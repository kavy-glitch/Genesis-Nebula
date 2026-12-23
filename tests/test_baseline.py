"""Tests for the simple baseline (R4.2): the text parser, the sealed test split, and one real OCR run."""
import pytest

from nebula import tesseract
from nebula.dataset.labels import load_labels
from nebula.evaluation import baseline, run_baseline
from nebula.paths import SAMPLES_DIR

needs_tesseract = pytest.mark.skipif(tesseract.find_tesseract() is None, reason="Tesseract is not installed")

GRIDDED_CARD = """Example Institute of Technology
SEMESTER GRADE CARD
Name of Student : ASHA VERMA
Enrollment No. : U24CS999
Programme : B.Tech. Computer Science
Semester : 3
Examination Session : NOV 2025
| Course Code | Course Title | Credits | Grade |
| CS201 | Data Structures | 4 | AA |
| MA-203 | Discrete Mathematics | 3 | BB |
Total Credits : 7
SGPA : 9.14
CGPA : 8.80
Grade points: AA=10 AB=9 BB=8
"""

SIDE_BY_SIDE_CARD = """Sample National Institute of Engineering
STATEMENT OF GRADES
Student Name : Asha Verma
Enrollment No. : U24CS999
Programme : B.Tech. Computer Science
Semester : 3 Exam Session : NOV 2025
Code Subject Credits Grade
CS-201 Data Structures 4 AA
MA-203 Discrete Mathematics 3 BB
Total Credits : 7 SGPA : 9.14 CGPA : 8.80
"""

EXPECTED_ROWS = [
    {"course_code": "CS201", "course_title": "Data Structures", "credits": "4", "grade": "AA"},
    {"course_code": "MA-203", "course_title": "Discrete Mathematics", "credits": "3", "grade": "BB"},
]


def test_parser_reads_a_gridded_card():
    card = baseline.parse_card(GRIDDED_CARD)
    assert card["institute_name"] == "Example Institute of Technology"
    assert card["student_name"] == "ASHA VERMA"
    assert card["enrollment_no"] == "U24CS999"
    assert card["programme"] == "B.Tech. Computer Science"
    assert card["semester"] == "3"
    assert card["exam_session"] == "NOV 2025"
    assert (card["total_credits"], card["sgpa"], card["cgpa"]) == ("7", "9.14", "8.80")
    assert card["courses"] == EXPECTED_ROWS


def test_parser_reads_fields_that_share_a_line():
    card = baseline.parse_card(SIDE_BY_SIDE_CARD)
    assert card["student_name"] == "Asha Verma"
    assert card["semester"] == "3"
    assert card["exam_session"] == "NOV 2025"
    assert (card["total_credits"], card["sgpa"], card["cgpa"]) == ("7", "9.14", "8.80")
    assert card["courses"][0]["course_code"] == "CS-201"
    assert len(card["courses"]) == 2


def test_parser_tolerates_a_missing_space_in_a_label_and_a_lowercase_code():
    card = baseline.parse_card("StudentName: Aarav Mehta\nws101 Workshop Practice 2 AB")
    assert card["student_name"] == "Aarav Mehta"
    assert card["courses"][0]["course_code"] == "ws101"  # kept as read; the scorer marks that one field wrong


def test_parser_returns_none_for_anything_it_cannot_find():
    card = baseline.parse_card("")
    assert card["courses"] == []
    assert all(value is None for name, value in card.items() if name != "courses")


def test_lines_that_are_not_course_rows_are_ignored():
    card = baseline.parse_card("Course Code Course Title Credits Grade\nGrade points: AA=10 AB=9\nCS2O1 Data 4 AA\nXX 1")
    assert [row["course_code"] for row in card["courses"]] == ["CS2O1"]  # a misread code is still taken, silently


def test_the_test_split_is_sealed(monkeypatch, capsys):
    monkeypatch.setattr(run_baseline, "predict", lambda *args, **kwargs: pytest.fail("OCR must not run on the sealed split"))
    assert run_baseline.main(["--split", "test"]) == 2
    assert "sealed" in capsys.readouterr().out


@needs_tesseract
def test_baseline_reads_something_from_a_real_clean_card():
    label = next(item for item in load_labels() if item.split == "dev" and item.tags == ["clean"] and item.layout == "A")
    card = baseline.predict(SAMPLES_DIR / label.image)
    assert isinstance(card["courses"], list)
    filled = [name for name in ("student_name", "enrollment_no", "sgpa", "cgpa") if card[name]]
    assert len(filled) >= 3
