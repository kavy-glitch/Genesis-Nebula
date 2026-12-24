"""Scoring: how many fields were read correctly, and how many wrong values slipped through silently?

Plain-English logic: every field on a card (a header field, a summary field, or one cell of the course table)
is compared with the printed truth. We then count four things:

  correct        the value equals the truth after light tidying (numbers as numbers, names ignoring case
                 and extra spaces, IDs and grades exactly).
  accepted       the system let the value through without asking a human. The baseline accepts everything.
  silent error   a field that was accepted AND wrong. This is the number we most want to push down.
  review rate    the share of fields that were sent to a human.

The pipeline will be judged on the same numbers, so the comparison with the baseline is fair. Course rows are
lined up with the true rows by course code (so a row the reader skipped does not shift every row after it);
a true row with no match counts as missing, a predicted row with no match counts as spurious.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Sequence, Tuple

from nebula.schema import (
    COURSE_FIELDS,
    HEADER_FIELDS,
    SUMMARY_FIELDS,
    GradeCardRecord,
    base_field_name,
    course_field_key,
    field_group,
)

NUMBER_FIELDS = {"credits", "total_credits", "sgpa", "cgpa", "semester"}
EXACT_FIELDS = {"enrollment_no", "course_code", "grade"}


def _squash(value: Any) -> str:
    """Trim and collapse runs of white space."""
    return re.sub(r"\s+", " ", str(value)).strip()


def _as_decimal(value: Any) -> Optional[Decimal]:
    try:
        return Decimal(_squash(value))
    except (InvalidOperation, ValueError):
        return None


def values_match(name: str, predicted: Any, truth: Any) -> bool:
    """Is the predicted value the same as the printed truth? `name` is the field's own name, e.g. 'sgpa'."""
    if predicted is None:
        return False
    if name in NUMBER_FIELDS:
        left, right = _as_decimal(predicted), _as_decimal(truth)
        return left is not None and right is not None and left == right
    if name in EXACT_FIELDS:
        return _squash(predicted) == _squash(truth)
    return _squash(predicted).casefold() == _squash(truth).casefold()


@dataclass
class FieldResult:
    key: str  # e.g. 'sgpa' or 'courses[2].grade'
    correct: bool
    accepted: bool
    predicted: Optional[str]
    truth: str
    confidence: Optional[float] = None  # the system's confidence in this field, when it has one
    predicted_key: Optional[str] = None  # the key of the predicted field that was lined up with this true field

    @property
    def group(self) -> str:
        return field_group(self.key)

    @property
    def name(self) -> str:
        return base_field_name(self.key)


@dataclass
class SampleScore:
    sample_id: str
    tags: List[str]
    split: str
    fields: List[FieldResult] = field(default_factory=list)
    missing_rows: int = 0
    spurious_rows: int = 0
    layout: str = ""


def align_rows(predicted_rows: Sequence[dict], truth_rows: Sequence[Any]) -> Dict[int, int]:
    """Match each true course row to a predicted row. Returns {true index: predicted index}."""

    def code(value: Any) -> str:
        return _squash("" if value is None else value).upper()

    predicted_codes = [code(row.get("course_code")) for row in predicted_rows]
    truth_codes = [code(row.course_code) for row in truth_rows]
    matcher = difflib.SequenceMatcher(a=truth_codes, b=predicted_codes, autojunk=False)
    pairs: Dict[int, int] = {}
    for tag, truth_start, truth_end, predicted_start, predicted_end in matcher.get_opcodes():
        if tag in ("equal", "replace"):  # a misread code in a 'replace' block still lines up by position
            for offset in range(min(truth_end - truth_start, predicted_end - predicted_start)):
                pairs[truth_start + offset] = predicted_start + offset
    return pairs


def score_card(
    predicted: Optional[dict],
    truth: GradeCardRecord,
    accepted: Optional[Dict[str, bool]] = None,
    confidences: Optional[Dict[str, float]] = None,
) -> Tuple[List[FieldResult], int, int]:
    """Score one card. Returns (field results, missing rows, spurious rows).

    `accepted` says, per field key, whether the system let the value through without a human. Leave it out
    for a system that accepts everything (the baseline). A key missing from `accepted` counts as not accepted.

    `confidences` gives the system's confidence per field of the PREDICTION (keys such as 'sgpa' or 'courses[2].grade'
    as the system numbered its own rows). Each true field is scored with the confidence of the predicted field that was
    lined up with it, and 0 when nothing lined up.
    """
    predicted = predicted or {}
    results: List[FieldResult] = []

    def add(key: str, name: str, predicted_value: Any, truth_value: Any, confidence: Optional[float] = None, predicted_key: Optional[str] = None) -> None:
        results.append(
            FieldResult(
                key=key,
                correct=values_match(name, predicted_value, truth_value),
                accepted=True if accepted is None else bool(accepted.get(key, False)),
                predicted=None if predicted_value is None else _squash(predicted_value),
                truth=_squash(truth_value),
                confidence=confidence,
                predicted_key=predicted_key,
            )
        )

    for name in HEADER_FIELDS + SUMMARY_FIELDS:
        add(name, name, predicted.get(name), getattr(truth, name), None if confidences is None else confidences.get(name, 0.0), name)

    predicted_rows = predicted.get("courses") or []
    pairs = align_rows(predicted_rows, truth.courses)
    for index, truth_row in enumerate(truth.courses):
        predicted_row = predicted_rows[pairs[index]] if index in pairs else {}
        for name in COURSE_FIELDS:
            confidence = None
            if confidences is not None:
                confidence = confidences.get(course_field_key(pairs[index], name), 0.0) if index in pairs else 0.0
            predicted_key = course_field_key(pairs[index], name) if index in pairs else None
            add(course_field_key(index, name), name, predicted_row.get(name), getattr(truth_row, name), confidence, predicted_key)

    missing = len(truth.courses) - len(pairs)
    spurious = len(predicted_rows) - len(pairs)
    return results, missing, spurious


def _accuracy(items: Sequence[FieldResult]) -> Optional[float]:
    return round(sum(item.correct for item in items) / len(items), 4) if items else None


def summarize(scores: Sequence[SampleScore]) -> dict:
    """Turn per-card scores into the headline numbers, plus breakdowns for the error analysis."""
    fields = [item for score in scores for item in score.fields]
    accepted = [item for item in fields if item.accepted]
    silent = sum(1 for item in accepted if not item.correct)

    by_tag = {}
    for tag in sorted({tag for score in scores for tag in score.tags}):
        subset = [score for score in scores if tag in score.tags]
        by_tag[tag] = {
            "samples": len(subset),
            "field_accuracy": _accuracy([item for score in subset for item in score.fields]),
        }

    by_layout = {}
    for layout in sorted({score.layout for score in scores if score.layout}):
        subset = [score for score in scores if score.layout == layout]
        by_layout[layout] = {
            "samples": len(subset),
            "field_accuracy": _accuracy([item for score in subset for item in score.fields]),
        }

    return {
        "samples": len(scores),
        "fields": len(fields),
        "field_accuracy": _accuracy(fields),
        "card_exact_match": round(sum(all(i.correct for i in s.fields) for s in scores) / len(scores), 4) if scores else None,
        "auto_accept_rate": round(len(accepted) / len(fields), 4) if fields else None,
        "review_rate": round(1 - len(accepted) / len(fields), 4) if fields else None,
        "silent_errors": silent,
        "silent_error_rate": round(silent / len(accepted), 4) if accepted else None,
        "missing_rows": sum(score.missing_rows for score in scores),
        "spurious_rows": sum(score.spurious_rows for score in scores),
        "by_group": {group: _accuracy([i for i in fields if i.group == group]) for group in ("header", "summary", "course")},
        "by_field": {name: _accuracy([i for i in fields if i.name == name]) for name in sorted({i.name for i in fields})},
        "by_tag": by_tag,
        "by_layout": by_layout,
    }
