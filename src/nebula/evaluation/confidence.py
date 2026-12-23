"""Does a confidence score rank fields from most to least trustworthy, and what would each cut-off cost?

Plain-English logic: a confidence score is only useful if the fields it rates highly really are right more often than
the ones it rates lowly. Two views answer that. AUROC is the chance that a randomly chosen right field has a higher
confidence than a randomly chosen wrong one (1.0 is a perfect ranking, 0.5 is no better than a coin). The threshold
table shows, for each possible cut-off, how many fields would go to a human (review rate), how many wrong values
would still slip through (silent errors), and what share of all the wrong fields the cut-off catches. This is the raw
material for choosing the automation boundary in Phase 5. The scores are not probabilities yet, so these numbers
describe ranking quality, not calibration.
"""
from __future__ import annotations

from dataclasses import replace
from typing import List, Optional, Sequence, Tuple

from nebula.evaluation.metrics import FieldResult, SampleScore, summarize

THRESHOLDS = (0.5, 0.6, 0.7, 0.8, 0.9, 0.95)


def pairs_of(scores: Sequence[SampleScore]) -> List[Tuple[float, bool]]:
    """(confidence, was it correct) for every field of every card."""
    return [(item.confidence or 0.0, item.correct) for score in scores for item in score.fields]


def auroc(pairs: Sequence[Tuple[float, bool]]) -> Optional[float]:
    """Chance that a random right field outranks a random wrong one; ties count half. None if either kind is missing."""
    right = [confidence for confidence, correct in pairs if correct]
    wrong = [confidence for confidence, correct in pairs if not correct]
    if not right or not wrong:
        return None
    wins = sum((r > w) + 0.5 * (r == w) for r in right for w in wrong)
    return wins / (len(right) * len(wrong))


def describe(pairs: Sequence[Tuple[float, bool]]) -> dict:
    right = [confidence for confidence, correct in pairs if correct]
    wrong = [confidence for confidence, correct in pairs if not correct]
    score = auroc(pairs)
    return {
        "fields": len(pairs),
        "wrong_fields": len(wrong),
        "mean_confidence_right": round(sum(right) / len(right), 4) if right else None,
        "mean_confidence_wrong": round(sum(wrong) / len(wrong), 4) if wrong else None,
        "auroc": round(score, 4) if score is not None else None,
    }


def accept_above(fields: Sequence[FieldResult], threshold: float) -> List[FieldResult]:
    """The same fields, with 'accepted' set to: confidence at or above the threshold."""
    return [replace(item, accepted=(item.confidence or 0.0) >= threshold) for item in fields]


def sweep(scores: Sequence[SampleScore], thresholds: Sequence[float] = THRESHOLDS) -> List[dict]:
    """For each cut-off: review rate, wrong values accepted, silent error rate, and share of wrong values caught."""
    total_wrong = sum(1 for score in scores for item in score.fields if not item.correct)
    table = []
    for threshold in thresholds:
        summary = summarize([replace(score, fields=accept_above(score.fields, threshold)) for score in scores])
        table.append(
            {
                "threshold": threshold,
                "review_rate": summary["review_rate"],
                "wrong_accepted": summary["silent_errors"],
                "silent_error_rate": summary["silent_error_rate"],
                "wrong_caught": round(1 - summary["silent_errors"] / total_wrong, 4) if total_wrong else None,
            }
        )
    return table
