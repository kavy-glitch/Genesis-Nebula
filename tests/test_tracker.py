"""Tests that keep docs/requirements.yaml honest: 'done' must be backed by files that exist."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
TRACKER = ROOT / "docs" / "requirements.yaml"
STATUSES = {"not_started", "in_progress", "done"}


def load():
    with TRACKER.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def all_items():
    for req_id, requirement in load()["requirements"].items():
        for item in requirement["items"]:
            yield req_id, item


def test_all_five_requirements_are_tracked():
    assert set(load()["requirements"]) == {"R1", "R2", "R3", "R4", "R5"}


def test_every_requirement_has_items():
    for req_id, requirement in load()["requirements"].items():
        assert requirement["items"], f"{req_id} has no items"


def test_item_ids_are_unique_and_belong_to_their_requirement():
    seen = set()
    for req_id, item in all_items():
        assert item["id"].startswith(req_id + "."), item["id"]
        assert item["id"] not in seen, f"duplicate id {item['id']}"
        seen.add(item["id"])


def test_items_have_a_valid_status_and_phases():
    for _, item in all_items():
        assert item["status"] in STATUSES, item["id"]
        assert item["phases"], f"{item['id']} is not scheduled to any phase"
        assert all(0 <= phase <= 8 for phase in item["phases"]), item["id"]


def test_done_items_have_evidence_that_exists():
    for _, item in all_items():
        if item["status"] == "done":
            assert item["evidence"], f"{item['id']} is done but lists no evidence"
            for relative_path in item["evidence"]:
                assert (ROOT / relative_path).exists(), f"{item['id']}: missing evidence file {relative_path}"
