"""The evidence and the rule of admission behind the automation boundary.

Plain-English logic: after Stages 1 to 3 every field has a value, a status and sometimes flags. Fields that share the same
status and flags have been right about equally often in the past, so we group them into TRUST CLASSES:

  agreed            both engines gave the same valid value (status ok, no flags).
  ok_flagged        valid, but something was off (only one engine found it; the engines wrote it differently).
  normalized        valid after a lossless tidy-up.
  resolved_by_rules the engines differed and the rules left exactly one valid choice.
  ambiguous, invalid, missing   there is no single valid value, so these can never be accepted automatically.

The calibration table counts, on labelled data, how often each class was right. That turns a class into a measured chance
of being right, with an honest interval: a class seen 10 times and right 10 times might still be wrong one time in four.
The admission rule is the point: a class is accepted automatically only if, with the policy's certainty, its error rate is
below the policy's target. A class that has not been seen enough has no proof of reliability, so its fields go to a human.
The raw Stage 2 score only enters through the flags it produced; it is measured separately (see calibrate.py).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, Optional, Tuple

import yaml
from pydantic import BaseModel, ConfigDict

from nebula.evaluation.calibration import wilson_interval, z_for
from nebula.paths import CONFIG_DIR
from nebula.validation.types import AMBIGUOUS, INVALID, MISSING, NORMALIZED, OK, RESOLVED, FieldCheck

AGREED = "agreed"
OK_FLAGGED = "ok_flagged"
AUTOMATABLE = (AGREED, OK_FLAGGED, NORMALIZED, RESOLVED)  # classes that hold exactly one valid value
NEVER_AUTOMATIC = (AMBIGUOUS, INVALID, MISSING)
POLICY_PATH = CONFIG_DIR / "automation.yaml"
CALIBRATION_PATH = CONFIG_DIR / "calibration.json"


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_error_rate: float = 0.01
    confidence_level: float = 0.95

    @property
    def z(self) -> float:
        return z_for(self.confidence_level)


def load_policy(path: Path = POLICY_PATH) -> Policy:
    return Policy(**yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def trust_class(check: FieldCheck) -> str:
    """Which group of fields this one belongs to, from its Stage 3 status and Stage 2 flags."""
    if check.status == OK:
        return AGREED if not check.flags else OK_FLAGGED
    return check.status


@dataclass
class CalibrationTable:
    """How often each trust class was right on labelled data: {class: (right, total)}."""

    classes: Dict[str, Tuple[int, int]] = field(default_factory=dict)
    meta: dict = field(default_factory=dict)

    @classmethod
    def fit(cls, observations: Iterable[Tuple[str, bool]], meta: Optional[dict] = None) -> "CalibrationTable":
        counts: Dict[str, list] = {}
        for name, correct in observations:
            entry = counts.setdefault(name, [0, 0])
            entry[0] += int(correct)
            entry[1] += 1
        return cls({name: (right, total) for name, (right, total) in counts.items()}, dict(meta or {}))

    def counts(self, name: str) -> Tuple[int, int]:
        return self.classes.get(name, (0, 0))

    def probability(self, name: str) -> float:
        """The chance a field of this class is right, with one imaginary right and one wrong field added so a small
        sample is never read as certainty (an unseen class gets 0.5)."""
        right, total = self.counts(name)
        return (right + 1) / (total + 2)

    def interval(self, name: str, z: float) -> Tuple[float, float]:
        right, total = self.counts(name)
        return wilson_interval(right, total, z)

    def is_proven(self, name: str, policy: Policy) -> bool:
        """True if, with the policy's certainty, this class's error rate is below the target."""
        if name not in AUTOMATABLE:
            return False
        return self.interval(name, policy.z)[0] >= 1.0 - policy.target_error_rate

    def to_json(self) -> str:
        payload = {"meta": self.meta, "classes": {name: {"right": r, "total": t} for name, (r, t) in sorted(self.classes.items())}}
        return json.dumps(payload, indent=2) + "\n"

    @classmethod
    def from_json(cls, text: str) -> "CalibrationTable":
        payload = json.loads(text)
        return cls({name: (int(item["right"]), int(item["total"])) for name, item in payload["classes"].items()}, payload.get("meta", {}))

    def save(self, path: Path = CALIBRATION_PATH) -> None:
        Path(path).write_text(self.to_json(), encoding="utf-8", newline="\n")


def load_calibration(path: Path = CALIBRATION_PATH) -> CalibrationTable:
    """The calibration table saved by `python -m nebula.routing.calibrate`. Without one, no class is proven."""
    path = Path(path)
    if not path.exists():
        return CalibrationTable()
    return CalibrationTable.from_json(path.read_text(encoding="utf-8"))
