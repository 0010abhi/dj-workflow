"""Beatgrids, corrected files and the archive (library side: no audio code here).

lib_grid        whole-track grid analysis + waveform (from the worker), per file version
lib_grid_user   your grid: BPM / first downbeat you set in the editor (wins over analysis)
lib_archive     originals replaced by a corrected file: where they went, why, what replaced
                them. Restorable until you delete them for good.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import time
from pathlib import Path

from djpipe.library.store import NotFound, add_event

SCHEMA = """
CREATE TABLE IF NOT EXISTS lib_grid (
    track_id    INTEGER PRIMARY KEY REFERENCES lib_tracks(id) ON DELETE CASCADE,
    file_size   INTEGER,
    analysed_at REAL NOT NULL,
    data        TEXT NOT NULL,        -- JSON from audio.gridmap.analyse (with waveforms)
    verdict     TEXT,                 -- copied out of data so the library list stays fast
    bpm         REAL,
    wander_ms   REAL
);
CREATE TABLE IF NOT EXISTS lib_grid_user (
    track_id    INTEGER PRIMARY KEY REFERENCES lib_tracks(id) ON DELETE CASCADE,
    bpm         REAL NOT NULL,
    downbeat_s  REAL NOT NULL,
    updated_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS lib_archive (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id      INTEGER REFERENCES lib_tracks(id) ON DELETE SET NULL,
    original_path TEXT NOT NULL,      -- where the file lived in the library
    archived_path TEXT NOT NULL,      -- where it is now (07_Archive/...)
    replaced_by   TEXT,               -- the corrected file that took its place
    reason        TEXT NOT NULL,
    operations    TEXT,               -- JSON: the fix plan that was applied
    archived_at   REAL NOT NULL,
    status        TEXT NOT NULL DEFAULT 'archived',   -- archived | restored | deleted
    resolved_at   REAL
);
"""


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(lib_grid)")}
    if "verdict" not in cols:  # grids saved before the summary columns existed
        for col, typ in (("verdict", "TEXT"), ("bpm", "REAL"), ("wander_ms", "REAL")):
            conn.execute(f"ALTER TABLE lib_grid ADD COLUMN {col} {typ}")
        conn.execute(
            "UPDATE lib_grid SET verdict = json_extract(data, '$.verdict'), "
            "bpm = json_extract(data, '$.bpm'), wander_ms = json_extract(data, '$.wander_ms')"
        )
        conn.commit()
    # covering index: the library list reads these without touching the big data column
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_grid_summary ON lib_grid(track_id, verdict, bpm, wander_ms)"
    )


# ---------------------------------------------------------------- grid
def save_grid(conn: sqlite3.Connection, track_id: int, file_size: int | None, data: dict) -> None:
    ensure(conn)
    conn.execute(
        "INSERT OR REPLACE INTO lib_grid(track_id, file_size, analysed_at, data, verdict, bpm, "
        "wander_ms) VALUES (?,?,?,?,?,?,?)",
        (
            track_id,
            file_size,
            time.time(),
            json.dumps(data),
            data.get("verdict"),
            data.get("bpm"),
            data.get("wander_ms"),
        ),  # fmt: skip
    )
    conn.commit()


def grid(conn: sqlite3.Connection, track_id: int) -> dict | None:
    """Analysis + your edits. `effective` is what the editor and exports use."""
    ensure(conn)
    row = conn.execute(
        "SELECT g.data, g.file_size, g.analysed_at, t.size FROM lib_grid g "
        "JOIN lib_tracks t ON t.id = g.track_id WHERE g.track_id = ?",
        (track_id,),
    ).fetchone()
    if row is None:
        return None
    data = json.loads(row[0])
    user = conn.execute(
        "SELECT bpm, downbeat_s, updated_at FROM lib_grid_user WHERE track_id = ?", (track_id,)
    ).fetchone()
    eff = {"bpm": data.get("bpm"), "downbeat_s": data.get("downbeat_s"), "source": "analysis"}
    if user:
        eff = {"bpm": user[0], "downbeat_s": user[1], "source": "you"}
    if eff["bpm"]:
        eff["period_s"] = 60.0 / eff["bpm"]
    return {
        "analysis": data,
        "analysed_at": row[2],
        "stale": row[1] is not None and row[3] is not None and row[1] != row[3],
        "user": {"bpm": user[0], "downbeat_s": user[1], "updated_at": user[2]} if user else None,
        "effective": eff,
    }


def set_user_grid(
    conn: sqlite3.Connection, track_id: int, bpm: float, downbeat_s: float
) -> dict | None:
    ensure(conn)
    if not conn.execute("SELECT 1 FROM lib_tracks WHERE id = ?", (track_id,)).fetchone():
        raise NotFound(track_id)
    if not 40 <= bpm <= 250 or downbeat_s < 0:
        raise ValueError("BPM must be 40-250 and the downbeat at or after 0 s")
    before = grid(conn, track_id)
    conn.execute(
        "INSERT OR REPLACE INTO lib_grid_user(track_id, bpm, downbeat_s, updated_at) "
        "VALUES (?,?,?,?)",
        (track_id, round(bpm, 4), round(downbeat_s, 4), time.time()),
    )
    old = (before or {}).get("effective") or {}
    add_event(
        conn, track_id, "grid",
        f"Beatgrid set: {bpm:g} BPM, bar 1 at {downbeat_s:.3f} s"
        + (f" (was {old.get('bpm'):g} BPM, {old.get('downbeat_s'):.3f} s)"
           if old.get("bpm") and old.get("downbeat_s") is not None else ""),
        {"bpm": bpm, "downbeat_s": downbeat_s, "previous": old},
    )  # fmt: skip
    conn.commit()
    return grid(conn, track_id)


def reset_user_grid(conn: sqlite3.Connection, track_id: int) -> dict | None:
    ensure(conn)
    if conn.execute("DELETE FROM lib_grid_user WHERE track_id = ?", (track_id,)).rowcount:
        add_event(conn, track_id, "grid", "Beatgrid reset to the analysed grid")
        conn.commit()
    return grid(conn, track_id)


def grid_summaries(conn: sqlite3.Connection) -> dict[int, dict]:
    """Small per-track grid facts for the library table: {id: {verdict, bpm, edited}}."""
    ensure(conn)
    out: dict[int, dict] = {}
    # summary columns: never read the waveforms (~110 KB a track) just for 3 fields
    rows = conn.execute("SELECT track_id, verdict, bpm, wander_ms FROM lib_grid")
    for tid, verdict, bpm, wander in rows:
        out[tid] = {"verdict": verdict, "bpm": bpm, "edited": False, "wander_ms": wander}
    for (tid,) in conn.execute("SELECT track_id FROM lib_grid_user"):
        out.setdefault(tid, {"verdict": None, "bpm": None, "wander_ms": None})["edited"] = True
    return out


# ---------------------------------------------------------------- archive
def archive_dir(root: Path) -> Path:
    return root / "07_Archive"


def archive_original(
    conn: sqlite3.Connection,
    root: Path,
    track_id: int,
    original: Path,
    replaced_by: Path,
    reason: str,
    operations: dict,
) -> Path:
    """Move the original out of the library into 07_Archive/<date>/..., record why."""
    ensure(conn)
    try:
        rel = original.relative_to(root)
    except ValueError:
        rel = Path(original.name)
    dest = archive_dir(root) / time.strftime("%Y-%m-%d") / rel
    n = 2
    while dest.exists():
        dest = dest.with_name(f"{dest.stem} ({n}){dest.suffix}")
        n += 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(original), str(dest))
    conn.execute(
        "INSERT INTO lib_archive(track_id, original_path, archived_path, replaced_by, reason, "
        "operations, archived_at) VALUES (?,?,?,?,?,?,?)",
        (track_id, str(original), str(dest), str(replaced_by), reason, json.dumps(operations),
         time.time()),
    )  # fmt: skip
    return dest


def replace_track_file(conn: sqlite3.Connection, track_id: int, old: Path, new: Path,
                       meta: dict, sha1: str, size: int) -> None:  # fmt: skip
    """Point the library (and the ingest origins) at the corrected file."""
    cols = {k: v for k, v in meta.items() if k in ("codec", "bitrate", "duration") and v}
    sets = ", ".join(f"{k} = ?" for k in cols)
    conn.execute(
        f"UPDATE lib_tracks SET path = ?, sha1 = ?, size = ?, updated_at = ?"
        f"{', ' + sets if sets else ''} WHERE id = ?",
        (str(new), sha1, size, time.time(), *cols.values(), track_id),
    )
    conn.execute("UPDATE ingest SET dest_path = ? WHERE dest_path = ?", (str(new), str(old)))
    conn.execute("DELETE FROM lib_grid WHERE track_id = ?", (track_id,))


def archive_list(conn: sqlite3.Connection, include_resolved: bool = False) -> list[dict]:
    ensure(conn)
    q = (
        "SELECT a.id, a.track_id, a.original_path, a.archived_path, a.replaced_by, a.reason, "
        "a.operations, a.archived_at, a.status, a.resolved_at, t.artist, t.title "
        "FROM lib_archive a LEFT JOIN lib_tracks t ON t.id = a.track_id"
    )
    if not include_resolved:
        q += " WHERE a.status = 'archived'"
    out = []
    for r in conn.execute(q + " ORDER BY a.archived_at DESC"):
        p = Path(r[3])
        out.append({
            "id": r[0], "track_id": r[1], "original_path": r[2], "archived_path": r[3],
            "replaced_by": r[4], "reason": r[5], "operations": json.loads(r[6] or "{}"),
            "archived_at": r[7], "status": r[8], "resolved_at": r[9], "artist": r[10],
            "title": r[11], "size": p.stat().st_size if p.is_file() else None,
            "exists": p.is_file(),
        })  # fmt: skip
    return out


def archive_entry(conn: sqlite3.Connection, archive_id: int) -> dict:
    for a in archive_list(conn, include_resolved=True):
        if a["id"] == archive_id:
            return a
    raise NotFound(archive_id)


def delete_archived(conn: sqlite3.Connection, archive_id: int) -> dict:
    """Delete an archived original for good (you confirmed it in the app)."""
    a = archive_entry(conn, archive_id)
    if a["status"] != "archived":
        raise ValueError(f"already {a['status']}")
    p = Path(a["archived_path"])
    if p.is_file():
        p.unlink()
    conn.execute(
        "UPDATE lib_archive SET status='deleted', resolved_at=? WHERE id=?",
        (time.time(), archive_id),
    )
    if a["track_id"]:
        add_event(conn, a["track_id"], "archived",
                  f"Archived original deleted for good: {p.name}", {"archive_id": archive_id})  # fmt: skip
    conn.commit()
    return archive_entry(conn, archive_id)
