"""Storage in SQLite: every processed record, and where each file of a batch stands.

Plain-English logic. A record is identified by the SHA-256 of its file's bytes, so the same file can never be stored
twice (a second scan of the same card has different bytes and is a separate record). Saving a record, marking its file
DONE and re-checking the student's other cards happen in ONE transaction: an interrupted run leaves a file either fully
done or still QUEUED. A later card can contradict an earlier one, so the whole group is judged again on every save.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from nebula.extraction.extractor import ExtractedCard
from nebula.pipeline import HUMAN_REVIEW, finalise
from nebula.routing.policy import load_calibration, load_policy
from nebula.validation import validate_card, validate_cards

QUEUED, DONE, FAILED = "QUEUED", "DONE", "FAILED"
PENDING = "PENDING"

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    sha256 TEXT PRIMARY KEY,
    source_path TEXT NOT NULL,
    fields TEXT NOT NULL,
    confidence TEXT NOT NULL,
    failed_rules TEXT NOT NULL,
    conflicts TEXT NOT NULL,
    evidence TEXT NOT NULL,
    route TEXT NOT NULL,
    route_reasons TEXT NOT NULL,
    review_status TEXT,
    template_id TEXT,
    template_version INTEGER,
    enrollment_no TEXT,
    needs_template INTEGER NOT NULL,
    record TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS records_student ON records (enrollment_no);
CREATE TABLE IF NOT EXISTS files (
    path TEXT PRIMARY KEY,
    sha256 TEXT,
    status TEXT NOT NULL,
    reason TEXT,
    duplicate INTEGER NOT NULL DEFAULT 0
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.table, self.policy = load_calibration(), load_policy()

    def close(self) -> None:
        self.db.close()

    # ---- files ----
    def file(self, path: str) -> Optional[sqlite3.Row]:
        return self.db.execute("SELECT * FROM files WHERE path = ?", (path,)).fetchone()

    def mark(self, path: str, sha: Optional[str], status: str, reason: Optional[str] = None, duplicate: bool = False) -> None:
        with self.db:
            self._mark(path, sha, status, reason, duplicate)

    def _mark(self, path, sha, status, reason=None, duplicate=False) -> None:
        self.db.execute(
            "INSERT INTO files (path, sha256, status, reason, duplicate) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT (path) DO UPDATE SET sha256 = excluded.sha256, status = excluded.status, "
            "reason = excluded.reason, duplicate = excluded.duplicate",
            (path, sha, status, reason, int(duplicate)),
        )

    def requeue_needing_template(self) -> int:
        """Queue again every unresolved record whose format was unknown, so the next run uses newly approved templates."""
        with self.db:
            return self.db.execute(
                "UPDATE files SET status = ? WHERE duplicate = 0 AND path IN "
                "(SELECT source_path FROM records WHERE needs_template = 1 AND review_status = ?)",
                (QUEUED, PENDING),
            ).rowcount

    # ---- records ----
    def get(self, sha: str) -> Optional[dict]:
        row = self.db.execute("SELECT record, review_status, source_path FROM records WHERE sha256 = ?", (sha,)).fetchone()
        if row is None:
            return None
        return {**json.loads(row["record"]), "review_status": row["review_status"], "file": row["source_path"]}

    def count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM records").fetchone()[0]

    def awaiting(self, template_id: str) -> List[str]:
        rows = self.db.execute("SELECT record, source_path FROM records WHERE needs_template = 1 ORDER BY created_at, source_path")
        return [r["source_path"] for r in rows if json.loads(r["record"]).get("awaiting_template") == template_id]

    def save(self, record: dict) -> None:
        """Store one record, mark its file DONE and re-check the student's cards, all or nothing."""
        with self.db:
            old = self.db.execute("SELECT enrollment_no FROM records WHERE sha256 = ?", (record["id"],)).fetchone()
            self._write(record)
            self._mark(record["file"], record["id"], DONE)
            for enrollment in {record["enrollment_no"], old["enrollment_no"] if old else None} - {None}:
                self._recheck(enrollment)

    def _write(self, record: dict) -> None:
        existing = self.db.execute("SELECT review_status, created_at FROM records WHERE sha256 = ?", (record["id"],)).fetchone()
        status = existing["review_status"] if existing else None
        if status in (None, PENDING):  # a person's decision (Week 4) is never overwritten
            status = PENDING if record["route"] == HUMAN_REVIEW else None
        template = record["template"] or {}
        values = (
            record["id"], record["file"], json.dumps(record["fields"]), json.dumps(record["confidence"]),
            json.dumps(record["validation"]["failed_rules"]), json.dumps(record["conflicts"]), json.dumps(record["evidence"]),
            record["route"], json.dumps(record["route_reasons"]), status, template.get("id"), template.get("version"),
            record["enrollment_no"], int(record["needs_template"]), json.dumps(record),
            existing["created_at"] if existing else _now(), _now(),
        )
        self.db.execute(f"INSERT OR REPLACE INTO records VALUES ({', '.join('?' * len(values))})", values)

    def _recheck(self, enrollment: str) -> None:
        rows = self.db.execute("SELECT record, source_path FROM records WHERE enrollment_no = ?", (enrollment,)).fetchall()
        records = [json.loads(row["record"]) for row in rows]
        validated = {r["id"]: validate_card(ExtractedCard.from_dict(r["extraction"])) for r in records}
        issues = validate_cards(validated)
        names = {r["id"]: Path(r["file"]).name for r in records}
        for record in records:
            self._write(finalise(record, validated[record["id"]], issues, names, self.table, self.policy))
