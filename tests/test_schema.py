"""Tests for the target record: every in-scope field is typed and format-checked."""
import pytest
from pydantic import ValidationError

from nebula.schema import validate_field
from nebula.schema import (
    COURSE_FIELDS,
    HEADER_FIELDS,
    SUMMARY_FIELDS,
    CourseRow,
    GradeCardRecord,
)


def course(**overrides):
    """One valid, fictional course row. Tests change one thing at a time."""
    data = {"course_code": "CS201", "course_title": "Data Structures", "credits": 4, "grade": "AA"}
    data.update(overrides)
    return data


def make_record(**overrides):
    """A small, valid, fictional grade card."""
    data = {
        "institute_name": "Example Institute of Technology",
        "student_name": "Asha Verma",
        "enrollment_no": "U24CS999",
        "programme": "B.Tech. Computer Science",
        "semester": 3,
        "exam_session": "NOV 2025",
        "courses": [
            course(),
            course(course_code="MA-203", course_title="Discrete Mathematics", credits=3, grade="BB"),
        ],
        "total_credits": 7,
        "sgpa": 9.14,
        "cgpa": 8.80,
    }
    data.update(overrides)
    return data


def test_a_valid_card_parses():
    record = GradeCardRecord(**make_record())
    assert record.enrollment_no == "U24CS999"
    assert len(record.courses) == 2


def test_numbers_read_as_text_are_converted():
    # Stage 3 will receive text from the reader, so "9.14" must be accepted as 9.14.
    record = GradeCardRecord(**make_record(sgpa="9.14", semester="3"))
    assert record.sgpa == 9.14
    assert record.semester == 3


@pytest.mark.parametrize("grade", ["ZZ", "aa", "A+"])
def test_grade_outside_the_scale_is_rejected(grade):
    with pytest.raises(ValidationError):
        CourseRow(**course(grade=grade))


# "8.6O" has the letter O instead of a zero, a typical misread.
@pytest.mark.parametrize("sgpa", [10.5, 86, -0.5, "8.6O"])
def test_misread_or_impossible_gpa_is_rejected(sgpa):
    with pytest.raises(ValidationError):
        GradeCardRecord(**make_record(sgpa=sgpa))


@pytest.mark.parametrize("enrollment_no", ["U24CS99", "U24C5999", "u24cs999", ""])
def test_malformed_enrollment_number_is_rejected(enrollment_no):
    with pytest.raises(ValidationError):
        GradeCardRecord(**make_record(enrollment_no=enrollment_no))


@pytest.mark.parametrize("code", ["M233", "MA23", "MATH-2X3"])
def test_malformed_course_code_is_rejected(code):
    with pytest.raises(ValidationError):
        CourseRow(**course(course_code=code))


@pytest.mark.parametrize("credits", [-1, 11])
def test_credits_outside_the_range_are_rejected(credits):
    with pytest.raises(ValidationError):
        CourseRow(**course(credits=credits))


@pytest.mark.parametrize("semester", [0, 11])
def test_semester_outside_the_range_is_rejected(semester):
    with pytest.raises(ValidationError):
        GradeCardRecord(**make_record(semester=semester))


def test_card_without_courses_is_rejected():
    with pytest.raises(ValidationError):
        GradeCardRecord(**make_record(courses=[]))


def test_unknown_field_is_rejected():
    # A typo in a label file should fail loudly, not be silently ignored.
    with pytest.raises(ValidationError):
        GradeCardRecord(**make_record(sgap=9.14))


def test_scope_lists_match_the_models():
    assert set(HEADER_FIELDS) | set(SUMMARY_FIELDS) | {"courses"} == set(GradeCardRecord.model_fields)
    assert set(COURSE_FIELDS) == set(CourseRow.model_fields)


@pytest.mark.parametrize(
    "name, value",
    [
        ("student_name", "Asha Verma"),
        ("student_name", "A. Kumar"),
        ("student_name", "Mary-Anne O'Neil"),
        ("institute_name", "Example Institute of Technology"),
        ("programme", "B.Tech. Electronics and Communication"),
        ("exam_session", "NOV 2025"),
        ("exam_session", "Nov-Dec 2025"),
        ("course_title", "Engineering Mathematics I"),
        ("semester", "3"),
        ("sgpa", "9.14"),
        ("grade", "AA"),
    ],
)
def test_real_values_pass_the_single_field_check(name, value):
    validate_field(name, value)


@pytest.mark.parametrize(
    "name, value",
    [
        ("student_name", "Rohan 'Trivedi"),  # a stray apostrophe
        ("student_name", "Asha V3rma"),  # a digit inside a name
        ("institute_name", "Sample Institute ~<"),  # logo junk
        ("programme", "B.Tech. Civil|"),
        ("exam_session", "NOV 2O25"),  # a letter O in the year
        ("exam_session", "2025"),
        ("semester", "A"),
        ("sgpa", "8.6O"),
        ("sgpa", "8"),  # GPAs are printed with two decimals
        ("grade", "cc"),
        ("enrollment_no", "U22Mc003"),
        ("course_title", "Data ~ Structures"),
    ],
)
def test_typical_misreads_fail_the_single_field_check(name, value):
    with pytest.raises(ValueError):
        validate_field(name, value)


def test_a_valid_value_comes_back_as_its_proper_type_and_a_rejection_says_why():
    assert validate_field("sgpa", "9.14") == 9.14 and validate_field("semester", "3") == 3
    with pytest.raises(ValueError, match="not in the grade scale"):
        validate_field("grade", "ZZ")


def test_the_record_still_accepts_a_gpa_given_as_a_number():
    assert GradeCardRecord(**make_record(cgpa=8.0)).cgpa == 8.0  # the decimals rule applies to printed text, not to numbers


def test_person_name_catches_lowercase_word_in_capitalised_name():
    
    assert validate_field("student_name", "Pranav Iyer") == "Pranav Iyer"
    assert validate_field("student_name", "PRANAV IYER") == "PRANAV IYER"
    assert validate_field("student_name", "Ludwig van Beethoven") == "Ludwig van Beethoven"
    with pytest.raises(ValueError, match="lower-case"):
        validate_field("student_name", "Pranav lyer")