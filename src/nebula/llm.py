"""The local LLM, used for one job only: proposing the labels of a card format that no template knows.

Plain-English logic: the model runs on this machine through Ollama (free), so no document leaves it. It is given the lines
of text on one document and asked which printed label stands in front of each field and what the table columns are.
Its answer is a proposal. templates.check_draft() tests it with code and a person approves it; the model never reads
field values into records, never changes a validation rule and never grades itself.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import List, Sequence

from nebula.schema import COURSE_FIELDS
from nebula.templates import LABELLED_FIELDS

DEFAULT_MODEL = "phi3.5"  # MIT licence
DEFAULT_URL = "http://localhost:11434"

SYSTEM_PROMPT = (
    "You extract ONLY the printed field labels (the heading text to the left of ':') "
    "and the printed table column headings from OCR lines of a grade card. "
    "NEVER output student values, numbers, grades, or invented names. "
    "Every label and column header you output MUST appear verbatim in the provided Lines."
)

PROMPT = """Task: Map each schema field to the exact printed LABEL on the card, identify the single course table header line, and map each of the 4 table column fields to its exact printed column heading on that line.

Example of the format (using dummy labels - NEVER copy these dummy words):
Lines:
Some College
LBL_STUDENT: John Doe
LBL_ID: U21XX001
LBL_PROG: Engineering
LBL_SEM: 2
LBL_SESS: MAY 2024
HDR_CODE HDR_TITLE HDR_CR HDR_GR
XX101 Intro 3 AA
LBL_TOT: 18
LBL_SGPA: 8.50
LBL_CGPA: 8.20

Correct JSON for the example above:
{{"fields": {{"student_name": "LBL_STUDENT", "enrollment_no": "LBL_ID", "programme": "LBL_PROG", "semester": "LBL_SEM", "exam_session": "LBL_SESS", "total_credits": "LBL_TOT", "sgpa": "LBL_SGPA", "cgpa": "LBL_CGPA"}}, "table_header_line": "HDR_CODE HDR_TITLE HDR_CR HDR_GR", "table_columns": {{"course_code": "HDR_CODE", "course_title": "HDR_TITLE", "credits": "HDR_CR", "grade": "HDR_GR"}}}}

Rules:
- For "fields": output ONLY the label BEFORE the colon (e.g. "LBL_ID", NEVER "U21XX001").
- sgpa is the semester/term GPA or index label; cgpa is the cumulative/overall GPA or index label.
- For "table_header_line": pick the single line of column headings right above the course rows.
- For "table_columns": pick the separate heading for each column from "table_header_line" (do NOT combine two columns into one heading).

Now do the same for the REAL card below.
Field names: {fields}

Lines:
{lines}
"""


class LLMUnavailable(RuntimeError):
    """Ollama is not running or the model is not installed. Known formats are not affected."""


class LLMBadReply(RuntimeError):
    """The model answered, but not with usable JSON."""


def _header_candidates(lines: Sequence[str]) -> List[str]:
    """1- and 2-word non-digit phrases printed on lines without colons (candidate table column headings)."""
    plain_lines = [line for line in lines if ":" not in line and not re.search(r"\d", line) and len(line.split()) >= 2]
    pool = plain_lines if plain_lines else list(lines)
    seen: List[str] = []
    for line in pool:
        words = [word.strip("|:;,") for word in line.split()]
        words = [word for word in words if word and not re.search(r"\d", word)]
        for index in range(len(words)):
            for length in (1, 2):
                if index + length <= len(words):
                    phrase = " ".join(words[index : index + length])
                    if phrase not in seen:
                        seen.append(phrase)
    return seen


def reply_schema(lines: Sequence[str] = ()) -> dict:
    clean_lines = [line for line in lines if line.strip()]
    candidates = _header_candidates(clean_lines)
    line_schema = {"type": "string", "enum": clean_lines} if clean_lines else {"type": "string"}
    col_schema = {"type": "string", "enum": candidates} if candidates else {"type": "string"}
    return {
        "type": "object",
        "properties": {
            "fields": {
                "type": "object",
                "properties": {name: {"type": "string"} for name in LABELLED_FIELDS},
                "required": list(LABELLED_FIELDS),
            },
            "table_header_line": line_schema,
            "table_columns": {
                "type": "object",
                "properties": {name: col_schema for name in COURSE_FIELDS},
                "required": list(COURSE_FIELDS),
            },
        },
        "required": ["fields", "table_header_line", "table_columns"],
    }


def _build_table(header_line: str, table_columns: dict) -> List[dict]:
    """Order the 4 mapped column headings left-to-right as they appear on header_line."""
    lower_line = header_line.lower()
    positioned = []
    for index, field in enumerate(COURSE_FIELDS):
        heading = str(table_columns.get(field, "")).strip()
        pos = lower_line.find(heading.lower()) if heading else -1
        positioned.append((pos if pos >= 0 else 10_000 + index, heading, field))
    positioned.sort(key=lambda item: item[0])
    return [{"header": heading, "field": field} for _, heading, field in positioned]


class OllamaDrafter:
    def __init__(self, model: str = "", url: str = "", timeout: float = 180.0):
        self.model = model or os.environ.get("NEBULA_LLM_MODEL", DEFAULT_MODEL)
        self.url = (url or os.environ.get("NEBULA_OLLAMA_URL", DEFAULT_URL)).rstrip("/")
        self.timeout = timeout
        self.calls = 0

    def propose(self, lines: List[str]) -> dict:
        prompt = PROMPT.format(fields=", ".join(LABELLED_FIELDS), lines="\n".join(lines))
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "format": reply_schema(lines),
            "stream": False,
            "options": {"temperature": 0},
        }
        request = urllib.request.Request(
            self.url + "/api/chat", data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}
        )
        self.calls += 1
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            raise LLMUnavailable(f"Ollama refused the request ({error.code}); is the model installed? ollama pull {self.model}") from None
        except (urllib.error.URLError, OSError) as error:
            raise LLMUnavailable(f"cannot reach Ollama at {self.url} ({error}); start it to create new templates") from None
        except ValueError:
            raise LLMBadReply("Ollama's answer was not JSON") from None
        try:
            raw = json.loads(payload["message"]["content"])
            fields = raw["fields"]
            header_line = str(raw["table_header_line"])
            table_columns = raw["table_columns"]
            if not isinstance(fields, dict) or not isinstance(table_columns, dict):
                raise TypeError("fields and table_columns must be objects")
        except (KeyError, TypeError, ValueError):
            raise LLMBadReply("the model's reply was not the requested JSON") from None
        return {"fields": fields, "table": _build_table(header_line, table_columns)}