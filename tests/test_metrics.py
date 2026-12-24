"""Tests for the scoring code. The expected numbers here are worked out by hand."""
import pytest

from nebula.evaluation.metrics import SampleScore, align_rows, score_card, summarize, values_match
from nebula.schema import COURSE_FIELDS, GradeCardRecord, base_field_name, field_group, field_keys

TRUTH = GradeCardRecord(
    institute_name="Example Institute of Technology",
    student_name="Asha Verma",
    enrollment_no="U24CS999",
    programme="B.Tech. Computer Science",
    semester=3,
    exam_session="NOV 2025",
    courses=[
        {"course_code": "CS201", "course_title": "Data Structures", "credits": 4, "grade": "AA"},
        {"course_code": "MA-203", "course_title": "Discrete Mathematics", "credits": 3, "grade": "BB"},
    ],
    total_credits=7,
    sgpa=9.14,
    cgpa=8.80,
)


def perfect_prediction():
    return {
        "institute_name": "Example Institute of Technology",
        "student_name": "ASHA VERMA",
        "enrollment_no": "U24CS999",
        "programme": "B.Tech. Computer Science",
        "semester": "3",
        "exam_session": "NOV 2025",
        "total_credits": "7",
        "sgpa": "9.14",
        "cgpa": "8.80",
        "courses": [
            {"course_code": "CS201", "course_title": "Data Structures", "credits": "4", "grade": "AA"},
            {"course_code": "MA-203", "course_title": "Discrete Mathematics", "credits": "3", "grade": "BB"},
        ],
    }


def test_numbers_match_whatever_their_formatting():
    assert values_match("sgpa", "9.14", 9.14)
    assert values_match("sgpa", "9.140", 9.14)
    assert values_match("credits", "4", 4.0)
    assert values_match("semester", "3", 3)
    assert not values_match("sgpa", "9,14", 9.14)
    assert not values_match("semester", "3.5", 3)
    assert not values_match("sgpa", None, 9.14)


def test_names_ignore_case_and_spacing_but_ids_do_not():
    assert values_match("student_name", "asha   VERMA", "Asha Verma")
    assert not values_match("enrollment_no", "u24cs999", "U24CS999")
    assert values_match("grade", " AA ", "AA")
    assert not values_match("course_code", "CS2O1", "CS201")


def test_rows_line_up_by_course_code():
    truth_rows = TRUTH.courses  # codes CS201, MA-203
    assert align_rows([{"course_code": "MA-203"}], truth_rows) == {1: 0}  # the first row was skipped
    assert align_rows([{"course_code": "CS201"}, {"course_code": "XX999"}, {"course_code": "MA-203"}], truth_rows) == {0: 0, 1: 2}
    assert align_rows([{"course_code": "C5201"}, {"course_code": "MA-203"}], truth_rows) == {0: 0, 1: 1}  # misread code


def test_a_perfect_reading_scores_everything_correct():
    fields, missing, spurious = score_card(perfect_prediction(), TRUTH)
    assert len(fields) == 17  # 9 document-level fields plus 4 per row x 2 rows
    assert all(item.correct for item in fields)
    assert (missing, spurious) == (0, 0)


def test_wrong_and_absent_values_are_counted_as_wrong():
    predicted = perfect_prediction()
    predicted["sgpa"] = "9.41"
    predicted["cgpa"] = None
    predicted["courses"][1]["grade"] = "BC"
    fields, _, _ = score_card(predicted, TRUTH)
    assert {item.key for item in fields if not item.correct} == {"sgpa", "cgpa", "courses[1].grade"}


def test_a_skipped_row_makes_all_its_fields_wrong_and_nothing_else():
    predicted = perfect_prediction()
    del predicted["courses"][0]
    fields, missing, spurious = score_card(predicted, TRUTH)
    assert (missing, spurious) == (1, 0)
    assert [item.key for item in fields if not item.correct] == [f"courses[0].{name}" for name in COURSE_FIELDS]


def test_a_misread_code_only_costs_that_one_field():
    predicted = perfect_prediction()
    predicted["courses"][0]["course_code"] = "C5201"
    fields, missing, spurious = score_card(predicted, TRUTH)
    assert (missing, spurious) == (0, 0)
    assert [item.key for item in fields if not item.correct] == ["courses[0].course_code"]


def test_an_invented_row_is_counted_as_spurious():
    predicted = perfect_prediction()
    predicted["courses"].append({"course_code": "XX999", "course_title": "Nothing", "credits": "1", "grade": "AA"})
    _, missing, spurious = score_card(predicted, TRUTH)
    assert (missing, spurious) == (0, 1)


def test_silent_errors_are_wrong_values_that_were_accepted():
    predicted = perfect_prediction()
    predicted["sgpa"] = "9.41"  # wrong, but sent to a human
    predicted["courses"][1]["grade"] = "BC"  # wrong, and slipped through
    accepted = {key: key != "sgpa" for key in field_keys(TRUTH)}
    fields, missing, spurious = score_card(predicted, TRUTH, accepted)
    summary = summarize([SampleScore("t1", ["clean"], "dev", fields, missing, spurious)])
    assert summary["fields"] == 17
    assert summary["field_accuracy"] == pytest.approx(15 / 17, abs=1e-4)
    assert summary["review_rate"] == pytest.approx(1 / 17, abs=1e-4)
    assert summary["silent_errors"] == 1
    assert summary["silent_error_rate"] == pytest.approx(1 / 16, abs=1e-4)


def test_a_system_that_accepts_everything_has_zero_review_rate():
    predicted = perfect_prediction()
    predicted["sgpa"] = "1.00"
    fields, _, _ = score_card(predicted, TRUTH)
    summary = summarize([SampleScore("t1", ["clean"], "dev", fields)])
    assert summary["review_rate"] == 0.0
    assert summary["silent_errors"] == 1
    assert summary["silent_error_rate"] == pytest.approx(1 / 17, abs=1e-4)


def test_results_are_broken_down_by_tag_group_and_field():
    good, _, _ = score_card(perfect_prediction(), TRUTH)
    wrong_prediction = perfect_prediction()
    wrong_prediction["sgpa"] = "1.00"
    bad, _, _ = score_card(wrong_prediction, TRUTH)
    summary = summarize([SampleScore("a", ["clean"], "dev", good, layout="A"), SampleScore("b", ["blur"], "dev", bad, layout="B")])
    assert summary["by_tag"]["clean"]["field_accuracy"] == 1.0
    assert summary["by_tag"]["blur"]["field_accuracy"] == pytest.approx(16 / 17, abs=1e-4)
    assert summary["card_exact_match"] == 0.5
    assert summary["by_field"]["sgpa"] == 0.5
    assert summary["by_group"]["header"] == 1.0
    assert summary["by_layout"]["A"]["field_accuracy"] == 1.0
    assert summary["by_layout"]["B"]["field_accuracy"] == pytest.approx(16 / 17, abs=1e-4)


def test_confidences_follow_the_row_alignment():
    predicted = perfect_prediction()
    del predicted["courses"][0]  # the first true row was skipped, so predicted row 0 is the second true row
    confidences = {"courses[0].grade": 0.7, "courses[0].course_code": 0.6}
    fields, _, _ = score_card(predicted, TRUTH, confidences=confidences)
    by_key = {item.key: item.confidence for item in fields}
    assert by_key["courses[1].grade"] == 0.7
    assert by_key["courses[1].course_code"] == 0.6
    assert by_key["courses[0].grade"] == 0.0  # nothing lined up with the skipped row
    assert by_key["sgpa"] == 0.0  # not in the dictionary
    assert all(item.confidence is None for item in score_card(predicted, TRUTH)[0])  # no confidences given


def test_each_true_field_remembers_which_predicted_field_it_was_lined_up_with():
    predicted = perfect_prediction()
    del predicted["courses"][0]
    fields, _, _ = score_card(predicted, TRUTH)
    by_key = {item.key: item.predicted_key for item in fields}
    assert by_key["sgpa"] == "sgpa"
    assert by_key["courses[1].grade"] == "courses[0].grade"  # the second true row is the first predicted row
    assert by_key["courses[0].grade"] is None  # the skipped row has nothing to line up with


def test_field_key_helpers():
    keys = field_keys(TRUTH)
    assert len(keys) == 17
    assert "courses[1].grade" in keys and "sgpa" in keys
    assert field_group("courses[1].grade") == "course"
    assert field_group("student_name") == "header"
    assert field_group("cgpa") == "summary"
    assert base_field_name("courses[1].grade") == "grade"
    assert base_field_name("cgpa") == "cgpa"
