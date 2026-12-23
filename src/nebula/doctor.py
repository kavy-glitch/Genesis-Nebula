"""Checks that this computer can run the project:  python -m nebula.doctor

Plain-English logic: most "it does not work on my laptop" problems are the same few things: the wrong
Python version, a missing package, or the Tesseract program not being installed or not being found. This
command checks each one and says what to fix. It also runs a tiny end-to-end test (draw some text with the
bundled font, read it back with Tesseract), so a pass means the whole chain works on this machine. Run it on
every team member's computer, macOS and Windows alike.
"""
from __future__ import annotations

import platform
import sys
from importlib import import_module
from importlib.metadata import PackageNotFoundError, version
from typing import List, Tuple

from nebula import tesseract
from nebula.paths import FONTS_DIR, LABELS_DIR, SAMPLES_DIR

Check = Tuple[str, bool, str]  # (name, passed, detail)

PACKAGES = (
    ("pydantic", "pydantic"),
    ("PyYAML", "yaml"),
    ("Pillow", "PIL"),
    ("numpy", "numpy"),
    ("pytesseract", "pytesseract"),
    ("opencv-python-headless", "cv2"),
    ("rapidocr", "rapidocr"),
    ("onnxruntime", "onnxruntime"),
)
FONT_FILES = ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSerif.ttf", "DejaVuSerif-Bold.ttf")


def check_python() -> Check:
    detail = f"{platform.python_version()} on {platform.system()} {platform.machine()}"
    ok = sys.version_info >= (3, 10)
    return ("Python 3.10 or newer", ok, detail if ok else detail + " (install Python 3.10 or newer)")


def check_packages() -> List[Check]:
    results: List[Check] = []
    for distribution, module in PACKAGES:
        try:
            import_module(module)
            results.append((f"package {distribution}", True, version(distribution)))
        except (ImportError, PackageNotFoundError):
            results.append((f"package {distribution}", False, "missing; run: pip install -r requirements.txt"))
    return results


def check_config() -> Check:
    try:
        from nebula.config import load_grading

        return ("grading config", True, f"{len(load_grading().grade_scale)} grades in config/grading.yaml")
    except Exception as error:  # report any problem instead of crashing the check
        return ("grading config", False, str(error))


def check_fonts() -> Check:
    missing = [name for name in FONT_FILES if not (FONTS_DIR / name).is_file()]
    return ("bundled fonts", not missing, "all found" if not missing else f"missing from assets/fonts: {missing}")


def check_tesseract() -> Check:
    path = tesseract.find_tesseract()
    if path is None:
        return ("Tesseract program", False, f"not found. {tesseract.install_hint()}")
    try:
        import pytesseract

        tesseract.configure()
        found_version = str(pytesseract.get_tesseract_version())
        languages = pytesseract.get_languages(config="")
    except Exception as error:
        return ("Tesseract program", False, f"found at {path} but could not be run: {error}")
    if "eng" not in languages:
        return ("Tesseract program", False, f"{found_version} at {path} has no English data (eng)")
    return ("Tesseract program", True, f"{found_version} at {path}")


def check_ocr_end_to_end() -> Check:
    try:
        import pytesseract
        from PIL import Image, ImageDraw, ImageFont

        tesseract.configure()
        font = ImageFont.truetype(str(FONTS_DIR / "DejaVuSans-Bold.ttf"), 64)
        image = Image.new("RGB", (700, 140), "white")
        ImageDraw.Draw(image).text((30, 30), "NEBULA 9.14", font=font, fill="black")
        text = pytesseract.image_to_string(image, lang="eng", config="--psm 7").strip()
    except Exception as error:
        return ("OCR end to end", False, str(error))
    return ("OCR end to end", "NEBULA" in text.upper(), f"drew 'NEBULA 9.14', read back {text!r}")


def check_rapidocr_end_to_end() -> Check:
    try:
        from PIL import Image, ImageDraw, ImageFont

        from nebula.extraction.engines import read_rapidocr

        font = ImageFont.truetype(str(FONTS_DIR / "DejaVuSans-Bold.ttf"), 64)
        image = Image.new("RGB", (700, 140), "white")
        ImageDraw.Draw(image).text((30, 30), "NEBULA 9.14", font=font, fill="black")
        text = " ".join(word.text for word in read_rapidocr(image))
    except Exception as error:
        return ("RapidOCR end to end", False, str(error))
    return ("RapidOCR end to end", "NEBULA" in text.upper(), f"drew 'NEBULA 9.14', read back {text!r}")


def check_dataset() -> Check:
    labels = len(list(LABELS_DIR.glob("*.json")))
    images = len([path for path in SAMPLES_DIR.glob("*") if path.suffix.lower() in {".png", ".jpg"}])
    return ("labelled test set", labels > 0 and labels == images, f"{labels} labels, {images} images")


def run_checks() -> List[Check]:
    checks: List[Check] = [check_python()]
    checks.extend(check_packages())
    checks.append(check_config())
    checks.append(check_fonts())
    tesseract_check = check_tesseract()
    checks.append(tesseract_check)
    if tesseract_check[1]:
        checks.append(check_ocr_end_to_end())
    else:
        checks.append(("OCR end to end", False, "skipped because Tesseract is not available"))
    checks.append(check_rapidocr_end_to_end())
    checks.append(check_dataset())
    return checks


def main() -> int:
    print(f"NEBULA doctor: {platform.platform()}")
    checks = run_checks()
    for name, passed, detail in checks:
        print(f"[{'ok' if passed else 'FAIL'}] {name}: {detail}")
    failed = [name for name, passed, _ in checks if not passed]
    if failed:
        print(f"\n{len(failed)} check(s) failed. Fix the lines marked FAIL, then run this again.")
        return 1
    print("\nAll checks passed. This machine can run NEBULA.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
