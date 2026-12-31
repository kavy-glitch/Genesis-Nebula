"""The local LLM, used for one job only: proposing the labels of a card format that no template knows.

Plain-English logic: the model runs on this machine through Ollama (free), so no document leaves it. It is given the lines
of text on one document and asked which printed label stands in front of each field and what the table columns are.
Its answer is a proposal. templates.check_draft() tests it with code and a person approves it; the model never reads
field values into records, never changes a validation rule and never grades itself.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import List

from nebula.schema import COURSE_FIELDS
from nebula.templates import LABELLED_FIELDS

DEFAULT_MODEL = "phi3.5"  # MIT licence
DEFAULT_URL = "http://localhost:11434"

PROMPT = """Below are the lines of text read from one student grade card.
Find the printed LABELS, not the values.

For "fields": give, for each field name, the label text printed just before that field's value. Copy it exactly as it
appears, without the colon. Use an empty string if there is none.
For "table": list the columns of the course table from left to right. "header" is the printed column heading, and
"field" is one of course_code, course_title, credits, grade, or skip for any other column.

Field names: {fields}

Lines:
{lines}
"""


class LLMUnavailable(RuntimeError):
    """Ollama is not running or the model is not installed. Known formats are not affected."""


class LLMBadReply(RuntimeError):
    """The model answered, but not with usable JSON."""


def reply_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "fields": {
                "type": "object",
                "properties": {name: {"type": "string"} for name in LABELLED_FIELDS},
                "required": list(LABELLED_FIELDS),
            },
            "table": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"header": {"type": "string"}, "field": {"enum": [*COURSE_FIELDS, "skip"]}},
                    "required": ["header", "field"],
                },
            },
        },
        "required": ["fields", "table"],
    }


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
            "messages": [{"role": "user", "content": prompt}],
            "format": reply_schema(),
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
            return json.loads(payload["message"]["content"])
        except (KeyError, TypeError, ValueError):
            raise LLMBadReply("the model's reply was not the requested JSON") from None
