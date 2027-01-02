"""Stage 2, EXTRACT: a cleaned page goes in; one value and one confidence per in-scope field come out.

Plain-English logic: two independent readers (Tesseract and RapidOCR) each read the cleaned page, and the same layout
parser turns each reading into fields. We then compare them field by field:

  both read the same value   it is probably right; confidence is the average of the two engines' own confidences.
  they read different values we have found a likely mistake; we keep the value the more confident engine read, but the
                             confidence is halved and scaled by how similar the two readings are, so a one-character
                             disagreement scores higher than a complete one.
  only one engine found it   the confidence is halved.
  nothing was read           the value is None and the confidence is 0.
  the field sits under an ink blot reported by Stage 1: the confidence is 0, whatever was "read".

These confidences are raw scores for ranking fields from most to least trustworthy. They are not probabilities yet:
Phase 5 measures how often each level is actually right and turns them into the automation boundary. Format and
arithmetic rules are Stage 3's job, so they are deliberately not used here: Stage 3 must stay independent of how the
values were read.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple, Union

from nebula.cleaning import CleaningResult, clean_file
from nebula.extraction.engines import Box, Word, read_rapidocr, read_tesseract
from nebula.extraction.layout import STANDARD_LAYOUT, LayoutSpec, Reading, RowReading, parse_card
from nebula.schema import COURSE_FIELDS, HEADER_FIELDS, SUMMARY_FIELDS, course_field_key

ENGINES = ("tesseract", "rapidocr")
BLOT_OVERLAP = 0.2  # a field with this share of its box under a dark blot cannot be trusted
DISAGREEMENT_PENALTY = 0.5  # confidence multiplier when two engines differ, and when only one found the value


@dataclass
class FieldReading:
    key: str  # e.g. 'sgpa' or 'courses[2].grade'
    value: Optional[str]
    confidence: float  # 0 to 1: higher means more trustworthy. A ranking score, not yet a probability
    box: Optional[Box]
    engines: Dict[str, Optional[str]]  # what each engine read, for the review app and the error analysis
    flags: List[str] = field(default_factory=list)  # engines_disagree, single_engine, nothing_read, over_dark_blot


@dataclass
class ExtractedCard:
    fields: Dict[str, FieldReading]
    row_count: int
    per_engine: Dict[str, dict]  # what each engine read on its own, in the same shape as values()

    def values(self) -> dict:
        """The merged reading as a plain dictionary (None where nothing was read)."""
        card = {name: self.fields[name].value for name in HEADER_FIELDS + SUMMARY_FIELDS}
        card["courses"] = [
            {name: self.fields[course_field_key(row, name)].value for name in COURSE_FIELDS} for row in range(self.row_count)
        ]
        return card

    def confidences(self) -> Dict[str, float]:
        return {key: reading.confidence for key, reading in self.fields.items()}

    @classmethod
    def from_dict(cls, data: dict) -> "ExtractedCard":
        """Rebuild a card from to_dict() output. The engines' separate readings (per_engine) are not kept."""
        fields = {
            key: FieldReading(
                key=key,
                value=item["value"],
                confidence=float(item["confidence"]),
                box=tuple(item["box"]) if item.get("box") else None,
                engines=dict(item["engines"]),
                flags=list(item.get("flags", [])),
            )
            for key, item in data.items()
        }
        rows = [int(key[len("courses[") : key.index("]")]) for key in fields if key.startswith("courses[")]
        return cls(fields, (max(rows) + 1) if rows else 0, {})

    def to_dict(self) -> dict:
        return {
            key: {
                "value": reading.value,
                "confidence": round(reading.confidence, 4),
                "engines": reading.engines,
                "flags": reading.flags,
                "box": list(reading.box) if reading.box else None,
            }
            for key, reading in self.fields.items()
        }


def merge_readings(first: Optional[Reading], second: Optional[Reading]) -> Tuple[Optional[str], float, List[str]]:
    """Combine the two engines' readings of one field into (value, confidence, flags)."""
    a = first if first is not None and first.value else None
    b = second if second is not None and second.value else None
    if a is None and b is None:
        return None, 0.0, ["nothing_read"]
    if a is None or b is None:
        only = a or b
        return only.value, DISAGREEMENT_PENALTY * only.confidence, ["single_engine"]
    if a.value == b.value:
        return a.value, (a.confidence + b.confidence) / 2.0, []
    similarity = SequenceMatcher(None, a.value, b.value).ratio()
    winner = a if a.confidence >= b.confidence else b
    return winner.value, DISAGREEMENT_PENALTY * max(a.confidence, b.confidence) * similarity, ["engines_disagree"]


def align_rows(first: Sequence[RowReading], second: Sequence[RowReading]) -> List[Tuple[Optional[RowReading], Optional[RowReading]]]:
    """Pair up the two engines' table rows by vertical position. A row only one engine saw is paired with None."""
    heights = [row.height for row in list(first) + list(second)]
    tolerance = 0.6 * (sorted(heights)[len(heights) // 2] if heights else 20.0) + 10.0
    pairs: List[Tuple[Optional[RowReading], Optional[RowReading]]] = []
    i = j = 0
    while i < len(first) or j < len(second):
        if i < len(first) and j < len(second) and abs(first[i].centre - second[j].centre) <= tolerance:
            pairs.append((first[i], second[j]))
            i, j = i + 1, j + 1
        elif j >= len(second) or (i < len(first) and first[i].centre < second[j].centre):
            pairs.append((first[i], None))
            i += 1
        else:
            pairs.append((None, second[j]))
            j += 1
    return pairs


def _union(boxes: Sequence[Box]) -> Optional[Box]:
    boxes = list(boxes)
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _under_a_blot(box: Optional[Box], blobs: Sequence[Box]) -> bool:
    if box is None:
        return False
    area = max(1, (box[2] - box[0]) * (box[3] - box[1]))
    for left, top, right, bottom in blobs:
        overlap = max(0, min(box[2], right) - max(box[0], left)) * max(0, min(box[3], bottom) - max(box[1], top))
        if overlap / area >= BLOT_OVERLAP:
            return True
    return False


def _field(key: str, first: Optional[Reading], second: Optional[Reading], blobs: Sequence[Box]) -> FieldReading:
    value, confidence, flags = merge_readings(first, second)
    box = _union([reading.box for reading in (first, second) if reading is not None and reading.box is not None])
    if _under_a_blot(box, blobs):
        confidence, flags = 0.0, flags + ["over_dark_blot"]
    return FieldReading(
        key=key,
        value=value,
        confidence=max(0.0, min(1.0, confidence)),
        box=box,
        engines={
            ENGINES[0]: first.value if first is not None else None,
            ENGINES[1]: second.value if second is not None else None,
        },
        flags=flags,
    )


def extract_words(
    tesseract_words: Sequence[Word],
    rapidocr_words: Sequence[Word],
    dark_blobs: Sequence[Box] = (),
    spec: LayoutSpec = STANDARD_LAYOUT,
) -> ExtractedCard:
    """The pure part of Stage 2: two engines' words in, fields with confidences out (no OCR is run here)."""
    first, second = parse_card(tesseract_words, spec), parse_card(rapidocr_words, spec)
    fields: Dict[str, FieldReading] = {}
    for name in HEADER_FIELDS + SUMMARY_FIELDS:
        fields[name] = _field(name, first.fields.get(name), second.fields.get(name), dark_blobs)
    pairs = align_rows(first.rows, second.rows)
    for index, (row_a, row_b) in enumerate(pairs):
        for name in COURSE_FIELDS:
            key = course_field_key(index, name)
            fields[key] = _field(key, row_a.cells[name] if row_a else None, row_b.cells[name] if row_b else None, dark_blobs)
    return ExtractedCard(fields, len(pairs), {ENGINES[0]: first.values(), ENGINES[1]: second.values()})


def read_words(cleaned: CleaningResult) -> Tuple[List[Word], List[Word]]:
    """Run both OCR readers on a cleaned page: the slow part of Stage 2, which does not depend on the card's format."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        tesseract_job = pool.submit(read_tesseract, cleaned.image)
        rapidocr_job = pool.submit(read_rapidocr, cleaned.image)
        return tesseract_job.result(), rapidocr_job.result()


def extract_cleaned(cleaned: CleaningResult) -> ExtractedCard:
    """Run both readers on a page that Stage 1 has cleaned, then merge."""
    tesseract_words, rapidocr_words = read_words(cleaned)
    return extract_words(tesseract_words, rapidocr_words, cleaned.notes.dark_blobs)


def extract_file(path: Union[str, Path]) -> ExtractedCard:
    """Stage 1 then Stage 2 on one image file."""
    return extract_cleaned(clean_file(path))
