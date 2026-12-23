"""The individual cleaning steps of Stage 1.

Plain-English logic: a scan can go wrong in many independent ways, so each fix is its own small function that
takes and returns a plain 8-bit NumPy image and can be tested alone. In the order the pipeline applies them:

  crop_page             a phone photo shows the card on a desk: find the card's four corners and flatten it.
  suppress_ink          stamps and pen marks are coloured, printed text is not: paint over strongly coloured pixels.
  noise_sigma, denoise  measure the grain; if there is a lot, smooth it away.
  flatten_lighting      divide out uneven lighting so the paper is evenly white, and stretch faded print to black.
  detect_quarter_turns  a page scanned sideways or upside down is turned upright (Tesseract's orientation detector
                        when it is confident, otherwise a text-direction test).
  estimate_skew, rotate_expand   measure a few degrees of tilt and rotate it back.
  remove_lines          table rules confuse OCR (Tesseract skipped whole columns), so erase long straight lines.
  sharpen_for_ocr       a blurry page gets its edges boosted, by the strength Tesseract reads best.
  rescale               text needs enough pixels per letter, so small scans are enlarged.
  find_dark_blobs       large solid dark patches are ink blots. Nothing can be read there, so they are only reported.

Limits worth knowing: ink is removed by colour, so black ink is not; an upside-down page is only fixed when the
orientation detector is confident; a blot is reported, never repaired.
"""
from __future__ import annotations

from typing import List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image

Box = Tuple[int, int, int, int]

# Thresholds. They were chosen by looking at the dev split only (see docs/DECISIONS.md).
NOISE_SIGMA_MIN = 6.0  # above this the page is grainy enough to smooth
INK_CHROMA_MIN = 45  # a pixel this colourful is ink, not printed text (text is grey)
INK_FRACTION_MIN = 0.0003  # fewer coloured pixels than this and we leave the page alone
OSD_CONFIDENCE_MIN = 2.0  # below this the orientation detector's answer is not trusted
LINE_INK_LEVEL = 170  # darker than this counts as ink when looking for table lines
BLUR_SHARPNESS_MAX = 120.0  # a flat-lit page sharper than this is left alone


def _odd(value: int) -> int:
    return value if value % 2 == 1 else value + 1


# ---- photos -------------------------------------------------------------------------------------


def looks_like_a_photo(gray: np.ndarray) -> bool:
    """A flat scan has paper all the way to the edge; a photo has a darker desk around the card."""
    height, width = gray.shape
    band_y, band_x = max(1, int(0.03 * height)), max(1, int(0.03 * width))
    border = np.concatenate([gray[:band_y].ravel(), gray[-band_y:].ravel(), gray[:, :band_x].ravel(), gray[:, -band_x:].ravel()])
    centre = gray[height // 4 : 3 * height // 4, width // 4 : 3 * width // 4]
    return float(np.median(border)) < 0.8 * float(np.median(centre))


def _order_corners(points: np.ndarray) -> np.ndarray:
    """Top-left, top-right, bottom-right, bottom-left."""
    sums = points.sum(axis=1)
    differences = np.diff(points, axis=1).ravel()
    return np.array(
        [points[np.argmin(sums)], points[np.argmin(differences)], points[np.argmax(sums)], points[np.argmax(differences)]],
        dtype=np.float32,
    )


def crop_page(rgb: np.ndarray) -> Tuple[np.ndarray, bool]:
    """If the picture is a photo of a card on a desk, cut the card out and flatten its perspective."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    if not looks_like_a_photo(gray):
        return rgb, False
    height, width = gray.shape
    blurred = cv2.GaussianBlur(gray, (0, 0), 5)
    _, mask = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (25, 25)))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return rgb, False
    page = max(contours, key=cv2.contourArea)
    if cv2.contourArea(page) < 0.3 * height * width:
        return rgb, False
    approximate = cv2.approxPolyDP(page, 0.02 * cv2.arcLength(page, True), True)
    if len(approximate) == 4:
        corners = approximate.reshape(-1, 2).astype(np.float32)
    else:
        corners = cv2.boxPoints(cv2.minAreaRect(page)).astype(np.float32)
    top_left, top_right, bottom_right, bottom_left = _order_corners(corners)
    out_width = int(round(max(np.linalg.norm(bottom_right - bottom_left), np.linalg.norm(top_right - top_left))))
    out_height = int(round(max(np.linalg.norm(top_right - bottom_right), np.linalg.norm(top_left - bottom_left))))
    target = np.array([[0, 0], [out_width - 1, 0], [out_width - 1, out_height - 1], [0, out_height - 1]], dtype=np.float32)
    matrix = cv2.getPerspectiveTransform(np.array([top_left, top_right, bottom_right, bottom_left], dtype=np.float32), target)
    flat = cv2.warpPerspective(rgb, matrix, (out_width, out_height), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    inset = max(1, int(0.008 * min(out_width, out_height)))  # trim the card's edge shadow
    return flat[inset:-inset, inset:-inset], True


# ---- ink, noise, lighting -------------------------------------------------------------------------


def suppress_ink(rgb: np.ndarray) -> Tuple[np.ndarray, float]:
    """Grey-scale the page, painting over strongly coloured pixels (stamps, blue or purple pen).

    Returns the grey image and the fraction of pixels that were coloured ink.
    """
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    chroma = rgb.max(axis=2).astype(np.int16) - rgb.min(axis=2).astype(np.int16)
    mask = (chroma > INK_CHROMA_MIN).astype(np.uint8)
    fraction = float(mask.mean())
    if fraction < INK_FRACTION_MIN:
        return gray, fraction
    mask = cv2.dilate(mask, np.ones((7, 7), np.uint8)) * 255  # generous: leftover fringe confuses OCR
    return cv2.inpaint(gray, mask, 3, cv2.INPAINT_TELEA), fraction


def noise_sigma(gray: np.ndarray) -> float:
    """Estimate the grain (standard deviation of the noise) with Immerkaer's fast method."""
    kernel = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], dtype=np.float32)
    filtered = cv2.filter2D(gray.astype(np.float32), -1, kernel)
    height, width = gray.shape
    return float(np.sqrt(np.pi / 2.0) / (6.0 * (width - 2) * (height - 2)) * np.abs(filtered[1:-1, 1:-1]).sum())


def denoise(gray: np.ndarray, sigma: float) -> np.ndarray:
    """Smooth grain away. Pages that are already clean are returned untouched."""
    if sigma < NOISE_SIGMA_MIN:
        return gray
    despeckled = cv2.medianBlur(gray, 3)  # removes single black and white dots
    return cv2.fastNlMeansDenoising(despeckled, None, float(min(30.0, 0.6 * sigma)), 7, 21)


def flatten_lighting(gray: np.ndarray) -> Tuple[np.ndarray, float]:
    """Make the paper evenly white. Returns the flattened page and the contrast it had (paper minus ink level)."""
    height, width = gray.shape
    small = cv2.resize(gray, (max(1, width // 4), max(1, height // 4)), interpolation=cv2.INTER_AREA)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (41, 41))  # about 160 px at full size: bigger than any blot
    background = cv2.GaussianBlur(cv2.morphologyEx(small, cv2.MORPH_CLOSE, kernel), (0, 0), 8)
    background = cv2.resize(background, (width, height), interpolation=cv2.INTER_LINEAR)
    flat = cv2.divide(gray, np.maximum(background, 1), scale=255)
    ink_level = float(np.percentile(flat, 1))
    contrast = 255.0 - ink_level
    if contrast < 200.0:  # faded print: stretch the ink to black
        stretched = (flat.astype(np.float32) - ink_level) * (255.0 / max(contrast, 1.0))
        flat = np.clip(stretched, 0, 255).astype(np.uint8)
    return flat, contrast


# ---- orientation and tilt ----------------------------------------------------------------------------


def _osd_turns(gray: np.ndarray) -> Optional[int]:
    """Counter-clockwise quarter turns according to Tesseract's orientation detector, or None if unsure."""
    try:
        import pytesseract

        from nebula.tesseract import configure

        configure()
        osd = pytesseract.image_to_osd(Image.fromarray(gray), config="--psm 0", output_type=pytesseract.Output.DICT)
        if float(osd["orientation_conf"]) < OSD_CONFIDENCE_MIN:
            return None
        return ((360 - int(osd["rotate"])) // 90) % 4  # OSD says how far to turn clockwise
    except Exception:
        return None


def text_direction_ratio(gray: np.ndarray) -> float:
    """How much more the ink bunches into rows than into columns. Well above 1 for an upright page."""
    height, width = gray.shape
    small = cv2.resize(gray, (800, max(1, int(height * 800 / width))), interpolation=cv2.INTER_AREA)
    ink = (cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1] > 0).astype(np.float64)
    rows, columns = ink.sum(axis=1), ink.sum(axis=0)

    def spread(profile: np.ndarray) -> float:
        return float(np.var(profile) / max(np.mean(profile), 1e-9) ** 2)

    return spread(rows) / max(spread(columns), 1e-9)


def _ocr_confidence(gray: np.ndarray) -> float:
    """Average Tesseract confidence over the words it finds. Higher means the page is the right way up."""
    import pytesseract

    from nebula.tesseract import configure

    configure()
    height, width = gray.shape
    small = cv2.resize(gray, (1000, max(1, int(height * 1000 / width))), interpolation=cv2.INTER_AREA)
    data = pytesseract.image_to_data(Image.fromarray(small), config="--psm 6", output_type=pytesseract.Output.DICT)
    scores = [float(conf) for conf, text in zip(data["conf"], data["text"]) if float(conf) >= 0 and len(text.strip()) >= 3]
    return float(np.mean(scores)) if scores else 0.0


def detect_quarter_turns(gray: np.ndarray) -> int:
    """How many counter-clockwise quarter turns bring the page upright (0 to 3)."""
    turns = _osd_turns(gray)
    if turns is not None:
        return turns
    if text_direction_ratio(gray) >= 0.5:
        return 0  # text runs along the rows: assume upright
    try:  # sideways, but which way? Let Tesseract's confidence decide.
        return 1 if _ocr_confidence(np.rot90(gray, 1)) >= _ocr_confidence(np.rot90(gray, 3)) else 3
    except Exception:
        return 0


def estimate_skew(gray: np.ndarray) -> float:
    """The page's tilt in degrees (positive = turned counter-clockwise), searched between -10 and +10."""
    height, width = gray.shape
    small = cv2.resize(gray, (600, max(1, int(height * 600 / width))), interpolation=cv2.INTER_AREA)
    ink = (small < LINE_INK_LEVEL).astype(np.uint8) * 255
    small_height, small_width = ink.shape
    centre = (small_width / 2.0, small_height / 2.0)

    def score(angle: float) -> float:
        matrix = cv2.getRotationMatrix2D(centre, angle, 1.0)
        rotated = cv2.warpAffine(ink, matrix, (small_width, small_height), flags=cv2.INTER_NEAREST)
        profile = rotated.sum(axis=1, dtype=np.float64) / 255.0
        return float(np.sum(np.diff(profile) ** 2))  # sharpest row structure = straightest text lines

    coarse = max(np.arange(-10.0, 10.01, 1.0), key=score)
    fine = max(np.arange(coarse - 1.0, coarse + 1.001, 0.1), key=score)
    return float(-round(float(fine), 2))  # the tilt is the opposite of the rotation that straightens it


def rotate_expand(gray: np.ndarray, angle: float) -> np.ndarray:
    """Rotate counter-clockwise by `angle` degrees, enlarging the canvas so nothing is cut off."""
    height, width = gray.shape
    matrix = cv2.getRotationMatrix2D((width / 2.0, height / 2.0), angle, 1.0)
    cosine, sine = abs(matrix[0, 0]), abs(matrix[0, 1])
    new_width, new_height = int(height * sine + width * cosine), int(height * cosine + width * sine)
    matrix[0, 2] += new_width / 2.0 - width / 2.0
    matrix[1, 2] += new_height / 2.0 - height / 2.0
    return cv2.warpAffine(gray, matrix, (new_width, new_height), flags=cv2.INTER_CUBIC, borderValue=255)


# ---- lines, blur, size, blots --------------------------------------------------------------------------


def line_length(width: int) -> int:
    """How long a straight run of ink must be to count as a table rule: a twelfth of the page width.

    Table rules are 400 to 1000 pixels long. Letters are far shorter, but after strong sharpening the bars of
    neighbouring capitals can line up into a run of 50 or 60 pixels, so the limit must stay well above that.
    """
    return max(40, width // 12)


def remove_lines(gray: np.ndarray) -> Tuple[np.ndarray, float]:
    """Erase long horizontal and vertical lines (table rules). Returns the page and the fraction erased."""
    height, width = gray.shape
    ink = (gray < LINE_INK_LEVEL).astype(np.uint8) * 255
    length = line_length(width)
    horizontal = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (length, 1)))
    vertical = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, length)))
    lines = cv2.bitwise_or(horizontal, vertical)
    # A solid blot is made of long horizontal runs too, but unlike a rule it is thick. Leave thick regions alone,
    # so a blot stays visible as evidence that the field underneath cannot be read.
    solid = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    lines[cv2.dilate(solid, np.ones((5, 5), np.uint8)) > 0] = 0
    lines = cv2.dilate(lines, np.ones((3, 3), np.uint8))
    cleaned = gray.copy()
    cleaned[lines > 0] = 255
    return cleaned, float((lines > 0).mean())


def sharpness_of(gray: np.ndarray) -> float:
    """Variance of the Laplacian at a standard page width: small means blurry."""
    height, width = gray.shape
    standard = cv2.resize(gray, (1240, max(1, int(round(height * 1240 / width)))), interpolation=cv2.INTER_AREA)
    return float(cv2.Laplacian(standard, cv2.CV_64F).var())


def unsharp(gray: np.ndarray, amount: float = 2.0, sigma: float = 2.0) -> np.ndarray:
    """Boost edges by subtracting a blurred copy."""
    blurred = cv2.GaussianBlur(gray, (0, 0), sigma)
    return cv2.addWeighted(gray, 1.0 + amount, blurred, -amount, 0)


SHARPEN_AMOUNTS = (2.0, 4.0, 6.0, 8.0, 10.0)


def sharpen_for_ocr(gray: np.ndarray) -> Tuple[np.ndarray, float]:
    """Sharpen a blurry page. Returns the page and the strength used.

    The strength is chosen per page: try several and keep the one Tesseract reads most confidently, because too
    little sharpening leaves the blur and too much adds halos that hurt just as much. If Tesseract cannot be run,
    a middle strength is used.
    """

    def candidate(amount: float) -> np.ndarray:
        return unsharp(gray, amount, 1.5)

    try:
        best = max(SHARPEN_AMOUNTS, key=lambda amount: _ocr_confidence(remove_lines(candidate(amount))[0]))
    except Exception:
        best = 6.0
    return candidate(best), best


def rescale(gray: np.ndarray, target_width: int) -> Tuple[np.ndarray, float]:
    """Resize so the page is target_width pixels wide. Returns the page and the scale factor used."""
    height, width = gray.shape
    scale = target_width / float(width)
    if abs(scale - 1.0) < 0.02:
        return gray, 1.0
    interpolation = cv2.INTER_CUBIC if scale > 1.0 else cv2.INTER_AREA
    return cv2.resize(gray, (target_width, int(round(height * scale))), interpolation=interpolation), scale


def find_dark_blobs(gray: np.ndarray) -> List[Box]:
    """Boxes (left, top, right, bottom) of large solid dark patches, such as an ink blot over a field."""
    height, width = gray.shape
    dark = (gray < 70).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
    boxes: List[Box] = []
    for index in range(1, count):
        x, y, box_width, box_height, area = (int(value) for value in stats[index])
        solid = area / float(box_width * box_height) >= 0.45
        if area >= 0.0007 * height * width and solid and box_width >= 0.02 * width and box_height >= 0.008 * height:
            boxes.append((x, y, x + box_width, y + box_height))
    return boxes
