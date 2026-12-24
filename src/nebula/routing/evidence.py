"""The labelled, validated material that calibration and the boundary's evaluation both use.

Plain-English logic: calibrating means counting how often each kind of field was right, so it needs fields that have been
read, validated AND compared with the printed truth. This loads them for the dev split from the Stage 2 results saved by
`python -m nebula.extraction.run`. The test split is refused here on purpose: thresholds are never fitted on it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import List, Tuple

from nebula.dataset.labels import SampleLabel, load_labels
from nebula.evaluation.metrics import FieldResult, score_card
from nebula.extraction.extractor import ExtractedCard
from nebula.paths import REPORTS_DIR
from nebula.routing.policy import trust_class
from nebula.validation import validate_card
from nebula.validation.types import MISSING, ValidatedCard


@dataclass
class CardMaterial:
    label: SampleLabel
    stage2: ExtractedCard
    validated: ValidatedCard
    stage2_fields: List[FieldResult]  # Stage 2's merged values, scored, each with Stage 2's confidence
    stage3_fields: List[FieldResult]  # Stage 3's final values, scored, each with the Stage 2 confidence of that field


def load_material(split: str = "dev") -> List[CardMaterial]:
    if split != "dev":
        raise ValueError("calibration and the boundary's tuning use the dev split only; the test split is sealed")
    saved = json.loads((REPORTS_DIR / "extraction_dev_fields.json").read_text(encoding="utf-8"))
    material = []
    for label in (item for item in load_labels() if item.split == "dev"):
        stage2 = ExtractedCard.from_dict(saved[label.id]["extracted"])
        validated = validate_card(stage2)
        confidences = stage2.confidences()
        before, _, _ = score_card(stage2.values(), label.record, confidences=confidences)
        after, _, _ = score_card(validated.values(), label.record, confidences=confidences)
        material.append(CardMaterial(label, stage2, validated, before, after))
    return material


def class_of(item: CardMaterial, result: FieldResult) -> str:
    """The trust class of the field Stage 3 produced for one true field (a true field nothing lined up with is 'missing')."""
    check = item.validated.fields.get(result.predicted_key) if result.predicted_key else None
    return trust_class(check) if check is not None else MISSING


def observations(item: CardMaterial) -> List[Tuple[str, bool]]:
    """(trust class, was the final value right) for every true field of one card."""
    return [(class_of(item, result), result.correct) for result in item.stage3_fields]
