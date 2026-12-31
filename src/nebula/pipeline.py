"""One document in, one record with a route out: process_record().

Plain-English logic. The slow part (cleaning and OCR, read_document) does not depend on the format, so the batch runs it
in worker processes. Everything after it is quick and happens in process_record(), in this order: match a template (or
have one drafted), Stage 2 parsing and merging, Stage 3 validation, then routing. A record is AUTO_ACCEPT only if it has
no reason at all to be looked at; every reason is listed. Conflicts with other cards of the same student are added by the
store (store.py), which calls finalise() again.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import List, Mapping, Optional, Sequence

from nebula import templates as tpl
from nebula.cleaning import clean_file
from nebula.extraction.extractor import ExtractedCard, extract_words, read_words
from nebula.extraction.layout import STANDARD_LAYOUT
from nebula.inspect import check_input_file
from nebula.llm import LLMBadReply, LLMUnavailable
from nebula.routing.boundary import REVIEW, decide_card
from nebula.routing.policy import CalibrationTable, Policy, load_calibration, load_policy
from nebula.validation import validate_card
from nebula.validation.types import AMBIGUOUS, INVALID, MISSING, TRUSTED_STATUSES, Issue

AUTO_ACCEPT, HUMAN_REVIEW = "AUTO_ACCEPT", "HUMAN_REVIEW"
MIN_WORDS_FOR_DRAFT = 8  # fewer readable words than this is an unreadable page, not a new format


class InputError(ValueError):
    """A file that cannot be processed at all."""


def file_hash(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_document(path: Path) -> dict:
    """Stage 1 and the OCR of Stage 2: the slow, format-independent part."""
    path = Path(path)
    problem = check_input_file(path)
    if problem is not None:
        raise InputError(problem)
    try:
        cleaned = clean_file(path)
    except (OSError, ValueError) as error:
        raise InputError(f"corrupted or unreadable image: {error}") from None
    tesseract_words, rapidocr_words = read_words(cleaned)
    return {
        "tesseract": tesseract_words,
        "rapidocr": rapidocr_words,
        "dark_blobs": list(cleaned.notes.dark_blobs),
        "cleaning_notes": cleaned.notes.to_dict(),
    }


def _draft_template(reading: dict, registry: tpl.Registry, drafter, lines) -> tuple:
    """For a format no ACTIVE template covers: (reason to list, id of the draft it is waiting for or None)."""
    saved = registry.all()
    waiting = tpl.best_matches([t for t in saved if t.status == tpl.DRAFT], lines)
    if waiting:
        return f"template_awaiting_approval: {waiting[0][1].template_id}", waiting[0][1].template_id
    words = tpl.fingerprint(reading["tesseract"])
    if len(words) < MIN_WORDS_FOR_DRAFT:
        return "unreadable_document: too little text to draft a template from", None
    rejected = next(
        (t for t in saved if t.status == tpl.REJECTED and tpl.overlap(words, set(t.fingerprint)) >= tpl.SAME_REJECTED_FORMAT), None
    )
    if rejected is not None and rejected.attempts >= tpl.MAX_ATTEMPTS:
        return f"template_draft_rejected: {'; '.join(rejected.problems)}", None
    if drafter is None:
        return "no_template_drafted: the local LLM is switched off", None
    try:
        proposal = drafter.propose([" ".join(line) for line in lines[0]])
        draft, problems = tpl.check_draft(proposal, reading["tesseract"], reading["rapidocr"], reading["dark_blobs"])
    except LLMUnavailable as error:
        return f"llm_unavailable: {error}", None
    except LLMBadReply as error:
        draft, problems = None, [str(error)]
    if draft is not None:
        registry.save(draft)
        return f"template_awaiting_approval: {draft.template_id}", draft.template_id
    if rejected is None:
        digest = hashlib.sha256("".join(sorted(words)).encode()).hexdigest()[:8]
        rejected = tpl.Template(f"rejected_{digest}", 1, tpl.REJECTED, [], {}, {}, fingerprint=sorted(words), attempts=0)
    rejected.attempts += 1
    rejected.problems = problems
    registry.save(rejected)
    return f"template_draft_rejected: {'; '.join(problems)}", None


def _evidence(card: ExtractedCard, validated, source: str) -> dict:
    evidence = {}
    for key, reading in card.fields.items():
        entry = {
            "source_text": reading.value,
            "engines": dict(reading.engines),
            "flags": list(reading.flags),
            "box": list(reading.box) if reading.box else None,
            "file": source,
            "page": 1,
        }
        if validated.fields[key].suggestion is not None:
            entry["suggestion"] = validated.fields[key].suggestion
        evidence[key] = entry
    return evidence


def finalise(
    record: dict,
    validated,
    cross_issues: Sequence[Issue],
    names: Mapping[str, str],
    table: CalibrationTable,
    policy: Policy,
) -> dict:
    """Fill in validation, conflicts, route and reasons. `names` maps card ids to file names for the messages."""
    card_id = record["id"]
    decision = decide_card(card_id, validated, list(cross_issues), table, policy)
    mine = [issue for issue in cross_issues if card_id in issue.cards]
    untrusted = {key: check.status for key, check in validated.fields.items() if check.status not in TRUSTED_STATUSES}
    if validated.row_count == 0:
        untrusted["courses"] = MISSING
    failed = [issue.rule for issue in validated.issues] + [issue.rule for issue in mine]

    reasons: List[str] = list(record["format_reasons"])
    conflicts = [issue.message for issue in validated.issues]
    reasons += [f"rule_failed: {issue.rule}" for issue in validated.issues]
    for issue in mine:
        others = ", ".join(names.get(other, other) for other in issue.cards if other != card_id)
        reasons.append(f"conflict: {issue.rule} with {others}")
        conflicts.append(f"{issue.rule} with {others}: {issue.message}")
    kinds = {MISSING: "missing_field", INVALID: "invalid_field", AMBIGUOUS: "uncertain_field"}
    reasons += [f"{kinds[status]}: {key}" for key, status in untrusted.items()]
    for key, field in decision.fields.items():
        if key not in untrusted and not table.is_proven(field.trust_class, policy):
            reasons.append(f"uncertain_field: {key}")
    if decision.action == REVIEW and not reasons:
        reasons.append("review_required_by_boundary")

    record["validation"] = {
        "status": "FAILED" if failed or untrusted else "PASSED",
        "failed_rules": failed,
        "skipped_rules": list(validated.skipped_rules),
        "untrusted_fields": untrusted,
    }
    record["conflicts"] = conflicts
    record["route"] = HUMAN_REVIEW if reasons else AUTO_ACCEPT
    record["route_reasons"] = list(dict.fromkeys(reasons))
    return record


def process_record(
    path: Path,
    registry: Optional[tpl.Registry] = None,
    drafter=None,
    reading: Optional[dict] = None,
    table: Optional[CalibrationTable] = None,
    policy: Optional[Policy] = None,
) -> dict:
    """The whole pipeline for one file. `reading` is read_document()'s result, if a worker already produced it."""
    path = Path(path)
    registry = registry or tpl.Registry()
    table = table or load_calibration()
    policy = policy or load_policy()
    digest = file_hash(path)
    reading = reading or read_document(path)
    lines = [tpl.page_lines(reading["tesseract"]), tpl.page_lines(reading["rapidocr"])]

    def extract(spec) -> ExtractedCard:
        return extract_words(reading["tesseract"], reading["rapidocr"], reading["dark_blobs"], spec)

    matches = tpl.best_matches([t for t in registry.all() if t.status == tpl.ACTIVE], lines)
    template = matches[0][1] if len(matches) == 1 else None
    card = extract(matches[0][1].spec() if matches else STANDARD_LAYOUT)
    # A required field with no value AND no printed label means the matched template does not really fit.
    unfound = template is not None and any(
        card.fields[name].value is None and not any(tpl.printed(s, page) for s in template.fields[name]["label"] for page in lines)
        for name in tpl.LABELLED_FIELDS
    )

    format_reasons: List[str] = []
    awaiting = None
    if len(matches) > 1:
        format_reasons.append(f"ambiguous_template: {', '.join(t.template_id for _, t in matches)}")
    elif template is None or unfound:
        reason, awaiting = _draft_template(reading, registry, drafter, lines)
        format_reasons += ["no_known_template" if template is None else "template_does_not_fit", reason]
        template = None

    validated = validate_card(card)
    enrollment = validated.fields["enrollment_no"]
    record = {
        "id": digest,
        "file": str(path),
        "fields": validated.values(),
        "confidence": {key: round(item.confidence, 4) for key, item in card.fields.items()},
        "evidence": _evidence(card, validated, str(path)),
        "template": template.reference() if template else None,
        "needs_template": bool(format_reasons),
        "awaiting_template": awaiting,
        "format_reasons": format_reasons,
        "enrollment_no": enrollment.typed if enrollment.status in TRUSTED_STATUSES else None,
        "extraction": card.to_dict(),
        "cleaning_notes": reading["cleaning_notes"],
    }
    return finalise(record, validated, [], {}, table, policy)
