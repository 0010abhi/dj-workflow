"""The browsable library: one row per inbox file, its origins, your tags, and an activity trail.

Lives in the same catalog.db as the pipeline. ``sync_from_ingest`` turns ingest results into
library tracks + "where it came from" events; the web app (and later the Rekordbox export) reads
and writes through this module only.

Tag model mirrors what Rekordbox can carry, so the export is a mapping, not a migration:
  rating 0-5 -> Rating, color -> Colour, comment -> Comments, genre -> Genre,
  tags (category, tag) -> My Tag (category = My Tag column, tag = value).
"""

from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from djpipe.core.config import GradingConfig
from djpipe.library import mik as mik_tags
from djpipe.library.metadata import probe
from djpipe.library.quality import grade

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS lib_tracks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    path        TEXT UNIQUE NOT NULL,
    sha1        TEXT,
    size        INTEGER,
    duration    REAL,
    artist      TEXT,
    title       TEXT,
    album       TEXT,
    genre       TEXT,
    year        INTEGER,
    bpm         REAL,
    musical_key TEXT,
    codec       TEXT,
    bitrate     REAL,
    meta_source TEXT,
    comment     TEXT,
    rating      INTEGER NOT NULL DEFAULT 0,
    color       TEXT,
    kind        TEXT NOT NULL DEFAULT 'track',  -- track | acapella
    added_at    REAL NOT NULL,
    updated_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS lib_tags (
    track_id INTEGER NOT NULL REFERENCES lib_tracks(id) ON DELETE CASCADE,
    category TEXT NOT NULL,
    tag      TEXT NOT NULL,
    PRIMARY KEY (track_id, category, tag)
);
CREATE TABLE IF NOT EXISTS lib_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id   INTEGER NOT NULL REFERENCES lib_tracks(id) ON DELETE CASCADE,
    ts         REAL NOT NULL,
    actor      TEXT NOT NULL,      -- pipeline | user
    kind       TEXT NOT NULL,      -- ingested|duplicate|edited|tagged|untagged|analysed|mik|kept
    summary    TEXT NOT NULL,
    detail     TEXT,               -- JSON
    dedupe_key TEXT UNIQUE         -- makes pipeline events idempotent across syncs
);
CREATE INDEX IF NOT EXISTS idx_lib_events_track ON lib_events(track_id, ts);
CREATE TABLE IF NOT EXISTS lib_prefs (
    track_id  INTEGER PRIMARY KEY REFERENCES lib_tracks(id) ON DELETE CASCADE,
    preferred INTEGER NOT NULL DEFAULT 0   -- "Keep this one": wins over its duplicates
);
CREATE TABLE IF NOT EXISTS lib_mik (
    track_id   INTEGER PRIMARY KEY REFERENCES lib_tracks(id) ON DELETE CASCADE,
    read_at    REAL NOT NULL,
    file_size  INTEGER,
    file_mtime REAL,
    camelot    TEXT,
    energy     INTEGER,
    cues       TEXT,                 -- JSON [{time_s, name}]
    by_mik     INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS lib_quality (
    track_id     INTEGER PRIMARY KEY REFERENCES lib_tracks(id) ON DELETE CASCADE,
    analysed_at  REAL NOT NULL,
    file_size    INTEGER,            -- re-analyse when the file changes
    measurements TEXT,               -- JSON: codec/bitrate/sample_rate + AudioAnalysis fields
    error        TEXT
);
CREATE INDEX IF NOT EXISTS idx_lib_tags_tag ON lib_tags(category, tag);
"""

# Starter My Tag columns (Rekordbox has four My Tag columns you can rename).
DEFAULT_CATEGORIES = ["Genre", "Vibe", "Situation", "Components"]
EDITABLE = {"artist", "title", "album", "genre", "year", "bpm", "musical_key", "comment",
            "rating", "color"}  # fmt: skip
COLORS = ["pink", "red", "orange", "yellow", "green", "aqua", "blue", "purple"]  # Rekordbox's 8

TRACK_COLUMNS = (
    "id, path, sha1, size, duration, artist, title, album, genre, year, bpm, musical_key, codec, "
    "bitrate, meta_source, comment, rating, color, kind, added_at, updated_at"
)


class NotFound(KeyError):
    pass


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # several processes share the catalogue (API, worker, CLI runs): wait for a lock rather
    # than fail, and use WAL so readers never block the writer
    conn = sqlite3.connect(db_path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    with contextlib.suppress(sqlite3.OperationalError):  # someone else may hold it right now
        conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='lib_tracks'").fetchone():
        cols = {r[1] for r in conn.execute("PRAGMA table_info(lib_tracks)")}
        if "kind" not in cols:  # added after the first release of the library
            conn.execute("ALTER TABLE lib_tracks ADD COLUMN kind TEXT NOT NULL DEFAULT 'track'")
    conn.executescript(SCHEMA)
    return conn


def _has_ingest(conn: sqlite3.Connection) -> bool:
    return bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ingest'").fetchone()
    )


def _rel(source_path: str, source_root: str) -> str:
    """'dj-music/DJ /Collection/HOUSE/x.mp3' style path: source folder name + path inside it."""
    root = Path(source_root)
    try:
        return str(Path(root.name) / Path(source_path).relative_to(root))
    except ValueError:
        return source_path


def add_event(
    conn: sqlite3.Connection,
    track_id: int,
    kind: str,
    summary: str,
    detail: dict | None = None,
    actor: str = "user",
    ts: float | None = None,
    dedupe_key: str | None = None,
) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO lib_events(track_id, ts, actor, kind, summary, detail, dedupe_key) "
        "VALUES (?,?,?,?,?,?,?)",
        (track_id, ts or time.time(), actor, kind, summary,
         json.dumps(detail) if detail else None, dedupe_key),
    )  # fmt: skip


def _read_meta(path: Path) -> dict[str, Any]:
    try:
        m = probe(path)
    except Exception as e:  # unreadable tags must not block the library
        log.debug("probe failed for %s: %s", path, e)
        return {}
    return {
        "artist": m.artist,
        "title": m.title,
        "album": m.album,
        "genre": m.genre,
        "year": m.year,
        "bpm": m.bpm_tag,
        "musical_key": m.key_tag,
        "codec": m.codec,
        "bitrate": m.bitrate_kbps,
        "duration": m.duration_s,
        "meta_source": m.meta_source,
    }


def sync_from_ingest(
    conn: sqlite3.Connection, progress: Callable[[int, int], None] | None = None
) -> int:
    """Create library tracks for newly ingested files and record where every copy came from.
    Idempotent: safe to run on every server start / after every ingest. Returns tracks added."""
    if not _has_ingest(conn):
        return 0
    rows = conn.execute(
        "SELECT source_path, source_root, status, sha1, dest_path, size, duration, updated_at, "
        "kind "
        "FROM ingest WHERE status IN ('copied','duplicate') AND dest_path IS NOT NULL "
        "ORDER BY status = 'duplicate', updated_at"
    ).fetchall()
    known = {r[0] for r in conn.execute("SELECT path FROM lib_tracks")}
    new = [r for r in rows if r["status"] == "copied" and r["dest_path"] not in known]
    new = [r for r in new if Path(r["dest_path"]).is_file()]

    with ThreadPoolExecutor(max_workers=8) as pool:
        metas = pool.map(lambda r: _read_meta(Path(r["dest_path"])), new)
        for i, (r, meta) in enumerate(zip(new, metas, strict=True), 1):
            now = time.time()
            meta["duration"] = meta.get("duration") or r["duration"]
            if not meta.get("title"):
                meta["title"] = Path(r["dest_path"]).stem
            kind = "acapella" if r["kind"] == "acapella" else "track"
            cols = ["path", "sha1", "size", "kind", "added_at", "updated_at", *meta]
            vals = [r["dest_path"], r["sha1"], r["size"], kind, r["updated_at"] or now, now,
                    *meta.values()]  # fmt: skip
            conn.execute(
                f"INSERT OR IGNORE INTO lib_tracks({', '.join(cols)}) "
                f"VALUES ({', '.join('?' * len(cols))})",
                vals,
            )
            if progress and (i % 100 == 0 or i == len(new)):
                progress(i, len(new))
    conn.commit()

    ids = {r[0]: r[1] for r in conn.execute("SELECT path, id FROM lib_tracks")}
    for r in rows:
        tid = ids.get(r["dest_path"])
        if tid is None:
            continue
        origin = _rel(r["source_path"], r["source_root"])
        if r["status"] == "copied":
            summary, key = f"Copied into the inbox from {origin}", f"ingest:{r['source_path']}"
        else:
            summary, key = (
                f"Identical copy found at {origin} (not copied again)",
                (f"dup:{r['source_path']}"),
            )
        add_event(
            conn, tid, "ingested" if r["status"] == "copied" else "duplicate", summary,
            {"source_path": r["source_path"], "inbox_path": r["dest_path"]},
            actor="pipeline", ts=r["updated_at"], dedupe_key=key,
        )  # fmt: skip
    conn.commit()
    return len(new)


# ---------------------------------------------------------------- reads
def _tags_by_track(conn: sqlite3.Connection, ids: list[int] | None = None) -> dict[int, list]:
    q = "SELECT track_id, category, tag FROM lib_tags"
    args: tuple = ()
    if ids is not None:
        q += f" WHERE track_id IN ({','.join('?' * len(ids))})"
        args = tuple(ids)
    out: dict[int, list] = {}
    for r in conn.execute(q + " ORDER BY category, tag", args):
        out.setdefault(r[0], []).append({"category": r[1], "tag": r[2]})
    return out


def _origins_by_path(conn: sqlite3.Connection) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    if not _has_ingest(conn):
        return out
    for r in conn.execute(
        "SELECT source_path, source_root, status, dest_path FROM ingest "
        "WHERE status IN ('copied','duplicate') AND dest_path IS NOT NULL ORDER BY status"
    ):
        rel = _rel(r[0], r[1])
        out.setdefault(r[3], []).append(
            {"path": r[0], "folder": str(Path(rel).parent), "status": r[2]}
        )
    return out


def _quality_rows(conn: sqlite3.Connection, ids: list[int] | None = None) -> dict[int, tuple]:
    q = "SELECT track_id, analysed_at, measurements, error FROM lib_quality"
    args: tuple = ()
    if ids is not None:
        q += f" WHERE track_id IN ({','.join('?' * len(ids))})"
        args = tuple(ids)
    return {r[0]: (r[1], r[2], r[3]) for r in conn.execute(q, args)}


def _quality(row: dict, q: tuple | None, cfg: GradingConfig | None) -> dict | None:
    """Graded at read time from stored measurements (+ the track's current title/duration)."""
    if q is None:
        return None
    analysed_at, measurements, error = q
    if error:
        return {"analysed_at": analysed_at, "error": error, "club": None, "set": None,
                "summary": "Analysis failed", "issues": [], "measurements": {}}  # fmt: skip
    m = json.loads(measurements or "{}")
    facts = {
        **m,
        **{k: row.get(k) for k in ("title", "artist", "album", "genre", "meta_source")},
        "duration": m.get("duration") or row.get("duration"),
    }
    rep = grade(facts, cfg)
    return {"analysed_at": analysed_at, "error": None, "measurements": m, **rep.to_dict()}


def _track_dict(
    row: sqlite3.Row,
    tags: list,
    origins: list,
    q: tuple | None = None,
    cfg: GradingConfig | None = None,
) -> dict:
    d = dict(row)
    d["tags"] = tags
    d["origins"] = origins
    d["filename"] = Path(d["path"]).name
    d["quality"] = _quality(d, q, cfg)
    d["mik"] = None
    return d


def _mik_rows(conn: sqlite3.Connection, ids: list[int] | None = None) -> dict[int, dict]:
    q = "SELECT track_id, camelot, energy, cues, by_mik FROM lib_mik"
    args: tuple = ()
    if ids is not None:
        q += f" WHERE track_id IN ({','.join('?' * len(ids))})"
        args = tuple(ids)
    return {
        r[0]: {"key": r[1], "energy": r[2], "cues": json.loads(r[3] or "[]"), "by_mik": bool(r[4])}
        for r in conn.execute(q, args)
    }


def list_tracks(conn: sqlite3.Connection, grading: GradingConfig | None = None) -> list[dict]:
    tags = _tags_by_track(conn)
    origins = _origins_by_path(conn)
    quality = _quality_rows(conn)
    mik = _mik_rows(conn)
    preferred = {r[0] for r in conn.execute("SELECT track_id FROM lib_prefs WHERE preferred=1")}
    rows = conn.execute(f"SELECT {TRACK_COLUMNS} FROM lib_tracks ORDER BY artist, title")
    out = []
    for r in rows:
        d = _track_dict(
            r, tags.get(r["id"], []), origins.get(r["path"], []), quality.get(r["id"]), grading
        )
        d["mik"] = mik.get(r["id"])
        d["preferred"] = r["id"] in preferred
        out.append(d)
    return out


def get_track(
    conn: sqlite3.Connection, track_id: int, grading: GradingConfig | None = None
) -> dict:
    row = conn.execute(
        f"SELECT {TRACK_COLUMNS} FROM lib_tracks WHERE id = ?", (track_id,)
    ).fetchone()
    if not row:
        raise NotFound(track_id)
    origins = _origins_by_path(conn).get(row["path"], [])
    tags = _tags_by_track(conn, [track_id]).get(track_id, [])
    q = _quality_rows(conn, [track_id]).get(track_id)
    d = _track_dict(row, tags, origins, q, grading)
    d["mik"] = _mik_rows(conn, [track_id]).get(track_id)
    from djpipe.library import categories

    d["crate"] = categories.crate(conn, track_id)
    d["preferred"] = bool(
        conn.execute(
            "SELECT 1 FROM lib_prefs WHERE track_id = ? AND preferred = 1", (track_id,)
        ).fetchone()
    )
    return d


def tracks_needing_quality(conn: sqlite3.Connection, force: bool = False) -> list[tuple[int, Path]]:
    """Library tracks with no quality analysis yet, or whose file changed since."""
    rows = conn.execute(
        "SELECT t.id, t.path, q.file_size FROM lib_tracks t "
        "LEFT JOIN lib_quality q ON q.track_id = t.id ORDER BY t.id"
    ).fetchall()
    out = []
    for tid, path, size in rows:
        p = Path(path)
        if not p.is_file():
            continue
        if force or size is None or p.stat().st_size != size:
            out.append((tid, p))
    return out


def save_quality(
    conn: sqlite3.Connection,
    track_id: int,
    measurements: dict[str, Any] | None,
    error: str | None = None,
    grading: GradingConfig | None = None,
) -> None:
    """Store measurements and record the result in the track's activity trail."""
    path = track_path(conn, track_id)
    now = time.time()
    conn.execute(
        "INSERT OR REPLACE INTO lib_quality(track_id, analysed_at, file_size, measurements, error) "
        "VALUES (?,?,?,?,?)",
        (track_id, now, path.stat().st_size if path.is_file() else None,
         json.dumps(measurements) if measurements else None, error),
    )  # fmt: skip
    if error:
        summary = f"Quality check failed: {error[:120]}"
    else:
        q = get_track(conn, track_id, grading)["quality"]
        top = next((i["message"] for i in q["issues"] if i["severity"] != "info"), None)
        summary = f"Quality check: Club {q['club']} · Sets {q['set']}" + (f". {top}" if top else "")
    add_event(conn, track_id, "analysed", summary, {"error": error} if error else None,
              actor="pipeline", ts=now)  # fmt: skip
    conn.commit()


def track_path(conn: sqlite3.Connection, track_id: int) -> Path:
    row = conn.execute("SELECT path FROM lib_tracks WHERE id = ?", (track_id,)).fetchone()
    if not row:
        raise NotFound(track_id)
    return Path(row[0])


def events(conn: sqlite3.Connection, track_id: int | None = None, limit: int = 200) -> list[dict]:
    q = (
        "SELECT e.id, e.track_id, e.ts, e.actor, e.kind, e.summary, e.detail, "
        "t.artist, t.title FROM lib_events e JOIN lib_tracks t ON t.id = e.track_id"
    )
    args: tuple = ()
    if track_id is not None:
        q += " WHERE e.track_id = ?"
        args = (track_id,)
    q += " ORDER BY e.ts DESC, e.id DESC LIMIT ?"
    out = []
    for r in conn.execute(q, (*args, limit)):
        d = dict(r)
        d["detail"] = json.loads(d["detail"]) if d["detail"] else None
        out.append(d)
    return out


def tag_vocabulary(conn: sqlite3.Connection) -> dict[str, list[dict]]:
    """{category: [{tag, count}]}: every category starts with the defaults, even when empty."""
    vocab: dict[str, list[dict]] = {c: [] for c in DEFAULT_CATEGORIES}
    for r in conn.execute(
        "SELECT category, tag, COUNT(*) FROM lib_tags GROUP BY category, tag ORDER BY category, tag"
    ):
        vocab.setdefault(r[0], []).append({"tag": r[1], "count": r[2]})
    return vocab


# ---------------------------------------------------------------- writes (each leaves a trail)
def update_track(conn: sqlite3.Connection, track_id: int, changes: dict[str, Any]) -> dict:
    before = get_track(conn, track_id)
    changes = {k: v for k, v in changes.items() if k in EDITABLE and before.get(k) != v}
    if "rating" in changes:
        changes["rating"] = max(0, min(5, int(changes["rating"] or 0)))
    if "color" in changes and changes["color"] not in (None, "", *COLORS):
        raise ValueError(f"color must be one of {COLORS}")
    if not changes:
        return before
    sets = ", ".join(f"{k} = ?" for k in changes)
    conn.execute(
        f"UPDATE lib_tracks SET {sets}, updated_at = ? WHERE id = ?",
        (*changes.values(), time.time(), track_id),
    )
    for k, v in changes.items():
        label = k.replace("musical_key", "key").replace("_", " ")
        old = before.get(k)
        summary = (
            f"Set {label} to '{v}'" if old in (None, "", 0) else f"Changed {label}: '{old}' → '{v}'"
        )
        if v in (None, "") or (k == "rating" and not v):
            summary = f"Cleared {label}"
        add_event(conn, track_id, "edited", summary, {"field": k, "from": old, "to": v})
    conn.commit()
    return get_track(conn, track_id)


def add_tag(conn: sqlite3.Connection, track_id: int, category: str, tag: str) -> dict:
    category, tag = category.strip(), tag.strip()
    if not category or not tag:
        raise ValueError("category and tag are required")
    get_track(conn, track_id)
    cur = conn.execute(
        "INSERT OR IGNORE INTO lib_tags(track_id, category, tag) VALUES (?,?,?)",
        (track_id, category, tag),
    )
    if cur.rowcount:
        add_event(conn, track_id, "tagged", f"Tagged {category}: {tag}",
                  {"category": category, "tag": tag})  # fmt: skip
    conn.commit()
    return get_track(conn, track_id)


def remove_tag(conn: sqlite3.Connection, track_id: int, category: str, tag: str) -> dict:
    cur = conn.execute(
        "DELETE FROM lib_tags WHERE track_id = ? AND category = ? AND tag = ?",
        (track_id, category, tag),
    )
    if cur.rowcount:
        add_event(conn, track_id, "untagged", f"Removed {category}: {tag}",
                  {"category": category, "tag": tag})  # fmt: skip
    conn.commit()
    return get_track(conn, track_id)


# ---------------------------------------------------------------- Mixed In Key
def import_mik(
    conn: sqlite3.Connection,
    force: bool = False,
    progress: Callable[[int, int], None] | None = None,
) -> dict[str, int]:
    """Read Mixed In Key's key / energy / cue tags from every library file that changed since
    the last read. Key changes also update the track's key, and each new result is logged."""
    rows = conn.execute(
        "SELECT t.id, t.path, t.musical_key, m.file_size, m.file_mtime, m.energy, m.camelot "
        "FROM lib_tracks t LEFT JOIN lib_mik m ON m.track_id = t.id"
    ).fetchall()
    stats = {"read": 0, "unchanged": 0, "with_mik": 0, "new_results": 0, "missing": 0}
    for i, (tid, path, cur_key, size, mtime, old_energy, old_key) in enumerate(rows, 1):
        p = Path(path)
        if not p.is_file():
            stats["missing"] += 1
            continue
        st = p.stat()
        if not force and size == st.st_size and mtime == st.st_mtime:
            stats["unchanged"] += 1
            continue
        data = mik_tags.read(p)
        stats["read"] += 1
        conn.execute(
            "INSERT OR REPLACE INTO lib_mik(track_id, read_at, file_size, file_mtime, camelot, "
            "energy, cues, by_mik) VALUES (?,?,?,?,?,?,?,?)",
            (tid, time.time(), st.st_size, st.st_mtime, data.key, data.energy,
             json.dumps(data.cues), int(data.by_mik)),
        )  # fmt: skip
        if data.key and data.key != cur_key:
            conn.execute("UPDATE lib_tracks SET musical_key = ? WHERE id = ?", (data.key, tid))
        if data.by_mik:
            stats["with_mik"] += 1
            if (data.energy, data.key) != (old_energy, old_key):
                stats["new_results"] += 1
                bits = [data.key, f"Energy {data.energy}" if data.energy else None,
                        f"{len(data.cues)} cue points" if data.cues else None]  # fmt: skip
                add_event(conn, tid, "mik", "Mixed In Key: " + " · ".join(b for b in bits if b),
                          data.to_dict(), actor="pipeline")  # fmt: skip
        if progress and (i % 200 == 0 or i == len(rows)):
            progress(i, len(rows))
    conn.commit()
    return stats


def mik_todo(
    conn: sqlite3.Connection, skip_grades: tuple[str, ...] = ("D",), grading=None
) -> list[dict]:
    """Tracks Mixed In Key hasn't analysed yet, minus ones not worth analysing (grade D)."""
    out = []
    for t in list_tracks(conn, grading):
        if t["mik"] and t["mik"]["by_mik"]:
            continue
        q = t["quality"]
        if q and not q.get("error") and q["club"] in skip_grades:
            continue
        out.append(t)
    return out


# ---------------------------------------------------------------- duplicates
def library_with_versions(
    conn: sqlite3.Connection, grading: GradingConfig | None = None, duration_tol_s: float = 3.0
) -> list[dict]:
    """All tracks, each with ``versions``: its song, duplicates and variants."""
    from djpipe.library import categories, edits, versions

    tracks = list_tracks(conn, grading)
    info = versions.group(tracks, duration_tol_s)
    grids = edits.grid_summaries(conn)
    crates = categories.crates(conn)
    for t in tracks:
        t["versions"] = info[t["id"]]
        t["grid"] = grids.get(t["id"])
        t["crate"] = crates.get(t["id"])
    return tracks


def keep_copy(
    conn: sqlite3.Connection,
    track_id: int,
    grading: GradingConfig | None = None,
    duration_tol_s: float = 3.0,
) -> list[int]:
    """Make ``track_id`` the copy kept in All Tracks, over its duplicates. Returns the group."""
    tracks = {t["id"]: t for t in library_with_versions(conn, grading, duration_tol_s)}
    if track_id not in tracks:
        raise NotFound(track_id)
    v = tracks[track_id]["versions"]
    if not v["duplicates"]:
        raise ValueError("this track has no duplicates to choose between")
    group = [track_id, *v["duplicates"]]
    previous = next((i for i in group if tracks[i]["versions"]["duplicate_of"] is None), None)
    conn.executemany(
        "INSERT INTO lib_prefs(track_id, preferred) VALUES (?, ?) "
        "ON CONFLICT(track_id) DO UPDATE SET preferred = excluded.preferred",
        [(i, int(i == track_id)) for i in group],
    )
    if previous != track_id:
        add_event(conn, track_id, "kept",
                  f"Chosen as the copy to keep (over {len(group) - 1} duplicate"
                  f"{'s' if len(group) > 2 else ''})",
                  {"group": group, "previous": previous})  # fmt: skip
        if previous is not None:
            add_event(conn, previous, "kept",
                      f"Replaced as the kept copy by #{track_id}",
                      {"group": group, "kept": track_id})  # fmt: skip
    conn.commit()
    return group
