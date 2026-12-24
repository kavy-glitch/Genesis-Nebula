"""Measuring calibration: when a system says "90% sure", is it right about 90% of the time?

Plain-English logic: a confidence score that ranks fields well can still be a bad probability (Stage 2's scores are
like that: fields scored 0.45 are right three times in four). Calibration measures the gap and fixes it. Four tools:

  wilson_interval            how sure we can be about an accuracy measured on a small sample. 10 right out of 10 is
                             compatible with a true accuracy as low as 72%, so a perfect small sample proves little.
  brier_score                the average squared gap between the stated probability and what happened (0 is perfect).
  reliability_table          fields grouped by stated confidence, with the accuracy actually observed in each group.
  expected_calibration_error the average gap between stated confidence and observed accuracy, weighted by group size.

All of them take plain (probability, was it right) pairs, so they work on any scores.
"""
from __future__ import annotations

import math
from statistics import NormalDist
from typing import List, Sequence, Tuple

Pair = Tuple[float, bool]
EDGES = (0.0, 0.2, 0.4, 0.6, 0.8, 0.9, 1.0000001)


def z_for(confidence_level: float) -> float:
    """The normal-distribution multiplier for a two-sided confidence level (0.95 gives 1.96)."""
    return NormalDist().inv_cdf(0.5 + confidence_level / 2.0)


def wilson_interval(right: int, total: int, z: float = 1.96) -> Tuple[float, float]:
    """The Wilson score interval for an accuracy of right/total. With no data it is the whole range, 0 to 1."""
    if total == 0:
        return 0.0, 1.0
    p = right / total
    denominator = 1.0 + z * z / total
    centre = (p + z * z / (2.0 * total)) / denominator
    half = z * math.sqrt(p * (1.0 - p) / total + z * z / (4.0 * total * total)) / denominator
    return max(0.0, centre - half), min(1.0, centre + half)


def brier_score(pairs: Sequence[Pair]) -> float:
    """Mean squared gap between the stated probability and the outcome (1 if right, 0 if wrong)."""
    return sum((probability - float(correct)) ** 2 for probability, correct in pairs) / len(pairs)


def reliability_table(pairs: Sequence[Pair], edges: Sequence[float] = EDGES) -> List[dict]:
    """For each confidence band: how many fields, the mean stated confidence, and the accuracy actually observed."""
    rows = []
    for low, high in zip(edges, edges[1:]):
        band = [(probability, correct) for probability, correct in pairs if low <= probability < high]
        if band:
            rows.append(
                {
                    "from": low,
                    "to": min(high, 1.0),
                    "fields": len(band),
                    "mean_confidence": round(sum(p for p, _ in band) / len(band), 4),
                    "accuracy": round(sum(correct for _, correct in band) / len(band), 4),
                }
            )
    return rows


def expected_calibration_error(pairs: Sequence[Pair], edges: Sequence[float] = EDGES) -> float:
    """Average |stated confidence - observed accuracy| over the bands, weighted by how many fields each holds."""
    total = len(pairs)
    return sum(row["fields"] / total * abs(row["accuracy"] - row["mean_confidence"]) for row in reliability_table(pairs, edges))
