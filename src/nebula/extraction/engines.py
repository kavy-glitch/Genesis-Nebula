"""The two independent OCR readers, both reduced to the same form: words with a position and a confidence.

Plain-English logic: confidence needs a second opinion. Tesseract and RapidOCR (which runs PaddleOCR's models through
ONNX Runtime) are built differently and make different mistakes, so where they agree a value is much more likely to be
right, and where they disagree we have found a likely mistake. RapidOCR is used instead of the PaddlePaddle framework
because it installs with pip on macOS and Windows and ships its models inside the package, so it also works offline.
Both engines give back phrases or words with boxes; here each is split into single words, so one parser can read both.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from typing import List, Tuple

import numpy as np
from PIL import Image

Box = Tuple[int, int, int, int]  # left, top, right, bottom, in the cleaned image's pixels


@dataclass(frozen=True)
class Word:
    text: str
    box: Box
    confidence: float  # 0 to 1, exactly as the engine reports it (not calibrated)


def read_tesseract(image: Image.Image, psm: int = 6) -> List[Word]:
    """Tesseract's words, with its own per-word confidence."""
    import pytesseract

    from nebula.tesseract import configure

    configure()
    data = pytesseract.image_to_data(
        image.convert("RGB"), lang="eng", config=f"--psm {psm}", output_type=pytesseract.Output.DICT
    )
    words: List[Word] = []
    for text, conf, left, top, width, height in zip(
        data["text"], data["conf"], data["left"], data["top"], data["width"], data["height"]
    ):
        text = str(text).strip()
        if text and float(conf) >= 0:
            words.append(Word(text, (int(left), int(top), int(left + width), int(top + height)), min(1.0, float(conf) / 100.0)))
    return words


@lru_cache(maxsize=1)
def _rapidocr():
    from rapidocr import RapidOCR

    logging.getLogger("RapidOCR").setLevel(logging.ERROR)  # it logs every model load at INFO level
    return RapidOCR(params={"Global.log_level": "error"})


def split_segment(text: str, box: Box, score: float) -> List[Word]:
    """Cut a phrase into words. Each word gets its share of the phrase's box, by character position."""
    text = unicodedata.normalize("NFKC", text)  # turns a full-width colon into a normal one, and so on
    left, top, right, bottom = box
    total = max(len(text), 1)
    words = []
    for match in re.finditer(r"\S+", text):
        word_left = left + (right - left) * match.start() / total
        word_right = left + (right - left) * match.end() / total
        words.append(Word(match.group(), (int(word_left), int(top), int(word_right), int(bottom)), float(score)))
    return words


def read_rapidocr(image: Image.Image) -> List[Word]:
    """RapidOCR's phrases split into words; every word carries its phrase's score."""
    result = _rapidocr()(np.asarray(image.convert("RGB")), use_cls=False)  # the page is already upright
    if result.txts is None:
        return []
    words: List[Word] = []
    for polygon, text, score in zip(result.boxes, result.txts, result.scores):
        xs, ys = polygon[:, 0], polygon[:, 1]
        words.extend(split_segment(str(text), (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())), float(score)))
    return words
