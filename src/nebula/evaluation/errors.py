"""List every wrong field, ready for the team's error analysis:  python -m nebula.evaluation.errors --split dev

Plain-English logic: each labelled sample goes through the same process_record() as the batch, then every field that
differs from the truth becomes one row of a CSV file, with the expected and actual value, the confidence and whether the
system caught it (sent it to a person). The category and notes columns are left empty: deciding WHY a value went wrong is
the team's analysis. The test split, and therefore "all", needs --final, because looking at it ends its being blind.
For documents of a new format, point --folder at images that each have a .json file of the same name holding the truth.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import List, Optional, Tuple

from nebula import templates as tpl
from nebula.dataset.labels import load_labels
from nebula.evaluation.metrics import score_card
from nebula.extraction.extractor import ExtractedCard
from nebula.paths import REPORTS_DIR, SAMPLES_DIR
from nebula.pipeline import finalise, process_record
from nebula.routing.policy import load_calibration, load_policy
from nebula.schema import GradeCardRecord
from nebula.validation import validate_card, validate_cards

COLUMNS = ["sample", "field", "expected", "actual", "confidence", "caught", "route", "category", "original_cause", "notes"]


def folder_items(folder: Path) -> List[Tuple[str, Path, GradeCardRecord]]:
    items = []
    for image in sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg")):
        truth = image.with_suffix(".json")
        if not truth.exists():
            raise FileNotFoundError(f"no truth file {truth.name} for {image.name}")
        data = json.loads(truth.read_text(encoding="utf-8"))
        items.append((image.stem, image, GradeCardRecord(**data.get("record", data))))
    return items


def split_items(split: str) -> List[Tuple[str, Path, GradeCardRecord]]:
    return [(l.id, SAMPLES_DIR / l.image, l.record) for l in load_labels() if split in ("all", l.split)]


def evaluate(items, registry: tpl.Registry, progress=lambda message: None) -> Tuple[List[dict], dict]:
    table, policy = load_calibration(), load_policy()
    records = {}
    for name, path, _ in items:
        progress(name)
        records[name] = process_record(path, registry, None, table=table, policy=policy)
    cards = {r["id"]: validate_card(ExtractedCard.from_dict(r["extraction"])) for r in records.values()}
    issues = validate_cards(cards)
    names = {r["id"]: name for name, r in records.items()}
    rows: List[dict] = []
    total = right = accepted = wrong_accepted = 0
    for name, _, truth in items:
        record = finalise(records[name], cards[records[name]["id"]], issues, names, table, policy)
        results, _, _ = score_card(record["fields"], truth, confidences=record["confidence"])
        automatic = record["route"] == "AUTO_ACCEPT"
        for result in results:
            total += 1
            right += result.correct
            accepted += automatic
            if result.correct:
                continue
            wrong_accepted += automatic
            rows.append({
                "sample": name, "field": result.key, "expected": result.truth, "actual": result.predicted,
                "confidence": result.confidence, "caught": "no" if automatic else "yes", "route": record["route"],
                "category": "", "original_cause": "", "notes": "",
            })
    summary = {
        "samples": len(items), "fields": total, "correct": right,
        "field_accuracy": round(right / total, 4) if total else None,
        "wrong_fields": total - right, "fields_in_auto_accepted_records": accepted,
        "wrong_and_auto_accepted": wrong_accepted,
    }
    return rows, summary


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="List every wrong field on labelled samples.")
    parser.add_argument("--split", choices=("dev", "test", "all"), default="dev")
    parser.add_argument("--folder", type=Path, help="your own labelled images instead of a split")
    parser.add_argument("--final", action="store_true", help="allow the sealed test split")
    parser.add_argument("--templates", type=Path, default=tpl.TEMPLATES_DIR)
    parser.add_argument("--out", type=Path, help="CSV file (default reports/errors_<name>.csv)")
    args = parser.parse_args(argv)
    if args.folder is None and args.split != "dev" and not args.final:
        print("the test split is sealed: add --final only for the real, one-time evaluation")
        return 2
    items = folder_items(args.folder) if args.folder else split_items(args.split)
    rows, summary = evaluate(items, tpl.Registry(args.templates), progress=lambda m: print(".", end="", flush=True))
    out = args.out or REPORTS_DIR / f"errors_{args.folder.name if args.folder else args.split}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"\n{summary}\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
