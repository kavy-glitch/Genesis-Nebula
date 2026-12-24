"""The arithmetic rules inside one card.

Plain-English logic: a grade card summarises itself, so its numbers must agree with each other. These rules recompute
what the card should say from its own course table and compare it with what it says:

  sgpa_matches_courses            SGPA is the credit-weighted average of the grade points, rounded half-up to 2 places
                                  (allowing a small tolerance, because institutes round in different ways).
  total_credits_match_courses     the printed total is the sum of the course credits.
  cgpa_equals_sgpa_in_semester_1  in the first semester there is no history, so CGPA must equal SGPA.
  no_duplicate_courses            the same course is not listed twice.

They are pure functions of already-checked values. They know nothing about OCR, confidences or engines, so they stay
independent of how the values were read. A rule that cannot run because an input is not valid is reported as skipped,
never as passed.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from nebula.config import load_grading
from nebula.schema import course_field_key

RULE_SGPA = "sgpa_matches_courses"
RULE_TOTAL = "total_credits_match_courses"
RULE_FIRST_SEMESTER = "cgpa_equals_sgpa_in_semester_1"
RULE_DUPLICATES = "no_duplicate_courses"
WITHIN_CARD_RULES = (RULE_SGPA, RULE_TOTAL, RULE_FIRST_SEMESTER, RULE_DUPLICATES)


def recompute_gpa(pairs: Sequence[Tuple[float, str]]) -> Optional[float]:
    """The credit-weighted average of grade points for (credits, grade) pairs, rounded half-up to two places."""
    scale = load_grading().grade_scale
    credits = [Decimal(str(credit)) for credit, _ in pairs]
    total = sum(credits, Decimal(0))
    if total == 0:
        return None
    weighted = sum((credit * Decimal(str(scale[grade])) for credit, (_, grade) in zip(credits, pairs)), Decimal(0))
    return float((weighted / total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def check_sgpa(pairs: Sequence[Tuple[float, str]], sgpa: float, tolerance: float) -> Optional[str]:
    expected = recompute_gpa(pairs)
    if expected is None or abs(expected - sgpa) <= tolerance + 1e-9:
        return None
    return f"printed SGPA is {sgpa:.2f}, but the courses give {expected:.2f}"


def check_total_credits(credits: Sequence[float], total: float) -> Optional[str]:
    summed = float(sum(Decimal(str(credit)) for credit in credits))
    if abs(summed - total) < 1e-6:
        return None
    return f"printed total credits are {total:g}, but the courses add up to {summed:g}"


def check_first_semester(sgpa: float, cgpa: float, tolerance: float) -> Optional[str]:
    if abs(sgpa - cgpa) <= tolerance + 1e-9:
        return None
    return f"in semester 1 the CGPA must equal the SGPA, but they are {cgpa:.2f} and {sgpa:.2f}"


def check_duplicates(codes: Sequence[str]) -> Optional[str]:
    seen, repeated = set(), []
    for code in codes:
        key = code.upper().replace("-", "")
        if key in seen and code not in repeated:
            repeated.append(code)
        seen.add(key)
    return f"the course {', '.join(repeated)} is listed more than once" if repeated else None


def run_arithmetic(typed: Mapping[str, Any], row_count: int, tolerance: float) -> Tuple[Dict[str, Optional[str]], List[str]]:
    """Run every rule whose inputs are available. Returns ({rule: message or None if it holds}, rules that could not run).

    `typed` maps field keys to valid typed values; keys without a valid value are simply absent or None.
    """
    rows = [(typed.get(course_field_key(i, "credits")), typed.get(course_field_key(i, "grade"))) for i in range(row_count)]
    credits_known = row_count > 0 and all(credit is not None for credit, _ in rows)
    grades_known = credits_known and all(grade is not None for _, grade in rows)
    results: Dict[str, Optional[str]] = {}
    skipped: List[str] = []

    if grades_known and typed.get("sgpa") is not None:
        results[RULE_SGPA] = check_sgpa(rows, typed["sgpa"], tolerance)
    else:
        skipped.append(RULE_SGPA)

    if credits_known and typed.get("total_credits") is not None:
        results[RULE_TOTAL] = check_total_credits([credit for credit, _ in rows], typed["total_credits"])
    else:
        skipped.append(RULE_TOTAL)

    semester = typed.get("semester")
    if semester is None:
        skipped.append(RULE_FIRST_SEMESTER)
    elif semester == 1:  # in any later semester this rule does not apply, so it is neither checked nor skipped
        if typed.get("sgpa") is not None and typed.get("cgpa") is not None:
            results[RULE_FIRST_SEMESTER] = check_first_semester(typed["sgpa"], typed["cgpa"], tolerance)
        else:
            skipped.append(RULE_FIRST_SEMESTER)

    codes = [typed.get(course_field_key(i, "course_code")) for i in range(row_count)]
    if row_count > 0 and all(code is not None for code in codes):
        results[RULE_DUPLICATES] = check_duplicates(codes)
    else:
        skipped.append(RULE_DUPLICATES)
    return results, skipped


def rule_fields(rule: str, row_count: int) -> List[str]:
    """The field keys a rule looks at."""
    credits = [course_field_key(i, "credits") for i in range(row_count)]
    grades = [course_field_key(i, "grade") for i in range(row_count)]
    codes = [course_field_key(i, "course_code") for i in range(row_count)]
    return {
        RULE_SGPA: ["sgpa", *credits, *grades],
        RULE_TOTAL: ["total_credits", *credits],
        RULE_FIRST_SEMESTER: ["semester", "sgpa", "cgpa"],
        RULE_DUPLICATES: codes,
    }[rule]
