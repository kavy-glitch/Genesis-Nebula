"""Draws a grade card as an image from a record.

Plain-English logic: there are two layouts (A: serif fonts and a gridded table; B: sans-serif fonts and a
borderless table with shaded rows) so the pipeline cannot simply memorise one template. Drawing also reports
where every field value was placed, which the damage step needs (to put a stamp over a number, or an ink
blot over a field). The fonts are bundled in assets/fonts, so the picture looks the same on macOS, Windows
and Linux, and everything is English.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Dict, Tuple

from PIL import Image, ImageDraw, ImageFont

from nebula.config import load_grading
from nebula.paths import FONTS_DIR
from nebula.schema import course_field_key

PAGE_W, PAGE_H = 1240, 1754  # A4 at 150 dpi
PAPER = (255, 255, 255)
INK = (22, 22, 22)
GREY = (125, 125, 125)
LIGHT = (232, 232, 232)

Box = Tuple[int, int, int, int]

_FONT_FILES = {
    "sans": "DejaVuSans.ttf",
    "sans-bold": "DejaVuSans-Bold.ttf",
    "serif": "DejaVuSerif.ttf",
    "serif-bold": "DejaVuSerif-Bold.ttf",
}


@lru_cache(maxsize=None)
def load_font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS_DIR / _FONT_FILES[kind]), size)


def fit_font(kind: str, text: str, max_width: int, start: int, minimum: int = 16) -> ImageFont.FreeTypeFont:
    """The largest font, not above `start`, in which the text fits inside max_width pixels."""
    size = start
    while size > minimum and load_font(kind, size).getlength(text) > max_width:
        size -= 1
    return load_font(kind, size)


def fmt_number(value: float) -> str:
    """4.0 is printed as 4, 1.5 as 1.5."""
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


class Page:
    """A blank page plus a note of where each field value was drawn."""

    def __init__(self) -> None:
        self.image = Image.new("RGB", (PAGE_W, PAGE_H), PAPER)
        self.draw = ImageDraw.Draw(self.image)
        self.boxes: Dict[str, Box] = {}

    def text(self, xy, text, font, fill=INK, key=None, anchor="la") -> None:
        self.draw.text(xy, text, font=font, fill=fill, anchor=anchor)
        if key is not None:
            left, top, right, bottom = self.draw.textbbox(xy, text, font=font, anchor=anchor)
            self.boxes[key] = (int(left), int(top), int(right), int(bottom))


def _footer(page: Page, y: int, kind: str) -> None:
    """Legend, issue date and signature line: realistic clutter that is not a field."""
    scale = load_grading().grade_scale
    legend = "Grade points:  " + "   ".join(f"{grade}={points:g}" for grade, points in scale.items())
    page.text((110, y), legend, load_font(kind, 21), fill=GREY)
    page.text((110, y + 50), "Date of Issue: 14-12-2026", load_font(kind, 22), fill=GREY)
    page.draw.line((PAGE_W - 460, y + 150, PAGE_W - 110, y + 150), fill=INK, width=2)
    page.text((PAGE_W - 285, y + 178), "Controller of Examinations", load_font(kind, 22), fill=GREY, anchor="mm")
    page.text((PAGE_W // 2, PAGE_H - 90), "This is a computer generated grade card.", load_font(kind, 20), fill=GREY, anchor="mm")


def _layout_a(record: dict) -> Tuple[Image.Image, Dict[str, Box]]:
    """Serif fonts, centred header, gridded table, one value per line."""
    page = Page()
    draw = page.draw

    draw.ellipse((110, 70, 200, 160), outline=INK, width=4)
    draw.ellipse((124, 84, 186, 146), outline=INK, width=2)
    page.text((155, 115), record["institute_name"][0], load_font("serif-bold", 34), anchor="mm")
    name = record["institute_name"]
    page.text((PAGE_W // 2 + 50, 105), name, fit_font("serif-bold", name, 880, 40), key="institute_name", anchor="mm")
    page.text((PAGE_W // 2 + 50, 165), "SEMESTER GRADE CARD", load_font("serif-bold", 30), anchor="mm")
    draw.line((110, 205, PAGE_W - 110, 205), fill=INK, width=3)

    label_font = load_font("serif", 26)
    info_rows = (
        ("Name of Student", "student_name"),
        ("Enrollment No.", "enrollment_no"),
        ("Programme", "programme"),
        ("Semester", "semester"),
        ("Examination Session", "exam_session"),
    )
    for position, (label, key) in enumerate(info_rows):
        y = 250 + position * 54
        page.text((110, y), label, label_font)
        page.text((470, y), ":", label_font)
        value = str(record[key])
        page.text((495, y), value, fit_font("serif-bold", value, PAGE_W - 110 - 495, 26), key=key)

    columns = [110, 310, 830, 980, 1130]
    top, header_height, row_height = 570, 56, 50
    rows = len(record["courses"])
    bottom = top + header_height + rows * row_height
    draw.rectangle((columns[0], top, columns[-1], bottom), outline=INK, width=3)
    for x in columns[1:-1]:
        draw.line((x, top, x, bottom), fill=INK, width=2)
    draw.line((columns[0], top + header_height, columns[-1], top + header_height), fill=INK, width=3)
    for row in range(1, rows):
        y = top + header_height + row * row_height
        draw.line((columns[0], y, columns[-1], y), fill=GREY, width=1)

    head_font = load_font("serif-bold", 24)
    for index, heading in enumerate(("Course Code", "Course Title", "Credits", "Grade")):
        page.text(((columns[index] + columns[index + 1]) // 2, top + header_height // 2), heading, head_font, anchor="mm")

    cell_font = load_font("serif", 25)
    for row, course in enumerate(record["courses"]):
        y = top + header_height + row * row_height + row_height // 2
        page.text((columns[0] + 14, y), course["course_code"], cell_font, key=course_field_key(row, "course_code"), anchor="lm")
        title_font = fit_font("serif", course["course_title"], columns[2] - columns[1] - 28, 25)
        page.text((columns[1] + 14, y), course["course_title"], title_font, key=course_field_key(row, "course_title"), anchor="lm")
        page.text(((columns[2] + columns[3]) // 2, y), fmt_number(course["credits"]), cell_font, key=course_field_key(row, "credits"), anchor="mm")
        page.text(((columns[3] + columns[4]) // 2, y), course["grade"], cell_font, key=course_field_key(row, "grade"), anchor="mm")

    summary_label, summary_value = load_font("serif", 26), load_font("serif-bold", 26)
    summary = (
        ("Total Credits", "total_credits", fmt_number(record["total_credits"])),
        ("SGPA", "sgpa", f"{record['sgpa']:.2f}"),
        ("CGPA", "cgpa", f"{record['cgpa']:.2f}"),
    )
    for position, (label, key, text) in enumerate(summary):
        y = bottom + 60 + position * 52
        page.text((110, y), label, summary_label)
        page.text((470, y), ":", summary_label)
        page.text((495, y), text, summary_value, key=key)

    _footer(page, 1450, "serif")
    return page.image, page.boxes


def _layout_b(record: dict) -> Tuple[Image.Image, Dict[str, Box]]:
    """Sans-serif fonts, left-aligned header, shaded info box, borderless table, summary on one line."""
    page = Page()
    draw = page.draw

    name = record["institute_name"]
    page.text((110, 95), name, fit_font("sans-bold", name, 880, 38), key="institute_name")
    page.text((110, 155), "STATEMENT OF GRADES", load_font("sans", 26), fill=GREY)
    draw.rectangle((1040, 70, 1130, 160), outline=INK, width=4)
    draw.line((1040, 70, 1130, 160), fill=INK, width=3)
    draw.line((1040, 160, 1130, 70), fill=INK, width=3)
    draw.line((110, 210, PAGE_W - 110, 210), fill=INK, width=2)

    draw.rectangle((110, 240, PAGE_W - 110, 540), fill=LIGHT)
    label_font, value_font = load_font("sans", 25), load_font("sans-bold", 25)

    def pair(x: int, y: int, label: str, value: str, key: str, value_x: int) -> None:
        page.text((x, y), label, label_font)
        page.text((value_x, y), value, fit_font("sans-bold", value, PAGE_W - 140 - value_x, 25), key=key)

    pair(140, 265, "Student Name :", record["student_name"], "student_name", 380)
    pair(140, 330, "Enrollment No. :", record["enrollment_no"], "enrollment_no", 380)
    pair(140, 395, "Programme :", record["programme"], "programme", 380)
    pair(140, 460, "Semester :", str(record["semester"]), "semester", 320)
    pair(560, 460, "Exam Session :", record["exam_session"], "exam_session", 790)

    columns = [110, 300, 880, 1030]
    top, header_height, row_height = 590, 54, 48
    rows = len(record["courses"])
    head_font = load_font("sans-bold", 23)
    for index, heading in enumerate(("Code", "Subject", "Credits", "Grade")):
        page.text((columns[index] + 10, top + header_height // 2), heading, head_font, anchor="lm")
    draw.line((110, top + header_height, PAGE_W - 110, top + header_height), fill=INK, width=3)

    cell_font = load_font("sans", 24)
    for row, course in enumerate(record["courses"]):
        y0 = top + header_height + row * row_height
        if row % 2 == 1:
            draw.rectangle((110, y0, PAGE_W - 110, y0 + row_height), fill=(244, 244, 244))
        y = y0 + row_height // 2
        page.text((columns[0] + 10, y), course["course_code"], cell_font, key=course_field_key(row, "course_code"), anchor="lm")
        subject_font = fit_font("sans", course["course_title"], columns[2] - columns[1] - 30, 24)
        page.text((columns[1] + 10, y), course["course_title"], subject_font, key=course_field_key(row, "course_title"), anchor="lm")
        page.text((columns[2] + 30, y), fmt_number(course["credits"]), cell_font, key=course_field_key(row, "credits"), anchor="lm")
        page.text((columns[3] + 30, y), course["grade"], cell_font, key=course_field_key(row, "grade"), anchor="lm")
    bottom = top + header_height + rows * row_height
    draw.line((110, bottom, PAGE_W - 110, bottom), fill=INK, width=2)

    x = 110
    summary = (
        ("Total Credits", "total_credits", fmt_number(record["total_credits"])),
        ("SGPA", "sgpa", f"{record['sgpa']:.2f}"),
        ("CGPA", "cgpa", f"{record['cgpa']:.2f}"),
    )
    for label, key, text in summary:
        caption = f"{label} :"
        page.text((x, bottom + 60), caption, label_font)
        value_x = x + int(label_font.getlength(caption)) + 14
        page.text((value_x, bottom + 60), text, value_font, key=key)
        x = value_x + int(value_font.getlength(text)) + 110

    _footer(page, 1450, "sans")
    return page.image, page.boxes


def render_card(record: dict, layout: str) -> Tuple[Image.Image, Dict[str, Box]]:
    """Draw one card. Returns the picture and the position of every field value."""
    if layout == "A":
        return _layout_a(record)
    if layout == "B":
        return _layout_b(record)
    raise ValueError(f"unknown layout {layout!r}")
