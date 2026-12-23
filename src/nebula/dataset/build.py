"""Builds the labelled test set:  python -m nebula.dataset.build

Plain-English logic: this reads the recipe list, invents the students, draws and damages each card, and writes
the picture to data/samples and its label to data/labels. The finished set is committed to the repo and treated
as frozen, so everyone scores the same files. This command only exists to recreate it, so it refuses to
overwrite an existing set unless you pass --force. The labels are repeatable from the seed; the pictures can
differ in tiny ways between operating systems because font drawing differs, which is one more reason to commit
the pictures instead of rebuilding them on each machine.
"""
from __future__ import annotations

import argparse
import copy
import random
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional

from nebula.dataset.degrade import degrade
from nebula.dataset.labels import SampleLabel, write_label
from nebula.dataset.recipes import RECIPES
from nebula.dataset.render import render_card
from nebula.dataset.synth import (
    Student,
    make_student,
    record_for,
    with_reissued_grade,
    with_wrong_cgpa,
    with_wrong_sgpa,
    with_wrong_total_credits,
)
from nebula.paths import DATA_DIR
from nebula.schema import GradeCardRecord

SEED = 20261213
IMAGE_SUFFIXES = (".png", ".jpg")


def _files(folder: Path, suffixes) -> List[Path]:
    return [path for path in folder.glob("*") if path.suffix.lower() in suffixes]


def build_dataset(
    out_dir: Path = DATA_DIR,
    seed: int = SEED,
    force: bool = False,
    limit: Optional[int] = None,
) -> List[SampleLabel]:
    """Create images and labels under out_dir. `limit` builds only the first N recipes (used by tests)."""
    out_dir = Path(out_dir)
    samples_dir, labels_dir = out_dir / "samples", out_dir / "labels"
    samples_dir.mkdir(parents=True, exist_ok=True)
    labels_dir.mkdir(parents=True, exist_ok=True)

    existing = _files(samples_dir, IMAGE_SUFFIXES) + _files(labels_dir, (".json",))
    if existing and not force:
        raise FileExistsError(
            f"{out_dir} already holds a test set, and it is frozen. Use --force only if you really mean to rebuild it."
        )
    for path in existing:
        path.unlink()

    rng = random.Random(seed)
    group_last_semester: Dict[str, int] = {}
    for spec in RECIPES:
        if spec.group:
            group_last_semester[spec.group] = max(group_last_semester.get(spec.group, 0), spec.semester or 1)

    group_student: Dict[str, Student] = {}
    group_base: Dict[str, dict] = {}
    used_enrollments = set()
    student_count = 0
    split_count: Counter = Counter()
    labels: List[SampleLabel] = []

    for index, spec in enumerate(RECIPES[:limit]):
        tags = set(spec.tags)
        confusable = "confusable_chars" in tags

        first_in_group = True
        if spec.group:
            first_in_group = spec.group not in group_student
            if first_in_group:
                student_count += 1
                group_student[spec.group] = make_student(
                    rng, student_count, used_enrollments, group_last_semester[spec.group], confusable
                )
            student = group_student[spec.group]
            semester = spec.semester or 1
        else:
            semester = spec.semester or rng.randint(1, 4)
            student_count += 1
            student = make_student(rng, student_count, used_enrollments, semester, confusable)

        base = record_for(student, semester)
        if spec.group and not first_in_group and "reissue_conflict" in tags:
            record = with_reissued_grade(rng, student, semester, group_base[spec.group])
        elif spec.group and not first_in_group and "duplicate_scan" in tags:
            record = copy.deepcopy(group_base[spec.group])
        else:
            record = base
            if "sgpa_mismatch" in tags:
                record = with_wrong_sgpa(rng, record)
            if "credits_mismatch" in tags:
                record = with_wrong_total_credits(rng, record)
            if "cgpa_history_conflict" in tags and semester == group_last_semester[spec.group]:
                record = with_wrong_cgpa(rng, record)
        if spec.group and first_in_group:
            group_base[spec.group] = base

        image, boxes = render_card(record, spec.layout)
        image, extension = degrade(image, boxes, spec.tags, spec.obscure, seed=seed * 1000 + index)

        split_count[spec.split] += 1
        sample_id = f"{spec.split}_{split_count[spec.split]:02d}"
        image_name = f"{sample_id}.{extension}"
        if extension == "jpg":
            image.convert("RGB").save(samples_dir / image_name, format="JPEG", quality=60 if "photo" in tags else 80)
        else:
            image.save(samples_dir / image_name, format="PNG")

        label = SampleLabel(
            id=sample_id,
            image=image_name,
            student_id=student.student_id,
            split=spec.split,
            layout=spec.layout,
            tags=list(spec.tags),
            obscured_fields=list(spec.obscure),
            record=GradeCardRecord(**record),
        )
        write_label(label, labels_dir)
        labels.append(label)

    return labels


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Rebuild the synthetic labelled test set.")
    parser.add_argument("--out", type=Path, default=DATA_DIR, help="folder that holds samples/ and labels/")
    parser.add_argument("--force", action="store_true", help="overwrite an existing (frozen) test set")
    args = parser.parse_args(argv)
    labels = build_dataset(args.out, force=args.force)
    splits = Counter(label.split for label in labels)
    tags = Counter(tag for label in labels for tag in label.tags)
    print(f"Built {len(labels)} samples in {args.out}: {dict(splits)}")
    print("Samples per tag:", dict(sorted(tags.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
