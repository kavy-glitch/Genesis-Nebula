"""Fake OCR output and a fake LLM, so routing, storage, batch and templates are tested without reading pictures."""
import os
from pathlib import Path

from nebula.extraction.engines import Word

COURSES = [("CS201", "Data Structures", "4", "AA"), ("MA203", "Discrete Mathematics", "3", "BB")]
STANDARD = {
    "student_name": "Name of Student", "enrollment_no": "Enrollment No", "programme": "Programme",
    "semester": "Semester", "exam_session": "Examination Session", "total_credits": "Total Credits",
    "sgpa": "SGPA", "cgpa": "CGPA",
}
OTHER = {  # a format no built-in template knows
    "student_name": "Candidate", "enrollment_no": "Roll Number", "programme": "Degree", "semester": "Term",
    "exam_session": "Held In", "total_credits": "Credit Sum", "sgpa": "Term Index", "cgpa": "Overall Index",
}
VALUES = {
    "student_name": "Asha Patel", "enrollment_no": "U23CS042", "programme": "Computer Science", "semester": "3",
    "exam_session": "NOV 2025", "total_credits": "7", "sgpa": "9.14", "cgpa": "8.50",
}
STANDARD_HEADER = ("Code", "Title", "Credits", "Grade")
OTHER_HEADER = ("Paper", "Subject", "Units", "Letter")
OTHER_PROPOSAL = {
    "fields": OTHER,
    "table": [{"header": h, "field": f} for h, f in zip(OTHER_HEADER, ("course_code", "course_title", "credits", "grade"))],
}


def _line(y, parts, height=30):
    words, x = [], 100
    for part in parts:
        for text in part.split():
            width = 18 * len(text)
            words.append(Word(text, (x, y, x + width, y + height), 0.96))
            x += width + 15
        x += 60
    return words


def reading(labels=STANDARD, header=STANDARD_HEADER, courses=COURSES, **changes):
    values = {**VALUES, **changes}
    words = _line(20, ["Sample Institute of Technology"], height=60)
    y = 150
    for name in ("student_name", "enrollment_no", "programme", "semester", "exam_session"):
        if values[name] is not None:
            words += _line(y, [labels[name] + ":", values[name]])
        else:
            words += _line(y, [labels[name] + ":"])
        y += 70
    words += _line(y, list(header))
    for row in courses:
        y += 70
        words += _line(y, list(row))
    for name in ("total_credits", "sgpa", "cgpa"):
        y += 70
        words += _line(y, [labels[name] + ":", values[name]] if values[name] is not None else [labels[name] + ":"])
    return {"tesseract": words, "rapidocr": list(words), "dark_blobs": [], "cleaning_notes": {}}


class FakeDrafter:
    def __init__(self, proposal=OTHER_PROPOSAL, error=None):
        self.proposal, self.error, self.calls = proposal, error, 0

    def propose(self, lines):
        self.calls += 1
        if self.error:
            raise self.error
        return self.proposal


def crashing_reader(path: Path):
    """Kills its worker process on one file, as a segfault in an OCR library would."""
    if path.name.startswith("crash"):
        os._exit(3)
    return reading(enrollment_no=f"U23CS{int(path.stem):03d}")
