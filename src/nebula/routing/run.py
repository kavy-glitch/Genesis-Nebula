"""Apply the automation boundary to the dev split and compare it with simpler rules:  python -m nebula.routing.run

Plain-English logic: a rule is justified by what it would have done. For the boundary of boundary.py, every dev card is
judged with a calibration table fitted on the other cards only (leave-one-card-out), so the table never saw the card it
judges. Four simpler rules are measured beside it, to show what each added condition buys:

  Stage 2 confidence at least 0.5 / 0.9   what you would do with only the raw score.
  Stage 3 status says one valid value      the validated values, without checking whether the class is proven.
  ... and no rule has flagged the field    the same, plus the arithmetic and cross-card rules.
  the boundary                             the same, plus the evidence requirement on the trust class.

For each rule: how many fields would be accepted automatically, how many of those are wrong (silent errors), and how many
whole cards would go through with no human. A card that goes through untouched but contains a wrong value is the failure we
most want to be zero.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from typing import Callable, Dict, List, Optional, Tuple

from nebula.evaluation.calibration import wilson_interval
from nebula.paths import REPORTS_DIR
from nebula.routing.boundary import AUTO, decide_card, involvement
from nebula.routing.evidence import CardMaterial, class_of, load_material, observations
from nebula.routing.policy import AUTOMATABLE, CalibrationTable, load_policy
from nebula.validation import validate_cards

CardOutcome = List[Tuple[bool, bool]]  # per true field: (accepted automatically?, is the value right?)


def _percent(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def summarise(outcomes: Dict[str, CardOutcome], card_auto: Dict[str, bool], seeded: List[str]) -> dict:
    fields = [pair for rows in outcomes.values() for pair in rows]
    accepted = [(auto, right) for auto, right in fields if auto]
    wrong_accepted = sum(1 for _, right in accepted if not right)
    cards_auto = [card_id for card_id, auto in card_auto.items() if auto]
    wrong_cards = [card_id for card_id in cards_auto if any(not right for _, right in outcomes[card_id])]
    low, high = wilson_interval(wrong_accepted, len(accepted)) if accepted else (0.0, 1.0)
    return {
        "fields": len(fields),
        "auto_fields": len(accepted),
        "review_rate": round(1 - len(accepted) / len(fields), 4),
        "wrong_auto": wrong_accepted,
        "silent_error_rate": round(wrong_accepted / len(accepted), 4) if accepted else None,
        "silent_error_upper_95": round(high, 4),
        "cards": len(card_auto),
        "cards_auto": len(cards_auto),
        "wrong_cards_auto": len(wrong_cards),
        "contradiction_cards": len(seeded),
        "contradiction_cards_auto": sum(card_auto[card_id] for card_id in seeded),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Apply the automation boundary to the dev split and compare it with simpler rules.")
    parser.add_argument("--no-save", action="store_true", help="print the summary but do not write the report")
    args = parser.parse_args(argv)

    material = load_material("dev")
    policy = load_policy()
    cards = {item.label.id: item.validated for item in material}
    cross = validate_cards(cards)
    by_id = {item.label.id: item for item in material}

    rules: Dict[str, Tuple[Dict[str, CardOutcome], Dict[str, bool]]] = {}

    for threshold in (0.5, 0.9):
        outcomes = {i.label.id: [((r.confidence or 0.0) >= threshold, r.correct) for r in i.stage2_fields] for i in material}
        rules[f"Stage 2 confidence >= {threshold}"] = (outcomes, {c: all(a for a, _ in rows) for c, rows in outcomes.items()})

    status = {i.label.id: [(class_of(i, r) in AUTOMATABLE, r.correct) for r in i.stage3_fields] for i in material}
    rules["Stage 3: one valid value"] = (status, {c: all(a for a, _ in rows) for c, rows in status.items()})

    flagged_outcomes, flagged_cards = {}, {}
    for i in material:
        flagged, card_reasons = involvement(i.label.id, i.validated, cross)
        rows = []
        for r in i.stage3_fields:
            auto = class_of(i, r) in AUTOMATABLE and not flagged.get(r.predicted_key or "", [])
            rows.append((auto, r.correct))
        flagged_outcomes[i.label.id] = rows
        flagged_cards[i.label.id] = all(a for a, _ in rows) and not card_reasons
    rules["... and no rule flags it"] = (flagged_outcomes, flagged_cards)

    final_outcomes, final_cards, probabilities, review_reasons = {}, {}, [], Counter()
    for index, i in enumerate(material):
        table = CalibrationTable.fit([pair for other, rest in enumerate(material) if other != index for pair in observations(rest)])
        decision = decide_card(i.label.id, i.validated, cross, table, policy)
        rows = []
        for r in i.stage3_fields:
            field_decision = decision.fields.get(r.predicted_key) if r.predicted_key else None
            auto = field_decision is not None and field_decision.action == AUTO
            rows.append((auto, r.correct))
            if auto:
                probabilities.append((field_decision.probability, r.correct))
            else:
                name = class_of(i, r)
                review_reasons["no single valid value" if name not in AUTOMATABLE else ("class not proven yet" if not table.is_proven(name, policy) else "flagged by a rule")] += 1
        final_outcomes[i.label.id] = rows
        final_cards[i.label.id] = decision.action == AUTO
    rules["the boundary (evidence required)"] = (final_outcomes, final_cards)

    seeded = [c for c, item in by_id.items() if {"sgpa_mismatch", "credits_mismatch", "reissue_conflict", "cgpa_history_conflict"} & set(item.label.tags)]
    results = {name: summarise(outcomes, cards_auto, seeded) for name, (outcomes, cards_auto) in rules.items()}
    print(f"Automation boundary on dev: {len(material)} cards, target {_percent(policy.target_error_rate)} errors at {_percent(policy.confidence_level)} certainty")
    print(f"  {'rule':36}{'auto fields':>12}{'review':>8}{'wrong auto':>12}{'(95% upper)':>13}{'cards auto':>12}{'wrong cards':>13}{'conflict cards auto':>21}")
    for name, s in results.items():
        print(f"  {name:36}{s['auto_fields']:>12}{_percent(s['review_rate']):>8}{s['wrong_auto']:>12}{_percent(s['silent_error_upper_95']):>13}{s['cards_auto']:>8}/{s['cards']:<3}{s['wrong_cards_auto']:>8}{s['contradiction_cards_auto']:>14}/{s['contradiction_cards']}")
    final = results["the boundary (evidence required)"]
    right_auto = sum(1 for _, right in probabilities if right)
    print(f"\n  Boundary, why fields go to a person: {dict(review_reasons)}")
    print(f"  Boundary, automatic fields: mean calibrated probability {sum(p for p, _ in probabilities) / len(probabilities):.4f}, observed accuracy {right_auto / len(probabilities):.4f}")

    if not args.no_save:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        report = {"policy": policy.model_dump(), "rules": results, "review_reasons": dict(review_reasons), "contradiction_cards": seeded}
        (REPORTS_DIR / "routing_dev_scores.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
        print("Saved reports/routing_dev_scores.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
