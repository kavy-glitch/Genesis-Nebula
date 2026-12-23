"""Clean every image of a split:  python -m nebula.cleaning.run --split dev --save-images

Plain-English logic: this proves Stage 1 runs on every sample without error, records what it found on each one
(reports/cleaning_notes_<split>.json), and can save the cleaned pictures (data/cleaned/, not committed) so a
person can look at them. It computes no accuracy, so it is safe to run on the sealed test split too.
"""
from __future__ import annotations

import argparse
import json
import time
from typing import List, Optional

from nebula.cleaning import steps
from nebula.cleaning.pipeline import MIN_SKEW_TO_CORRECT, clean_file
from nebula.dataset.labels import load_labels
from nebula.paths import CLEANED_DIR, REPORTS_DIR, SAMPLES_DIR


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run Stage 1 (cleaning) on every image of a split.")
    parser.add_argument("--split", choices=("dev", "test", "all"), default="dev")
    parser.add_argument("--save-images", action="store_true", help="write the cleaned pictures to data/cleaned/")
    parser.add_argument("--no-save", action="store_true", help="do not write the notes file")
    args = parser.parse_args(argv)

    labels = [label for label in load_labels() if args.split == "all" or label.split == args.split]
    notes = {}
    failures = []
    if args.save_images:
        CLEANED_DIR.mkdir(parents=True, exist_ok=True)
    started = time.time()
    for label in labels:
        try:
            result = clean_file(SAMPLES_DIR / label.image)
        except Exception as error:  # one bad image must not stop the run
            failures.append((label.id, str(error)))
            continue
        notes[label.id] = result.notes.to_dict()
        if args.save_images:
            result.image.save(CLEANED_DIR / f"{label.id}.png")
    seconds = time.time() - started

    found = list(notes.values())
    print(f"Cleaned {len(found)} of {len(labels)} {args.split} images in {seconds:.0f}s ({seconds / max(1, len(labels)):.1f}s each); {len(failures)} failed")
    for sample_id, message in failures:
        print(f"  {sample_id}: {message}")
    print(f"  photos cropped      : {sum(n['page_cropped'] for n in found)}")
    print(f"  pages turned        : {sum(n['quarter_turns'] != 0 for n in found)}")
    print(f"  tilt corrected      : {sum(abs(n['skew_degrees']) >= MIN_SKEW_TO_CORRECT for n in found)}")
    print(f"  coloured ink removed: {sum(n['coloured_ink_fraction'] >= steps.INK_FRACTION_MIN for n in found)}")
    print(f"  grain smoothed      : {sum(n['noise_sigma'] >= steps.NOISE_SIGMA_MIN for n in found)}")
    print(f"  blurry, sharpened   : {sum(n['sharpen_amount'] > 0 for n in found)}")
    print(f"  with a dark blot    : {sum(bool(n['dark_blobs']) for n in found)}")

    if not args.no_save:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        path = REPORTS_DIR / f"cleaning_notes_{args.split}.json"
        path.write_text(json.dumps({"split": args.split, "notes": notes}, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"Saved reports/cleaning_notes_{args.split}.json")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
