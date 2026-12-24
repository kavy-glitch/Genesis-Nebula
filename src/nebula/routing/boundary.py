"""The automation boundary: one rule decides what is accepted automatically and what goes to a human.

Plain-English logic. A FIELD is accepted automatically only if ALL of these hold; otherwise it goes to a person, with the
reasons written next to it:

  1. It ended Stage 3 with exactly one valid value (not ambiguous, invalid or missing).
  2. Its trust class is PROVEN: on labelled data, with the policy's certainty, fields of that class are wrong less often
     than the target. A class with too little evidence is not trusted yet, however well it did so far.
  3. No rule has flagged it: it is not among the fields of a violated arithmetic rule, nor of a conflict between cards.

A CARD is accepted automatically only if every field is, and no conflict involves the card. Otherwise the card goes to
the review queue showing which fields need a look; the automatic fields arrive already filled in. Each field also carries
its calibrated chance of being right and a suggestion where Stage 3 could work one out.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Tuple

from nebula.routing.policy import AUTOMATABLE, CalibrationTable, Policy, trust_class
from nebula.validation import validate_cards
from nebula.validation.types import Issue, ValidatedCard

AUTO = "auto"
REVIEW = "review"


@dataclass
class FieldDecision:
    key: str
    value: Optional[str]
    action: str  # auto or review
    trust_class: str
    probability: float  # the calibrated chance this value is right, from how often its class was right
    lower: float  # the lower end of the interval for that class (how little we can be sure of)
    reasons: List[str] = field(default_factory=list)  # why a person must look; empty for automatic fields
    suggestion: Optional[str] = None


@dataclass
class CardDecision:
    card_id: str
    action: str  # auto or review
    fields: Dict[str, FieldDecision]
    reasons: List[str] = field(default_factory=list)  # conflicts with other cards, which no single field explains

    @property
    def review_fields(self) -> List[str]:
        return [key for key, decision in self.fields.items() if decision.action == REVIEW]

    def to_dict(self) -> dict:
        return {
            "action": self.action,
            "reasons": self.reasons,
            "fields": {
                key: {
                    "value": d.value,
                    "action": d.action,
                    "trust_class": d.trust_class,
                    "probability": round(d.probability, 4),
                    "lower": round(d.lower, 4),
                    "reasons": d.reasons,
                    "suggestion": d.suggestion,
                }
                for key, d in self.fields.items()
            },
        }


def involvement(card_id: str, card: ValidatedCard, cross_issues: List[Issue]) -> Tuple[Dict[str, List[str]], List[str]]:
    """Which of this card's fields a rule has flagged (with why), and the conflicts with other cards."""
    flagged: Dict[str, List[str]] = {}
    card_reasons: List[str] = []
    for issue in card.issues:
        for key in issue.fields:
            flagged.setdefault(key, []).append(f"{issue.rule}: {issue.message}")
    for issue in cross_issues:
        if card_id not in issue.cards:
            continue
        others = ", ".join(other for other in issue.cards if other != card_id)
        card_reasons.append(f"{issue.rule}" + (f" with {others}" if others else "") + f": {issue.message}")
        for entry in issue.fields:
            owner, _, key = entry.partition(":")
            if owner == card_id:
                flagged.setdefault(key, []).append(f"{issue.rule}: {issue.message}")
    return flagged, card_reasons


def decide_card(
    card_id: str,
    card: ValidatedCard,
    cross_issues: List[Issue],
    table: CalibrationTable,
    policy: Policy,
) -> CardDecision:
    """Apply the boundary to one validated card."""
    flagged, card_reasons = involvement(card_id, card, cross_issues)
    decisions: Dict[str, FieldDecision] = {}
    for key, check in card.fields.items():
        name = trust_class(check)
        right, total = table.counts(name)
        lower, _ = table.interval(name, policy.z)
        reasons: List[str] = []
        if name not in AUTOMATABLE:
            why = check.reasons[0] if check.reasons else "there is no single valid value"
            reasons.append(f"{check.status}: {why}")
        elif not table.is_proven(name, policy):
            reasons.append(
                f"not enough evidence yet that '{name}' fields are reliable: right {right} of {total}, "
                f"at least {lower:.1%} sure, and {1 - policy.target_error_rate:.1%} is required"
            )
        reasons.extend(flagged.get(key, []))
        decisions[key] = FieldDecision(
            key=key,
            value=check.value,
            action=REVIEW if reasons else AUTO,
            trust_class=name,
            probability=table.probability(name),
            lower=lower,
            reasons=reasons,
            suggestion=check.suggestion,
        )
    needs_review = bool(card_reasons) or any(decision.action == REVIEW for decision in decisions.values())
    return CardDecision(card_id, REVIEW if needs_review else AUTO, decisions, card_reasons)


def decide_cards(cards: Mapping[str, ValidatedCard], table: CalibrationTable, policy: Policy) -> Dict[str, CardDecision]:
    """Apply the boundary to a set of cards. Conflicts between cards are looked for once, across all of them."""
    cross = validate_cards(cards)
    return {card_id: decide_card(card_id, card, cross, table, policy) for card_id, card in cards.items()}
