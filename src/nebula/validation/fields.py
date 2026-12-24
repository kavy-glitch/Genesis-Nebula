"""Checking one field: tidy each reading, test it against the schema, and let the rules choose between readings.

Plain-English logic: a field can arrive with two readings (one per engine). Each is tidied in ways that lose nothing
(extra spaces; capital letters for fields whose schema is capitals only, such as the grade 'cc' that means 'CC') and
tested against the field's type from schema.py. Then:

  no reading is valid            the field is invalid (or missing, if nothing was read).
  exactly one valid value        that is the value. If the readings differed, the rules have resolved the disagreement.
  two different valid values     the field is ambiguous: formats cannot decide. Arithmetic across fields may still
                                 decide (see card.py); otherwise a human must.

Nothing is ever invented: Stage 3 chooses between readings the engines produced; it does not repair characters.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, List, Optional, Sequence, Tuple

from nebula.schema import validate_field
from nebula.validation.types import AMBIGUOUS, INVALID, MISSING, NORMALIZED, OK, RESOLVED

UPPERCASE_FIELDS = {"enrollment_no", "course_code", "grade"}  # their schema allows capitals only


def is_regularly_cased(text: str) -> bool:
    """True if every word is ALL CAPS, all lower case or Capitalised. 'NoV' and 'Wws' are not."""
    words = [word for word in re.split(r"[^A-Za-z]+", text) if word]
    return all(word.isupper() or word.islower() or word == word.capitalize() for word in words)


@dataclass(frozen=True)
class Candidate:
    raw: str  # the reading as it came from the engine
    text: Optional[str]  # its canonical form, when it is valid
    typed: Any  # the value as its proper type, when it is valid
    reason: Optional[str]  # why it is not valid
    changed: bool  # whether tidying changed it


@dataclass
class Settled:
    status: str
    value: Optional[str]
    typed: Any
    reasons: List[str]
    options: List[Tuple[str, Any]]  # the distinct valid values (text, typed), best first


def evaluate(name: str, raw: str) -> Candidate:
    """Tidy one reading and test it. Capitals are tried only if the reading as given fails."""
    text = " ".join(str(raw).split())
    variants = [text]
    if name in UPPERCASE_FIELDS and text.upper() != text:
        variants.append(text.upper())
    reason: Optional[str] = None
    for variant in variants:
        try:
            return Candidate(raw, variant, validate_field(name, variant), None, variant != raw)
        except ValueError as error:
            reason = reason or str(error)  # the reason for the reading as given is the one worth showing
    return Candidate(raw, None, None, reason, False)


def settle(name: str, readings: Sequence[Optional[str]], default: Optional[str]) -> Settled:
    """Decide one field's value and status from its readings. `default` is what Stage 2 kept."""
    distinct: List[str] = []
    for reading in [default, *readings]:  # the default first, so it wins ties
        if reading is not None and reading.strip() and reading not in distinct:
            distinct.append(reading)
    candidates = [evaluate(name, reading) for reading in distinct]
    if not candidates:
        return Settled(MISSING, None, None, ["nothing was read"], [])

    valid = [candidate for candidate in candidates if candidate.text is not None]
    rejected = [f"{candidate.raw!r}: {candidate.reason}" for candidate in candidates if candidate.text is None]
    if not valid:
        return Settled(INVALID, default, None, rejected, [])

    options: List[Tuple[str, Any]] = []
    for candidate in valid:
        if all(candidate.typed != typed for _, typed in options):
            options.append((candidate.text, candidate.typed))

    if len(options) > 1 and all(isinstance(typed, str) for _, typed in options) and len({typed.casefold() for _, typed in options}) == 1:
        regular = [option for option in options if is_regularly_cased(option[0])]
        text, typed = regular[0] if len(regular) == 1 else options[0]  # otherwise the default, which comes first
        return Settled(NORMALIZED, text, typed, ["the readings differ only in capital letters"], [(text, typed)])

    if len(options) == 1:
        text, typed = options[0]
        if rejected:
            return Settled(RESOLVED, text, typed, rejected, options)
        if any(candidate.changed for candidate in valid):
            return Settled(NORMALIZED, text, typed, ["tidied without losing anything (capital letters or spacing)"], options)
        return Settled(OK, text, typed, [], options)

    chosen = next((candidate for candidate in valid if candidate.raw == default), valid[0])
    reasons = [f"two different valid readings: {', '.join(repr(text) for text, _ in options)}"] + rejected
    return Settled(AMBIGUOUS, chosen.text, chosen.typed, reasons, options)
