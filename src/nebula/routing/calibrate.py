"""Measure calibration and fit the calibration table:  python -m nebula.routing.calibrate

Plain-English logic: this answers "when the system says it is sure, how often is it right?" on the dev split, in four steps.

  1. Stage 2's raw confidence is checked against reality: fields grouped by score, with the accuracy actually seen.
  2. Fields are grouped into trust classes (see policy.py) and, for each class, how often it was right is counted, with an
     interval that says how much a small sample can be trusted.
  3. To avoid grading the table on the data that built it, each card is scored with a table fitted on all the OTHER cards
     (leave-one-card-out). The calibrated probabilities are compared with the raw scores by Brier score and expected
     calibration error.
  4. The target is varied to show which classes the evidence can currently prove reliable.

The table is fitted on dev only and saved to config/calibration.json. The test split is never used for fitting.
"""
from __future__ import annotations

import argparse
import json
from typing import List, Optional

from nebula.evaluation.calibration import brier_score, expected_calibration_error, reliability_table
from nebula.paths import REPORTS_DIR
from nebula.routing.evidence import CardMaterial, class_of, load_material, observations
from nebula.routing.policy import AUTOMATABLE, CALIBRATION_PATH, CalibrationTable, Policy, load_policy

TARGETS = (0.2, 0.05, 0.02, 0.01, 0.005, 0.001)


def fit_all(material: List[CardMaterial]) -> CalibrationTable:
    observed = [pair for item in material for pair in observations(item)]
    return CalibrationTable.fit(observed, {"fitted_on": "dev", "cards": len(material), "fields": len(observed)})


def leave_one_card_out(material: List[CardMaterial]):
    """(calibrated probability, right?) and (raw Stage 2 confidence, right?) for every field, each card scored with a
    table that never saw it."""
    calibrated, raw = [], []
    for index, item in enumerate(material):
        table = CalibrationTable.fit([pair for other, rest in enumerate(material) if other != index for pair in observations(rest)])
        for result in item.stage3_fields:
            calibrated.append((table.probability(class_of(item, result)), result.correct))
            raw.append((result.confidence or 0.0, result.correct))
    return calibrated, raw


def _percent(value: float) -> str:
    return f"{value * 100:.1f}%"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Measure the confidence's calibration and fit the calibration table (dev split only).")
    parser.add_argument("--no-save", action="store_true", help="print the results but do not write config/calibration.json or the report")
    args = parser.parse_args(argv)

    material = load_material("dev")
    policy = load_policy()
    table = fit_all(material)

    stage2_pairs = [((r.confidence or 0.0), r.correct) for item in material for r in item.stage2_fields]
    raw_table = reliability_table(stage2_pairs)
    print(f"Calibration on dev: {len(material)} cards, {table.meta['fields']} fields")
    print("\n1. Stage 2's raw confidence against what actually happened (its own values)")
    print(f"   {'band':>11}{'fields':>8}{'mean confidence':>17}{'observed accuracy':>19}")
    for row in raw_table:
        print(f"   {row['from']:>5.1f}-{row['to']:<5.1f}{row['fields']:>8}{row['mean_confidence']:>17.3f}{row['accuracy']:>19.3f}")
    print(f"   Brier score {brier_score(stage2_pairs):.4f}, expected calibration error {expected_calibration_error(stage2_pairs):.4f}")

    print(f"\n2. Trust classes: how often each was right (target {_percent(policy.target_error_rate)} errors, {_percent(policy.confidence_level)} sure)")
    print(f"   {'class':18}{'fields':>7}{'right':>7}{'95% interval for accuracy':>29}{'calibrated p':>14}{'automatic?':>12}")
    class_rows = []
    for name in sorted(table.classes, key=lambda n: -table.counts(n)[1]):
        right, total = table.counts(name)
        low, high = table.interval(name, policy.z)
        proven = table.is_proven(name, policy)
        class_rows.append({"class": name, "fields": total, "right": right, "interval": [round(low, 4), round(high, 4)], "probability": round(table.probability(name), 4), "automatic": proven})
        print(f"   {name:18}{total:>7}{right:>7}{f'[{low:.3f}, {high:.3f}]':>29}{table.probability(name):>14.3f}{('yes' if proven else 'no'):>12}")

    calibrated, raw = leave_one_card_out(material)
    print("\n3. Honest check (each card scored with a table fitted on the other cards), on the final values")
    print(f"   {'':32}{'Brier score':>13}{'calibration error':>19}")
    print(f"   {'raw Stage 2 confidence':32}{brier_score(raw):>13.4f}{expected_calibration_error(raw):>19.4f}")
    print(f"   {'calibrated class probability':32}{brier_score(calibrated):>13.4f}{expected_calibration_error(calibrated):>19.4f}")

    print("\n4. What the evidence can prove at different targets (in-sample)")
    print(f"   {'target error':>13}{'classes accepted automatically':>34}{'auto fields':>13}{'wrong among them':>18}")
    sensitivity = []
    for target in TARGETS:
        trial = Policy(target_error_rate=target, confidence_level=policy.confidence_level)
        admitted = [name for name in AUTOMATABLE if table.is_proven(name, trial)]
        total = sum(table.counts(name)[1] for name in admitted)
        wrong = sum(table.counts(name)[1] - table.counts(name)[0] for name in admitted)
        sensitivity.append({"target_error_rate": target, "classes": admitted, "auto_fields": total, "wrong": wrong})
        print(f"   {_percent(target):>13}{(', '.join(admitted) or 'none'):>34}{total:>13}{wrong:>18}")

    if not args.no_save:
        table.save()
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        report = {
            "policy": policy.model_dump(),
            "raw_confidence": {"reliability": raw_table, "brier": round(brier_score(stage2_pairs), 4), "ece": round(expected_calibration_error(stage2_pairs), 4)},
            "classes": class_rows,
            "leave_one_card_out": {
                "raw": {"brier": round(brier_score(raw), 4), "ece": round(expected_calibration_error(raw), 4)},
                "calibrated": {"brier": round(brier_score(calibrated), 4), "ece": round(expected_calibration_error(calibrated), 4)},
            },
            "sensitivity": sensitivity,
        }
        (REPORTS_DIR / "calibration_dev.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"\nSaved {CALIBRATION_PATH.relative_to(CALIBRATION_PATH.parents[1]).as_posix()} and reports/calibration_dev.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
