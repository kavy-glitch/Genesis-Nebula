"""Stage 3, VALIDATE across cards: cards that belong to the same student must agree with each other.

Plain-English logic: some contradictions cannot be seen on one card. A card can be perfectly consistent with itself and
still disagree with another card of the same student. Cards are grouped by enrollment number, then:

  same_student_same_details  two cards with one enrollment number must show the same name, programme and institute.
  same_semester_agrees       two cards for the same semester must carry the same courses, grades, credits and GPAs. Two
                             identical cards (the same card scanned twice) are fine; a re-issue that differs is a conflict.
  cgpa_follows_history       when the cards for semesters 1 to s are all present, the CGPA printed on semester s must equal
                             the credit-weighted average over all their courses.

Only values that ended with exactly one valid reading are compared; a field that is unknown is never treated as a mismatch.
As with the single-card rules, an issue is marked 'document' when every field involved was read cleanly and 'reading'
when any was shaky. The rules take validated cards only, so they know nothing about OCR.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from nebula.config import load_grading
from nebula.schema import course_field_key
from nebula.validation import rules
from nebula.validation.card import cause_of
from nebula.validation.types import CROSS_CARD, DOCUMENT, READING, TRUSTED_STATUSES, Issue, ValidatedCard

RULE_IDENTITY = "same_student_same_details"
RULE_SAME_SEMESTER = "same_semester_agrees"
RULE_HISTORY = "cgpa_follows_history"
CROSS_CARD_RULES = (RULE_IDENTITY, RULE_SAME_SEMESTER, RULE_HISTORY)
IDENTITY_FIELDS = ("student_name", "programme", "institute_name")

Row = Tuple[float, str, str, str]  # credits, grade, the credits field's key, the grade field's key


@dataclass
class _Facts:
    card_id: str
    card: ValidatedCard
    enrollment: Optional[str]
    semester: Optional[int]
    identity: Dict[str, Optional[str]]
    rows: Optional[Dict[str, Row]]  # normalised course code -> row; None when any row is not fully reliable
    sgpa: Optional[float]
    cgpa: Optional[float]
    total: Optional[float]


def _trusted(card: ValidatedCard, key: str):
    check = card.fields.get(key)
    return check.typed if check is not None and check.status in TRUSTED_STATUSES else None


def _facts(card_id: str, card: ValidatedCard) -> _Facts:
    rows: Optional[Dict[str, Row]] = {}
    for index in range(card.row_count):
        credits_key, grade_key = course_field_key(index, "credits"), course_field_key(index, "grade")
        code, credits, grade = _trusted(card, course_field_key(index, "course_code")), _trusted(card, credits_key), _trusted(card, grade_key)
        if code is None or credits is None or grade is None:
            rows = None
            break
        rows[code.upper().replace("-", "")] = (credits, grade, credits_key, grade_key)
    if card.row_count == 0:
        rows = None
    identity = {name: (str(_trusted(card, name)).casefold() if _trusted(card, name) is not None else None) for name in IDENTITY_FIELDS}
    return _Facts(
        card_id, card, _trusted(card, "enrollment_no"), _trusted(card, "semester"), identity, rows,
        _trusted(card, "sgpa"), _trusted(card, "cgpa"), _trusted(card, "total_credits"),
    )


def _cause(parts: Sequence[Tuple[_Facts, Sequence[str]]]) -> str:
    return READING if any(cause_of(facts.card.fields, keys) == READING for facts, keys in parts) else DOCUMENT


def _row_keys(facts: _Facts) -> List[str]:
    return [key for row in (facts.rows or {}).values() for key in row[2:]]


def _identity_issues(group: Sequence[_Facts]) -> List[Issue]:
    issues = []
    for a, b in combinations(group, 2):
        differing = [name for name in IDENTITY_FIELDS if a.identity[name] and b.identity[name] and a.identity[name] != b.identity[name]]
        if differing:
            fields = [f"{facts.card_id}:{name}" for name in differing for facts in (a, b)]
            message = f"cards with the same enrollment number show a different {', '.join(differing)}"
            issues.append(Issue(RULE_IDENTITY, CROSS_CARD, fields, [a.card_id, b.card_id], message, _cause([(a, differing), (b, differing)])))
    return issues


def _differences(a: _Facts, b: _Facts, tolerance: float) -> Tuple[List[str], List[str], List[str], bool]:
    """What differs between two cards of one semester: messages, keys on card a, keys on card b, a row only on one card."""
    messages: List[str] = []
    keys_a: List[str] = []
    keys_b: List[str] = []
    one_sided = False
    if a.rows is not None and b.rows is not None:
        for code in sorted(set(a.rows) | set(b.rows)):
            row_a, row_b = a.rows.get(code), b.rows.get(code)
            if row_a is None or row_b is None:
                messages.append(f"course {code} is on only one of the cards")
                one_sided = True
                continue
            if row_a[1] != row_b[1]:
                messages.append(f"course {code}: grade {row_a[1]} against {row_b[1]}")
                keys_a.append(row_a[3])
                keys_b.append(row_b[3])
            if abs(row_a[0] - row_b[0]) > 1e-9:
                messages.append(f"course {code}: credits {row_a[0]:g} against {row_b[0]:g}")
                keys_a.append(row_a[2])
                keys_b.append(row_b[2])
    for label, key, limit in (("SGPA", "sgpa", tolerance), ("CGPA", "cgpa", tolerance), ("total credits", "total", 1e-6)):
        value_a, value_b = getattr(a, key), getattr(b, key)
        if value_a is not None and value_b is not None and abs(value_a - value_b) > limit + 1e-9:
            messages.append(f"{label} {value_a:g} against {value_b:g}")
            field = "total_credits" if key == "total" else key
            keys_a.append(field)
            keys_b.append(field)
    return messages, keys_a, keys_b, one_sided


def _same_semester_issues(group: Sequence[_Facts], tolerance: float) -> List[Issue]:
    issues = []
    for a, b in combinations(group, 2):
        if a.semester is None or a.semester != b.semester:
            continue
        messages, keys_a, keys_b, one_sided = _differences(a, b, tolerance)
        if not messages:
            continue  # identical: the same card scanned twice is not a conflict
        cause = READING if one_sided else _cause([(a, keys_a), (b, keys_b)])
        fields = [f"{a.card_id}:{key}" for key in keys_a] + [f"{b.card_id}:{key}" for key in keys_b]
        issues.append(Issue(RULE_SAME_SEMESTER, CROSS_CARD, fields, [a.card_id, b.card_id], "; ".join(messages), cause))
    return issues


def _history_issues(group: Sequence[_Facts], tolerance: float) -> List[Issue]:
    by_semester: Dict[int, List[_Facts]] = {}
    for facts in group:
        if facts.semester is not None:
            by_semester.setdefault(facts.semester, []).append(facts)

    def representative(items: List[_Facts]) -> Optional[_Facts]:
        first = items[0]
        for other in items[1:]:
            if _differences(first, other, tolerance)[0]:
                return None  # conflicting cards for one semester: the same_semester rule reports it
        return first

    chosen = {semester: representative(items) for semester, items in by_semester.items()}
    issues = []
    for facts in group:
        semester = facts.semester
        if semester is None or semester < 2 or facts.cgpa is None:
            continue
        chain = [chosen.get(number) for number in range(1, semester + 1)]
        if any(link is None or link.rows is None for link in chain):
            continue  # an earlier semester is missing or unreliable, so the history cannot be checked
        expected = rules.recompute_gpa([(row[0], row[1]) for link in chain for row in link.rows.values()])
        if expected is not None and abs(expected - facts.cgpa) > tolerance + 1e-9:
            message = f"printed CGPA is {facts.cgpa:.2f}, but the courses of semesters 1 to {semester} give {expected:.2f}"
            parts = [(facts, ["cgpa"])] + [(link, _row_keys(link)) for link in chain]
            issues.append(Issue(RULE_HISTORY, CROSS_CARD, [f"{facts.card_id}:cgpa"], [link.card_id for link in chain], message, _cause(parts)))
    return issues


def validate_cards(cards: Mapping[str, ValidatedCard]) -> List[Issue]:
    """Compare validated cards of the same student. `cards` maps a card's id to its validated reading."""
    tolerance = load_grading().gpa_tolerance
    groups: Dict[str, List[_Facts]] = {}
    for card_id, card in cards.items():
        facts = _facts(card_id, card)
        if facts.enrollment is not None:
            groups.setdefault(facts.enrollment, []).append(facts)
    issues: List[Issue] = []
    for group in groups.values():
        if len(group) < 2:
            continue
        issues += _identity_issues(group)
        issues += _same_semester_issues(group, tolerance)
        issues += _history_issues(group, tolerance)
    return issues
