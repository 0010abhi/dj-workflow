"""SQLite catalog: caches analysis (re-runs skip unchanged files) and is the queryable library
state that later phases and agents read from."""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterable
from pathlib import Path

from djpipe.core.models import TrackRecord, Verdict

SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks (
    path        TEXT PRIMARY KEY,
    cache_key   TEXT NOT NULL,
    verdict     TEXT,
    destination TEXT,
    record      TEXT NOT NULL,
    updated_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tracks_verdict ON tracks(verdict);
CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  REAL NOT NULL,
    finished_at REAL,
    sources     TEXT,
    applied     INTEGER,
    summary     TEXT
);
"""


class Catalog:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.executescript(SCHEMA)

    def cached(self, rec: TrackRecord) -> TrackRecord | None:
        """Return the stored analysis if the file is unchanged since we last saw it."""
        row = self.conn.execute(
            "SELECT record FROM tracks WHERE path = ? AND cache_key = ?",
            (str(rec.path), rec.cache_key),
        ).fetchone()
        if not row:
            return None
        cached = TrackRecord.model_validate_json(row[0])
        if cached.verdict == Verdict.ERROR:
            return None  # retry failures (maybe ffmpeg was missing last time)
        # Only measurements are cached; gate/dedupe/routing decisions are recomputed every run
        # so threshold changes in djpipe.yaml take effect without re-analysing audio.
        if cached.verdict != Verdict.SKIPPED:
            cached.verdict = None
            cached.reasons = []
        cached.duplicate_of = cached.destination = None
        cached.extra_copies = []
        cached.needs_ableton = cached.needs_master = False
        return cached

    def upsert(self, records: Iterable[TrackRecord]) -> None:
        now = time.time()
        self.conn.executemany(
            "INSERT INTO tracks(path, cache_key, verdict, destination, record, updated_at) "
            "VALUES (?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET cache_key=excluded.cache_key, "
            "verdict=excluded.verdict, destination=excluded.destination, record=excluded.record, "
            "updated_at=excluded.updated_at",
            [
                (
                    str(r.path),
                    r.cache_key,
                    r.verdict,
                    str(r.destination or ""),
                    r.model_dump_json(),
                    now,
                )
                for r in records
            ],
        )
        self.conn.commit()

    def start_run(self, sources: list[Path], applied: bool) -> int:
        cur = self.conn.execute(
            "INSERT INTO runs(started_at, sources, applied) VALUES (?,?,?)",
            (time.time(), "|".join(map(str, sources)), int(applied)),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def finish_run(self, run_id: int, summary: str) -> None:
        self.conn.execute(
            "UPDATE runs SET finished_at=?, summary=? WHERE id=?", (time.time(), summary, run_id)
        )
        self.conn.commit()

    def counts(self) -> dict[str, int]:
        return dict(self.conn.execute("SELECT verdict, COUNT(*) FROM tracks GROUP BY verdict"))

    def close(self) -> None:
        self.conn.close()
