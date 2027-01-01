"""Week 3: routing, storage, batch and templates. Each row of the task sheet's test table has a test here."""
import shutil
from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool

import pytest

from nebula import templates as tpl
from nebula.approve import main as approve
from nebula.batch import read_all, run_batch
from nebula.llm import LLMUnavailable, OllamaDrafter
from nebula.pipeline import AUTO_ACCEPT, HUMAN_REVIEW, InputError, process_record, read_document
from nebula.store import DONE, FAILED, PENDING, QUEUED, Store
from week3_helpers import (COURSES, OTHER, OTHER_HEADER, OTHER_PROPOSAL, FakeDrafter, crashing_reader, reading)


@pytest.fixture
def registry(tmp_path):
    folder = tmp_path / "templates"
    folder.mkdir()
    shutil.copy(tpl.TEMPLATES_DIR / "standard_grade_card.json", folder)
    return tpl.Registry(folder)


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "test.db")
    yield store
    store.close()


def make_files(folder, readings):
    """Files with distinct bytes, and a reader that returns the matching fake OCR output (by content)."""
    folder.mkdir(exist_ok=True)
    by_content = {}
    for name, (content, fake) in readings.items():
        (folder / name).write_bytes(content.encode())
        by_content[content.encode()] = fake
    calls = []

    def reader(path):
        calls.append(path.name)
        fake = by_content[path.read_bytes()]
        if isinstance(fake, BaseException):
            raise fake
        return fake

    reader.calls = calls
    return reader


def one(tmp_path, registry, fake, drafter=None, name="a.png"):
    path = tmp_path / name
    path.write_bytes(name.encode())
    return process_record(path, registry, drafter, fake)


def new_format(number=1, **changes):
    return reading(OTHER, OTHER_HEADER, enrollment_no=f"U23CS{number:03d}", **changes)


def approve_the_draft(tmp_path, registry, draft_id, readings, answer="yes"):
    paths = []
    for index, _ in enumerate(readings):
        path = tmp_path / f"sample{index}.png"
        path.write_bytes(str(index).encode())
        paths.append(path)
    fakes = dict(zip(paths, readings))
    return approve(
        [draft_id, "--by", "Tester", "--db", str(tmp_path / "test.db"), "--templates", str(registry.folder),
         "--try", *map(str, paths)],
        ask=lambda question: answer, reader=lambda path: fakes[path],
    )


# ---- routing ----
def test_a_clean_card_is_accepted(tmp_path, registry):
    record = one(tmp_path, registry, reading())
    assert record["route"] == AUTO_ACCEPT and record["route_reasons"] == []
    assert record["template"] == {"id": "standard_grade_card", "version": 1}


def test_a_wrong_total_goes_to_review_and_names_the_rule(tmp_path, registry):
    record = one(tmp_path, registry, reading(total_credits="9"))
    assert record["route"] == HUMAN_REVIEW
    assert "rule_failed: total_credits_match_courses" in record["route_reasons"]


def test_a_missing_value_goes_to_review(tmp_path, registry):
    record = one(tmp_path, registry, reading(cgpa=None))
    assert record["fields"]["cgpa"] is None and "missing_field: cgpa" in record["route_reasons"]


def test_a_card_with_no_table_rows_is_never_accepted(tmp_path, registry):
    record = one(tmp_path, registry, reading(courses=[]))
    assert record["route"] == HUMAN_REVIEW and "missing_field: courses" in record["route_reasons"]


def test_a_corrupted_file_is_refused_with_a_reason(tmp_path):
    path = tmp_path / "bad.png"
    path.write_bytes(b"not a picture")
    with pytest.raises(InputError):
        read_document(path)


# ---- storage and batch ----
def test_one_bad_file_does_not_stop_the_batch(tmp_path, registry, store):
    reader = make_files(tmp_path / "in", {
        "1.png": ("one", reading()), "2.png": ("two", InputError("corrupted")),
        "3.png": ("three", reading(enrollment_no="U23CS043")),
    })
    summary = run_batch(tmp_path / "in", store, registry, workers=0, reader=reader)
    assert (summary["accepted"], summary["failed"], store.count()) == (2, 1, 2)
    row = store.file(str((tmp_path / "in" / "2.png").resolve()))
    assert row["status"] == FAILED and row["reason"] == "corrupted"
    again = run_batch(tmp_path / "in", store, registry, workers=0, reader=reader)
    assert (again["skipped_done"], again["skipped_failed"]) == (2, 1) and len(reader.calls) == 3
    retried = run_batch(tmp_path / "in", store, registry, workers=0, reader=reader, retry_failed=True)
    assert retried["failed"] == 1 and len(reader.calls) == 4


def test_an_interrupted_batch_continues_with_the_unfinished_files(tmp_path, registry, store):
    cards = {f"{n}.png": (str(n), reading(enrollment_no=f"U23CS{n:03d}")) for n in range(1, 5)}
    cards["3.png"] = ("3", KeyboardInterrupt())
    reader = make_files(tmp_path / "in", cards)
    with pytest.raises(KeyboardInterrupt):
        run_batch(tmp_path / "in", store, registry, workers=0, reader=reader)
    assert store.count() == 2
    assert store.file(str((tmp_path / "in" / "4.png").resolve()))["status"] == QUEUED
    cards["3.png"] = ("3", reading(enrollment_no="U23CS003"))
    reader = make_files(tmp_path / "in", cards)
    summary = run_batch(tmp_path / "in", store, registry, workers=0, reader=reader)
    assert reader.calls == ["3.png", "4.png"] and summary["skipped_done"] == 2 and store.count() == 4


def test_the_same_content_twice_makes_one_record(tmp_path, registry, store):
    reader = make_files(tmp_path / "in", {"1.png": ("same", reading()), "2.png": ("same", reading())})
    summary = run_batch(tmp_path / "in", store, registry, workers=0, reader=reader)
    assert (store.count(), summary["duplicates"], len(reader.calls)) == (1, 1, 1)
    again = run_batch(tmp_path / "in", store, registry, workers=0, reader=reader)
    assert store.count() == 1 and again["skipped_done"] == 2
    (tmp_path / "in" / "3.png").write_bytes(b"same")
    assert run_batch(tmp_path / "in", store, registry, workers=0, reader=reader)["duplicates"] == 1


def test_a_later_card_can_send_an_accepted_one_to_review(tmp_path, registry, store):
    reissued = [("CS201", "Data Structures", "4", "BB"), COURSES[1]]
    reader = make_files(tmp_path / "in", {
        "1.png": ("one", reading()), "2.png": ("two", reading(courses=reissued, sgpa="8.00", cgpa="8.00")),
    })
    summary = run_batch(tmp_path / "in", store, registry, workers=0, reader=reader)
    assert (summary["accepted"], summary["review"], summary["moved_to_review_by_conflicts"]) == (0, 2, 2)
    first = store.db.execute("SELECT * FROM records WHERE source_path LIKE '%1.png'").fetchone()
    assert first["route"] == HUMAN_REVIEW and first["review_status"] == PENDING
    assert "conflict: same_semester_agrees with 2.png" in first["route_reasons"]


def test_a_persons_decision_is_not_overwritten(tmp_path, registry, store):
    record = one(tmp_path, registry, reading(total_credits="9"))
    store.save(record)
    with store.db:
        store.db.execute("UPDATE records SET review_status = 'RESOLVED'")
    store.save(record)
    assert store.get(record["id"])["review_status"] == "RESOLVED"


def test_a_crashing_file_fails_alone(tmp_path):
    paths = []
    for name in ("1.png", "crash.png", "2.png", "3.png"):
        (tmp_path / name).write_bytes(name.encode())
        paths.append(str(tmp_path / name))
    results = {path: (got, error) for path, got, error in read_all(paths, 2, crashing_reader)}
    assert len(results) == 4
    assert [path for path, (_, error) in results.items() if error] == [paths[1]]


# ---- templates ----
def test_a_known_format_never_calls_the_llm(tmp_path, registry):
    drafter = FakeDrafter()
    one(tmp_path, registry, reading(), drafter)
    one(tmp_path, registry, reading(cgpa=None), drafter, "b.png")
    assert drafter.calls == 0


def test_a_new_format_gets_a_draft_and_goes_to_review(tmp_path, registry):
    record = one(tmp_path, registry, new_format(), FakeDrafter())
    [draft] = [t for t in registry.all() if t.status == tpl.DRAFT]
    assert record["route"] == HUMAN_REVIEW and record["awaiting_template"] == draft.template_id
    assert draft.approved_by is None


def test_after_approval_the_new_format_is_read_without_the_llm(tmp_path, registry, store):
    drafter = FakeDrafter()
    reader = make_files(tmp_path / "in", {"1.png": ("one", new_format(1)), "2.png": ("two", new_format(2))})
    run_batch(tmp_path / "in", store, registry, drafter, workers=0, reader=reader)
    [draft] = [t for t in registry.all() if t.status == tpl.DRAFT]
    assert drafter.calls == 1
    assert approve_the_draft(tmp_path, registry, draft.template_id, [new_format(1), new_format(2)]) == 0
    summary = run_batch(tmp_path / "in", store, registry, drafter, workers=0, reader=reader)
    assert (summary["accepted"], drafter.calls, store.count()) == (2, 1, 2)
    third = one(tmp_path, registry, new_format(3), drafter)
    assert third["route"] == AUTO_ACCEPT and third["template"]["id"] == draft.template_id
    assert third["fields"]["sgpa"] == "9.14" and drafter.calls == 1
    assert one(tmp_path, registry, reading(), drafter, "old.png")["route"] == AUTO_ACCEPT  # old format unaffected


def test_approval_needs_a_yes(tmp_path, registry):
    one(tmp_path, registry, new_format(), FakeDrafter())
    [draft] = [t for t in registry.all() if t.status == tpl.DRAFT]
    assert approve_the_draft(tmp_path, registry, draft.template_id, [new_format(1), new_format(2)], answer="no") == 1
    assert registry.get(draft.template_id).status == tpl.DRAFT


def test_eighty_documents_of_one_new_format_make_one_draft(tmp_path, registry):
    drafter = FakeDrafter()
    for number in range(1, 81):
        record = one(tmp_path, registry, new_format(number, student_name="Ravi Shah"), drafter, f"{number}.png")
        assert record["route"] == HUMAN_REVIEW
    assert drafter.calls == 1 and len([t for t in registry.all() if t.status == tpl.DRAFT]) == 1


def test_a_label_that_is_not_printed_is_rejected(tmp_path, registry):
    invented = {**OTHER_PROPOSAL, "fields": {**OTHER, "cgpa": "Cumulative Average"}}
    drafter = FakeDrafter(invented)
    for number in range(1, 9):
        record = one(tmp_path, registry, new_format(number), drafter, f"{number}.png")
    assert drafter.calls == tpl.MAX_ATTEMPTS  # it stops asking
    assert not [t for t in registry.all() if t.status == tpl.DRAFT]
    assert any("not printed" in reason for reason in record["route_reasons"])


def test_a_document_that_resembles_two_templates_is_not_guessed(tmp_path, registry):
    standard = registry.get("standard_grade_card")
    registry.save(tpl.Template("twin", 1, tpl.ACTIVE, standard.match_labels, standard.fields, standard.table, "Tester"))
    drafter = FakeDrafter()
    record = one(tmp_path, registry, reading(), drafter)
    assert record["route"] == HUMAN_REVIEW and record["template"] is None and drafter.calls == 0
    assert any(reason.startswith("ambiguous_template") for reason in record["route_reasons"])


def test_without_the_llm_known_formats_still_work(tmp_path, registry):
    drafter = FakeDrafter(error=LLMUnavailable("cannot reach Ollama"))
    assert one(tmp_path, registry, reading(), drafter)["route"] == AUTO_ACCEPT
    record = one(tmp_path, registry, new_format(), drafter, "b.png")
    assert any(reason.startswith("llm_unavailable") for reason in record["route_reasons"])


def test_the_real_client_reports_that_ollama_is_not_running():
    with pytest.raises(LLMUnavailable):
        OllamaDrafter(url="http://127.0.0.1:9", timeout=2).propose(["x"])


def test_no_file_is_lost_if_the_pool_breaks_while_a_file_is_being_submitted(monkeypatch):
    """A worker can die between two submits; the file being handed over must still be read."""
    pools = []

    class Pool:
        def __init__(self, *args):
            pools.append(self)
            self.submitted = 0

        def submit(self, function, *args):
            self.submitted += 1
            if self is pools[0] and self.submitted == 2:
                raise BrokenProcessPool("a worker died")
            job = Future()
            job.set_result(function(*args))
            return job

        def shutdown(self, **kwargs):
            pass

    monkeypatch.setattr("nebula.batch.ProcessPoolExecutor", Pool)
    results = [path for path, _, _ in read_all(["1", "2", "3", "4"], 2, lambda path: {})]
    assert sorted(results) == ["1", "2", "3", "4"]
