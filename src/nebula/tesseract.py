"""Finds the Tesseract program on macOS, Windows and Linux.

Plain-English logic: pytesseract is only a thin wrapper. The OCR itself is done by a separate program,
Tesseract, which has to be installed on the computer. On Linux it is normally on the PATH. The Windows
installer does not add it to the PATH by default, and on macOS a program started from an editor may not
see Homebrew's folder. So we look in this order: the TESSERACT_CMD environment variable, then the PATH,
then the usual install folders. If nothing is found, the error says how to install it.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import List, Optional

ENV_VAR = "TESSERACT_CMD"


class TesseractNotFoundError(RuntimeError):
    """Raised when the Tesseract program cannot be found."""


def install_hint(platform: Optional[str] = None) -> str:
    """How to install Tesseract on this operating system."""
    platform = platform or sys.platform
    if platform == "darwin":
        return "Install it with Homebrew: brew install tesseract"
    if platform.startswith("win"):
        return (
            "Install the Windows build from https://github.com/UB-Mannheim/tesseract/wiki "
            f"(its default folder is found automatically), or set {ENV_VAR} to the full path of tesseract.exe."
        )
    return f"Install it with your package manager, for example: sudo apt install tesseract-ocr (or set {ENV_VAR})."


def _candidate_paths(platform: Optional[str] = None) -> List[Path]:
    """The usual install locations, used when the program is not on the PATH."""
    platform = platform or sys.platform
    if platform.startswith("win"):
        folders = [os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")]
        paths = [Path(folder) / "Tesseract-OCR" / "tesseract.exe" for folder in folders if folder]
        local = os.environ.get("LOCALAPPDATA")
        if local:
            paths.append(Path(local) / "Programs" / "Tesseract-OCR" / "tesseract.exe")
        return paths
    if platform == "darwin":
        # Homebrew on Apple Silicon, Homebrew on Intel, MacPorts.
        return [Path("/opt/homebrew/bin/tesseract"), Path("/usr/local/bin/tesseract"), Path("/opt/local/bin/tesseract")]
    return [Path("/usr/bin/tesseract"), Path("/usr/local/bin/tesseract")]


def find_tesseract() -> Optional[str]:
    """Return the full path of the Tesseract program, or None if it is not installed."""
    from_env = os.environ.get(ENV_VAR)
    if from_env and Path(from_env).is_file():
        return from_env
    on_path = shutil.which("tesseract")
    if on_path:
        return on_path
    for candidate in _candidate_paths():
        if candidate.is_file():
            return str(candidate)
    return None


def configure() -> str:
    """Point pytesseract at the program it should call, and return that program's path."""
    path = find_tesseract()
    if path is None:
        raise TesseractNotFoundError(f"Tesseract was not found. {install_hint()}")
    import pytesseract

    pytesseract.pytesseract.tesseract_cmd = path
    return path
