"""Tests for the labelled test set (R4.1): is it big enough, honest, and built the way the recipe says?"""
import pytest
from PIL import Image

from nebula.dataset.build import build_dataset
from nebula.dataset.labels import ALL_TAGS, load_labels
from nebula.dataset.synth import expected_cgpa, expected_sgpa
from nebula.paths import SAMPLES_DIR


@pytest.fixture(scope="module")
def labels():
    return load_labels()


def rows(label):
    return [course.model_dump() for course in label.record.courses]


def by_student(labels):
    groups = {}
    for label in labels:
        groups.setdefault(label.student_id, []).append(label)
    return groups


def test_there_are_at_least_30_labelled_samples(labels):
    assert len(labels) >= 30
    assert len({label.id for label in labels}) == len(labels)


def test_every_label_has_exactly_one_readable_image(labels):
    on_disk = {path.name for path in SAMPLES_DIR.iterdir() if path.suffix in {".png", ".jpg"}}
    assert on_disk == {label.image for label in labels}
    for label in labels:
        with Image.open(SAMPLES_DIR / label.image) as image:
            image.load()
            assert image.width > 500 and image.height > 500


def test_most_samples_are_hard_cases(labels):
    hard = [label for label in labels if label.tags != ["clean"]]
    assert len(hard) >= 30


def test_every_kind_of_hard_case_is_in_both_splits(labels):
    for tag in ALL_TAGS:
        for split in ("dev", "test"):
            assert any(tag in label.tags and label.split == split for label in labels), f"{tag} missing from {split}"


def test_both_splits_are_big_enough_and_split_by_student(labels):
    assert sum(label.split == "dev" for label in labels) >= 15
    assert sum(label.split == "test" for label in labels) >= 20
    for student_id, cards in by_student(labels).items():
        assert len({card.split for card in cards}) == 1, f"{student_id} is on both sides of the split"


def test_printed_arithmetic_is_right_unless_a_contradiction_was_seeded(labels):
    for label in labels:
        record = label.record
        total = sum(course.credits for course in record.courses)
        if "sgpa_mismatch" in label.tags:
            assert abs(record.sgpa - expected_sgpa(rows(label))) >= 0.1, label.id
        else:
            assert record.sgpa == expected_sgpa(rows(label)), label.id
        if "credits_mismatch" in label.tags:
            assert abs(record.total_credits - total) >= 1, label.id
        else:
            assert record.total_credits == total, label.id
        if record.semester == 1 and "sgpa_mismatch" not in label.tags:
            assert record.cgpa == record.sgpa, label.id


def test_cross_card_cases_behave_as_designed(labels):
    seen = set()
    for cards in by_student(labels).values():
        tags = {tag for card in cards for tag in card.tags}
        if len(cards) > 1:
            assert tags & {"reissue_conflict", "cgpa_history_conflict", "duplicate_scan"}, "unexplained extra cards"
        if "reissue_conflict" in tags:
            seen.add("reissue_conflict")
            assert len(cards) == 2
            first, second = cards
            assert first.record.semester == second.record.semester
            assert first.record != second.record
            for card in cards:  # each card agrees with itself; only the pair is contradictory
                assert card.record.sgpa == expected_sgpa(rows(card))
        if "duplicate_scan" in tags:
            seen.add("duplicate_scan")
            assert len(cards) == 2 and cards[0].record == cards[1].record
        if "cgpa_history_conflict" in tags:
            seen.add("cgpa_history_conflict")
            first, second = sorted(cards, key=lambda card: card.record.semester)
            assert (first.record.semester, second.record.semester) == (1, 2)
            true_cgpa = expected_cgpa([rows(first), rows(second)])
            assert abs(second.record.cgpa - true_cgpa) >= 0.3 - 1e-9
    assert seen == {"reissue_conflict", "duplicate_scan", "cgpa_history_conflict"}


def snapshot(root):
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


def test_building_twice_gives_identical_files(tmp_path):
    build_dataset(tmp_path / "first", limit=4)
    build_dataset(tmp_path / "second", limit=4)
    first, second = snapshot(tmp_path / "first"), snapshot(tmp_path / "second")
    assert len(first) == 8  # 4 images and 4 labels
    assert first == second


def test_an_existing_test_set_is_not_overwritten_by_accident(tmp_path):
    build_dataset(tmp_path, limit=1)
    with pytest.raises(FileExistsError):
        build_dataset(tmp_path, limit=1)
    assert len(build_dataset(tmp_path, limit=1, force=True)) == 1
