"""What Stage 3 hands on: a checked value and a status for every field, plus any problems the rules found.

Plain-English logic: Stage 2 says what was read and how confident it was. Stage 3 says whether the value is acceptable
on its own terms. Every field gets one status:

  ok                 one valid reading, or both engines gave the same valid value.
  normalized         valid after a lossless tidy-up (capital letters, spacing). Nothing was invented.
  resolved_by_rules  the engines read different things and the rules left exactly one valid choice.
  ambiguous          two different readings are both valid and the rules cannot choose between them.
  invalid            every reading breaks the field's rules.
  missing            nothing was read.

Problems that involve several fields (the printed SGPA does not follow from the courses) are listed as issues, each
naming the fields involved and whether the cause looks like a misreading or a genuine contradiction in the document.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from nebula.schema import COURSE_FIELDS, HEADER_FIELDS, SUMMARY_FIELDS, GradeCardRecord, course_field_key

OK = "ok"
NORMALIZED = "normalized"
RESOLVED = "resolved_by_rules"
AMBIGUOUS = "ambiguous"
INVALID = "invalid"
MISSING = "missing"
TRUSTED_STATUSES = (OK, NORMALIZED, RESOLVED)  # the field ended with exactly one valid value

WITHIN_CARD = "within_card"
CROSS_CARD = "cross_card"
DOCUMENT = "document"  # every involved field was read cleanly, so the document itself looks contradictory
READING = "reading"  # an involved field was shaky (engines differed, nothing read ...): a misreading is likely


@dataclass
class FieldCheck:
    key: str  # e.g. 'sgpa' or 'courses[2].grade'
    value: Optional[str]  # the value after Stage 3 (canonical text); for invalid fields, what Stage 2 had
    status: str
    typed: Any = None  # the value as its proper type (float, int, str) when it is valid
    stage2_value: Optional[str] = None  # what Stage 2 kept, before Stage 3 looked at it
    readings: List[str] = field(default_factory=list)  # the distinct readings that were considered, as read
    reasons: List[str] = field(default_factory=list)  # why a reading was rejected, or why a choice was made
    suggestion: Optional[str] = None  # a value worked out from other fields, for a human to confirm. Never applied
    flags: List[str] = field(default_factory=list)  # Stage 2's flags, carried through


@dataclass
class Issue:
    rule: str
    scope: str  # within_card or cross_card
    fields: List[str]  # field keys involved (for cross-card issues, keys of the cards involved)
    cards: List[str]  # sample ids involved (cross-card only)
    message: str
    likely_cause: str  # document or reading


@dataclass
class ValidatedCard:
    fields: Dict[str, FieldCheck]
    row_count: int
    issues: List[Issue] = field(default_factory=list)
    skipped_rules: List[str] = field(default_factory=list)  # rules that could not run because an input was not valid
    record: Optional[GradeCardRecord] = None  # the typed record, only when every field ended with one valid value

    def values(self) -> dict:
        """The final values as a plain dictionary (None where there is none), the shape the scorer expects."""
        card = {name: self.fields[name].value for name in HEADER_FIELDS + SUMMARY_FIELDS}
        card["courses"] = [
            {name: self.fields[course_field_key(row, name)].value for name in COURSE_FIELDS} for row in range(self.row_count)
        ]
        return card

    def to_dict(self) -> dict:
        return {
            "fields": {
                key: {
                    "value": check.value,
                    "status": check.status,
                    "stage2_value": check.stage2_value,
                    "readings": check.readings,
                    "reasons": check.reasons,
                    "suggestion": check.suggestion,
                }
                for key, check in self.fields.items()
            },
            "issues": [
                {"rule": i.rule, "scope": i.scope, "fields": i.fields, "cards": i.cards, "message": i.message, "likely_cause": i.likely_cause}
                for i in self.issues
            ],
            "skipped_rules": self.skipped_rules,
            "has_record": self.record is not None,
        }
