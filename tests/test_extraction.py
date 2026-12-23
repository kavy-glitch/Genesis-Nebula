"""Tests for Stage 2, extraction (R1.2). Most use hand-made words, so they need no OCR; a few read real dev cards."""
from difflib import SequenceMatcher
from functools import lru_cache

import pytest

from nebula import tesseract
from nebula.dataset.labels import load_labels
from nebula.evaluation.metrics import score_card
from nebula.extraction import Word, extract_file, extract_words
from nebula.extraction.engines import split_segment
from nebula.extraction.extractor import DISAGREEMENT_PENALTY, align_rows, merge_readings
from nebula.extraction.layout import Reading, RowReading, find_labels, group_lines, parse_card, split_glued
from nebula.paths import SAMPLES_DIR

try:
    import rapidocr  # noqa: F401

    HAVE_RAPIDOCR = True
except ImportError:
    HAVE_RAPIDOCR = False
needs_engines = pytest.mark.skipif(
    tesseract.find_tesseract() is None or not HAVE_RAPIDOCR, reason="Tesseract and RapidOCR are both needed"
)


def line_words(y, tokens, start_x=100, height=30, confidence=0.9, gap=20):
    """Lay tokens out left to right on one line; each character is 12 pixels wide."""
    words, x = [], start_x
    for token in tokens:
        width = 12 * len(token)
        words.append(Word(token, (x, y, x + width, y + height), confidence))
        x += width + gap
    return words


CARD_LINES = [  # (tokens, height, start_x)
    (["Example", "Institute", "of", "Technology"], 50, 300),
    (["SEMESTER", "GRADE", "CARD"], 36, 400),
    (["Name", "of", "Student", ":", "ASHA", "VERMA"], 30, 100),
    (["Enrollment", "No.", ":", "U24CS999"], 30, 100),
    (["Programme", ":", "B.Tech.", "Computer", "Science"], 30, 100),
    (["Semester", ":", "3"], 30, 100),
    (["Examination", "Session", ":", "NOV", "2025"], 30, 100),
    (["Course", "Code", "Course", "Title", "Credits", "Grade"], 30, 100),
    (["CS201", "Data", "Structures", "4", "AA"], 30, 100),
    (["MA-203", "Discrete", "Mathematics", "3", "BB"], 30, 100),
    (["Total", "Credits", ":", "7"], 30, 100),
    (["SGPA", ":", "9.14"], 30, 100),
    (["CGPA", ":", "8.80"], 30, 100),
    (["Grade", "points:", "AA=10", "AB=9", "BB=8", "BC=7"], 22, 100),
]


def card_words(confidence=0.9, lines=CARD_LINES):
    words = []
    for index, (tokens, height, start_x) in enumerate(lines):
        words += line_words(60 + 90 * index, tokens, start_x, height, confidence)
    return words


EXPECTED = {
    "institute_name": "Example Institute of Technology",
    "student_name": "ASHA VERMA",
    "enrollment_no": "U24CS999",
    "programme": "B.Tech. Computer Science",
    "semester": "3",
    "exam_session": "NOV 2025",
    "total_credits": "7",
    "sgpa": "9.14",
    "cgpa": "8.80",
}


# ---- reading one engine's words -----------------------------------------------------------------------


def test_words_are_grouped_into_lines_left_to_right():
    words = line_words(100, ["b", "a"]) + line_words(220, ["c"])
    lines = group_lines(list(reversed(words)))
    assert [[word.text for word in line.words] for line in lines] == [["b", "a"], ["c"]]


def test_labels_are_found_even_with_a_misread_character():
    assert find_labels(line_words(0, ["Programmo", ":", "x"])) == [(0, 1, "programme")]
    assert find_labels(line_words(0, ["SGPA*>", "9.0"])) == [(0, 1, "sgpa")]
    assert find_labels(line_words(0, ["Enrolment", "No.", ":", "x"])) == [(0, 2, "enrollment_no")]
    assert find_labels(line_words(0, ["Course", "Title", "Credits"])) == []  # table headings are not labels


def test_a_label_and_value_stuck_together_are_separated():
    words = split_glued([Word("CGPA:8.49", (0, 0, 108, 30), 0.9), Word("Plain", (200, 0, 260, 30), 0.9)])
    assert [word.text for word in words] == ["CGPA:", "8.49", "Plain"]
    assert words[0].box[2] == words[1].box[0]  # the box was cut where the word was cut


def test_every_field_of_a_clean_card_is_read():
    parsed = parse_card(card_words())
    assert {name: parsed.fields[name].value for name in EXPECTED} == EXPECTED
    assert parsed.values()["courses"] == [
        {"course_code": "CS201", "course_title": "Data Structures", "credits": "4", "grade": "AA"},
        {"course_code": "MA-203", "course_title": "Discrete Mathematics", "credits": "3", "grade": "BB"},
    ]


def test_the_footer_legend_is_not_read_as_a_course_row():
    assert len(parse_card(card_words()).rows) == 2


def test_two_fields_on_one_line_are_cut_at_the_next_label():
    lines = [(["Semester", ":", "3", "Exam", "Session", ":", "NOV", "2025"], 30, 100)]
    parsed = parse_card(card_words(lines=CARD_LINES[:5] + lines + CARD_LINES[7:]))
    assert (parsed.fields["semester"].value, parsed.fields["exam_session"].value) == ("3", "NOV 2025")


def test_the_cards_title_is_not_mistaken_for_the_semester():
    parsed = parse_card(card_words(lines=CARD_LINES[:5] + [(["Semester", ":", "A"], 30, 100)] + CARD_LINES[6:]))
    assert parsed.fields["semester"].value == "A"  # read as printed; rejecting it is Stage 3's job
    without_the_line = parse_card(card_words(lines=CARD_LINES[:5] + CARD_LINES[6:]))
    assert without_the_line.fields["semester"].value is None  # "GRADE" from the title must not be taken instead


def test_stray_ink_between_a_label_and_its_value_is_skipped():
    lines = CARD_LINES[:11] + [(["SGPA", "*>", "9.00"], 30, 100)] + CARD_LINES[12:]
    assert parse_card(card_words(lines=lines)).fields["sgpa"].value == "9.00"


def test_a_missing_value_is_none_never_a_guess():
    lines = CARD_LINES[:12] + [(["CGPA", ":"], 30, 100)] + CARD_LINES[13:]
    reading = parse_card(card_words(lines=lines)).fields["cgpa"]
    assert reading.value is None and reading.confidence == 0.0


def test_a_logo_standing_apart_from_the_institute_name_is_ignored():
    logo = line_words(60, ["X"], start_x=100, height=50)
    lines = [(tokens, height, start_x) for tokens, height, start_x in CARD_LINES]
    words = card_words(lines=lines) + logo  # the logo shares the institute's line, far to the left
    assert parse_card(words).fields["institute_name"].value == "Example Institute of Technology"


def test_each_word_of_a_rapidocr_phrase_gets_its_own_slice_of_the_box():
    words = split_segment("Enrollment No. : U22Mc003", (100, 10, 500, 40), 0.9)
    assert [word.text for word in words] == ["Enrollment", "No.", ":", "U22Mc003"]
    lefts = [word.box[0] for word in words]
    assert lefts == sorted(lefts) and lefts[0] == 100 and words[-1].box[2] == 500
    assert split_segment("\uff1a3", (0, 0, 20, 30), 0.8)[0].text == ":3"  # a full-width colon becomes a normal one


# ---- merging the two engines ----------------------------------------------------------------------------


def test_two_engines_that_agree_give_the_average_of_their_confidences():
    assert merge_readings(Reading("U22MC003", 0.8), Reading("U22MC003", 0.9)) == ("U22MC003", pytest.approx(0.85), [])


def test_two_engines_that_disagree_give_a_low_confidence_and_a_flag():
    value, confidence, flags = merge_readings(Reading("U22MC003", 0.8), Reading("U22Mc003", 0.9))
    assert value == "U22Mc003"  # the more confident engine's reading is kept by default
    assert confidence == pytest.approx(DISAGREEMENT_PENALTY * 0.9 * SequenceMatcher(None, "U22MC003", "U22Mc003").ratio())
    assert flags == ["engines_disagree"] and confidence < 0.5


def test_a_completely_different_reading_scores_lower_than_a_near_miss():
    near = merge_readings(Reading("8.07", 0.9), Reading("8.O7", 0.9))[1]
    far = merge_readings(Reading("8.07", 0.9), Reading("Sa2", 0.9))[1]
    assert far < near


def test_a_value_only_one_engine_found_gets_half_confidence():
    assert merge_readings(Reading("AA", 0.9), None) == ("AA", pytest.approx(0.45), ["single_engine"])
    assert merge_readings(Reading(None, 0.0), Reading("AA", 0.8))[2] == ["single_engine"]


def test_nothing_read_means_no_value_and_zero_confidence():
    assert merge_readings(Reading(None, 0.0), None) == (None, 0.0, ["nothing_read"])


def test_table_rows_from_the_two_engines_are_paired_by_position():
    def row(centre):
        return RowReading(centre, 30.0, {})

    first, second = [row(100), row(200), row(300)], [row(101), row(301)]
    pairs = align_rows(first, second)
    assert [(a.centre if a else None, b.centre if b else None) for a, b in pairs] == [(100, 101), (200, None), (300, 301)]


def test_a_field_under_a_dark_blot_gets_zero_confidence_whatever_was_read():
    words = card_words()
    sgpa_box = parse_card(words).fields["sgpa"].box
    card = extract_words(words, words, dark_blobs=[sgpa_box])
    assert card.fields["sgpa"].confidence == 0.0 and "over_dark_blot" in card.fields["sgpa"].flags
    assert card.fields["cgpa"].confidence > 0.8  # the neighbouring field is unaffected


def test_a_card_where_both_engines_agree_is_read_confidently_and_correctly():
    card = extract_words(card_words(0.9), card_words(0.95))
    assert all(reading.confidence == pytest.approx(0.925) for reading in card.fields.values())
    assert card.row_count == 2
    assert card.values()["sgpa"] == "9.14"
    assert card.fields["courses[1].grade"].engines == {"tesseract": "BB", "rapidocr": "BB"}


def test_every_field_is_present_even_when_nothing_was_read():
    card = extract_words([], [])
    assert len(card.fields) == 9 and card.row_count == 0
    assert all(reading.value is None and reading.confidence == 0.0 for reading in card.fields.values())


def test_the_two_engines_own_readings_are_kept_for_the_error_analysis():
    other = card_words()
    other = [Word("9.41" if word.text == "9.14" else word.text, word.box, word.confidence) for word in other]
    card = extract_words(card_words(), other)
    assert card.per_engine["tesseract"]["sgpa"] == "9.14" and card.per_engine["rapidocr"]["sgpa"] == "9.41"
    assert card.fields["sgpa"].flags == ["engines_disagree"]
    assert card.to_dict()["sgpa"]["engines"] == {"tesseract": "9.14", "rapidocr": "9.41"}


# ---- real cards ---------------------------------------------------------------------------------------


def dev_label(*tags, layout=None):
    for label in load_labels():
        if label.split == "dev" and label.tags == list(tags) and (layout is None or label.layout == layout):
            return label
    raise LookupError(tags)


@lru_cache(maxsize=None)
def read_card(*tags, layout=None):
    label = dev_label(*tags, layout=layout)
    return label, extract_file(SAMPLES_DIR / label.image)


@needs_engines
def test_a_clean_card_is_read_accurately_and_every_field_has_a_confidence():
    label, card = read_card("clean", layout="A")
    fields, _, _ = score_card(card.values(), label.record, confidences=card.confidences())
    assert sum(item.correct for item in fields) / len(fields) >= 0.95
    assert all(0.0 <= reading.confidence <= 1.0 for reading in card.fields.values())
    right = [item.confidence for item in fields if item.correct]
    assert sum(right) / len(right) > 0.8


@needs_engines
def test_a_blotted_field_is_never_trusted():
    _, card = read_card("obscured_field")
    assert card.fields["cgpa"].confidence == 0.0


@needs_engines
def test_wrong_fields_rank_below_right_fields_on_a_hard_card():
    label, card = read_card("stamp")
    fields, _, _ = score_card(card.values(), label.record, confidences=card.confidences())
    right = [item.confidence for item in fields if item.correct]
    wrong = [item.confidence for item in fields if not item.correct]
    assert wrong, "this card is expected to contain at least one misread"
    assert sum(right) / len(right) > sum(wrong) / len(wrong) + 0.3
