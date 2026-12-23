"""Tests for the parts that make the project work the same on macOS, Windows and Linux."""
import stat
from pathlib import Path

import pytest

from nebula import doctor, tesseract


def make_fake_program(folder: Path, name: str) -> Path:
    path = folder / name
    path.write_text("not a real program", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)  # the executable bit; harmless on Windows
    return path


def test_environment_variable_takes_priority(tmp_path, monkeypatch):
    fake = make_fake_program(tmp_path, "my-tesseract")
    monkeypatch.setenv(tesseract.ENV_VAR, str(fake))
    assert tesseract.find_tesseract() == str(fake)


def test_program_on_the_path_is_found(tmp_path, monkeypatch):
    monkeypatch.delenv(tesseract.ENV_VAR, raising=False)
    make_fake_program(tmp_path, "tesseract")  # macOS and Linux
    make_fake_program(tmp_path, "tesseract.exe")  # Windows
    monkeypatch.setenv("PATH", str(tmp_path))
    found = tesseract.find_tesseract()
    assert found is not None and Path(found).parent == tmp_path


def test_missing_program_gives_a_clear_error(monkeypatch):
    monkeypatch.delenv(tesseract.ENV_VAR, raising=False)
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(tesseract, "_candidate_paths", lambda platform=None: [])
    assert tesseract.find_tesseract() is None
    with pytest.raises(tesseract.TesseractNotFoundError, match="not found"):
        tesseract.configure()


def test_install_hint_names_the_right_tool_for_each_system():
    assert "brew install tesseract" in tesseract.install_hint("darwin")
    assert "UB-Mannheim" in tesseract.install_hint("win32")
    assert "apt install tesseract-ocr" in tesseract.install_hint("linux")
    assert all(tesseract.install_hint(system).isascii() for system in ("darwin", "win32", "linux"))


def test_usual_install_folders_are_checked_on_windows_and_mac(monkeypatch):
    monkeypatch.setenv("ProgramFiles", r"C:\Program Files")
    windows = tesseract._candidate_paths("win32")
    assert any(path.name == "tesseract.exe" and "Tesseract-OCR" in str(path) for path in windows)
    mac = [path.as_posix() for path in tesseract._candidate_paths("darwin")]
    assert any("/opt/homebrew/bin/tesseract" in path for path in mac)  # Apple Silicon
    assert any("/usr/local/bin/tesseract" in path for path in mac)  # Intel


def test_doctor_reports_every_check_once_with_a_detail():
    checks = doctor.run_checks()
    names = [name for name, _, _ in checks]
    assert len(names) == len(set(names))
    assert all(detail for _, _, detail in checks)
    assert dict((name, passed) for name, passed, _ in checks)["Python 3.10 or newer"] is True
    assert dict((name, passed) for name, passed, _ in checks)["bundled fonts"] is True
