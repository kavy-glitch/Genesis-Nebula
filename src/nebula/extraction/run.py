"""Run Stage 1 and Stage 2 on a split and score them:  python -m nebula.extraction.run --split dev

Plain-English logic: for every card this cleans the picture, reads it with both engines, merges the readings, and
scores three things against the printed truth: each engine on its own, the merged reading, and the confidence that
comes with it (does it rank the wrong fields below the right ones?). Showing the engines alone next to the merged
reading is what proves the second engine earns its place. The test split is sealed exactly as in the baseline command:
it needs --final to be scored, and --check only proves the stages can process it.
"""
from __future__ import annotations

import argparse
import json
from importlib.metadata import version
from pathlib import Path
from typing import List, Optional

from nebula.dataset.labels import load_labels
from nebula.evaluation.confidence import THRESHOLDS, describe, pairs_of, sweep
from nebula.evaluation.metrics import SampleScore, score_card, summarize
from nebula.extraction.extractor import ExtractedCard, extract_file
from nebula.paths import REPORTS_DIR, SAMPLES_DIR


def _percent(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _write_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")


def _engine_versions() -> dict:
    import pytesseract

    from nebula.tesseract import configure

    configure()
    return {"tesseract": str(pytesseract.get_tesseract_version()), "rapidocr": version("rapidocr"), "onnxruntime": version("onnxruntime")}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run Stage 1 (cleaning) and Stage 2 (extraction) on one split and score them.")
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--only", help="comma-separated sample ids, to look at a few cards (for example dev_01,dev_02)")
    parser.add_argument("--final", action="store_true", help="allow SCORING the sealed test split (Phase 7 only)")
    parser.add_argument("--check", action="store_true", help="only check that every image can be processed; computes no scores")
    parser.add_argument("--no-save", action="store_true", help="print the summary but do not write report files")
    args = parser.parse_args(argv)

    if args.split == "test" and not (args.final or args.check):
        print(
            "The test split is sealed until the final comparison in Phase 7.\n"
            "Use --check to confirm the stages can process it (no scores), or --final to score it."
        )
        return 2

    wanted = set(args.only.split(",")) if args.only else None
    labels = [label for label in load_labels() if label.split == args.split and (wanted is None or label.id in wanted)]
    if not labels:
        print(f"No labelled samples found for the {args.split} split.")
        return 1

    engines = _engine_versions()
    scores = {"tesseract": [], "rapidocr": [], "merged": []}
    extracted = {}
    failures = []
    for label in labels:
        try:
            card: ExtractedCard = extract_file(SAMPLES_DIR / label.image)
        except Exception as error:  # one bad image must not stop the run
            failures.append((label.id, str(error)))
            continue
        if args.check:
            extracted[label.id] = None
            continue
        readings = {"tesseract": card.per_engine["tesseract"], "rapidocr": card.per_engine["rapidocr"], "merged": card.values()}
        for name, reading in readings.items():
            confidences = card.confidences() if name == "merged" else None
            fields, missing, spurious = score_card(reading, label.record, confidences=confidences)
            scores[name].append(SampleScore(label.id, list(label.tags), label.split, fields, missing, spurious, label.layout))
        extracted[label.id] = card

    if args.check:
        print(f"Checked {len(labels)} {args.split} images: {len(extracted)} processed, {len(failures)} failed. No scores computed.")
        for sample_id, message in failures:
            print(f"  {sample_id}: {message}")
        return 0 if not failures else 1

    summaries = {name: summarize(items) for name, items in scores.items()}
    pairs = pairs_of(scores["merged"])
    confidence = {"merged": describe(pairs), "thresholds": sweep(scores["merged"], THRESHOLDS)}

    merged = summaries["merged"]
    print(f"Stage 2 on {args.split}: {merged['samples']} cards, {merged['fields']} fields (Tesseract {engines['tesseract']} + RapidOCR {engines['rapidocr']})")
    print(f"  {'':16}{'accuracy':>10}{'card exact':>12}{'header':>9}{'summary':>9}{'course':>9}")
    for name, label in (("tesseract", "Tesseract alone"), ("rapidocr", "RapidOCR alone"), ("merged", "merged (Stage 2)")):
        s = summaries[name]
        print(f"  {label:16}{_percent(s['field_accuracy']):>10}{_percent(s['card_exact_match']):>12}"
              f"{_percent(s['by_group']['header']):>9}{_percent(s['by_group']['summary']):>9}{_percent(s['by_group']['course']):>9}")
    c = confidence["merged"]
    print(f"  confidence: mean {c['mean_confidence_right']} on right fields, {c['mean_confidence_wrong']} on wrong ones; AUROC {c['auroc']}")
    print(f"  {'cut-off':>8}{'review rate':>13}{'wrong accepted':>16}{'silent error rate':>19}{'wrong caught':>14}")
    for row in confidence["thresholds"]:
        print(f"  {row['threshold']:>8.2f}{_percent(row['review_rate']):>13}{row['wrong_accepted']:>16}{_percent(row['silent_error_rate']):>19}{_percent(row['wrong_caught']):>14}")
    if failures:
        print(f"  {len(failures)} image(s) could not be processed: {[sample_id for sample_id, _ in failures]}")

    if not args.no_save:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        cards = []
        detail = {}
        for score in scores["merged"]:
            wrong = [item for item in score.fields if not item.correct]
            cards.append(
                {
                    "id": score.sample_id,
                    "tags": score.tags,
                    "layout": score.layout,
                    "field_accuracy": round(1 - len(wrong) / len(score.fields), 4),
                    "wrong_fields": [
                        {"key": i.key, "read": i.predicted, "truth": i.truth, "confidence": round(i.confidence or 0.0, 4)} for i in wrong
                    ],
                }
            )
            detail[score.sample_id] = {
                "extracted": extracted[score.sample_id].to_dict(),
                "scored": [
                    {"key": i.key, "truth": i.truth, "read": i.predicted, "confidence": round(i.confidence or 0.0, 4), "correct": i.correct}
                    for i in score.fields
                ],
            }
        report = {"split": args.split, "engines": engines, "accuracy": summaries, "confidence": confidence, "cards": cards}
        _write_json(REPORTS_DIR / f"extraction_{args.split}_scores.json", report)
        _write_json(REPORTS_DIR / f"extraction_{args.split}_fields.json", detail)
        print(f"Saved reports/extraction_{args.split}_scores.json and reports/extraction_{args.split}_fields.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
