"""The label stored next to every sample image.

Plain-English logic: each sample image has one JSON label. It says what is truly printed on the card (the
ground truth), which hard cases were built in (the tags), and which split the card belongs to. The label
records what is PRINTED even when the card contradicts itself: the pipeline's job is to read the card
faithfully and then flag the contradiction, not to quietly repair it.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from nebula.paths import LABELS_DIR
from nebula.schema import GradeCardRecord, field_keys

# Damage done to the picture.
IMAGE_TAGS = ("blur", "skew", "noise", "low_contrast", "low_res", "photo", "stamp", "pen_marks", "rotated_90")
# Properties of the content. The conflict tags mean the printed content contradicts itself or another card.
WITHIN_CARD_CONFLICTS = ("sgpa_mismatch", "credits_mismatch")
CROSS_CARD_CONFLICTS = ("reissue_conflict", "cgpa_history_conflict")
CONFLICT_TAGS = WITHIN_CARD_CONFLICTS + CROSS_CARD_CONFLICTS
CONTENT_TAGS = ("clean", "confusable_chars", "obscured_field", "duplicate_scan") + CONFLICT_TAGS
ALL_TAGS = IMAGE_TAGS + CONTENT_TAGS


class SampleLabel(BaseModel):
    """Ground truth for one sample image."""

    model_config = ConfigDict(extra="forbid")

    id: str
    image: str  # a plain file name inside data/samples, never a path
    student_id: str
    split: Literal["dev", "test"]
    layout: Literal["A", "B"]
    tags: List[str] = Field(min_length=1)
    obscured_fields: List[str] = Field(default_factory=list)
    record: GradeCardRecord

    @field_validator("id", "image")
    @classmethod
    def _plain_name(cls, value: str) -> str:
        if re.search(r"[\\/]", value):
            raise ValueError("must be a plain name without folders, so it works on every operating system")
        return value

    @field_validator("tags")
    @classmethod
    def _known_tags(cls, value: List[str]) -> List[str]:
        unknown = sorted(set(value) - set(ALL_TAGS))
        if unknown:
            raise ValueError(f"unknown tags: {unknown}")
        if len(set(value)) != len(value):
            raise ValueError("duplicate tags")
        return value

    @model_validator(mode="after")
    def _obscured_fields_match_the_record(self) -> "SampleLabel":
        valid = set(field_keys(self.record))
        unknown = [key for key in self.obscured_fields if key not in valid]
        if unknown:
            raise ValueError(f"obscured_fields not found in the record: {unknown}")
        if bool(self.obscured_fields) != ("obscured_field" in self.tags):
            raise ValueError("the tag 'obscured_field' and a non-empty obscured_fields must go together")
        return self


def load_labels(labels_dir: Path = LABELS_DIR) -> List[SampleLabel]:
    """Read every label file in a folder, sorted by id."""
    paths = sorted(Path(labels_dir).glob("*.json"))
    labels = [SampleLabel.model_validate_json(path.read_text(encoding="utf-8")) for path in paths]
    return sorted(labels, key=lambda label: label.id)


def write_label(label: SampleLabel, labels_dir: Path) -> Path:
    """Write one label as JSON with the same line endings on every operating system."""
    path = Path(labels_dir) / f"{label.id}.json"
    path.write_text(label.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    return path
