"""The simple baseline: one OCR engine, no cleaning, a few regular expressions, accepts everything.

Plain-English logic: this is what a first-day attempt looks like, and it is the yardstick the real pipeline
must beat. It runs Tesseract on the raw image, then pulls fields out of the text with patterns that look for
the card's own labels ("SGPA", "Enrollment No." and so on). It has no confidence score, no validation and no
rule for asking a human, so every value it produces is accepted, including the wrong ones. Its job is to show
how many errors slip through silently.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional

from nebula import tesseract

BASELINE_PSM = 6  # Tesseract page-segmentation mode, chosen on the dev split only (see docs/DECISIONS.md)

_GAP = r"[ \t]*[:;=\-]?[ \t]*"  # the colon (or similar) between a label and its value, on the same line
PATTERNS = {
    "student_name": rf"(?:Name[ \t]*of[ \t]*Student|Student[ \t]*Name){_GAP}(.+)",
    "enrollment_no": rf"Enrollment[ \t]*No\.?{_GAP}([A-Za-z0-9]+)",
    "programme": rf"Programme{_GAP}(.+)",
    "semester": rf"Semester{_GAP}(\d+)",
    "exam_session": rf"Exam(?:ination)?[ \t]*Session{_GAP}(.+)",
    "total_credits": rf"Total[ \t]*Credits{_GAP}([\d.]+)",
    "sgpa": rf"SGPA{_GAP}([\d.]+)",
    "cgpa": rf"CGPA{_GAP}([\d.]+)",
}
_CODE = re.compile(r"[A-Za-z]{2,4}-?\w{3}")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _clean(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    return re.sub(r"\s+", " ", value).strip(" |:;_") or None


def _institute(lines: List[str]) -> Optional[str]:
    """The first line that mentions an institute, university or college; otherwise the first line."""
    for line in lines:
        if re.search(r"institute|university|college", line, re.IGNORECASE):
            return _clean(line)
    return _clean(lines[0]) if lines else None


def _rows(lines: List[str]) -> List[dict]:
    """A line is a course row if it starts with a course code and ends with credits and a two-letter grade."""
    rows = []
    for line in lines:
        tokens = line.replace("|", " ").split()
        if len(tokens) >= 4 and _CODE.fullmatch(tokens[0]) and _NUMBER.fullmatch(tokens[-2]) and len(tokens[-1]) == 2:
            rows.append(
                {
                    "course_code": tokens[0],
                    "course_title": " ".join(tokens[1:-2]),
                    "credits": tokens[-2],
                    "grade": tokens[-1],
                }
            )
    return rows


def parse_card(text: str) -> dict:
    """Pull every in-scope field out of OCR text. A field that is not found is None."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    joined = "\n".join(lines)
    card = {"institute_name": _institute(lines)}
    for name, pattern in PATTERNS.items():
        match = re.search(pattern, joined, re.IGNORECASE)
        card[name] = _clean(match.group(1)) if match else None
    card["courses"] = _rows(lines)
    return card


def ocr_text(source, psm: int = BASELINE_PSM) -> str:
    """Run Tesseract (English only) on an image file or a PIL image, with no cleaning of its own."""
    import pytesseract
    from PIL import Image

    tesseract.configure()
    config = f"--psm {psm}"
    if isinstance(source, Image.Image):
        return pytesseract.image_to_string(source.convert("RGB"), lang="eng", config=config)
    with Image.open(source) as image:
        return pytesseract.image_to_string(image.convert("RGB"), lang="eng", config=config)


def predict(image_path: Path, psm: int = BASELINE_PSM, clean: bool = False) -> dict:
    """The baseline's whole job: image in, record out. No confidence, no checks.

    With clean=True the picture first goes through Stage 1. That is no longer the baseline: it is the same reader
    on cleaned pictures, used to measure what cleaning alone buys.
    """
    if clean:
        from nebula.cleaning import clean_file

        return parse_card(ocr_text(clean_file(image_path).image, psm))
    return parse_card(ocr_text(image_path, psm))
