"""The automation boundary. Validated fields go in; a decision comes out: accept automatically, or send to a human. Phase 5."""
from nebula.routing.boundary import AUTO, REVIEW, CardDecision, FieldDecision, decide_card, decide_cards
from nebula.routing.policy import CalibrationTable, Policy, load_calibration, load_policy, trust_class

__all__ = [
    "AUTO",
    "REVIEW",
    "CalibrationTable",
    "CardDecision",
    "FieldDecision",
    "Policy",
    "decide_card",
    "decide_cards",
    "load_calibration",
    "load_policy",
    "trust_class",
]
