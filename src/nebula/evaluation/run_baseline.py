"""Run the simple baseline on one split and score it:  python -m nebula.evaluation.run_baseline --split dev

Plain-English logic: the labelled set has two halves. dev is for building and tuning; test stays sealed until the
final comparison in Phase 7, so we never tune on the data that gives the final numbers. This command therefore
refuses to SCORE the test split unless you pass --final. Use --check to prove the baseline can process every image
of a split without computing any score.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Dict, List, Optional

from nebula.dataset.labels import load_labels
from nebula.evaluation.baseline import BASELINE_PSM, predict
from nebula.evaluation.metrics import SampleScore, score_card, summarize
from nebula.paths import REPORTS_DIR, SAMPLES_DIR
from nebula.tesseract import configure


def _engine_name() -> str:
    import pytesseract

    configure()
    return f"Tesseract {pytesseract.get_tesseract_version()}"


def _percent(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _print_summary(summary: dict, split: str, engine: str, psm: int, clean: bool = False) -> None:
    name = "Baseline reader + Stage 1 cleaning" if clean else "Baseline"
    print(f"{name} on {split}: {summary['samples']} samples, {summary['fields']} fields ({engine}, psm {psm})")
    print(f"  field accuracy    : {_percent(summary['field_accuracy'])}")
    print(f"  card exact match  : {_percent(summary['card_exact_match'])}")
    print(f"  review rate       : {_percent(summary['review_rate'])}  (the baseline never asks a human)")
    print(f"  silent error rate : {_percent(summary['silent_error_rate'])}  ({summary['silent_errors']} wrong fields accepted)")
    print(f"  missing rows      : {summary['missing_rows']}, spurious rows: {summary['spurious_rows']}")
    print("  by group          : " + ", ".join(f"{group} {_percent(value)}" for group, value in summary["by_group"].items()))
    print("  by layout         : " + ", ".join(f"{name} {_percent(info['field_accuracy'])}" for name, info in summary["by_layout"].items()))
    weakest = sorted(summary["by_tag"].items(), key=lambda item: (item[1]["field_accuracy"] is None, item[1]["field_accuracy"]))[:6]
    print("  weakest tags      : " + ", ".join(f"{tag} {_percent(info['field_accuracy'])}" for tag, info in weakest))


def _write_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run the simple baseline on one split of the labelled test set.")
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--psm", type=int, default=BASELINE_PSM, help="Tesseract page-segmentation mode")
    parser.add_argument("--final", action="store_true", help="allow SCORING the sealed test split (Phase 7 only)")
    parser.add_argument("--check", action="store_true", help="only check that every image can be processed; computes no scores")
    parser.add_argument("--clean", action="store_true", help="read Stage 1 cleaned pictures instead of the raw ones (an ablation, not the baseline)")
    parser.add_argument("--no-save", action="store_true", help="print the summary but do not write report files")
    args = parser.parse_args(argv)

    if args.split == "test" and not (args.final or args.check):
        print(
            "The test split is sealed until the final comparison in Phase 7.\n"
            "Use --check to confirm the baseline can process it (no scores), or --final to score it."
        )
        return 2

    labels = [label for label in load_labels() if label.split == args.split]
    if not labels:
        print(f"No labelled samples found for the {args.split} split.")
        return 1

    engine = _engine_name()
    scores: List[SampleScore] = []
    predictions: Dict[str, Optional[dict]] = {}
    failures = []
    for label in labels:
        try:
            predicted: Optional[dict] = predict(SAMPLES_DIR / label.image, args.psm, clean=args.clean)
        except Exception as error:  # one bad image must not stop the run
            failures.append((label.id, str(error)))
            predicted = None
        predictions[label.id] = predicted
        if not args.check:
            fields, missing, spurious = score_card(predicted, label.record)
            scores.append(SampleScore(label.id, list(label.tags), label.split, fields, missing, spurious, label.layout))

    if args.check:
        print(f"Checked {len(labels)} {args.split} images: {len(labels) - len(failures)} processed, {len(failures)} failed. No scores computed.")
        for sample_id, message in failures:
            print(f"  {sample_id}: {message}")
        return 0 if not failures else 1

    summary = summarize(scores)
    _print_summary(summary, args.split, engine, args.psm, args.clean)
    if failures:
        print(f"  {len(failures)} image(s) could not be processed: {[sample_id for sample_id, _ in failures]}")

    if not args.no_save:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        samples = []
        for score in scores:
            wrong = [item for item in score.fields if not item.correct]
            samples.append(
                {
                    "id": score.sample_id,
                    "tags": score.tags,
                    "field_accuracy": round(1 - len(wrong) / len(score.fields), 4),
                    "missing_rows": score.missing_rows,
                    "spurious_rows": score.spurious_rows,
                    "wrong_fields": [{"key": item.key, "predicted": item.predicted, "truth": item.truth} for item in wrong],
                }
            )
        report = {
            "baseline": {"engine": engine, "psm": args.psm, "cleaning": "Stage 1" if args.clean else "none", "validation": "none", "accepts": "every value"},
            "split": args.split,
            "summary": summary,
            "samples": samples,
        }
        stem = f"baseline_{args.split}" + ("_cleaned" if args.clean else "")
        _write_json(REPORTS_DIR / f"{stem}_scores.json", report)
        _write_json(REPORTS_DIR / f"{stem}_predictions.json", predictions)
        print(f"Saved reports/{stem}_scores.json and reports/{stem}_predictions.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
