"""The target record: what a fully read and checked grade card looks like.

Plain-English logic: this file is the scope of the project written as code. It lists every field
we extract and what a well-formed value looks like (a grade must be on the grade scale, SGPA must
be between 0 and 10, an enrollment number must match its pattern, and so on).

It is used three ways: as the shape of the ground-truth labels (Phase 1), as the schema that
Stage 3 validates extracted text against (Phase 4), and as the shape saved after review (Phase 6).

Arithmetic checks that compare fields with each other (for example, recomputing SGPA from credits
and grades) are deliberately NOT here. They belong to the independent validation stage (Phase 4),
so this file stays about types and formats only.
"""
from __future__ import annotations

import re
from typing import List

from pydantic import BaseModel, ConfigDict, Field, field_validator

from nebula.config import load_grading

# The scope, as data. tests/test_schema.py checks these lists match the models below, so any
# change of scope is a deliberate, reviewed edit.
HEADER_FIELDS = ("institute_name", "student_name", "enrollment_no", "programme", "semester", "exam_session")
COURSE_FIELDS = ("course_code", "course_title", "credits", "grade")
SUMMARY_FIELDS = ("total_credits", "sgpa", "cgpa")


class CourseRow(BaseModel):
    """One line of the course table."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    course_code: str
    course_title: str = Field(min_length=2)
    credits: float
    grade: str

    @field_validator("course_code")
    @classmethod
    def _course_code_format(cls, value: str) -> str:
        if not re.fullmatch(load_grading().course_code_pattern, value):
            raise ValueError(f"course_code {value!r} does not match the expected pattern")
        return value

    @field_validator("credits")
    @classmethod
    def _credits_in_range(cls, value: float) -> float:
        low, high = load_grading().credits_per_course_range
        if not low <= value <= high:
            raise ValueError(f"credits {value} outside the allowed range {low} to {high}")
        return value

    @field_validator("grade")
    @classmethod
    def _grade_in_scale(cls, value: str) -> str:
        if value not in load_grading().grade_scale:
            raise ValueError(f"grade {value!r} is not in the grade scale")
        return value


class GradeCardRecord(BaseModel):
    """A complete grade card: every in-scope field present and well-formed."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    # header
    institute_name: str = Field(min_length=2)
    student_name: str = Field(min_length=2)
    enrollment_no: str
    programme: str = Field(min_length=2)
    semester: int
    exam_session: str = Field(min_length=3)
    # course table
    courses: List[CourseRow] = Field(min_length=1)
    # summary
    total_credits: float = Field(ge=0)
    sgpa: float
    cgpa: float

    @field_validator("enrollment_no")
    @classmethod
    def _enrollment_format(cls, value: str) -> str:
        if not re.fullmatch(load_grading().enrollment_pattern, value):
            raise ValueError(f"enrollment_no {value!r} does not match the expected pattern")
        return value

    @field_validator("semester")
    @classmethod
    def _semester_in_range(cls, value: int) -> int:
        low, high = load_grading().semester_range
        if not low <= value <= high:
            raise ValueError(f"semester {value} outside the allowed range {low} to {high}")
        return value

    @field_validator("sgpa", "cgpa")
    @classmethod
    def _gpa_in_range(cls, value: float) -> float:
        low, high = load_grading().gpa_range
        if not low <= value <= high:
            raise ValueError(f"GPA {value} outside the allowed range {low} to {high}")
        return value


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
