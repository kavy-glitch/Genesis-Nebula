"""Shared builders for tests: a Stage 2 card made by hand, so tests need no OCR."""
from nebula.extraction.extractor import ExtractedCard, FieldReading
from nebula.schema import COURSE_FIELDS, HEADER_FIELDS, SUMMARY_FIELDS, course_field_key
from nebula.validation import validate_card

BASE = {
    "institute_name": "Example Institute of Technology",
    "student_name": "ASHA VERMA",
    "enrollment_no": "U24CS999",
    "programme": "B.Tech. Computer Science",
    "semester": "3",
    "exam_session": "NOV 2025",
    "total_credits": "7",
    "sgpa": "9.14",  # (4 x 10 + 3 x 8) / 7 = 9.142...
    "cgpa": "8.80",
    "courses": [("CS201", "Data Structures", "4", "AA"), ("MA-203", "Discrete Mathematics", "3", "BB")],
}


def make_card(second=None, flags=None, **changes):
    """A Stage 2 card in which the first engine read `changes` over BASE. `second` says what the second engine read
    instead, for some keys. `flags` adds Stage 2 flags to some keys."""
    values = {**BASE, **changes}
    first = {name: values[name] for name in HEADER_FIELDS + SUMMARY_FIELDS}
    for index, row in enumerate(values["courses"]):
        for name, text in zip(COURSE_FIELDS, row):
            first[course_field_key(index, name)] = text
    other = {**first, **(second or {})}
    fields = {
        key: FieldReading(key, first[key], 0.9, None, {"tesseract": first[key], "rapidocr": other.get(key)}, list((flags or {}).get(key, [])))
        for key in first
    }
    return ExtractedCard(fields, len(values["courses"]), {})


def checked(cards):
    return {card_id: validate_card(card) for card_id, card in cards.items()}


def card_from_record(record):
    return make_card(
        institute_name=record.institute_name,
        student_name=record.student_name,
        enrollment_no=record.enrollment_no,
        programme=record.programme,
        semester=str(record.semester),
        exam_session=record.exam_session,
        total_credits=f"{record.total_credits:g}",
        sgpa=f"{record.sgpa:.2f}",
        cgpa=f"{record.cgpa:.2f}",
        courses=[(c.course_code, c.course_title, f"{c.credits:g}", c.grade) for c in record.courses],
    )
