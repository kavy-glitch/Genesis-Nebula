"""Templates: which printed label fills which field, for each card format.

Plain-English logic. A template is a small JSON file in config/templates/. It lists the printed label of every header and
summary field and the order of the table columns. All formats fill the same fields, so Stage 3's rules do not change.

  match   code compares the labels on a new document with every saved template. One clear winner is used. Two close
          winners are ambiguous, and the document goes to a person. No winner means the format is unknown.
  create  for an unknown format, a local LLM proposes the labels and column order (llm.py). Nothing else: it cannot
          change types or validation rules.
  check   code rejects a proposal whose labels are not printed on the document, or whose values have the wrong type.
  approve a person tries the draft on documents of that format and approves it (approve.py). Only ACTIVE templates can
          lead to automatic acceptance.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

from nebula.extraction.engines import Word
from nebula.extraction.extractor import extract_words
from nebula.extraction.layout import LABEL_MATCH, MAX_LABEL_WORDS, LayoutSpec, group_lines
from nebula.paths import CONFIG_DIR
from nebula.schema import COURSE_FIELDS, HEADER_FIELDS, SUMMARY_FIELDS
from nebula.validation import validate_card
from nebula.validation.types import INVALID, MISSING

TEMPLATES_DIR = CONFIG_DIR / "templates"
ACTIVE, DRAFT, REJECTED = "ACTIVE", "DRAFT", "REJECTED"
# The institute name has no label: it is the biggest text above the details, in every format.
LABELLED_FIELDS = tuple(name for name in HEADER_FIELDS + SUMMARY_FIELDS if name != "institute_name")
FIELD_KINDS = {
    "student_name": "name", "enrollment_no": "id", "programme": "text", "semester": "integer",
    "exam_session": "session", "total_credits": "number", "sgpa": "gpa", "cgpa": "gpa",
}
MATCH_THRESHOLD = 0.8  # share of a template's labels that must be printed on the document (7 of 8)
AMBIGUITY_MARGIN = 0.15  # two templates both over the threshold and closer than this: do not guess
SAME_REJECTED_FORMAT = 0.5  # word overlap at which an unknown document counts as an already rejected format
MAX_ATTEMPTS = 3  # LLM drafts tried for one format before it is left to people


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


@dataclass
class Template:
    template_id: str
    version: int
    status: str
    match_labels: List[List[str]]
    fields: Dict[str, dict]
    table: Dict[str, List[str]]
    approved_by: Optional[str] = None
    fingerprint: List[str] = field(default_factory=list)  # words of the document a draft was made from
    attempts: int = 1
    problems: List[str] = field(default_factory=list)  # why a rejected draft was rejected

    def check_shape(self) -> None:
        """Refuse a file (perhaps edited by hand) that the parser could not use."""
        if self.status not in (ACTIVE, DRAFT, REJECTED):
            raise ValueError(f"{self.template_id}: unknown status {self.status!r}")
        if self.status == REJECTED:
            return
        missing = [name for name in LABELLED_FIELDS if not self.fields.get(name, {}).get("label")]
        if missing:
            raise ValueError(f"{self.template_id}: no label for {', '.join(missing)}")
        columns = self.table.get("columns", [])
        if any(columns.count(name) != 1 for name in COURSE_FIELDS) or any(c not in (*COURSE_FIELDS, "skip") for c in columns):
            raise ValueError(f"{self.template_id}: table columns must name each of {', '.join(COURSE_FIELDS)} once")

    def spec(self) -> LayoutSpec:
        labels = {name: tuple(norm(s) for s in self.fields[name]["label"]) for name in LABELLED_FIELDS}
        words = frozenset(norm(word) for text in self.table["header"] for word in text.split() if norm(word))
        return LayoutSpec(labels, words, tuple(self.table["columns"]))

    def reference(self) -> dict:
        return {"id": self.template_id, "version": self.version}


class Registry:
    """The saved templates. Files are re-read on every call, so an approval takes effect at once."""

    def __init__(self, folder: Path = TEMPLATES_DIR):
        self.folder = Path(folder)

    def all(self) -> List[Template]:
        found = []
        for path in sorted(self.folder.glob("*.json")):
            template = Template(**json.loads(path.read_text(encoding="utf-8")))
            template.check_shape()
            found.append(template)
        return found

    def get(self, template_id: str) -> Template:
        for template in self.all():
            if template.template_id == template_id:
                return template
        raise KeyError(template_id)

    def save(self, template: Template) -> None:
        template.check_shape()
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / f"{template.template_id}.json"
        path.write_text(json.dumps(asdict(template), indent=2) + "\n", encoding="utf-8", newline="\n")


def page_lines(words: Sequence[Word]) -> List[List[str]]:
    return [[word.text for word in line.words] for line in group_lines(words)]


def printed(label: str, lines: Sequence[Sequence[str]]) -> bool:
    """True if a run of words on some line reads like the label (a character of misreading is tolerated)."""
    wanted = norm(label)
    if not wanted:
        return False
    for line in lines:
        # "CGPA:8.49" is one word to the engine; look at the part before the separator too
        tokens = [norm(re.split(r"[:;=]", word)[0]) or norm(word) for word in line]
        for start in range(len(tokens)):
            joined = ""
            for token in tokens[start : start + MAX_LABEL_WORDS]:
                joined += token
                if joined and SequenceMatcher(None, joined, wanted).ratio() >= LABEL_MATCH:
                    return True
    return False


def score(template: Template, readings: Sequence[Sequence[List[str]]]) -> float:
    """The share of the template's labels that either engine saw."""
    if not template.match_labels:
        return 0.0
    found = sum(
        any(printed(spelling, lines) for spelling in spellings for lines in readings) for spellings in template.match_labels
    )
    return found / len(template.match_labels)


def best_matches(templates: Sequence[Template], readings) -> List[Tuple[float, Template]]:
    """The templates that fit, best first. Two entries mean the choice is ambiguous."""
    scored = sorted(((score(t, readings), t) for t in templates), key=lambda item: -item[0])
    fitting = [item for item in scored if item[0] >= MATCH_THRESHOLD]
    complete = len(fitting) > 1 and fitting[0][0] == 1.0 and fitting[1][0] < 1.0  # one has every label: it is the one
    if len(fitting) > 1 and not complete and fitting[0][0] - fitting[1][0] < AMBIGUITY_MARGIN:
        return fitting[:2]
    return fitting[:1]


def fingerprint(words: Sequence[Word]) -> Set[str]:
    """The document's words, hashed: enough to recognise the format again without saving names into a template file."""
    plain = {norm(w.text) for w in words if len(norm(w.text)) >= 3 and norm(w.text).isalpha()}
    return {hashlib.sha256(word.encode()).hexdigest()[:10] for word in plain}


def overlap(a: Set[str], b: Set[str]) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def check_draft(proposal: dict, tesseract_words, rapidocr_words, dark_blobs=()) -> Tuple[Optional[Template], List[str]]:
    """Turn an LLM proposal into a DRAFT template, or say why not. Code decides; the LLM's opinion of itself is not used."""
    readings = [page_lines(tesseract_words), page_lines(rapidocr_words)]
    problems: List[str] = []
    labels = proposal.get("fields") if isinstance(proposal, dict) else None
    table = proposal.get("table") if isinstance(proposal, dict) else None
    if not isinstance(labels, dict) or not isinstance(table, list):
        return None, ["the reply does not have the expected 'fields' and 'table' parts"]

    fields: Dict[str, dict] = {}
    used: Set[str] = set()
    for name in LABELLED_FIELDS:
        label = labels.get(name)
        label = label.strip().rstrip(":;=").strip() if isinstance(label, str) else ""
        if not label:
            problems.append(f"no label proposed for {name}")
        elif re.search(r"\d", label):
            problems.append(f"the label {label!r} for {name} contains digits, so it looks like a value")
        elif not any(printed(label, lines) for lines in readings):
            problems.append(f"the label {label!r} for {name} is not printed on the document")
        elif norm(label) in used:
            problems.append(f"the label {label!r} is used for two fields")
        else:
            used.add(norm(label))
            fields[name] = {"label": [label], "type": FIELD_KINDS[name], "rule": "right_of_label"}

    header, columns = [], []
    for column in table:
        text = column.get("header") if isinstance(column, dict) else None
        role = column.get("field") if isinstance(column, dict) else None
        if not isinstance(text, str) or role not in (*COURSE_FIELDS, "skip"):
            problems.append(f"bad table column {column!r}")
        elif not any(printed(text, lines) for lines in readings):
            problems.append(f"the column heading {text!r} is not printed on the document")
        else:
            header.append(text.strip())
            columns.append(role)
    if any(columns.count(name) != 1 for name in COURSE_FIELDS):
        problems.append("the table must have one column for each of " + ", ".join(COURSE_FIELDS))
    if problems:
        return None, problems

    digest = hashlib.sha256("|".join(sorted(used)).encode()).hexdigest()[:8]
    template = Template(
        template_id=f"format_{digest}", version=1, status=DRAFT,
        match_labels=[fields[name]["label"] for name in LABELLED_FIELDS], fields=fields,
        table={"header": header, "columns": columns}, fingerprint=sorted(fingerprint(tesseract_words)),
    )

    card = validate_card(extract_words(tesseract_words, rapidocr_words, dark_blobs, template.spec()))
    for name in HEADER_FIELDS + SUMMARY_FIELDS:
        if card.fields[name].status == INVALID:
            problems.append(f"{name}: the value found, {card.fields[name].value!r}, has the wrong type")
    absent = [name for name in LABELLED_FIELDS if card.fields[name].status == MISSING]
    if len(absent) > 1:  # one may be blotted out on this document; more means the rule does not work
        problems.append("no value found for " + ", ".join(absent))
    if card.row_count == 0:
        problems.append("no table rows could be read with these columns")
    return (None, problems) if problems else (template, [])
