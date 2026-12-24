"""Run Stage 3 on a split and score it:  python -m nebula.validation.run --split dev

Plain-English logic: Stage 3 takes Stage 2's readings, so this command gets them first. For the dev split it reuses the
results saved by `python -m nebula.extraction.run` (fast, and repeatable); --live runs Stages 1 and 2 again (slow). Then
it measures four things against the printed truth:

  1. fields fixed and broken   how many wrong Stage 2 fields Stage 3 corrected, and whether it ever broke a right one.
  2. status quality            how often fields with each status are right. 'ok' should be nearly always right.
  3. wrong fields flagged      every wrong field that is left should carry a status that asks for a human.
  4. contradictions            each seeded contradiction (wrong SGPA, wrong total, re-issued card that disagrees, CGPA
                               that disagrees with the history) against the issues the rules actually raised, plus any
                               false alarms. A duplicate scan is the control: it must not be reported.

The test split is sealed exactly as elsewhere: scoring needs --final; --check only proves the stages can process it.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Optional

from nebula.dataset.labels import SampleLabel, load_labels
from nebula.evaluation.metrics import score_card
from nebula.extraction.extractor import ExtractedCard, extract_file
from nebula.paths import REPORTS_DIR, SAMPLES_DIR
from nebula.validation import validate_card, validate_cards
from nebula.validation.crosscard import RULE_HISTORY, RULE_SAME_SEMESTER
from nebula.validation.rules import RULE_SGPA, RULE_TOTAL
from nebula.validation.types import AMBIGUOUS, INVALID, MISSING, NORMALIZED, OK, RESOLVED, TRUSTED_STATUSES, Issue, ValidatedCard

STATUSES = (OK, NORMALIZED, RESOLVED, AMBIGUOUS, INVALID, MISSING)
WITHIN_CARD_TAGS = {"sgpa_mismatch": RULE_SGPA, "credits_mismatch": RULE_TOTAL}
CROSS_CARD_TAGS = {"reissue_conflict": RULE_SAME_SEMESTER, "cgpa_history_conflict": RULE_HISTORY}


def _percent(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _write_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")


def conflict_table(labels: List[SampleLabel], validated: Dict[str, ValidatedCard], cross: List[Issue]) -> dict:
    """Compare the seeded contradictions with the issues the rules raised."""
    by_card = {card_id: card.issues for card_id, card in validated.items()}
    explained: List[Issue] = []
    rows = {}

    for tag, rule in WITHIN_CARD_TAGS.items():
        seeded = [label.id for label in labels if tag in label.tags]
        found = [card_id for card_id in seeded if any(issue.rule == rule for issue in by_card[card_id])]
        rows[tag] = {"seeded": len(seeded), "flagged": len(found), "rule": rule}
        explained += [issue for card_id in seeded for issue in by_card[card_id] if issue.rule == rule]

    groups: Dict[str, List[SampleLabel]] = defaultdict(list)
    for label in labels:
        groups[label.student_id].append(label)
    for tag, rule in CROSS_CARD_TAGS.items():
        seeded = [group for group in groups.values() if any(tag in label.tags for label in group)]
        found = 0
        for group in seeded:
            ids = {label.id for label in group}
            matches = [issue for issue in cross if issue.rule == rule and set(issue.cards) <= ids and issue.cards]
            found += bool(matches)
            explained += matches
        rows[tag] = {"seeded": len(seeded), "flagged": found, "rule": rule}

    control = [group for group in groups.values() if any("duplicate_scan" in label.tags for label in group)]
    reported = [issue for issue in cross if any(set(issue.cards) <= {label.id for label in group} for group in control)]
    rows["duplicate_scan"] = {"seeded": len(control), "wrongly_flagged": len(reported), "rule": "none expected"}

    every_issue = [issue for issues in by_card.values() for issue in issues] + cross
    ids = {id(issue) for issue in explained}
    false_alarms = [issue for issue in every_issue if id(issue) not in ids]
    return {
        "by_tag": rows,
        "false_alarms": len(false_alarms),
        "false_alarm_causes": dict(Counter(issue.likely_cause for issue in false_alarms)),
        "false_alarm_list": [{"rule": i.rule, "cards": i.cards, "cause": i.likely_cause, "message": i.message} for i in false_alarms],
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run Stage 3 (validation) on one split and score it.")
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--live", action="store_true", help="run Stages 1 and 2 again instead of reusing the saved Stage 2 results (slow)")
    parser.add_argument("--final", action="store_true", help="allow SCORING the sealed test split (Phase 7 only)")
    parser.add_argument("--check", action="store_true", help="only check that every image can be processed; computes no scores")
    parser.add_argument("--no-save", action="store_true", help="print the summary but do not write report files")
    parser.add_argument("--only", help="comma-separated sample ids")
    args = parser.parse_args(argv)

    if args.split == "test" and not (args.final or args.check):
        print(
            "The test split is sealed until the final comparison in Phase 7.\n"
            "Use --check to confirm the stages can process it (no scores), or --final to score it."
        )
        return 2

    wanted = set(args.only.split(",")) if args.only else None
    labels = [label for label in load_labels() if label.split == args.split and (wanted is None or label.id in wanted)]
    if not labels:
        print(f"No labelled samples found for the {args.split} split.")
        return 1

    saved_path = REPORTS_DIR / f"extraction_{args.split}_fields.json"
    saved = None
    if not args.live and not args.check and saved_path.exists():
        saved = json.loads(saved_path.read_text(encoding="utf-8"))

    stage2: Dict[str, ExtractedCard] = {}
    validated: Dict[str, ValidatedCard] = {}
    failures = []
    for label in labels:
        try:
            if saved is not None and label.id in saved:
                card = ExtractedCard.from_dict(saved[label.id]["extracted"])
            else:
                card = extract_file(SAMPLES_DIR / label.image)
            stage2[label.id], validated[label.id] = card, validate_card(card)
        except Exception as error:  # one bad card must not stop the run
            failures.append((label.id, str(error)))

    if args.check:
        print(f"Checked {len(labels)} {args.split} images: {len(validated)} processed through Stages 1 to 3, {len(failures)} failed. No scores computed.")
        for sample_id, message in failures:
            print(f"  {sample_id}: {message}")
        return 0 if not failures else 1

    cross = validate_cards(validated)
    done = [label for label in labels if label.id in validated]
    transitions: Counter = Counter()
    status_total: Counter = Counter()
    status_right: Counter = Counter()
    wrong_after = []
    right_but_flagged = 0
    total_fields = 0
    for label in done:
        before, _, _ = score_card(stage2[label.id].values(), label.record)
        after, _, _ = score_card(validated[label.id].values(), label.record)
        for old, new in zip(before, after):
            total_fields += 1
            transitions[(old.correct, new.correct)] += 1
            check = validated[label.id].fields.get(new.predicted_key) if new.predicted_key else None
            status = check.status if check else MISSING
            status_total[status] += 1
            status_right[status] += new.correct
            if new.correct and status not in TRUSTED_STATUSES:
                right_but_flagged += 1
            if not new.correct:
                wrong_after.append({"card": label.id, "key": new.key, "read": new.predicted, "truth": new.truth, "status": status})

    flagged_wrong = [item for item in wrong_after if item["status"] not in TRUSTED_STATUSES]
    stage2_right = transitions[(True, True)] + transitions[(True, False)]
    stage3_right = transitions[(True, True)] + transitions[(False, True)]
    conflicts = conflict_table(done, validated, cross)
    summary = {
        "split": args.split,
        "cards": len(done),
        "fields": total_fields,
        "stage2_accuracy": round(stage2_right / total_fields, 4),
        "stage3_accuracy": round(stage3_right / total_fields, 4),
        "fixed": transitions[(False, True)],
        "broken": transitions[(True, False)],
        "still_wrong": transitions[(False, False)],
        "wrong_after_stage3_flagged": len(flagged_wrong),
        "wrong_after_stage3_unflagged": len(wrong_after) - len(flagged_wrong),
        "right_fields_flagged_unnecessarily": right_but_flagged,
        "status": {s: {"fields": status_total[s], "right": status_right[s]} for s in STATUSES},
        "cards_with_a_typed_record": sum(card.record is not None for card in validated.values()),
        "skipped_rules": dict(Counter(rule for card in validated.values() for rule in card.skipped_rules)),
        "conflicts": conflicts,
    }

    print(f"Stage 3 on {args.split}: {len(done)} cards, {total_fields} fields")
    print(f"  accuracy        : Stage 2 {_percent(summary['stage2_accuracy'])} -> Stage 3 {_percent(summary['stage3_accuracy'])} "
          f"({summary['fixed']} fixed, {summary['broken']} broken, {summary['still_wrong']} still wrong)")
    print("  status           fields     right")
    for status in STATUSES:
        if status_total[status]:
            print(f"    {status:18}{status_total[status]:5}  {_percent(status_right[status] / status_total[status]):>8}")
    print(f"  wrong fields left: {len(wrong_after)}; flagged for a human by their status: {len(flagged_wrong)}; slipping through as trusted: {len(wrong_after) - len(flagged_wrong)}")
    print(f"  right fields flagged unnecessarily by Stage 3: {right_but_flagged}")
    print("  contradictions    seeded  flagged")
    for tag, row in conflicts["by_tag"].items():
        flagged = row.get("flagged", row.get("wrongly_flagged"))
        print(f"    {tag:22}{row['seeded']:4}{flagged:8}" + ("   (control: must be 0)" if tag == "duplicate_scan" else ""))
    print(f"  false alarms: {conflicts['false_alarms']} {conflicts['false_alarm_causes']}")
    print(f"  cards with a typed record: {summary['cards_with_a_typed_record']} of {len(done)}; rules skipped: {summary['skipped_rules']}")
    if failures:
        print(f"  {len(failures)} card(s) could not be processed: {[sample_id for sample_id, _ in failures]}")

    if not args.no_save:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        details = {card_id: card.to_dict() for card_id, card in validated.items()}
        details["_cross_card_issues"] = [
            {"rule": i.rule, "cards": i.cards, "fields": i.fields, "cause": i.likely_cause, "message": i.message} for i in cross
        ]
        _write_json(REPORTS_DIR / f"validation_{args.split}_scores.json", {**summary, "wrong_fields_left": wrong_after})
        _write_json(REPORTS_DIR / f"validation_{args.split}_cards.json", details)
        print(f"Saved reports/validation_{args.split}_scores.json and reports/validation_{args.split}_cards.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
