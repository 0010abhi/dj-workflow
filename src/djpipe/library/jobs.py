"""Job queue in catalog.db: the API (and later the agents) enqueue, the worker runs.

Heavy work (decoding audio, beat tracking, rendering fixed files) never runs inside the API
process: the API stays light and responsive, and the worker can live in its own container.
"""

from __future__ import annotations

import json
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL,          -- grid | fix | preview | restore
    track_id    INTEGER,
    params      TEXT NOT NULL DEFAULT '{}',
    status      TEXT NOT NULL,          -- queued | running | done | error
    result      TEXT,
    error       TEXT,
    created_at  REAL NOT NULL,
    started_at  REAL,
    finished_at REAL
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, id);
"""
KINDS = ("grid", "fix", "preview", "restore", "recordings", "crates")
COLS = "id, kind, track_id, params, status, result, error, created_at, started_at, finished_at"


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def _row(r) -> dict | None:
    if r is None:
        return None
    d = dict(zip(COLS.split(", "), tuple(r), strict=True))
    d["params"] = json.loads(d["params"] or "{}")
    d["result"] = json.loads(d["result"]) if d["result"] else None
    return d


def enqueue(
    conn: sqlite3.Connection,
    kind: str,
    track_id: int | None,
    params: dict | None = None,
    dedupe: bool = True,
) -> dict:
    """Queue a job. With dedupe, an identical queued/running job is returned instead."""
    if kind not in KINDS:
        raise ValueError(f"unknown job kind {kind!r}")
    ensure(conn)
    p = json.dumps(params or {}, sort_keys=True)
    if dedupe:
        same = conn.execute(
            f"SELECT {COLS} FROM jobs WHERE kind=? AND track_id IS ? AND params=? "
            "AND status IN ('queued','running') ORDER BY id DESC LIMIT 1",
            (kind, track_id, p),
        ).fetchone()
        if same:
            return _row(same)
    cur = conn.execute(
        "INSERT INTO jobs(kind, track_id, params, status, created_at) VALUES (?,?,?,?,?)",
        (kind, track_id, p, "queued", time.time()),
    )
    conn.commit()
    return get(conn, cur.lastrowid)


def get(conn: sqlite3.Connection, job_id: int) -> dict | None:
    ensure(conn)
    return _row(conn.execute(f"SELECT {COLS} FROM jobs WHERE id=?", (job_id,)).fetchone())


def latest(conn: sqlite3.Connection, track_id: int, kind: str) -> dict | None:
    ensure(conn)
    return _row(
        conn.execute(
            f"SELECT {COLS} FROM jobs WHERE track_id=? AND kind=? ORDER BY id DESC LIMIT 1",
            (track_id, kind),
        ).fetchone()
    )


def claim(conn: sqlite3.Connection) -> dict | None:
    """Take the oldest queued job (atomic: one worker per job)."""
    ensure(conn)
    conn.execute("BEGIN IMMEDIATE")
    r = conn.execute(
        f"SELECT {COLS} FROM jobs WHERE status='queued' ORDER BY id LIMIT 1"
    ).fetchone()
    if r is None:
        conn.execute("COMMIT")
        return None
    conn.execute("UPDATE jobs SET status='running', started_at=? WHERE id=?", (time.time(), r[0]))
    conn.execute("COMMIT")
    return get(conn, r[0])


def finish(
    conn: sqlite3.Connection, job_id: int, result: dict | None = None, error: str | None = None
) -> None:
    conn.execute(
        "UPDATE jobs SET status=?, result=?, error=?, finished_at=? WHERE id=?",
        (
            "error" if error else "done",
            json.dumps(result) if result is not None else None,
            error,
            time.time(),
            job_id,
        ),
    )
    conn.commit()


def fail_stale(conn: sqlite3.Connection) -> int:
    """Jobs left 'running' by a worker that died: mark them failed so the UI stops waiting."""
    ensure(conn)
    n = conn.execute(
        "UPDATE jobs SET status='error', error='worker stopped while running', finished_at=? "
        "WHERE status='running'",
        (time.time(),),
    ).rowcount
    conn.commit()
    return n
