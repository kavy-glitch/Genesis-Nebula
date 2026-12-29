"""Tests for the single/multi-file live inspection CLI (nebula.inspect)."""
from __future__ import annotations

import json
from pathlib import Path

from nebula.inspect import inspect_files, main
from nebula.paths import SAMPLES_DIR


def test_bad_inputs_return_clear_errors_without_crashing(tmp_path: Path, capsys):
    empty = tmp_path / "empty.png"
    empty.write_bytes(b"")

    unsupported = tmp_path / "notes.txt"
    unsupported.write_text("not an image", encoding="utf-8")

    corrupt = tmp_path / "corrupt.png"
    corrupt.write_bytes(b"broken png bytes")

    missing = tmp_path / "does_not_exist.png"

    code = main([str(empty), str(unsupported), str(corrupt), str(missing), "--json"])
    assert code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["cards"] == {}
    assert "empty file" in payload["errors"][str(empty)]
    assert "unsupported file type" in payload["errors"][str(unsupported)]
    assert "corrupted or unreadable image" in payload["errors"][str(corrupt)]
    assert "file not found" in payload["errors"][str(missing)]


def test_clear_card_with_wrong_sgpa_fails_validation_despite_high_confidence():
    result, code = inspect_files([SAMPLES_DIR / "dev_14.png"])
    assert code == 0
    card = next(iter(result["cards"].values()))
    assert card["confidence"]["sgpa"] >= 0.8
    assert card["validation"]["status"] == "FAILED"
    assert "sgpa_matches_courses" in card["validation"]["failed_rules"]
    assert card["routing"]["action"] == "review"


def test_reissue_conflict_pair_preserves_cross_card_conflict():
    result, code = inspect_files([SAMPLES_DIR / "dev_16.png", SAMPLES_DIR / "dev_17.png"])
    assert code == 0
    rules = [issue["rule"] for issue in result["cross_card_issues"]]
    assert "same_semester_agrees" in rules
    for card in result["cards"].values():
        assert card["routing"]["action"] == "review"