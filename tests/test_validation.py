"""Tests for Stage 3, validation (R1.3, R2.1, R2.2). They use hand-made readings, so no OCR is needed."""
import pytest

from nebula.dataset.labels import load_labels
from helpers import BASE, card_from_record, checked, make_card
from nebula.validation import validate_card, validate_cards
from nebula.validation.crosscard import RULE_HISTORY, RULE_IDENTITY, RULE_SAME_SEMESTER
from nebula.validation.fields import evaluate, is_regularly_cased, settle
from nebula.validation.rules import RULE_DUPLICATES, RULE_FIRST_SEMESTER, RULE_SGPA, RULE_TOTAL
from nebula.validation.types import AMBIGUOUS, DOCUMENT, INVALID, MISSING, NORMALIZED, OK, READING, RESOLVED

# ---- one field ----------------------------------------------------------------------------------------


def test_a_reading_both_engines_agree_on_and_the_schema_accepts_is_ok():
    result = settle("sgpa", ["9.14", "9.14"], "9.14")
    assert (result.status, result.value, result.typed) == (OK, "9.14", 9.14)


def test_capital_letters_are_fixed_but_nothing_is_invented():
    result = settle("grade", ["cc"], "cc")
    assert (result.status, result.value) == (NORMALIZED, "CC")
    assert settle("enrollment_no", ["U22Mc003", "U22MC003"], "U22Mc003").status == NORMALIZED
    assert settle("enrollment_no", ["U22MCO03"], "U22MCO03").status == INVALID  # a letter O for a zero is not repaired


def test_when_the_engines_disagree_the_rules_can_pick_the_valid_reading():
    result = settle("semester", ["A", "4"], "A")
    assert (result.status, result.value) == (RESOLVED, "4")
    assert "'A'" in result.reasons[0]


def test_two_valid_but_different_readings_are_ambiguous_and_the_default_is_kept():
    result = settle("course_title", ["Engineering Mathematics", "Engineering Mathematics I"], "Engineering Mathematics I")
    assert result.status == AMBIGUOUS and result.value == "Engineering Mathematics I"


def test_nothing_valid_is_invalid_and_nothing_read_is_missing():
    assert settle("sgpa", ["807", "\u20ac.97"], "807").status == INVALID
    assert settle("sgpa", [None, None], None).status == MISSING
    assert settle("sgpa", ["", "  "], "").status == MISSING


def test_a_gpa_must_be_written_with_two_decimals():
    assert settle("cgpa", ["8"], "8").status == INVALID
    assert evaluate("sgpa", "8.5").text is None
    assert evaluate("sgpa", "10.00").text == "10.00"


def test_readings_that_differ_only_in_capital_letters_are_one_reading():
    result = settle("exam_session", ["NoV 2022", "NOV 2022"], "NoV 2022")
    assert (result.status, result.value) == (NORMALIZED, "NOV 2022")
    assert is_regularly_cased("B.Tech. Computer Science") and is_regularly_cased("NOV 2022")
    assert not is_regularly_cased("NoV") and not is_regularly_cased("mIxEd")
    assert is_regularly_cased("Wws")  # oddly spelt, but normally capitalised: casing rules cannot judge spelling


# ---- one card -----------------------------------------------------------------------------------------


def test_a_consistent_card_passes_everything_and_gets_a_typed_record():
    result = validate_card(make_card())
    assert result.issues == [] and result.skipped_rules == []
    assert all(check.status == OK for check in result.fields.values())
    assert result.record is not None and result.record.sgpa == 9.14 and result.record.semester == 3


def test_an_sgpa_that_does_not_follow_from_the_courses_is_a_document_problem_when_read_cleanly():
    issue = validate_card(make_card(sgpa="8.64")).issues[0]
    assert (issue.rule, issue.likely_cause) == (RULE_SGPA, DOCUMENT)
    assert "9.14" in issue.message and "sgpa" in issue.fields


def test_the_same_failure_is_blamed_on_the_reading_when_an_involved_field_was_shaky():
    result = validate_card(make_card(sgpa="8.64", flags={"courses[1].grade": ["engines_disagree"]}))
    assert result.issues[0].likely_cause == READING


def test_wrong_total_credits_are_flagged():
    assert [issue.rule for issue in validate_card(make_card(total_credits="9")).issues] == [RULE_TOTAL]


def test_in_semester_one_the_cgpa_must_equal_the_sgpa():
    assert validate_card(make_card(semester="1", cgpa="9.14")).issues == []
    assert [issue.rule for issue in validate_card(make_card(semester="1", cgpa="8.80")).issues] == [RULE_FIRST_SEMESTER]


def test_a_course_listed_twice_is_flagged():
    courses = [("CS201", "Data Structures", "4", "AA"), ("CS-201", "Data Structures", "4", "AA")]
    result = validate_card(make_card(courses=courses, total_credits="8", sgpa="10.00"))
    assert [issue.rule for issue in result.issues] == [RULE_DUPLICATES]


def test_arithmetic_can_choose_between_two_valid_sgpa_readings():
    result = validate_card(make_card(second={"sgpa": "9.41"}))  # both are valid numbers; only 9.14 fits the courses
    check = result.fields["sgpa"]
    assert (check.status, check.value) == (RESOLVED, "9.14")
    assert "add up" in check.reasons[-1] and result.issues == []


def test_arithmetic_can_choose_between_two_valid_grades():
    check = validate_card(make_card(second={"courses[1].grade": "BC"})).fields["courses[1].grade"]
    assert (check.status, check.value) == (RESOLVED, "BB")


def test_when_no_reading_makes_the_card_add_up_the_field_stays_ambiguous():
    result = validate_card(make_card(sgpa="8.00", second={"sgpa": "8.50"}))
    assert result.fields["sgpa"].status == AMBIGUOUS
    assert RULE_SGPA in result.skipped_rules  # the rule could not run, and that is reported, not hidden
    assert result.record is None


def test_a_broken_sgpa_gets_a_suggestion_but_is_never_filled_in():
    result = validate_card(make_card(sgpa="807", second={"sgpa": "\u20ac.97"}))
    check = result.fields["sgpa"]
    assert (check.status, check.value, check.suggestion) == (INVALID, "807", "9.14")
    assert "person must confirm" in check.reasons[-1]
    assert RULE_SGPA in result.skipped_rules


def test_a_missing_total_and_a_missing_first_semester_cgpa_are_suggested_from_other_fields():
    assert validate_card(make_card(total_credits="")).fields["total_credits"].suggestion == "7"
    assert validate_card(make_card(semester="1", cgpa="")).fields["cgpa"].suggestion == "9.14"
    assert validate_card(make_card(semester="3", cgpa="")).fields["cgpa"].suggestion is None  # not derivable later on


def test_stage_three_ignores_how_confident_stage_two_was():
    low, high = make_card(), make_card()
    for reading in low.fields.values():
        reading.confidence = 0.0
    assert validate_card(low).to_dict() == validate_card(high).to_dict()


@pytest.mark.parametrize("text", ["", "   ", "\u00e9\u4e2d\u6587", "9" * 500, "\x00", "None", "-", "8.6\n4"])
def test_odd_readings_never_crash_the_validator(text):
    result = validate_card(make_card(sgpa=text, student_name=text, semester=text, institute_name=text, total_credits=text))
    assert result.fields["sgpa"].status in (INVALID, MISSING)


def test_a_typed_record_is_only_built_when_every_field_has_one_valid_value():
    assert validate_card(make_card()).record is not None
    assert validate_card(make_card(student_name="Asha V3rma")).record is None


# ---- several cards of one student ---------------------------------------------------------------------


SEMESTER_1 = dict(
    semester="1",
    courses=[("CS101", "Programming Fundamentals", "4", "AA"), ("MA101", "Engineering Mathematics I", "4", "BB")],
    total_credits="8",
    sgpa="9.00",  # (40 + 32) / 8
    cgpa="9.00",
)


def test_the_same_card_scanned_twice_is_not_a_conflict():
    assert validate_cards(checked({"a": make_card(), "b": make_card()})) == []


def test_a_reissued_card_that_disagrees_is_a_conflict_even_though_each_card_adds_up():
    reissued = make_card(courses=[("CS201", "Data Structures", "4", "BB"), ("MA-203", "Discrete Mathematics", "3", "BB")], sgpa="8.00", cgpa="8.00")
    cards = checked({"a": make_card(), "b": reissued})
    assert all(card.issues == [] for card in cards.values())  # a single-card check sees nothing wrong
    issues = validate_cards(cards)
    assert [issue.rule for issue in issues] == [RULE_SAME_SEMESTER]
    assert issues[0].cards == ["a", "b"] and issues[0].likely_cause == DOCUMENT and "CS201" in issues[0].message


def test_a_cgpa_that_follows_the_semester_history_passes_and_one_that_does_not_is_flagged():
    semester_2 = dict(semester="2", cgpa="9.07")  # (40 + 32 + 40 + 24) / 15
    assert validate_cards(checked({"s1": make_card(**SEMESTER_1), "s2": make_card(**semester_2)})) == []
    bad = validate_cards(checked({"s1": make_card(**SEMESTER_1), "s2": make_card(semester="2", cgpa="8.50")}))
    assert [issue.rule for issue in bad] == [RULE_HISTORY]
    assert bad[0].cards == ["s1", "s2"] and "9.07" in bad[0].message


def test_the_history_is_not_checked_when_an_earlier_semester_is_missing():
    cards = checked({"s2": make_card(semester="2", cgpa="1.00"), "s3": make_card(semester="3", cgpa="1.00")})
    assert validate_cards(cards) == []


def test_cards_with_one_enrollment_number_must_show_the_same_student():
    other_name = make_card(semester="4", student_name="RAVI KUMAR")
    assert [issue.rule for issue in validate_cards(checked({"a": make_card(), "b": other_name}))] == [RULE_IDENTITY]


def test_a_card_whose_enrollment_number_is_uncertain_is_not_compared_with_others():
    reissued = make_card(courses=[("CS201", "Data Structures", "4", "BB"), ("MA-203", "Discrete Mathematics", "3", "BB")], sgpa="8.00", cgpa="8.00")
    reissued.fields["enrollment_no"].engines["rapidocr"] = "U24CS998"  # two valid readings: ambiguous
    assert validate_cards(checked({"a": make_card(), "b": reissued})) == []


# ---- the seeded contradictions in the dev labels ------------------------------------------------------


def test_on_perfectly_read_dev_cards_the_rules_find_exactly_the_seeded_contradictions():
    labels = [label for label in load_labels() if label.split == "dev"]
    cards = {label.id: validate_card(card_from_record(label.record)) for label in labels}
    for label in labels:
        card = cards[label.id]
        assert all(check.status == OK for check in card.fields.values()) and card.record is not None, label.id
        expected = set()
        if "sgpa_mismatch" in label.tags:
            expected.add(RULE_SGPA)
        if "credits_mismatch" in label.tags:
            expected.add(RULE_TOTAL)
        assert {issue.rule for issue in card.issues} == expected, label.id
        assert all(issue.likely_cause == DOCUMENT for issue in card.issues)

    by_student = {}
    for label in labels:
        by_student.setdefault(label.student_id, []).append(label)
    reissue_ids = {l.id for group in by_student.values() if any("reissue_conflict" in l.tags for l in group) for l in group}
    history_ids = {l.id for group in by_student.values() if any("cgpa_history_conflict" in l.tags for l in group) for l in group}
    duplicate_ids = {l.id for group in by_student.values() if any("duplicate_scan" in l.tags for l in group) for l in group}

    cross = validate_cards(cards)
    assert sorted(issue.rule for issue in cross) == sorted([RULE_SAME_SEMESTER, RULE_HISTORY])
    for issue in cross:
        assert set(issue.cards) <= (reissue_ids if issue.rule == RULE_SAME_SEMESTER else history_ids)
        assert not set(issue.cards) & duplicate_ids  # a duplicate scan is never reported
