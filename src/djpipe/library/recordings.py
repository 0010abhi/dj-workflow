"""Your own recordings (voice memos): catalogue, Voice Memos metadata, de-duplication rules
and the recording-quality verdict.

Light on purpose (sqlite + stdlib): the API imports it. Decoding and measuring audio lives in
``djpipe.audio.recording``; the import itself in ``djpipe.pipeline.recordings``.

A recording is graded for what it is (a take of a voice or an instrument, an idea), never
against the club rules: a phone memo would always fail those.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS rec_items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    uid          TEXT,                  -- Voice Memos' own id: stays the same when you edit it
    hash         TEXT NOT NULL UNIQUE,  -- sha256 of the library copy
    path         TEXT NOT NULL UNIQUE,  -- 08_Recordings/Library/...
    recorded_at  TEXT,                  -- ISO, UTC
    duration     REAL,
    title        TEXT,                  -- yours (Voice Memos titles are encrypted on disk)
    kind         TEXT,                  -- yours: idea | singing | guitar | instrument | sample | speech | other
    notes        TEXT,
    source       TEXT,                  -- where it was first imported from
    fingerprint  TEXT,                  -- chromaprint (json), finds re-encoded copies
    imported_at  REAL NOT NULL,
    updated_at   REAL,                  -- set when a newer edit replaced the audio
    analysis     TEXT,                  -- measurements (json)
    analysed_at  REAL,
    error        TEXT
);
CREATE INDEX IF NOT EXISTS idx_rec_uid ON rec_items(uid);
CREATE TABLE IF NOT EXISTS rec_copies (
    hash         TEXT PRIMARY KEY,      -- a file we saw and did not add again
    item_id      INTEGER NOT NULL,
    source_path  TEXT NOT NULL,
    reason       TEXT NOT NULL,         -- same_file | same_audio | older_edit
    seen_at      REAL NOT NULL
);
"""

KINDS = ("idea", "singing", "guitar", "instrument", "sample", "speech", "other")
AUDIO_EXT = {".m4a", ".wav", ".aif", ".aiff", ".mp3", ".caf", ".flac", ".aac", ".qta"}
# Voice Memos filenames: "20220707 025259-47A256BF.m4a"; Finder adds " 2" for "Keep both"
MEMO_NAME = re.compile(r"^(\d{8}) (\d{6})(?:-([0-9A-F]{8}))?(?: \d+)?$")
APPLE_EPOCH = datetime(2001, 1, 1, tzinfo=UTC)


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


# ---------------------------------------------------------------- Voice Memos metadata
@dataclass
class MemoInfo:
    uid: str | None
    recorded_at: str | None
    duration: float | None


def read_memo_db(folder: Path) -> dict[str, MemoInfo]:
    """filename -> MemoInfo from a copied CloudRecordings.db (and its -wal/-shm) in ``folder``.

    The database is copied to a temp dir first, so the copy in the inbox is never touched
    (SQLite writes to the -shm file even when only reading a WAL database)."""
    db = folder / "CloudRecordings.db"
    if not db.is_file():
        return {}
    with tempfile.TemporaryDirectory() as tmp:
        for f in folder.glob("CloudRecordings.db*"):
            shutil.copy2(f, Path(tmp) / f.name)
        try:
            c = sqlite3.connect(Path(tmp) / "CloudRecordings.db")
            rows = c.execute(
                "SELECT ZPATH, ZUNIQUEID, ZDATE, ZDURATION FROM ZCLOUDRECORDING "
                "WHERE ZPATH IS NOT NULL"
            ).fetchall()
            c.close()
        except sqlite3.Error:
            return {}
    out = {}
    for zpath, uid, zdate, dur in rows:
        when = (APPLE_EPOCH + timedelta(seconds=zdate)).isoformat() if zdate else None
        out[Path(zpath).name] = MemoInfo(uid, when, float(dur) if dur else None)
    return out


def memo_info(path: Path, db: dict[str, MemoInfo]) -> MemoInfo:
    """What we know of one file: from the Voice Memos DB, else from its name, else its date."""
    m = MEMO_NAME.match(path.stem)
    canonical = f"{m.group(1)} {m.group(2)}{'-' + m.group(3) if m.group(3) else ''}" if m else None
    info = db.get(path.name) or (db.get(canonical + path.suffix) if canonical else None)
    if info:
        return info
    if m:
        when = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").isoformat()
        return MemoInfo(None, when, None)  # name time is local; good enough to sort and name
    when = datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat()
    return MemoInfo(None, when, None)


def library_name(info: MemoInfo, digest: str, suffix: str) -> Path:
    """2022/2022-07-07 0252 1a2b3c4d.m4a: sortable, unique, readable in Finder."""
    try:
        when = datetime.fromisoformat(info.recorded_at or "")
        if when.tzinfo:
            when = when.astimezone()  # show the local time the memo was recorded at
        stamp, year = when.strftime("%Y-%m-%d %H%M"), when.strftime("%Y")
    except ValueError:
        stamp, year = "undated", "undated"
    return Path(year) / f"{stamp} {digest[:8]}{suffix.lower()}"


# ---------------------------------------------------------------- catalogue
COLS = (
    "id, uid, hash, path, recorded_at, duration, title, kind, notes, source, imported_at, "
    "updated_at, analysis, analysed_at, error"
)


def _item(row: sqlite3.Row | tuple, copies: int = 0) -> dict:
    d = dict(zip(COLS.split(", "), tuple(row), strict=True))
    m = json.loads(d.pop("analysis") or "null")
    d["measurements"] = m
    d["filename"] = Path(d["path"]).name
    d["copies"] = copies
    d["assessment"] = asdict(assess(m)) if m else None
    return d


def items(conn: sqlite3.Connection) -> list[dict]:
    ensure(conn)
    counts = dict(conn.execute("SELECT item_id, COUNT(*) FROM rec_copies GROUP BY item_id"))
    rows = conn.execute(f"SELECT {COLS} FROM rec_items ORDER BY recorded_at DESC, id DESC")
    return [_item(r, counts.get(r[0], 0)) for r in rows]


def item(conn: sqlite3.Connection, item_id: int) -> dict:
    ensure(conn)
    r = conn.execute(f"SELECT {COLS} FROM rec_items WHERE id=?", (item_id,)).fetchone()
    if r is None:
        raise KeyError(item_id)
    n = conn.execute("SELECT COUNT(*) FROM rec_copies WHERE item_id=?", (item_id,)).fetchone()[0]
    return _item(r, n)


def copies(conn: sqlite3.Connection, item_id: int) -> list[dict]:
    ensure(conn)
    rows = conn.execute(
        "SELECT source_path, reason, seen_at FROM rec_copies WHERE item_id=? ORDER BY seen_at",
        (item_id,),
    )
    return [{"source_path": p, "reason": r, "seen_at": t} for p, r, t in rows]


def update(conn: sqlite3.Connection, item_id: int, changes: dict[str, Any]) -> dict:
    allowed = {k: v for k, v in changes.items() if k in ("title", "kind", "notes")}
    if allowed.get("kind") not in (None, "", *KINDS):
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if allowed:
        sets = ", ".join(f"{k}=?" for k in allowed)
        conn.execute(
            f"UPDATE rec_items SET {sets} WHERE id=?",
            (*[v or None for v in allowed.values()], item_id),
        )
        conn.commit()
    return item(conn, item_id)


def save_analysis(
    conn: sqlite3.Connection, item_id: int, m: dict | None, error: str | None = None
) -> None:
    conn.execute(
        "UPDATE rec_items SET analysis=?, analysed_at=?, error=?, duration=COALESCE(?, duration) "
        "WHERE id=?",
        (json.dumps(m) if m else None, time.time(), error, (m or {}).get("duration"), item_id),
    )
    conn.commit()


def needing_analysis(conn: sqlite3.Connection, force: bool = False) -> list[tuple[int, Path]]:
    ensure(conn)
    q = "SELECT id, path FROM rec_items" + ("" if force else " WHERE analysed_at IS NULL")
    return [(i, Path(p)) for i, p in conn.execute(q + " ORDER BY id")]


def audio_path(conn: sqlite3.Connection, item_id: int) -> Path:
    r = conn.execute("SELECT path FROM rec_items WHERE id=?", (item_id,)).fetchone()
    if r is None or not Path(r[0]).is_file():
        raise KeyError(item_id)
    return Path(r[0])


# ---------------------------------------------------------------- the verdict
@dataclass
class RecIssue:
    code: str
    severity: str  # bad | warn | info
    message: str
    fix: str | None = None


@dataclass
class Assessment:
    verdict: str  # ready | cleanup | idea | unknown
    label: str
    summary: str
    issues: list[RecIssue] = field(default_factory=list)


VERDICT_LABEL = {
    "ready": "Usable as-is",
    "cleanup": "Usable after cleanup",
    "idea": "Idea only: re-record",
    "unknown": "Not checked",
}


def assess(m: dict | None) -> Assessment:
    """Grade a recording for use in a production: a sample, a vocal, a guitar take.

    ``m`` is what ``djpipe.audio.recording.analyse`` measured."""
    if not m:
        return Assessment("unknown", VERDICT_LABEL["unknown"], "Not analysed yet")
    issues: list[RecIssue] = []
    add = issues.append
    clip, hot = m.get("clip_ratio") or 0.0, m.get("hot_ratio") or 0.0
    if clip > 1e-3 or hot > 5e-3:
        add(RecIssue("clipped", "bad",
                     "Distorted: the input was too loud and the peaks clipped. Clipping can't be "
                     "undone afterwards.",
                     "Re-record about an arm's length from the phone, or sing/play a little softer."))  # fmt: skip
    elif clip > 1e-5 or hot > 5e-4:
        add(RecIssue("clipped_some", "warn", "A few peaks clipped (short crackles on the loudest notes).",
                     "Usually fine for an idea; for a final take keep more distance from the mic."))  # fmt: skip
    snr = m.get("snr_db")
    if snr is not None:
        if snr < 15:
            add(RecIssue("noisy", "bad",
                         f"Noisy: the background is only {snr:.0f} dB below the performance.",
                         "Noise reduction would damage the take; record again in a quieter room."))  # fmt: skip
        elif snr < 28:
            add(RecIssue("noise", "warn",
                         f"Background noise is audible ({snr:.0f} dB below the performance).",
                         "Noise reduction (Ableton/Audacity/RX) on the quiet parts, gentle settings."))  # fmt: skip
    if (m.get("hum_db") or 0) >= 10:
        add(RecIssue("hum", "warn", f"Electrical hum at {m.get('hum_hz'):.0f} Hz.",
                     "A narrow notch (EQ) at that frequency and its first harmonics removes it."))  # fmt: skip
    peak = m.get("peak_dbfs")
    if peak is not None and peak < -24 and not any(i.severity == "bad" for i in issues):
        add(RecIssue("quiet", "warn", f"Recorded very quietly (peaks at {peak:.0f} dBFS).",
                     "Turn it up (normalise) before use: the noise comes up with it."))  # fmt: skip
    if (m.get("rumble_db") or -99) > -12:
        add(RecIssue("rumble", "warn", "A lot of low rumble (handling, wind, traffic, a desk).",
                     "High-pass (low cut) at 80-100 Hz for vocals, 60-80 Hz for guitar."))  # fmt: skip
    ceil = m.get("ceiling_hz")
    if ceil and ceil < 11000:
        add(RecIssue("dull", "info", f"Narrow top end (nothing above {ceil / 1000:.1f} kHz): phone-call quality.",
                     "Fine for a reference or lo-fi texture; not for a lead vocal."))  # fmt: skip
    lead, tail = m.get("lead_silence_s") or 0, m.get("tail_silence_s") or 0
    if lead > 3 or tail > 3:
        add(RecIssue("silence", "info", f"Silence/handling to trim: {lead:.0f} s at the start, {tail:.0f} s at the end."))  # fmt: skip
    if (m.get("duration") or 0) < 4:
        add(RecIssue("short", "info", "Very short: probably a test or an accidental tap."))
    sev = {i.severity for i in issues}
    verdict = "idea" if "bad" in sev else "cleanup" if "warn" in sev else "ready"
    bits = []
    if m.get("guess"):
        bits.append(m["guess"])
    if m.get("key"):
        bits.append(m["key"])
    if m.get("tempo"):
        bits.append(f"{m['tempo']:.0f} BPM")
    summary = " · ".join(bits) if bits else VERDICT_LABEL[verdict]
    return Assessment(verdict, VERDICT_LABEL[verdict], summary, issues)
