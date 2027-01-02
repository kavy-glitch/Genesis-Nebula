"""Many fictional cards for speed and recovery tests:  python -m nebula.dataset.bulk --count 500 --out data/bulk

Plain-English logic: the same generator as the labelled set, one invented student per card and a random mix of picture
damage. No labels are written: accuracy is measured only on the labelled samples. --broken adds files that must fail.
"""
from __future__ import annotations

import argparse
import random
from pathlib import Path
from typing import List, Optional

from nebula.dataset.degrade import degrade
from nebula.dataset.render import render_card
from nebula.dataset.synth import make_student, record_for

DAMAGE = ((), (), (), ("blur",), ("skew",), ("noise",), ("low_contrast",), ("stamp",), ("pen_marks",), ("photo",))


def build_bulk(out: Path, count: int, seed: int = 7, broken: int = 0) -> None:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    rng, used = random.Random(seed), set()
    for number in range(1, count + 1):
        semester = rng.randint(1, 4)
        student = make_student(rng, number, used, semester)
        image, boxes = render_card(record_for(student, semester), rng.choice("AB"))
        image, extension = degrade(image, boxes, rng.choice(DAMAGE), (), seed=seed * 1000 + number)
        path = out / f"card_{number:04d}.{extension}"
        if extension == "jpg":
            image.convert("RGB").save(path, format="JPEG", quality=80)
        else:
            image.save(path, format="PNG")
    for number in range(1, broken + 1):
        (out / f"broken_{number}.png").write_bytes(b"" if number % 2 else b"not a picture " + str(number).encode())


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Generate fictional cards for batch testing.")
    parser.add_argument("--count", type=int, default=500)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--broken", type=int, default=0)
    args = parser.parse_args(argv)
    build_bulk(args.out, args.count, broken=args.broken)
    print(f"wrote {args.count} cards and {args.broken} broken files to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
