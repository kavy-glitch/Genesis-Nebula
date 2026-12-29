"""Run the full NEBULA pipeline (Stages 1-3 + Phase 5 routing) on one or more unseen images."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import UnidentifiedImageError

from nebula.cleaning import CleaningResult, clean_file
from nebula.extraction.extractor import ExtractedCard, extract_cleaned
from nebula.routing.boundary import REVIEW, CardDecision, decide_card
from nebula.routing.policy import load_calibration, load_policy
from nebula.validation import validate_card, validate_cards
from nebula.validation.types import TRUSTED_STATUSES, Issue, ValidatedCard

SUPPORTED_EXTENSIONS = {".png", ".jpg", ".jpeg"}


def check_input_file(path: Path) -> Optional[str]:
    """Validate that a path points to a non-empty supported image file."""
    if not path.exists():
        return f"file not found: '{path}'"
    if not path.is_file():
        return f"not a regular file: '{path}'"
    if path.stat().st_size == 0:
        return f"empty file (0 bytes): '{path}'"
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        return f"unsupported file type '{path.suffix or '(none)'}': expected PNG or JPEG"
    return None


def _build_card_payload(
    card_id: str,
    path: Path,
    cleaned: CleaningResult,
    extracted: ExtractedCard,
    validated: ValidatedCard,
    cross_issues: List[Issue],
    decision: CardDecision,
    cleaned_path: Optional[Path] = None,
) -> dict:
    card_cross = [issue for issue in cross_issues if card_id in issue.cards]
    untrusted = {
        key: check.status
        for key, check in validated.fields.items()
        if check.status not in TRUSTED_STATUSES
    }
    failed_rules = [issue.rule for issue in validated.issues] + [issue.rule for issue in card_cross]
    validation_failed = bool(failed_rules or untrusted)

    conflicts = [issue.message for issue in validated.issues] + [
        f"{issue.rule} ({', '.join(issue.cards)}): {issue.message}" for issue in card_cross
    ]

    evidence = {}
    for key, reading in extracted.fields.items():
        check = validated.fields.get(key)
        entry = {
            "source_text": reading.value,
            "engines": dict(reading.engines),
            "flags": list(reading.flags),
            "box": list(reading.box) if reading.box else None,
            "file": str(path),
            "page": 1,
        }
        if check is not None and check.suggestion is not None:
            entry["suggestion"] = check.suggestion
        evidence[key] = entry

    payload = {
        "file": str(path),
        "fields": validated.values(),
        "confidence": {key: round(reading.confidence, 4) for key, reading in extracted.fields.items()},
        "uncertain_fields": decision.review_fields,
        "validation": {
            "status": "FAILED" if validation_failed else "PASSED",
            "failed_rules": failed_rules,
            "skipped_rules": list(validated.skipped_rules),
            "untrusted_fields": untrusted,
        },
        "conflicts": conflicts,
        "evidence": evidence,
        "routing": decision.to_dict(),
        "cleaning_notes": cleaned.notes.to_dict(),
    }
    if cleaned_path is not None:
        payload["saved_cleaned_image"] = str(cleaned_path)
    return payload


def inspect_files(
    paths: List[Path],
    save_cleaned_dir: Optional[Path] = None,
) -> Tuple[dict, int]:
    """Process one or more image files through Stages 1-3 and Phase 5 routing."""
    errors: Dict[str, str] = {}
    cleaned_map: Dict[str, CleaningResult] = {}
    extracted_map: Dict[str, ExtractedCard] = {}
    validated_map: Dict[str, ValidatedCard] = {}
    path_map: Dict[str, Path] = {}
    saved_map: Dict[str, Path] = {}

    if save_cleaned_dir is not None:
        save_cleaned_dir.mkdir(parents=True, exist_ok=True)

    for raw_path in paths:
        card_id = str(raw_path)
        problem = check_input_file(raw_path)
        if problem is not None:
            errors[card_id] = problem
            continue
        try:
            cleaned = clean_file(raw_path)
            extracted = extract_cleaned(cleaned)
            validated = validate_card(extracted)
        except (UnidentifiedImageError, OSError) as exc:
            errors[card_id] = f"corrupted or unreadable image '{raw_path}': {exc}"
            continue
        except Exception as exc:
            errors[card_id] = f"processing failed for '{raw_path}': {exc}"
            continue

        cleaned_map[card_id] = cleaned
        extracted_map[card_id] = extracted
        validated_map[card_id] = validated
        path_map[card_id] = raw_path
        if save_cleaned_dir is not None:
            out_img = save_cleaned_dir / f"cleaned_{raw_path.stem}.png"
            cleaned.image.save(out_img)
            saved_map[card_id] = out_img

    cross_issues = validate_cards(validated_map) if len(validated_map) > 1 else []
    policy = load_policy()
    table = load_calibration()

    cards_out = {}
    for card_id, validated in validated_map.items():
        decision = decide_card(card_id, validated, cross_issues, table, policy)
        cards_out[card_id] = _build_card_payload(
            card_id=card_id,
            path=path_map[card_id],
            cleaned=cleaned_map[card_id],
            extracted=extracted_map[card_id],
            validated=validated,
            cross_issues=cross_issues,
            decision=decision,
            cleaned_path=saved_map.get(card_id),
        )

    result = {
        "cards": cards_out,
        "cross_card_issues": [
            {
                "rule": i.rule,
                "cards": i.cards,
                "fields": i.fields,
                "cause": i.likely_cause,
                "message": i.message,
            }
            for i in cross_issues
        ],
        "errors": errors,
    }
    return result, (1 if errors else 0)


def _print_summary(result: dict) -> None:
    for card_id, card in result["cards"].items():
        routing = card["routing"]
        val = card["validation"]
        print(f"=== {card_id} ===")
        print(f"  Routing    : {routing['action'].upper()}  |  Validation: {val['status']}")
        if "saved_cleaned_image" in card:
            print(f"  Cleaned img: {card['saved_cleaned_image']}")
        if val["failed_rules"]:
            print(f"  Failed rules: {', '.join(val['failed_rules'])}")
        if card["conflicts"]:
            print("  Conflicts:")
            for msg in card["conflicts"]:
                print(f"    - {msg}")
        review_keys = card["uncertain_fields"]
        print(f"  Fields needing review: {len(review_keys)} of {len(routing['fields'])}")
        for key in review_keys:
            fd = routing["fields"][key]
            raw_conf = card["confidence"].get(key)
            engines = card["evidence"][key]["engines"]
            line = (
                f"    - {key}: value={fd['value']!r}, raw_conf={raw_conf}, "
                f"class={fd['trust_class']} (p={fd['probability']}), engines={engines}"
            )
            if fd["suggestion"] is not None:
                line += f", suggestion={fd['suggestion']!r}"
            print(line)
            for reason in fd["reasons"]:
                print(f"        why: {reason}")
    if result["cross_card_issues"]:
        print("=== Cross-card conflicts ===")
        for issue in result["cross_card_issues"]:
            print(f"  - [{issue['rule']}] {issue['cards']} (cause={issue['cause']}): {issue['message']}")
    if result["errors"]:
        print("=== Input errors ===", file=sys.stderr)
        for card_id, message in result["errors"].items():
            print(f"  - {card_id}: {message}", file=sys.stderr)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run NEBULA (Stages 1-3 + Phase 5 routing) on one or more unseen grade card images."
    )
    parser.add_argument("files", nargs="+", type=Path, help="one or more PNG/JPEG image paths")
    parser.add_argument("--json", action="store_true", dest="as_json", help="print full enriched JSON to stdout")
    parser.add_argument("--save-cleaned", type=Path, help="directory to save cleaned preview images")
    parser.add_argument("--out", type=Path, help="optional path to write the enriched JSON output")
    args = parser.parse_args(argv)

    result, exit_code = inspect_files(args.files, save_cleaned_dir=args.save_cleaned)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")

    if args.as_json:
        print(json.dumps(result, indent=2))
    else:
        _print_summary(result)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())