"""Turns a clean rendered card into a hard test case.

Plain-English logic: each tag in a sample's recipe switches on one kind of damage. Damage that needs to know
where a field sits (a stamp, pen marks, an ink blot over a field) is applied first, on the flat page, using
the field positions the renderer reported. Then come the geometric problems (a tilted page, a page scanned
sideways, a phone photo taken at an angle), then the picture-quality problems (faded print, blur, low
resolution, noise). Every random choice comes from the sample's own seed, so the same recipe always gives
the same picture. The handwriting-like marks are simple pen strokes, not real handwriting: reading real
handwriting is out of scope.
"""
from __future__ import annotations

import random
from typing import Dict, Iterable, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from nebula.dataset.render import PAPER, load_font

Box = Tuple[int, int, int, int]
DESK = (118, 92, 66)


def _obscure(image: Image.Image, boxes: Dict[str, Box], keys: Iterable[str], rng: random.Random) -> Image.Image:
    """An opaque ink blot over each named field, so its value cannot be read at all."""
    draw = ImageDraw.Draw(image)
    for key in keys:
        left, top, right, bottom = boxes[key]
        pad = 12
        l, t, r, b = left - pad, top - pad, right + pad, bottom + pad
        outline = [(l, t), ((l + r) / 2, t - 5), (r, t), (r + 6, (t + b) / 2), (r, b), ((l + r) / 2, b + 5), (l, b), (l - 6, (t + b) / 2)]
        draw.polygon([(x + rng.uniform(-5, 5), y + rng.uniform(-4, 4)) for x, y in outline], fill=(28, 28, 28))
    return image


def _stamp(image: Image.Image, boxes: Dict[str, Box], rng: random.Random) -> Image.Image:
    """A semi-transparent round office stamp over the SGPA/CGPA area, so some text is partly covered."""
    left, top, right, bottom = boxes["sgpa"]
    radius = 120
    centre_x = min(right + 70, image.width - radius - 20)
    centre_y = (top + bottom) // 2 + 10
    ink = (70, 55, 175, 175)
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.ellipse((centre_x - radius, centre_y - radius, centre_x + radius, centre_y + radius), outline=ink, width=6)
    draw.ellipse((centre_x - radius + 16, centre_y - radius + 16, centre_x + radius - 16, centre_y + radius - 16), outline=ink, width=3)
    font = load_font("sans-bold", 24)
    for line_number, line in enumerate(("EXAMINATION", "SECTION", "VERIFIED")):
        draw.text((centre_x, centre_y - 30 + line_number * 30), line, font=font, fill=ink, anchor="mm")
    overlay = overlay.rotate(rng.uniform(-20, 20), center=(centre_x, centre_y), resample=Image.Resampling.BICUBIC)
    return Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")


def _wobbly_circle(draw: ImageDraw.ImageDraw, centre, radius_x: float, radius_y: float, ink, rng: random.Random) -> None:
    points = []
    for angle in np.linspace(0, 2 * np.pi * 1.08, 48):
        wobble = rng.uniform(-3, 3)
        points.append((float(centre[0] + (radius_x + wobble) * np.cos(angle)), float(centre[1] + (radius_y + wobble) * np.sin(angle))))
    draw.line(points, fill=ink, width=4, joint="curve")


def _pen_marks(image: Image.Image, boxes: Dict[str, Box], rng: random.Random) -> Image.Image:
    """A pen circle round the SGPA, a tick beside one grade, and a scribble in the right margin."""
    draw = ImageDraw.Draw(image)
    ink = (25, 35, 130)

    left, top, right, bottom = boxes["sgpa"]
    _wobbly_circle(draw, ((left + right) / 2, (top + bottom) / 2), (right - left) / 2 + 24, (bottom - top) / 2 + 16, ink, rng)

    rows = 1 + max(int(key[len("courses["):key.index("]")]) for key in boxes if key.startswith("courses["))
    left, top, right, bottom = boxes[f"courses[{rng.randrange(rows)}].grade"]
    x, y = right + 50, (top + bottom) / 2
    draw.line([(x - 14, y), (x - 5, y + 13), (x + 16, y - 15)], fill=ink, width=4, joint="curve")

    x, y = image.width - 90, rng.uniform(300, 800)
    points = [(x, y)]
    for _ in range(26):
        x += rng.uniform(-22, 22)
        y += rng.uniform(4, 16)
        points.append((min(max(x, image.width - 150), image.width - 20), y))
    draw.line(points, fill=ink, width=3, joint="curve")
    return image


def _skew(image: Image.Image, rng: random.Random) -> Image.Image:
    """The page is scanned a few degrees crooked."""
    angle = rng.choice((-1, 1)) * rng.uniform(3.0, 6.0)
    return image.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=PAPER)


def _low_contrast(image: Image.Image) -> Image.Image:
    """Faded print: black text becomes light grey."""
    array = np.asarray(image.convert("RGB")).astype(np.float32)
    array = 255 - (255 - array) * 0.35
    return Image.fromarray(array.clip(0, 255).astype(np.uint8))


def _low_res(image: Image.Image, scale: float = 0.55) -> Image.Image:
    """A low-resolution scan: the page is simply smaller, so the text has fewer pixels."""
    return image.resize((int(image.width * scale), int(image.height * scale)), Image.Resampling.BILINEAR)


def _noise(image: Image.Image, nrng: np.random.Generator) -> Image.Image:
    """Grain plus black and white speckles, like a dirty scanner or an old photocopy."""
    array = np.asarray(image.convert("RGB")).astype(np.float32)
    height, width = array.shape[:2]
    array += nrng.normal(0, 22, (height, width))[..., None]
    speckle = nrng.random((height, width))
    array[speckle < 0.008] = 0
    array[speckle > 0.992] = 255
    return Image.fromarray(array.clip(0, 255).astype(np.uint8))


def _perspective_coeffs(output_points: Sequence[Tuple[float, float]], input_points: Sequence[Tuple[float, float]]):
    """Coefficients for Pillow's PERSPECTIVE transform (maps output pixels back to input pixels)."""
    matrix = []
    for (x, y), (u, v) in zip(output_points, input_points):
        matrix.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        matrix.append([0, 0, 0, x, y, 1, -v * x, -v * y])
    target = [value for point in input_points for value in point]
    return np.linalg.solve(np.array(matrix, dtype=np.float64), np.array(target, dtype=np.float64)).tolist()


def _photo(image: Image.Image, rng: random.Random, nrng: np.random.Generator) -> Image.Image:
    """A phone photo: card on a desk, viewed at an angle, uneven lighting, grain, a little blur."""
    pad = int(0.08 * image.width)
    canvas = Image.new("RGB", (image.width + 2 * pad, image.height + 2 * pad), DESK)
    canvas.paste(image, (pad, pad))
    width, height = canvas.size
    corners = [(0, 0), (width, 0), (width, height), (0, height)]
    moved = [(x + rng.uniform(-0.03, 0.03) * width, y + rng.uniform(-0.03, 0.03) * height) for x, y in corners]
    canvas = canvas.transform(
        (width, height), Image.Transform.PERSPECTIVE, _perspective_coeffs(moved, corners), Image.Resampling.BICUBIC, fillcolor=DESK
    )
    array = np.asarray(canvas).astype(np.float32)
    across = np.linspace(rng.uniform(0.78, 0.92), rng.uniform(0.98, 1.06), width)
    down = np.linspace(rng.uniform(0.90, 1.00), rng.uniform(0.86, 1.04), height)
    array *= (down[:, None] * across[None, :])[..., None]
    array += nrng.normal(0, 5, (height, width))[..., None]
    photo = Image.fromarray(array.clip(0, 255).astype(np.uint8))
    return photo.filter(ImageFilter.GaussianBlur(0.9))


def degrade(
    image: Image.Image,
    boxes: Dict[str, Box],
    tags: Sequence[str],
    obscure_keys: Sequence[str],
    seed: int,
) -> Tuple[Image.Image, str]:
    """Apply the damage named by the tags. Returns the damaged picture and its file extension."""
    active = set(tags)
    rng = random.Random(seed)
    nrng = np.random.default_rng(seed)
    result = image.copy()

    if obscure_keys:
        result = _obscure(result, boxes, obscure_keys, rng)
    if "stamp" in active:
        result = _stamp(result, boxes, rng)
    if "pen_marks" in active:
        result = _pen_marks(result, boxes, rng)

    if "skew" in active:
        result = _skew(result, rng)
    if "rotated_90" in active:
        result = result.rotate(-90, expand=True, fillcolor=PAPER)  # a clockwise quarter turn

    if "low_contrast" in active:
        result = _low_contrast(result)
    if "photo" in active:
        result = _photo(result, rng, nrng)
    if "blur" in active:
        result = result.filter(ImageFilter.GaussianBlur(2.2))
    if "low_res" in active:
        result = _low_res(result)
    if "noise" in active:
        result = _noise(result, nrng)

    extension = "jpg" if active & {"photo", "noise"} else "png"  # noisy pictures are far smaller as JPEG
    return result, extension
