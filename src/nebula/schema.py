"""The target record: what a fully read and checked grade card looks like.

Plain-English logic: this file is the scope of the project written as code. It lists every field we extract and what
a well-formed value looks like (a grade must be on the grade scale, SGPA must be between 0 and 10, an enrollment
number must match its pattern, a student's name has letters and not stray symbols, and so on).

Each field has its own reusable type (CourseCode, Grade, Gpa ...). The same types build the record below AND can check
a single value on its own (validate_field), so the labels, the Stage 3 validator and the review app all judge a value by
one definition. It is used three ways: as the shape of the ground-truth labels (Phase 1), as the schema that Stage 3
validates extracted text against (Phase 4), and as the shape saved after review (Phase 6).

Arithmetic checks that compare fields with each other (for example, recomputing SGPA from credits and grades) are
deliberately NOT here. They belong to the validation stage (src/nebula/validation), so this file stays about the types
and formats of single values.
"""
from __future__ import annotations

import re
from typing import Annotated, Any, Dict, List

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, ValidationError

from nebula.config import load_grading

# The scope, as data. tests/test_schema.py checks these lists match the models below, so any
# change of scope is a deliberate, reviewed edit.
HEADER_FIELDS = ("institute_name", "student_name", "enrollment_no", "programme", "semester", "exam_session")
COURSE_FIELDS = ("course_code", "course_title", "credits", "grade")
SUMMARY_FIELDS = ("total_credits", "sgpa", "cgpa")

# A person's name: words of letters, with an apostrophe or hyphen inside a word and a full stop after an initial.
_NAME = re.compile(r"[A-Za-z]+(?:['-][A-Za-z]+)*\.?(?: [A-Za-z]+(?:['-][A-Za-z]+)*\.?)*")
# Institute, programme and course titles: starts with a letter or digit; only ordinary punctuation after that.
_TEXT = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .,&()'/-]*")
# An exam session such as "NOV 2025" or "Nov-Dec 2025": month words, then a four-digit year.
_SESSION = re.compile(r"[A-Za-z]{3,9}(?:[ /-]+[A-Za-z]{3,9})*[ ,-]*(?:19|20)\d{2}")


def _matches(pattern: re.Pattern, value: str, what: str) -> str:
    if not pattern.fullmatch(value):
        raise ValueError(f"{what} {value!r} contains characters or a shape a real {what} would not have")
    return value


# Standard lowercase surname particles allowed inside a capitalised name.
_NAME_PARTICLES = frozenset({"al", "bin", "binti", "da", "de", "del", "della", "di", "du", "el", "la", "le", "van", "von"})


def _check_person_name(value: str) -> str:
    _matches(_NAME, value, "name")
    words = value.split()
    # If any word is capitalised, every other non-particle word must start with a capital too
    # (catches sans-serif I->l OCR confusions like "Pranav lyer" even when both engines agree).
    if any(word[0].isupper() for word in words):
        bad = [word for word in words if word[0].islower() and word.rstrip(".").lower() not in _NAME_PARTICLES]
        if bad:
            raise ValueError(f"name {value!r} has an unexpectedly lower-case word {bad[0]!r}")
    return value

def _check_text(value: str) -> str:
    return _matches(_TEXT, value, "text")


def _check_session(value: str) -> str:
    return _matches(_SESSION, value, "exam session")


def _check_enrollment(value: str) -> str:
    if not re.fullmatch(load_grading().enrollment_pattern, value):
        raise ValueError(f"enrollment_no {value!r} does not match the expected pattern")
    return value


def _check_course_code(value: str) -> str:
    if not re.fullmatch(load_grading().course_code_pattern, value):
        raise ValueError(f"course_code {value!r} does not match the expected pattern")
    return value


def _check_credits(value: float) -> float:
    low, high = load_grading().credits_per_course_range
    if not low <= value <= high:
        raise ValueError(f"credits {value} outside the allowed range {low} to {high}")
    return value


def _check_grade(value: str) -> str:
    if value not in load_grading().grade_scale:
        raise ValueError(f"grade {value!r} is not in the grade scale")
    return value


def _check_semester(value: int) -> int:
    low, high = load_grading().semester_range
    if not low <= value <= high:
        raise ValueError(f"semester {value} outside the allowed range {low} to {high}")
    return value


def _check_gpa(value: float) -> float:
    low, high = load_grading().gpa_range
    if not low <= value <= high:
        raise ValueError(f"GPA {value} outside the allowed range {low} to {high}")
    return value


_STRIPPED = StringConstraints(strip_whitespace=True)
InstituteName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2), AfterValidator(_check_text)]
PersonName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2), AfterValidator(_check_person_name)]
EnrollmentNo = Annotated[str, _STRIPPED, AfterValidator(_check_enrollment)]
Programme = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2), AfterValidator(_check_text)]
Semester = Annotated[int, AfterValidator(_check_semester)]
ExamSession = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3), AfterValidator(_check_session)]
CourseCode = Annotated[str, _STRIPPED, AfterValidator(_check_course_code)]
CourseTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2), AfterValidator(_check_text)]
Credits = Annotated[float, AfterValidator(_check_credits)]
Grade = Annotated[str, _STRIPPED, AfterValidator(_check_grade)]
TotalCredits = Annotated[float, Field(ge=0)]
Gpa = Annotated[float, AfterValidator(_check_gpa)]

# Every in-scope field and the type that judges it.
FIELD_TYPES: Dict[str, Any] = {
    "institute_name": InstituteName,
    "student_name": PersonName,
    "enrollment_no": EnrollmentNo,
    "programme": Programme,
    "semester": Semester,
    "exam_session": ExamSession,
    "course_code": CourseCode,
    "course_title": CourseTitle,
    "credits": Credits,
    "grade": Grade,
    "total_credits": TotalCredits,
    "sgpa": Gpa,
    "cgpa": Gpa,
}
_ADAPTERS: Dict[str, TypeAdapter] = {}


def validate_field(name: str, value: Any) -> Any:
    """Check one value against its field's type and return it converted (for example '9.14' becomes 9.14).

    Raises ValueError with a short reason when the value is not acceptable.
    """
    if isinstance(value, str) and name in ("sgpa", "cgpa"):  # a printed GPA has a fixed number of decimals ("8" is a misread)
        decimals = load_grading().gpa_decimals
        if not re.fullmatch(rf"\d{{1,2}}\.\d{{{decimals}}}", value.strip()):
            raise ValueError(f"{name} {value!r} is not written with exactly {decimals} decimal places, as GPAs are on the card")
    adapter = _ADAPTERS.get(name)
    if adapter is None:
        adapter = _ADAPTERS[name] = TypeAdapter(FIELD_TYPES[name])
    try:
        return adapter.validate_python(value)
    except ValidationError as error:
        message = str(error.errors()[0]["msg"])
        raise ValueError(message.removeprefix("Value error, ")) from None


class CourseRow(BaseModel):
    """One line of the course table."""

    model_config = ConfigDict(extra="forbid")

    course_code: CourseCode
    course_title: CourseTitle
    credits: Credits
    grade: Grade


class GradeCardRecord(BaseModel):
    """A complete grade card: every in-scope field present and well-formed."""

    model_config = ConfigDict(extra="forbid")

    # header
    institute_name: InstituteName
    student_name: PersonName
    enrollment_no: EnrollmentNo
    programme: Programme
    semester: Semester
    exam_session: ExamSession
    # course table
    courses: List[CourseRow] = Field(min_length=1)
    # summary
    total_credits: TotalCredits
    sgpa: Gpa
    cgpa: Gpa


def course_field_key(index: int, name: str) -> str:
    """The key used for one cell of the course table, for example 'courses[2].grade'."""
    return f"courses[{index}].{name}"


def field_keys(record: GradeCardRecord) -> List[str]:
    """Every in-scope field of one card as a flat list of keys. This is the unit that gets scored."""
    keys = list(HEADER_FIELDS) + list(SUMMARY_FIELDS)
    for index in range(len(record.courses)):
        keys.extend(course_field_key(index, name) for name in COURSE_FIELDS)
    return keys


def field_group(key: str) -> str:
    """'header', 'summary' or 'course' for a field key."""
    if key.startswith("courses["):
        return "course"
    return "header" if key in HEADER_FIELDS else "summary"


def base_field_name(key: str) -> str:
    """'courses[2].grade' becomes 'grade'; document-level keys are returned unchanged."""
    return key.split(".", 1)[1] if key.startswith("courses[") else key
