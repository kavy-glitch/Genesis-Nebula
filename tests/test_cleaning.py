"""Tests for Stage 1, cleaning (R1.1). Each step is checked on its own, then the whole stage on real dev cards."""
import json
from functools import lru_cache

import cv2
import numpy as np
import pytest
from PIL import Image

from nebula import tesseract
from nebula.cleaning import clean_file, steps
from nebula.cleaning.pipeline import TARGET_WIDTH
from nebula.dataset.labels import load_labels
from nebula.evaluation import baseline
from nebula.evaluation.metrics import score_card
from nebula.paths import SAMPLES_DIR

needs_tesseract = pytest.mark.skipif(tesseract.find_tesseract() is None, reason="Tesseract is not installed")


def dev_label(*tags, layout=None):
    for label in load_labels():
        if label.split == "dev" and label.tags == list(tags) and (layout is None or label.layout == layout):
            return label
    raise LookupError(tags)


def dev_path(*tags, layout=None):
    return SAMPLES_DIR / dev_label(*tags, layout=layout).image


def rgb_of(path):
    return np.asarray(Image.open(path).convert("RGB"))


def gray_of(path):
    return np.asarray(Image.open(path).convert("L"))


@lru_cache(maxsize=None)
def cleaned(*tags, layout=None):
    return clean_file(dev_path(*tags, layout=layout))


def card_accuracy(label, source):
    card = baseline.parse_card(baseline.ocr_text(source, 6))
    fields, _, _ = score_card(card, label.record)
    return sum(item.correct for item in fields) / len(fields)


# ---- photos ---------------------------------------------------------------------------------------


def test_a_flat_scan_is_not_mistaken_for_a_photo():
    assert not steps.looks_like_a_photo(gray_of(dev_path("clean", layout="A")))
    assert steps.looks_like_a_photo(gray_of(dev_path("photo")))


def test_a_photo_is_cut_out_and_flattened():
    page, was_cropped = steps.crop_page(rgb_of(dev_path("photo")))
    assert was_cropped
    height, width = page.shape[:2]
    assert 1.30 < height / width < 1.50  # an A4 card, not the whole desk picture
    assert np.median(cv2.cvtColor(page, cv2.COLOR_RGB2GRAY)[:20]) > 150  # the top edge is paper, not desk


# ---- ink, noise, lighting -------------------------------------------------------------------------


def test_coloured_ink_is_painted_over_and_plain_cards_are_left_alone():
    rgb = rgb_of(dev_path("stamp"))
    plain_gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    cleaned_gray, fraction = steps.suppress_ink(rgb)
    assert fraction >= 0.003
    chroma = rgb.max(axis=2).astype(int) - rgb.min(axis=2).astype(int)
    ink = chroma > steps.INK_CHROMA_MIN
    assert cleaned_gray[ink].mean() > plain_gray[ink].mean() + 40  # the stamp became paper-coloured

    clean_rgb = rgb_of(dev_path("clean", layout="A"))
    unchanged, clean_fraction = steps.suppress_ink(clean_rgb)
    assert clean_fraction < steps.INK_FRACTION_MIN
    assert np.array_equal(unchanged, cv2.cvtColor(clean_rgb, cv2.COLOR_RGB2GRAY))


def test_grain_is_measured_and_smoothed_but_clean_pages_are_untouched():
    noisy = gray_of(dev_path("noise"))
    sigma = steps.noise_sigma(noisy)
    assert sigma > 15
    assert steps.noise_sigma(steps.denoise(noisy, sigma)) < 0.5 * sigma

    clean = gray_of(dev_path("clean", layout="B"))
    clean_sigma = steps.noise_sigma(clean)
    assert clean_sigma < steps.NOISE_SIGMA_MIN
    assert steps.denoise(clean, clean_sigma) is clean


def test_faded_print_is_stretched_to_black():
    flat, contrast = steps.flatten_lighting(gray_of(dev_path("low_contrast")))
    assert contrast < 200  # the original was faded
    assert np.percentile(flat, 1) < 60  # and the ink is dark again


def test_uneven_lighting_is_evened_out():
    page = gray_of(dev_path("clean", layout="B")).astype(np.float32)
    shade = np.linspace(0.55, 1.0, page.shape[1], dtype=np.float32)[None, :]
    flat, _ = steps.flatten_lighting(np.clip(page * shade, 0, 255).astype(np.uint8))
    left, right = np.median(flat[:, :120]), np.median(flat[:, -120:])
    assert abs(float(left) - float(right)) < 12  # was about 115 levels apart before


# ---- orientation and tilt -------------------------------------------------------------------------


@pytest.mark.parametrize("tilt", [-5.0, -2.0, 3.5, 6.0])
def test_known_tilts_are_measured_and_removed(tilt):
    page = Image.fromarray(gray_of(dev_path("clean", layout="B")))
    tilted = np.asarray(page.rotate(tilt, expand=True, fillcolor=255, resample=Image.Resampling.BICUBIC))
    assert steps.estimate_skew(tilted) == pytest.approx(tilt, abs=0.6)
    assert abs(steps.estimate_skew(steps.rotate_expand(tilted, -tilt))) < 0.5


def sideways(k):
    page = Image.fromarray(gray_of(dev_path("clean", layout="B")))
    return np.asarray(page.rotate(90 * k, expand=True, fillcolor=255))


@needs_tesseract
@pytest.mark.parametrize("k", [0, 1, 2, 3])
def test_every_quarter_turn_is_recognised(k):
    assert steps.detect_quarter_turns(sideways(k)) == (4 - k) % 4  # counter-clockwise turns that restore it


@needs_tesseract
@pytest.mark.parametrize("k, expected", [(0, 0), (1, 3), (3, 1)])
def test_a_sideways_page_is_still_turned_when_the_orientation_detector_is_unsure(monkeypatch, k, expected):
    monkeypatch.setattr(steps, "_osd_turns", lambda gray: None)
    assert steps.detect_quarter_turns(sideways(k)) == expected


@needs_tesseract
def test_an_upside_down_page_is_left_alone_when_the_detector_is_unsure(monkeypatch):
    monkeypatch.setattr(steps, "_osd_turns", lambda gray: None)  # known limit: 180 degrees needs the detector
    assert steps.detect_quarter_turns(sideways(2)) == 0


# ---- lines and blots ------------------------------------------------------------------------------


def test_table_lines_are_erased_but_text_is_kept():
    flat, _ = steps.flatten_lighting(gray_of(dev_path("clean", layout="A")))
    erased, fraction = steps.remove_lines(flat)
    assert fraction > 0.01
    length = steps.line_length(flat.shape[1])
    ink_after = (erased < steps.LINE_INK_LEVEL).astype(np.uint8)
    long_runs = cv2.morphologyEx(ink_after, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (length, 1)))
    assert long_runs.sum() == 0  # no long horizontal line is left
    assert np.array_equal(flat[260:530], erased[260:530])  # the student-details block has no lines and is untouched


def test_a_solid_blot_is_reported_and_clean_cards_report_none():
    assert len(cleaned("obscured_field").notes.dark_blobs) == 1
    assert cleaned("clean", layout="A").notes.dark_blobs == []
    assert cleaned("clean", layout="B").notes.dark_blobs == []


# ---- the whole stage --------------------------------------------------------------------------------


def test_the_notes_describe_what_was_found_on_each_kind_of_card():
    assert cleaned("rotated_90").notes.quarter_turns == 1
    assert 2.5 <= abs(cleaned("skew").notes.skew_degrees) <= 7.0
    assert cleaned("photo").notes.page_cropped
    assert cleaned("stamp").notes.coloured_ink_fraction >= 0.003
    assert cleaned("noise").notes.noise_sigma > 15
    assert cleaned("low_contrast").notes.contrast < 200
    plain = cleaned("clean", layout="A").notes
    assert (plain.quarter_turns, plain.page_cropped, plain.sharpen_amount) == (0, False, 0.0)
    assert plain.line_pixel_fraction > 0.01  # the gridded layout had its table lines erased


@needs_tesseract
def test_a_blurry_page_is_sharpened_by_a_strength_chosen_for_it():
    assert cleaned("blur").notes.sharpen_amount in steps.SHARPEN_AMOUNTS


def test_the_result_is_a_repeatable_grey_page_of_the_standard_width():
    first, second = cleaned("clean", layout="B"), clean_file(dev_path("clean", layout="B"))
    assert first.image.mode == "L"
    assert first.image.width == TARGET_WIDTH
    assert first.image.tobytes() == second.image.tobytes()


def test_notes_can_be_saved_as_json():
    notes = cleaned("obscured_field").notes.to_dict()
    assert json.loads(json.dumps(notes)) == notes


@needs_tesseract
@pytest.mark.parametrize("tags, layout, minimum_gain", [(("clean",), "A", 0.4), (("rotated_90",), "A", 0.8)])
def test_cleaning_really_helps_the_reader_on_the_cards_it_was_built_for(tags, layout, minimum_gain):
    label = dev_label(*tags, layout=layout)
    raw = card_accuracy(label, SAMPLES_DIR / label.image)
    after = card_accuracy(label, cleaned(*tags, layout=layout).image)
    assert after >= raw + minimum_gain
