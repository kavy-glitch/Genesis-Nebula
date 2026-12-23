"""The recipe for the labelled test set: one line per sample.

Plain-English logic: the hard cases are made on purpose, so the list of them is written down here where a
teammate can read it and argue with it. Each line says which split the card goes to, which layout it uses
and which problems are built into it (its tags). Cards that share a group belong to the same student. The
split is made by student, so one student's cards never end up on both sides.

What the tags do:
  blur, skew, noise, low_contrast, low_res, photo, stamp, pen_marks, rotated_90
                       damage the picture (see degrade.py).
  clean                a control: no damage and no contradiction.
  confusable_chars     the enrollment number is full of look-alike characters (0/O, 1/I, 5/S, 8/B).
  obscured_field       ink hides the fields listed in `obscure`. The truth stays in the label, so a good
                       system must flag the field instead of guessing it.
  sgpa_mismatch, credits_mismatch
                       the printed SGPA / total credits contradict the course table on the same card.
  reissue_conflict     in a group, the first card is the original and each later card re-issues the same
                       semester with one different grade. Each card agrees with itself; the two cards
                       disagree with each other.
  cgpa_history_conflict
                       in a group of semester 1 and semester 2, the semester 2 card prints a CGPA that does
                       not follow from the two semesters together.
  duplicate_scan       in a group, the same card scanned twice. No conflict should be reported (a control).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass(frozen=True)
class Spec:
    split: str  # "dev" or "test"
    layout: str  # "A" or "B"
    tags: Tuple[str, ...]
    group: Optional[str] = None  # cards with the same group are the same student
    semester: Optional[int] = None  # None means "pick one"
    obscure: Tuple[str, ...] = ()  # fields hidden by ink (with the obscured_field tag)


def _s(split, layout, *tags, group=None, semester=None, obscure=()) -> Spec:
    return Spec(split, layout, tuple(tags), group, semester, tuple(obscure))


RECIPES: List[Spec] = [
    # ---- dev: used while building and tuning ----
    _s("dev", "A", "clean"),
    _s("dev", "B", "clean"),
    _s("dev", "A", "confusable_chars"),
    _s("dev", "A", "blur"),
    _s("dev", "B", "skew"),
    _s("dev", "A", "noise"),
    _s("dev", "B", "low_contrast"),
    _s("dev", "A", "low_res"),
    _s("dev", "B", "photo"),
    _s("dev", "A", "stamp"),
    _s("dev", "B", "pen_marks"),
    _s("dev", "A", "rotated_90"),
    _s("dev", "B", "obscured_field", obscure=("cgpa",)),
    _s("dev", "A", "sgpa_mismatch"),
    _s("dev", "B", "credits_mismatch"),
    _s("dev", "A", "reissue_conflict", group="dev-reissue", semester=2),
    _s("dev", "A", "reissue_conflict", "blur", group="dev-reissue", semester=2),
    _s("dev", "B", "cgpa_history_conflict", group="dev-history", semester=1),
    _s("dev", "B", "cgpa_history_conflict", "low_contrast", group="dev-history", semester=2),
    _s("dev", "B", "duplicate_scan", group="dev-duplicate", semester=3),
    _s("dev", "B", "duplicate_scan", "noise", group="dev-duplicate", semester=3),
    # ---- test: sealed until the final comparison in Phase 7 ----
    _s("test", "A", "clean"),
    _s("test", "B", "clean"),
    _s("test", "A", "confusable_chars"),
    _s("test", "A", "blur"),
    _s("test", "B", "blur", "skew"),
    _s("test", "A", "skew"),
    _s("test", "B", "noise"),
    _s("test", "A", "noise", "low_contrast"),
    _s("test", "B", "low_contrast"),
    _s("test", "A", "low_res"),
    _s("test", "B", "low_res", "blur"),
    _s("test", "A", "photo"),
    _s("test", "B", "photo", "stamp"),
    _s("test", "B", "stamp"),
    _s("test", "A", "pen_marks", "noise"),
    _s("test", "B", "rotated_90"),
    _s("test", "A", "obscured_field", obscure=("sgpa",)),
    _s("test", "B", "obscured_field", "blur", obscure=("courses[2].grade",)),
    _s("test", "B", "sgpa_mismatch"),
    _s("test", "A", "credits_mismatch"),
    _s("test", "B", "reissue_conflict", group="test-reissue", semester=2),
    _s("test", "B", "reissue_conflict", "skew", group="test-reissue", semester=2),
    _s("test", "A", "cgpa_history_conflict", group="test-history", semester=1),
    _s("test", "A", "cgpa_history_conflict", "noise", group="test-history", semester=2),
    _s("test", "A", "duplicate_scan", group="test-duplicate", semester=4),
    _s("test", "A", "duplicate_scan", "blur", group="test-duplicate", semester=4),
]
