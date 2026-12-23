"""Stage 1, CLEAN: a scanned image goes in; a cleaned grey-scale image plus quality notes comes out.

Plain-English logic: the pipeline runs the steps in steps.py in a fixed order (see that file for what each one
does) and keeps a note of what it found and did. The notes are part of the stage's contract, not a by-product:
later stages can use them as signals (a page that needed heavy denoising, or one with an ink blot, deserves less
trust), and the review app can show them to a human. The cleaned image is grey-scale with an evenly white page,
no table lines, no coloured ink, upright and straight. Binarising is left to the OCR engines.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple, Union

import numpy as np
from PIL import Image, ImageOps

from nebula.cleaning import steps

TARGET_WIDTH = 1600  # pixels; chosen on the dev split (see docs/DECISIONS.md)
MIN_SKEW_TO_CORRECT = 0.3  # degrees


@dataclass
class CleaningNotes:
    """What Stage 1 found and did. All positions are in the cleaned image's own pixels."""

    page_cropped: bool  # a photo: the card was cut out of its background
    coloured_ink_fraction: float  # share of pixels that were stamp or pen ink
    noise_sigma: float  # grain level before smoothing
    contrast: float  # paper level minus ink level before stretching (about 230 is normal)
    quarter_turns: int  # counter-clockwise quarter turns applied to bring the page upright
    skew_degrees: float  # tilt that was found (positive = counter-clockwise) and removed
    sharpness: float  # edge sharpness before any boost (small means blurry)
    sharpen_amount: float  # strength of the sharpening that was applied (0 = none)
    line_pixel_fraction: float  # share of pixels erased as table lines
    scale: float  # resize factor applied at the end
    dark_blobs: List[Tuple[int, int, int, int]]  # solid dark patches, e.g. an ink blot over a field

    def to_dict(self) -> dict:
        return {
            "page_cropped": self.page_cropped,
            "coloured_ink_fraction": round(self.coloured_ink_fraction, 5),
            "noise_sigma": round(self.noise_sigma, 2),
            "contrast": round(self.contrast, 1),
            "quarter_turns": self.quarter_turns,
            "skew_degrees": round(self.skew_degrees, 2),
            "sharpness": round(self.sharpness, 1),
            "sharpen_amount": self.sharpen_amount,
            "line_pixel_fraction": round(self.line_pixel_fraction, 5),
            "scale": round(self.scale, 3),
            "dark_blobs": [list(box) for box in self.dark_blobs],
        }


@dataclass
class CleaningResult:
    image: Image.Image  # grey-scale ("L")
    notes: CleaningNotes


def clean_array(rgb: np.ndarray) -> CleaningResult:
    """Clean one page given as an RGB array."""
    rgb, page_cropped = steps.crop_page(rgb)
    gray, ink_fraction = steps.suppress_ink(rgb)
    sigma = steps.noise_sigma(gray)
    gray = steps.denoise(gray, sigma)
    gray, contrast = steps.flatten_lighting(gray)

    turns = steps.detect_quarter_turns(gray)
    if turns:
        gray = np.ascontiguousarray(np.rot90(gray, turns))
    skew = steps.estimate_skew(gray)
    if abs(skew) >= MIN_SKEW_TO_CORRECT:
        gray = steps.rotate_expand(gray, -skew)

    sharpness = steps.sharpness_of(gray)
    sharpen_amount = 0.0
    if sharpness < steps.BLUR_SHARPNESS_MAX:  # sharpen first: blurred table lines are too faint to find
        gray, sharpen_amount = steps.sharpen_for_ocr(gray)
    gray, line_fraction = steps.remove_lines(gray)
    gray, scale = steps.rescale(gray, TARGET_WIDTH)

    notes = CleaningNotes(
        page_cropped=page_cropped,
        coloured_ink_fraction=ink_fraction,
        noise_sigma=sigma,
        contrast=contrast,
        quarter_turns=turns,
        skew_degrees=skew,
        sharpness=sharpness,
        sharpen_amount=sharpen_amount,
        line_pixel_fraction=line_fraction,
        scale=scale,
        dark_blobs=steps.find_dark_blobs(gray),
    )
    return CleaningResult(Image.fromarray(gray), notes)


def clean_image(image: Image.Image) -> CleaningResult:
    """Clean one page given as a PIL image."""
    rgb = np.asarray(ImageOps.exif_transpose(image).convert("RGB"))
    return clean_array(rgb)


def clean_file(path: Union[str, Path]) -> CleaningResult:
    """Clean one page given as an image file (PNG or JPEG)."""
    with Image.open(path) as image:
        return clean_image(image)
