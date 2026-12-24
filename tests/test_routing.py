"""Tests for the automation boundary (R1.4, R2.3, R2.4). Cards are made by hand, so no OCR is needed."""
import pytest
from pydantic import ValidationError

from helpers import card_from_record, make_card
from nebula.dataset.labels import load_labels
from nebula.routing import AUTO, REVIEW, CalibrationTable, Policy, decide_cards, load_calibration, load_policy, trust_class
from nebula.routing.evidence import load_material, observations
from nebula.routing.policy import AGREED, OK_FLAGGED
from nebula.validation import validate_card
from nebula.validation.types import AMBIGUOUS, INVALID, NORMALIZED, OK, RESOLVED, FieldCheck

POLICY = Policy()  # at most 1% errors, 95% sure
PROVEN = CalibrationTable({name: (1000, 1000) for name in ("agreed", "ok_flagged", "normalized", "resolved_by_rules")})
EMPTY = CalibrationTable()


def decide(cards, table=PROVEN, policy=POLICY):
    return decide_cards({card_id: validate_card(card) for card_id, card in cards.items()}, table, policy)


def one(card, table=PROVEN, policy=POLICY):
    return decide({"a": card}, table, policy)["a"]


# ---- trust classes and the calibration table ----------------------------------------------------------


def test_the_trust_class_comes_from_the_status_and_the_flags():
    assert trust_class(FieldCheck("sgpa", "9.14", OK)) == AGREED
    assert trust_class(FieldCheck("sgpa", "9.14", OK, flags=["single_engine"])) == OK_FLAGGED
    for status in (NORMALIZED, RESOLVED, AMBIGUOUS, INVALID):
        assert trust_class(FieldCheck("sgpa", "9.14", status)) == status


def test_the_table_counts_how_often_each_class_was_right():
    table = CalibrationTable.fit([("agreed", True)] * 3 + [("agreed", False)])
    assert table.counts("agreed") == (3, 4)
    assert table.probability("agreed") == pytest.approx(4 / 6)  # one imaginary right and wrong field added
    assert table.probability("never_seen") == 0.5


def test_a_class_is_automatic_only_when_its_record_proves_it():
    table = CalibrationTable({"agreed": (699, 699), "normalized": (16, 16), "ambiguous": (1000, 1000)})
    assert table.is_proven("agreed", POLICY)
    assert not table.is_proven("normalized", POLICY)  # perfect so far, but too few to be sure
    assert not table.is_proven("ambiguous", POLICY)  # no single valid value, whatever the numbers say
    assert not table.is_proven("agreed", Policy(target_error_rate=0.001))  # a stricter target needs more evidence


def test_the_table_survives_saving_and_loading(tmp_path):
    table = CalibrationTable({"agreed": (5, 6)}, {"fitted_on": "dev"})
    table.save(tmp_path / "calibration.json")
    loaded = load_calibration(tmp_path / "calibration.json")
    assert loaded.classes == {"agreed": (5, 6)} and loaded.meta == {"fitted_on": "dev"}


def test_without_a_calibration_file_nothing_is_proven(tmp_path):
    table = load_calibration(tmp_path / "missing.json")
    assert not table.is_proven("agreed", POLICY)


def test_the_policy_is_read_from_the_config_file_and_checked():
    policy = load_policy()
    assert (policy.target_error_rate, policy.confidence_level) == (0.01, 0.95)
    assert policy.z == pytest.approx(1.96, abs=0.001)
    with pytest.raises(ValidationError):
        Policy(target_error=0.01)  # a typo in the file must not be ignored silently


# ---- the boundary -------------------------------------------------------------------------------------


def test_a_clean_card_with_proven_classes_is_accepted_without_a_person():
    decision = one(make_card())
    assert decision.action == AUTO and decision.review_fields == []
    assert all(field.probability > 0.99 and field.reasons == [] for field in decision.fields.values())


def test_without_evidence_nothing_is_automatic():
    decision = one(make_card(), EMPTY)
    assert decision.action == REVIEW and len(decision.review_fields) == len(decision.fields)
    assert "not enough evidence" in decision.fields["sgpa"].reasons[0]


def test_a_field_without_one_valid_value_goes_to_a_person_with_its_suggestion():
    decision = one(make_card(sgpa="807", second={"sgpa": "\u20ac.97"}))
    field = decision.fields["sgpa"]
    assert (field.action, field.trust_class, field.suggestion) == (REVIEW, INVALID, "9.14")
    assert field.reasons[0].startswith("invalid:")
    assert decision.fields["cgpa"].action == AUTO


def test_every_field_involved_in_a_broken_rule_goes_to_a_person():
    decision = one(make_card(sgpa="8.64"))
    flagged = set(decision.review_fields)
    assert {"sgpa", "courses[0].grade", "courses[1].credits"} <= flagged
    assert "total_credits" not in flagged and "student_name" not in flagged
    assert any("sgpa_matches_courses" in reason for reason in decision.fields["sgpa"].reasons)
    assert decision.action == REVIEW


def test_two_cards_that_disagree_are_both_sent_to_a_person():
    reissued = make_card(courses=[("CS201", "Data Structures", "4", "BB"), ("MA-203", "Discrete Mathematics", "3", "BB")], sgpa="8.00", cgpa="8.00")
    decisions = decide({"a": make_card(), "b": reissued})
    assert [decisions[i].action for i in ("a", "b")] == [REVIEW, REVIEW]
    assert "same_semester_agrees with b" in decisions["a"].reasons[0]
    assert "courses[0].grade" in decisions["a"].review_fields


def test_a_duplicate_scan_is_accepted_and_a_history_conflict_is_not():
    duplicate = decide({"a": make_card(), "b": make_card()})
    assert [duplicate[i].action for i in ("a", "b")] == [AUTO, AUTO]
    first = make_card(semester="1", courses=[("CS101", "Programming", "4", "AA"), ("MA101", "Mathematics I", "4", "BB")], total_credits="8", sgpa="9.00", cgpa="9.00")
    history = decide({"s1": first, "s2": make_card(semester="2", cgpa="8.50")})
    assert history["s2"].review_fields == ["cgpa"]
    assert history["s1"].action == REVIEW and history["s1"].review_fields == []  # named in the conflict, no field blamed


def test_a_stricter_target_sends_a_previously_automatic_class_to_a_person():
    table = CalibrationTable({"agreed": (699, 699)})
    assert one(make_card(), table).action == AUTO
    assert one(make_card(), table, Policy(target_error_rate=0.001)).action == REVIEW


def test_on_perfectly_read_dev_cards_exactly_the_contradiction_cards_go_to_a_person():
    labels = [label for label in load_labels() if label.split == "dev"]
    decisions = decide({label.id: card_from_record(label.record) for label in labels})
    conflicts = {"sgpa_mismatch", "credits_mismatch", "reissue_conflict", "cgpa_history_conflict"}
    for label in labels:
        expected = REVIEW if conflicts & set(label.tags) else AUTO
        assert decisions[label.id].action == expected, f"{label.id} {label.tags}"


# ---- the evidence used to fit it ----------------------------------------------------------------------


def test_the_test_split_can_never_be_used_to_fit_the_boundary():
    with pytest.raises(ValueError, match="sealed"):
        load_material("test")


def test_the_committed_table_matches_the_dev_evidence():
    material = load_material("dev")
    observed = [pair for item in material for pair in observations(item)]
    table = CalibrationTable.fit(observed)
    committed = load_calibration()
    assert committed.meta == {"fitted_on": "dev", "cards": len(material), "fields": len(observed)}
    assert committed.classes == table.classes  # if this fails, run: python -m nebula.routing.calibrate
    assert committed.is_proven("agreed", load_policy()) and not committed.is_proven("normalized", load_policy())
