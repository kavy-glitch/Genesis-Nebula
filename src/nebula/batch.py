"""Process a whole folder with one command:  python batch.py samples/

Plain-English logic. Every file is first recorded as QUEUED. Worker processes do the slow reading; this process alone
matches templates, validates and writes to SQLite, so there is one writer and one view of the templates. A bad file is
marked FAILED with its reason and the run continues. Run the same command again after an interruption: DONE and FAILED
files are skipped (FAILED ones are tried again with --retry-failed).
"""
from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import signal
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Optional, Tuple

from nebula import templates as tpl
from nebula.llm import OllamaDrafter
from nebula.pipeline import AUTO_ACCEPT, file_hash, process_record, read_document
from nebula.store import DONE, FAILED, QUEUED, Store

Result = Tuple[str, Optional[dict], Optional[str]]  # path, reading, error


def _start_worker() -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C is handled by the main process; a file is never "failed" by it
    os.environ["OMP_THREAD_LIMIT"] = "1"  # several workers must not each start a thread per core


def _safe_read(reader: Callable, path: str) -> Result:
    try:
        return path, reader(Path(path)), None
    except Exception as error:  # one bad file must never stop the batch
        return path, None, str(error) or type(error).__name__


def read_all(paths: List[str], workers: int, reader: Callable = read_document) -> Iterator[Result]:
    """Read files in worker processes, as they finish. workers=0 reads in this process (used by tests).

    If a file kills its worker outright, the files in flight are retried one at a time, so only the culprit fails.
    """
    if workers <= 0:
        for path in paths:
            yield _safe_read(reader, path)
        return
    waiting, suspects = list(paths), []
    while waiting or suspects:
        alone = bool(suspects)
        source = suspects if alone else waiting
        size = 1 if alone else workers
        pool = ProcessPoolExecutor(size, multiprocessing.get_context("spawn"), _start_worker)
        jobs: Dict = {}
        try:
            while source or jobs:
                while source and len(jobs) < size:
                    # submit() raises if a worker has just died, so take the path off the list only after it succeeds
                    jobs[pool.submit(_safe_read, reader, source[0])] = source[0]
                    source.pop(0)
                done, _ = wait(jobs, return_when=FIRST_COMPLETED)
                for job in done:
                    result = job.result()  # raises BrokenProcessPool before the job is forgotten
                    del jobs[job]
                    yield result
        except BrokenProcessPool:
            if alone:
                for path in jobs.values():
                    yield path, None, "the reader process crashed on this file"
            else:
                suspects.extend(jobs.values())
        finally:
            pool.shutdown(wait=False, cancel_futures=True)


def find_files(folder: Path) -> List[Path]:
    return sorted(
        path.resolve()
        for path in folder.rglob("*")
        if path.is_file() and not any(part.startswith(".") for part in path.relative_to(folder).parts)
    )


def run_batch(
    folder: Path,
    store: Store,
    registry: tpl.Registry,
    drafter=None,
    workers: int = 1,
    retry_failed: bool = False,
    reader: Callable = read_document,
    progress: Callable[[str], None] = lambda message: None,
) -> dict:
    started = time.monotonic()
    summary = {"files": 0, "accepted": 0, "review": 0, "failed": 0, "duplicates": 0,
               "skipped_done": 0, "skipped_failed": 0, "moved_to_review_by_conflicts": 0,
               "database_accepted": 0, "database_review": 0}
    groups: Dict[str, List[str]] = {}
    for file in find_files(Path(folder)):
        path = str(file)
        summary["files"] += 1
        try:
            sha = file_hash(file)
        except OSError as error:
            store.mark(path, None, FAILED, f"cannot be opened: {error}")
            summary["failed"] += 1
            continue
        row = store.file(path)
        if row is not None and row["sha256"] == sha and row["status"] == DONE:
            summary["skipped_done"] += 1
        elif row is not None and row["sha256"] == sha and row["status"] == FAILED and not retry_failed:
            summary["skipped_failed"] += 1
        else:
            store.mark(path, sha, QUEUED)
            groups.setdefault(sha, []).append(path)

    todo: Dict[str, str] = {}  # the one path to read -> its hash
    for sha, paths in groups.items():
        record = store.get(sha)
        if record is not None and record["file"] not in paths:
            for path in paths:
                store.mark(path, sha, DONE, "same content as a stored record", duplicate=True)
                summary["duplicates"] += 1
        else:
            todo[record["file"] if record else paths[0]] = sha

    handled: List[Tuple[str, str]] = []  # (hash, route when saved)

    def fail(sha: str, reason: str) -> None:
        for path in groups[sha]:
            store.mark(path, sha, FAILED, reason)
            summary["failed"] += 1

    for count, (path, reading, error) in enumerate(read_all(list(todo), workers, reader), start=1):
        sha = todo[path]
        if error is None:
            try:
                record = process_record(Path(path), registry, drafter, reading, store.table, store.policy)
                if record["id"] != sha:
                    raise ValueError("the file changed while it was being processed; run the batch again")
                store.save(record)
            except Exception as problem:  # recorded against this file; the batch goes on
                error = str(problem) or type(problem).__name__
        if error is not None:
            fail(sha, error)
            progress(f"[{count}/{len(todo)}] FAILED {Path(path).name}: {error}")
            continue
        handled.append((sha, record["route"]))
        for copy in groups[sha]:
            if copy != path:
                store.mark(copy, sha, DONE, f"same content as {Path(path).name}", duplicate=True)
                summary["duplicates"] += 1
        progress(f"[{count}/{len(todo)}] {record['route']} {Path(path).name}")

    for sha, first_route in handled:  # final routes: a conflict found later can change an earlier one
        route = store.get(sha)["route"]
        summary["accepted" if route == AUTO_ACCEPT else "review"] += 1
        summary["moved_to_review_by_conflicts"] += first_route == AUTO_ACCEPT and route != AUTO_ACCEPT
    summary["records_in_database"] = store.count()
    for route, number in store.db.execute("SELECT route, COUNT(*) FROM records GROUP BY route"):
        summary["database_accepted" if route == AUTO_ACCEPT else "database_review"] = number  # across all runs
    summary["seconds"] = round(time.monotonic() - started, 1)
    return summary


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Process a folder of grade card images into SQLite.")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--db", type=Path, default=Path("nebula.db"))
    parser.add_argument("--workers", type=int, default=1, help="files read at the same time (try 2 to 4)")
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--recheck-templates", action="store_true", help="process unknown-format records again")
    parser.add_argument("--no-llm", action="store_true", help="never call the local LLM")
    parser.add_argument("--templates", type=Path, default=tpl.TEMPLATES_DIR)
    parser.add_argument("--summary", type=Path, help="also write the summary as JSON")
    args = parser.parse_args(argv)
    if not args.folder.is_dir():
        print(f"not a folder: {args.folder}", file=sys.stderr)
        return 2
    store = Store(args.db)
    if args.recheck_templates:
        print(f"queued {store.requeue_needing_template()} unknown-format files again")

    def progress(message: str) -> None:
        print(message, flush=True)

    try:
        summary = run_batch(
            args.folder, store, tpl.Registry(args.templates), None if args.no_llm else OllamaDrafter(),
            args.workers, args.retry_failed, progress=progress,
        )
    except KeyboardInterrupt:
        signal.signal(signal.SIGINT, signal.SIG_IGN)  # a second Ctrl+C must not interrupt the clean-up
        for worker in multiprocessing.active_children():
            worker.terminate()  # safe: workers only read pictures, this process alone writes the database
        store.close()
        print("\ninterrupted: run the same command again to continue", file=sys.stderr, flush=True)
        return 130
    unreachable = store.db.execute("SELECT COUNT(*) FROM records WHERE record LIKE '%llm_unavailable%'").fetchone()[0]
    if unreachable:
        print(f"NOTE: {unreachable} records could not get a template draft because the local LLM was not available. "
              "Start Ollama, then run again with --recheck-templates.", file=sys.stderr)
    print("\nSummary: " + ", ".join(f"{key.replace('_', ' ')} {value}" for key, value in summary.items()))
    if args.summary:
        args.summary.parent.mkdir(parents=True, exist_ok=True)
        args.summary.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
