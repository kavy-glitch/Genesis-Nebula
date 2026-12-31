"""Reads a card's fields out of one OCR engine's words, using the card's own layout.

Plain-English logic: an OCR engine gives words with positions. A grade card is a form. Each detail has a printed
label ("Enrollment No.", "SGPA") and its value sits to the right of the label on the same line; the course table is
a block of lines between a header row and the totals; the institute name is the biggest text at the top. So we:

  1. group the words into lines by height,
  2. find the label words in each line, allowing a character or two of misreading,
  3. take what follows a label, up to the next label, as that field's value,
  4. read the table rows from the lines between the table header and the totals,
  5. take the institute name from the biggest text above the details, ignoring a logo that sits apart from it.

The same code reads both engines' words, so the two readings are directly comparable. Values are returned exactly as
read: fixing or rejecting them is Stage 3's job, and a value that was not found is None, never a guess.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple

from nebula.extraction.engines import Box, Word
from nebula.schema import COURSE_FIELDS, HEADER_FIELDS, SUMMARY_FIELDS

# What each printed label looks like, with spaces and punctuation removed.
LABELS = {
    "student_name": ("nameofstudent", "studentname"),
    "enrollment_no": ("enrollmentno", "enrolmentno"),
    "programme": ("programme",),
    "semester": ("semester",),
    "exam_session": ("examinationsession", "examsession"),
    "total_credits": ("totalcredits",),
    "sgpa": ("sgpa",),
    "cgpa": ("cgpa",),
}
DETAIL_FIELDS = ("student_name", "enrollment_no", "programme", "semester", "exam_session")
SUMMARY_LABELS = ("total_credits", "sgpa", "cgpa")
SINGLE_WORD_FIELDS = {"enrollment_no", "semester", "total_credits", "sgpa", "cgpa"}  # their value is one word
# A rough look of the value, used only to tell the real line from lookalikes such as the title "SEMESTER GRADE CARD".
SHAPES = {"semester": r"\d", "total_credits": r"\d", "sgpa": r"\d", "cgpa": r"\d", "enrollment_no": r"[A-Za-z]\d"}
SEPARATORS = ":;="
EDGE_JUNK = " :;=|*>_~[]<"  # characters that are never part of a value's edge (stray ink, borders, colons)
MAX_LABEL_WORDS = 4  # the longest label, in words
LABEL_MATCH = 0.85  # how closely a word must match a label (one wrong character is fine in a long label)
HEADER_WORDS = {"code", "title", "subject", "credits", "grade"}
FOOTER_WORDS = ("gradepoints", "dateofissue", "controller", "computergenerated")


@dataclass(frozen=True)
class LayoutSpec:
    """What changes from one card format to another. Everything else in this parser is shared by all formats."""

    labels: Mapping[str, Tuple[str, ...]]  # field -> accepted spellings, lower case, no spaces or punctuation
    header_words: FrozenSet[str]  # a line with two or more of these is the table's header row
    columns: Tuple[str, ...]  # table columns left to right: course fields, or "skip" (e.g. a serial number)
    footer_words: Tuple[str, ...] = FOOTER_WORDS


STANDARD_LAYOUT = LayoutSpec(LABELS, frozenset(HEADER_WORDS), COURSE_FIELDS)


@dataclass
class Reading:
    """One engine's reading of one field."""

    value: Optional[str]
    confidence: float  # the engine's own confidence in what it read; 0 when nothing was read
    box: Optional[Box] = None


@dataclass
class RowReading:
    centre: float  # vertical centre of the table row, used to line up the two engines' rows
    height: float
    cells: Dict[str, Reading]


@dataclass
class ParsedCard:
    fields: Dict[str, Reading]  # every document-level field, found or not
    rows: List[RowReading] = field(default_factory=list)

    def values(self) -> dict:
        """The reading as a plain dictionary (None where nothing was read), the shape the scorer expects."""
        card = {name: self.fields[name].value for name in HEADER_FIELDS + SUMMARY_FIELDS}
        card["courses"] = [{name: row.cells[name].value for name in COURSE_FIELDS} for row in self.rows]
        return card


@dataclass
class Line:
    words: List[Word]  # left to right

    @property
    def top(self) -> int:
        return min(word.box[1] for word in self.words)

    @property
    def bottom(self) -> int:
        return max(word.box[3] for word in self.words)

    @property
    def centre(self) -> float:
        return (self.top + self.bottom) / 2.0

    @property
    def height(self) -> float:
        return float(statistics.median(word.box[3] - word.box[1] for word in self.words))


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _union(boxes: Sequence[Box]) -> Box:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def split_glued(words: Sequence[Word], spec: LayoutSpec = STANDARD_LAYOUT) -> List[Word]:
    """Split a word such as 'CGPA:8.49' into 'CGPA:' and '8.49', when the first part is a known label."""
    result: List[Word] = []
    for word in words:
        match = re.fullmatch(r"([^:;=]+[:;=])([^:;=]+)", word.text)
        if match and find_labels([Word(match.group(1), word.box, word.confidence)], spec):
            left_text, right_text = match.groups()
            left, top, right, bottom = word.box
            cut = left + (right - left) * len(left_text) / len(word.text)
            result.append(Word(left_text, (left, top, int(cut), bottom), word.confidence))
            result.append(Word(right_text, (int(cut), top, right, bottom), word.confidence))
        else:
            result.append(word)
    return result


def group_lines(words: Sequence[Word]) -> List[Line]:
    """Group words into text lines: words whose vertical centres are close belong to the same line."""
    if not words:
        return []
    typical = statistics.median(word.box[3] - word.box[1] for word in words)
    ordered = sorted(words, key=lambda word: (word.box[1] + word.box[3]) / 2.0)
    lines: List[List[Word]] = [[ordered[0]]]
    for word in ordered[1:]:
        centre = (word.box[1] + word.box[3]) / 2.0
        current = lines[-1]
        current_centre = _mean([(w.box[1] + w.box[3]) / 2.0 for w in current])
        if abs(centre - current_centre) <= 0.6 * typical:
            current.append(word)
        else:
            lines.append([word])
    return [Line(sorted(group, key=lambda word: word.box[0])) for group in lines]


def find_labels(words: Sequence[Word], spec: LayoutSpec = STANDARD_LAYOUT) -> List[Tuple[int, int, str]]:
    """Label words in a line as (first word, one past the last word, field), left to right, never overlapping."""
    norms = [_norm(word.text) for word in words]
    found = []
    for name, spellings in spec.labels.items():
        for spelling in spellings:
            for start in range(len(words)):
                joined = ""
                for end in range(start, min(start + MAX_LABEL_WORDS, len(words))):
                    joined += norms[end]
                    if joined and SequenceMatcher(None, joined, spelling).ratio() >= LABEL_MATCH:
                        ratio = SequenceMatcher(None, joined, spelling).ratio()
                        found.append((ratio, len(spelling), -(end - start), start, end + 1, name))
    found.sort(reverse=True)  # best match, then the longer label ("Term Index" over "Term"), then the fewer words
    chosen, used = [], set()
    for _, _, _, start, end, name in found:
        if not used.intersection(range(start, end)):
            chosen.append((start, end, name))
            used.update(range(start, end))
    return sorted(chosen)


def _kept(words: Sequence[Word]) -> List[Tuple[Word, str]]:
    """Words with stray edge characters removed, dropping those that are nothing but junk."""
    result = []
    for word in words:
        text = word.text.strip(EDGE_JUNK)
        if re.search(r"[A-Za-z0-9]", text):
            result.append((word, text))
    return result


@dataclass
class _Candidate:
    name: str
    reading: Reading
    has_separator: bool
    shape_ok: bool
    order: int


def _candidates(line: Line, order: int, spec: LayoutSpec) -> List[_Candidate]:
    words = line.words
    matches = find_labels(words, spec)
    found = []
    for index, (start, end, name) in enumerate(matches):
        stop = matches[index + 1][0] if index + 1 < len(matches) else len(words)
        value_words = words[end:stop]
        kept = _kept(value_words)
        if not kept:
            continue
        if name in SINGLE_WORD_FIELDS:
            kept = kept[:1]
        text = " ".join(text for _, text in kept)
        separator = words[end - 1].text[-1:] in SEPARATORS or bool(value_words and value_words[0].text[:1] in SEPARATORS)
        shape = SHAPES.get(name)
        found.append(
            _Candidate(
                name=name,
                reading=Reading(text, _mean([word.confidence for word, _ in kept]), _union([word.box for word, _ in kept])),
                has_separator=separator,
                shape_ok=shape is None or re.search(shape, text) is not None,
                order=order,
            )
        )
    return found


def _pick(candidates: Sequence[_Candidate]) -> Dict[str, Reading]:
    """For each field, the best candidate: one after a colon, looking like the value it should be, nearest the top."""
    best: Dict[str, Tuple[tuple, Reading]] = {}
    for candidate in candidates:
        if candidate.name in SHAPES and not (candidate.has_separator or candidate.shape_ok):
            continue  # e.g. "GRADE" after "SEMESTER" in the card's title
        rank = (candidate.has_separator, candidate.shape_ok, -candidate.order)
        if candidate.name not in best or rank > best[candidate.name][0]:
            best[candidate.name] = (rank, candidate.reading)
    return {name: reading for name, (_, reading) in best.items()}


def _institute(lines: Sequence[Line], details_top: float) -> Reading:
    """The institute name: the tallest line above the details, minus any logo standing apart from it."""
    above = [line for line in lines if line.bottom <= details_top]
    if not above:
        return Reading(None, 0.0)
    line = max(above, key=lambda candidate: candidate.height)
    gaps = [word.box[0] - previous.box[2] for previous, word in zip(line.words, line.words[1:])]
    wide = max(2.5 * statistics.median(gaps), 0.6 * line.height) if gaps else 0.0  # wide for THIS line's spacing
    segments: List[List[Word]] = [[line.words[0]]]
    for gap, word in zip(gaps, line.words[1:]):
        if gap > wide:  # a wide gap: what follows is a different thing (a logo)
            segments.append([word])
        else:
            segments[-1].append(word)
    kept = _kept(max(segments, key=lambda group: sum(len(word.text) for word in group)))
    if not kept:
        return Reading(None, 0.0)
    return Reading(" ".join(text for _, text in kept), _mean([word.confidence for word, _ in kept]), _union([word.box for word, _ in kept]))


def _is_header(line: Line, spec: LayoutSpec) -> bool:
    return len({_norm(word.text) for word in line.words} & spec.header_words) >= 2


def _ends_the_table(line: Line, spec: LayoutSpec) -> bool:
    if any(name in SUMMARY_LABELS for _, _, name in find_labels(line.words, spec)):
        return True
    squashed = _norm(line.words and " ".join(word.text for word in line.words))
    return any(marker in squashed for marker in spec.footer_words)


def _rows(lines: Sequence[Line], details_bottom: float, spec: LayoutSpec) -> List[RowReading]:
    """Table rows: every line between the table header and the totals that has a code, a title, credits and a grade."""
    start = next((i for i, line in enumerate(lines) if line.top >= details_bottom and _is_header(line, spec)), None)
    if start is None:  # no header found: begin right after the details block
        start = next((i for i, line in enumerate(lines) if line.top >= details_bottom), len(lines)) - 1
    title_at = spec.columns.index("course_title")  # the only column that may hold several words
    before, after = spec.columns[:title_at], spec.columns[title_at + 1 :]
    rows = []
    for line in lines[start + 1 :]:
        if _ends_the_table(line, spec):
            break
        if _is_header(line, spec):
            continue
        tokens = _kept(line.words)
        if len(tokens) < len(spec.columns):
            continue  # too few words to tell the columns apart
        title = tokens[len(before) : len(tokens) - len(after)]

        def cell(text: str, words: Sequence[Word]) -> Reading:
            return Reading(text, _mean([word.confidence for word in words]), _union([word.box for word in words]))

        cells = {"course_title": cell(" ".join(text for _, text in title), [word for word, _ in title])}
        for name, (word, text) in list(zip(before, tokens)) + list(zip(after, tokens[len(tokens) - len(after) :])):
            if name in COURSE_FIELDS:
                cells[name] = cell(text, [word])
        rows.append(RowReading(centre=line.centre, height=line.height, cells=cells))
    return rows


def parse_card(words: Sequence[Word], spec: LayoutSpec = STANDARD_LAYOUT) -> ParsedCard:
    """Read every in-scope field from one engine's words."""
    lines = group_lines(split_glued(words, spec))
    candidates: List[_Candidate] = []
    detail_lines = []
    for order, line in enumerate(lines):
        candidates.extend(_candidates(line, order, spec))
        if any(name in DETAIL_FIELDS for _, _, name in find_labels(line.words, spec)):
            detail_lines.append(line)

    fields = {name: Reading(None, 0.0) for name in HEADER_FIELDS + SUMMARY_FIELDS}
    fields.update(_pick(candidates))
    details_top = min((line.top for line in detail_lines), default=lines[-1].bottom * 0.2 if lines else 0.0)
    details_bottom = max((line.bottom for line in detail_lines), default=0.0)
    if lines:
        fields["institute_name"] = _institute(lines, details_top)
    return ParsedCard(fields, _rows(lines, details_bottom, spec))
