"""Stage 3, VALIDATE one card: Stage 2's readings in; a checked value, a status and any problems out.

Plain-English logic, in order:

  1. Every field is settled on its own (fields.py): each reading is tidied and tested against the schema, and the rules
     choose between the two engines' readings where they can.
  2. Fields that are still ambiguous (two different valid readings) may be decided by arithmetic. Every combination of the
     candidate readings is tried against the card's own sums (SGPA, total credits ...). If exactly one combination makes
     the card add up, that is the answer, and it is strong evidence because an accidental fit is unlikely. If none or
     several fit, the field stays ambiguous for a human.
  3. The arithmetic rules (rules.py) run on the values that ended with one valid reading. A violated rule becomes an
     issue naming the fields involved. If every involved field was read cleanly the cause is marked 'document' (the card
     contradicts itself); if any was shaky it is marked 'reading' (a misreading is more likely). Rules whose inputs are
     not valid are listed as skipped, never as passed.
  4. For a field that is missing or invalid, a value worked out from the others (for example, the SGPA recomputed from the
     courses) is offered as a suggestion for a human to confirm. It is never applied.
  5. If every field ended with one valid value, the typed record is built.

Nothing here uses Stage 2's confidence: the judgement rests on the values alone, so it is independent of how they were read.
"""
from __future__ import annotations

import itertools
from typing import Any, Dict, List, Sequence, Tuple

from nebula.config import load_grading
from nebula.extraction.extractor import ExtractedCard
from nebula.schema import COURSE_FIELDS, HEADER_FIELDS, SUMMARY_FIELDS, GradeCardRecord, base_field_name, course_field_key
from nebula.validation import rules
from nebula.validation.fields import settle
from nebula.validation.types import (
    AMBIGUOUS,
    DOCUMENT,
    INVALID,
    MISSING,
    OK,
    READING,
    RESOLVED,
    TRUSTED_STATUSES,
    WITHIN_CARD,
    FieldCheck,
    Issue,
    ValidatedCard,
)

MAX_COMBINATIONS = 64  # more candidate combinations than this are left to a human


def _arithmetic_keys(row_count: int) -> set:
    keys = {"semester", "sgpa", "cgpa", "total_credits"}
    for row in range(row_count):
        keys.update(course_field_key(row, name) for name in ("credits", "grade"))
    return keys


def _typed(checks: Dict[str, FieldCheck]) -> Dict[str, Any]:
    """Valid typed values of the fields that ended with exactly one valid reading."""
    return {key: check.typed for key, check in checks.items() if check.status in TRUSTED_STATUSES}


def cause_of(checks: Dict[str, FieldCheck], keys: Sequence[str]) -> str:
    """'document' if every involved field was read cleanly, otherwise 'reading'."""
    for key in keys:
        check = checks.get(key)
        if check is None or check.status != OK or check.flags:
            return READING
    return DOCUMENT


def _resolve_jointly(checks: Dict[str, FieldCheck], options: Dict[str, list], row_count: int, tolerance: float) -> None:
    """Let the card's own arithmetic decide between candidate readings, when exactly one combination fits."""
    usable = _arithmetic_keys(row_count)
    ambiguous = [key for key, check in checks.items() if check.status == AMBIGUOUS and key in usable]
    if not ambiguous:
        return
    choices = [options[key] for key in ambiguous]
    combinations = 1
    for choice in choices:
        combinations *= len(choice)
    if combinations > MAX_COMBINATIONS:
        return
    base = _typed(checks)
    passing = []
    for combination in itertools.product(*choices):
        typed = dict(base)
        typed.update({key: picked[1] for key, picked in zip(ambiguous, combination)})
        results, _ = rules.run_arithmetic(typed, row_count, tolerance)
        involved = [rule for rule in results if set(rules.rule_fields(rule, row_count)) & set(ambiguous)]
        if involved and all(results[rule] is None for rule in involved):
            passing.append((combination, involved))
    if len(passing) != 1:
        return
    combination, involved = passing[0]
    for key, (text, typed_value) in zip(ambiguous, combination):
        check = checks[key]
        check.value, check.typed, check.status = text, typed_value, RESOLVED
        check.reasons = check.reasons + [f"only this reading makes the card add up ({', '.join(involved)})"]


def _suggest(checks: Dict[str, FieldCheck], row_count: int) -> None:
    """Offer a value worked out from other fields for a missing or unusable field. Never applied."""
    typed = _typed(checks)
    pairs = [(typed.get(course_field_key(i, "credits")), typed.get(course_field_key(i, "grade"))) for i in range(row_count)]
    unusable = (INVALID, MISSING, AMBIGUOUS)

    def offer(key: str, value: str, how: str) -> None:
        if key in checks and checks[key].status in unusable:
            checks[key].suggestion = value
            checks[key].reasons = checks[key].reasons + [f"{how}; a person must confirm it"]

    if row_count and all(credit is not None for credit, _ in pairs):
        offer("total_credits", f"{sum(credit for credit, _ in pairs):g}", "worked out as the sum of the course credits")
        if all(grade is not None for _, grade in pairs):
            expected = rules.recompute_gpa(pairs)
            if expected is not None:
                offer("sgpa", f"{expected:.2f}", "recomputed from the courses")
    if typed.get("semester") == 1 and typed.get("sgpa") is not None:
        offer("cgpa", f"{typed['sgpa']:.2f}", "in semester 1 the CGPA equals the SGPA")


def _build_record(checks: Dict[str, FieldCheck], row_count: int):
    if row_count == 0 or any(check.status not in TRUSTED_STATUSES for check in checks.values()):
        return None
    data = {name: checks[name].value for name in HEADER_FIELDS + SUMMARY_FIELDS}
    data["courses"] = [{name: checks[course_field_key(row, name)].value for name in COURSE_FIELDS} for row in range(row_count)]
    try:
        return GradeCardRecord(**data)
    except ValueError:
        return None


def validate_card(extracted: ExtractedCard) -> ValidatedCard:
    """Check one card's fields and the arithmetic between them."""
    tolerance = load_grading().gpa_tolerance
    row_count = extracted.row_count
    checks: Dict[str, FieldCheck] = {}
    options: Dict[str, list] = {}
    for key, reading in extracted.fields.items():
        settled = settle(base_field_name(key), list(reading.engines.values()), reading.value)
        checks[key] = FieldCheck(
            key=key,
            value=settled.value,
            status=settled.status,
            typed=settled.typed,
            stage2_value=reading.value,
            readings=[value for value in dict.fromkeys(reading.engines.values()) if value],
            reasons=list(settled.reasons),
            flags=list(reading.flags),
        )
        options[key] = settled.options

    _resolve_jointly(checks, options, row_count, tolerance)
    results, skipped = rules.run_arithmetic(_typed(checks), row_count, tolerance)
    issues: List[Issue] = []
    for rule, message in results.items():
        if message is not None:
            keys = rules.rule_fields(rule, row_count)
            issues.append(Issue(rule, WITHIN_CARD, keys, [], message, cause_of(checks, keys)))
    _suggest(checks, row_count)
    return ValidatedCard(checks, row_count, issues, skipped, _build_record(checks, row_count))
