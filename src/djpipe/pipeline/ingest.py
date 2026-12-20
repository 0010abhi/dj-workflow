"""Step 0: gather DJ tracks from wherever they live into 00_Legacy_Inbox.

scan sources -> classify (track vs sample-pack material) -> copy tracks (verified, deduped by
sha1) -> manifest. Originals are never modified. Every decision is stored in the catalog's
``ingest`` table, so re-runs only look at new/changed files and the manifest always says where
each inbox file came from (that's what lets you decide when the originals can be deleted).
"""

from __future__ import annotations

import csv
import logging
import os
import shutil
import sqlite3
import stat
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from djpipe.core.config import Settings
from djpipe.core.paths import PipelinePaths
from djpipe.library.classify import Kind, classify, duration_s, is_excluded, stem_groups
from djpipe.library.scanner import content_hash

log = logging.getLogger(__name__)

Progress = Callable[[str, int, int], None]

SCHEMA = """
CREATE TABLE IF NOT EXISTS ingest (
    source_path TEXT PRIMARY KEY,
    source_root TEXT NOT NULL,
    size        INTEGER NOT NULL,
    mtime       REAL NOT NULL,
    duration    REAL,
    kind        TEXT NOT NULL,
    reason      TEXT,
    status      TEXT NOT NULL,   -- planned | copied | duplicate | ignored | error
    sha1        TEXT,
    dest_path   TEXT,
    updated_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ingest_sha1 ON ingest(sha1);
"""

DONE = ("copied", "duplicate")
SKIP_DIRS = {"node_modules", "__MACOSX", "site-packages"}
SKIP_SUFFIXES = (".app", ".photoslibrary", ".logicx", ".band")


@dataclass
class Row:
    source_path: Path
    source_root: Path
    size: int
    mtime: float
    duration: float | None = None
    kind: str = ""
    reason: str = ""
    status: str = "planned"
    sha1: str | None = None
    dest_path: Path | None = None


@dataclass
class FolderSummary:
    tracks: int = 0
    done: int = 0
    other: int = 0  # samples, short files, unreadable: left where they are
    track_bytes: int = 0

    @property
    def all_tracks_ingested(self) -> bool:
        return self.tracks > 0 and self.done == self.tracks


@dataclass
class IngestResult:
    rows: list[Row]
    manifest_path: Path
    counts: Counter = field(default_factory=Counter)
    folders: dict[str, FolderSummary] = field(default_factory=dict)
    bytes_to_copy: int = 0


def _noop(stage: str, done: int, total: int) -> None:
    pass


def iter_candidates(
    root: Path, extensions: set[str], exclude: list[str], skip: Path
) -> Iterator[tuple[Path, str | None]]:
    """Yield (audio file, matched exclude pattern or None). Excluded folders are pruned, so huge
    sample libraries aren't walked at all."""
    for dirpath, dirnames, filenames in os.walk(root):
        d = Path(dirpath)
        keep = []
        for name in sorted(dirnames):
            sub = d / name
            if name.startswith(".") or name in SKIP_DIRS or name.endswith(SKIP_SUFFIXES):
                continue
            if sub == skip or is_excluded(sub, exclude):
                continue
            keep.append(name)
        dirnames[:] = keep
        for name in sorted(filenames):
            if name.startswith("._") or Path(name).suffix.lower() not in extensions:
                continue
            p = d / name
            yield p, is_excluded(p, exclude)


def _label(root: Path, roots: list[Path]) -> str:
    """Inbox subfolder for a source: its name, plus the parent's if two sources share a name."""
    if sum(r.name == root.name for r in roots) > 1:
        return f"{root.parent.name}_{root.name}"
    return root.name


def _unique_dest(dest: Path) -> Path:
    if not dest.exists():
        return dest
    for i in range(2, 10_000):
        cand = dest.with_name(f"{dest.stem} ({i}){dest.suffix}")
        if not cand.exists():
            return cand
    raise RuntimeError(f"no free name for {dest}")


def _unlock(path: Path) -> None:
    """Clear Finder's 'Locked' flag (uchg), which copy2 carries over from locked originals.
    Inbox copies are ours: later steps retag and move them."""
    flags = getattr(os.stat(path, follow_symlinks=False), "st_flags", 0)
    if flags & stat.UF_IMMUTABLE and hasattr(os, "chflags"):
        os.chflags(path, flags & ~stat.UF_IMMUTABLE)


def _copy_verified(src: Path, dest: Path, sha1: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    try:
        shutil.copy2(src, part)
        _unlock(part)
        if content_hash(part) != sha1:
            raise OSError("copy verification failed (hash mismatch)")
        part.rename(dest)
    except BaseException:
        if part.exists():
            _unlock(part)
            part.unlink()
        raise


class IngestDB:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.executescript(SCHEMA)

    def get(self, path: Path) -> Row | None:
        r = self.conn.execute(
            "SELECT source_path, source_root, size, mtime, duration, kind, reason, status, sha1, "
            "dest_path FROM ingest WHERE source_path = ?",
            (str(path),),
        ).fetchone()
        if not r:
            return None
        return Row(
            Path(r[0]),
            Path(r[1]),
            r[2],
            r[3],
            r[4],
            r[5],
            r[6] or "",
            r[7],
            r[8],
            Path(r[9]) if r[9] else None,
        )

    def copied_dest_for(self, sha1: str) -> Path | None:
        for (dest,) in self.conn.execute(
            "SELECT dest_path FROM ingest WHERE sha1 = ? AND status = 'copied'", (sha1,)
        ):
            if dest and Path(dest).is_file():
                return Path(dest)
        return None

    def save(self, rows: list[Row]) -> None:
        now = time.time()
        self.conn.executemany(
            "INSERT OR REPLACE INTO ingest VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [
                (
                    str(r.source_path),
                    str(r.source_root),
                    r.size,
                    r.mtime,
                    r.duration,
                    r.kind,
                    r.reason,
                    r.status,
                    r.sha1,
                    str(r.dest_path) if r.dest_path else None,
                    now,
                )
                for r in rows
            ],
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()


def _folder_key(row: Row) -> str:
    """Group by source + first sub-folder: e.g. 'Downloads/Music2025'."""
    rel = row.source_path.relative_to(row.source_root)
    head = rel.parts[0] if len(rel.parts) > 1 else "(loose files)"
    return f"{row.source_root.name}/{head}"


def run_ingest(
    settings: Settings,
    sources: list[Path] | None = None,
    apply_changes: bool = False,
    progress: Progress = _noop,
) -> IngestResult:
    paths = PipelinePaths(settings.root)
    paths.ensure()
    roots = [Path(s).expanduser().resolve() for s in (sources or settings.ingest.sources)]
    for r in roots:
        if not r.is_dir():
            # e.g. an external SSD that isn't plugged in: say so, don't fail the whole run
            log.warning("source not found (not mounted?): %s", r)
    roots = [r for r in roots if r.is_dir()]
    exts = set(settings.scan.extensions)
    exclude = settings.ingest.exclude
    db = IngestDB(paths.catalog_db)

    # 1. discover
    found: list[tuple[Path, Path, str | None]] = []
    for root in roots:
        for p, excl in iter_candidates(root, exts, exclude, settings.root.resolve()):
            found.append((root, p, excl))
        progress("scan", len(found), len(found))

    # 2. classify (re-use stored decisions for unchanged files)
    rows: list[Row] = []
    todo: list[Row] = []
    for root, p, excl in found:
        try:
            st = p.stat()
        except OSError:
            continue
        prev = db.get(p)
        if prev and prev.size == st.st_size and prev.mtime == st.st_mtime and prev.status in DONE:
            rows.append(prev)
            continue
        row = Row(p, root, st.st_size, st.st_mtime)
        if prev and prev.size == st.st_size and prev.mtime == st.st_mtime:
            row.duration = prev.duration  # unchanged file: skip re-reading the header
        if excl:
            row.kind, row.reason, row.status = Kind.EXCLUDED, f"matches '{excl}'", "ignored"
            rows.append(row)
        else:
            todo.append(row)

    with ThreadPoolExecutor(max_workers=8) as pool:
        for i, (row, dur) in enumerate(
            zip(
                todo, pool.map(lambda r: r.duration or duration_s(r.source_path), todo), strict=True
            ),
            1,
        ):
            row.duration = dur
            kind, row.reason = classify(
                row.source_path, row.source_root, dur, settings.scan.min_duration_s
            )
            row.kind = kind
            row.status = "planned" if kind in (Kind.TRACK, Kind.ACAPELLA) else "ignored"
            rows.append(row)
            if i % 200 == 0 or i == len(todo):
                progress("classify", i, len(todo))

    # multitrack stem exports: every file in the folder is exactly as long as the song
    tracks = [r for r in rows if r.kind == Kind.TRACK and r.duration]
    stems = stem_groups([(r.source_path, r.duration) for r in tracks])
    for row in tracks:
        if (n := stems.get(row.source_path)) and row.status != "copied":
            row.kind, row.status = Kind.SAMPLE, "ignored"
            row.reason = f"{n} files in this folder are exactly as long (multitrack stems)"

    # 3. copy
    planned = [r for r in rows if r.status == "planned"]
    # Decisions are stored even on a dry run (only our own state, not your files), so the next
    # run doesn't re-read thousands of sample headers.
    db.save([r for r in rows if r.status in ("ignored", "planned")])
    if apply_changes:
        for i, row in enumerate(planned, 1):
            try:
                row.sha1 = content_hash(row.source_path)
                existing = db.copied_dest_for(row.sha1)
                if existing:
                    row.status, row.dest_path = "duplicate", existing
                    row.reason = "identical file already in inbox"
                else:
                    rel = row.source_path.relative_to(row.source_root)
                    dest = _unique_dest(paths.legacy_inbox / _label(row.source_root, roots) / rel)
                    _copy_verified(row.source_path, dest, row.sha1)
                    row.status, row.dest_path = "copied", dest
            except OSError as e:
                row.status, row.reason = "error", str(e)
                log.warning("could not ingest %s: %s", row.source_path, e)
            db.save([row])  # per file: an interrupted run resumes cleanly
            progress("copy", i, len(planned))
    db.close()

    # 4. summarise + manifest
    result = IngestResult(rows=rows, manifest_path=paths.exports / "ingest_manifest.csv")
    folders: dict[str, FolderSummary] = defaultdict(FolderSummary)
    for r in rows:
        result.counts[
            r.status
            if r.kind == Kind.TRACK
            else f"acapella {r.status}"
            if r.kind == Kind.ACAPELLA
            else r.kind
        ] += 1
        f = folders[_folder_key(r)]
        if r.kind == Kind.TRACK:
            f.tracks += 1
            f.track_bytes += r.size
            f.done += r.status in DONE
        else:
            f.other += 1
    result.folders = dict(sorted(folders.items()))
    result.bytes_to_copy = sum(r.size for r in rows if r.status == "planned")

    paths.exports.mkdir(parents=True, exist_ok=True)
    with result.manifest_path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["status", "kind", "reason", "minutes", "source_path", "inbox_path", "sha1"])
        for r in sorted(rows, key=lambda r: str(r.source_path)):
            w.writerow(
                [
                    r.status,
                    r.kind,
                    r.reason,
                    f"{r.duration / 60:.1f}" if r.duration else "",
                    r.source_path,
                    r.dest_path or "",
                    r.sha1 or "",
                ]
            )
    return result


def collapse_folders(
    folders: dict[str, FolderSummary], max_rows_per_source: int = 25
) -> dict[str, FolderSummary]:
    """Library-style sources (one folder per artist) would flood the table: merge them into
    one '<source>/*' row when a source has more than ``max_rows_per_source`` folders."""
    by_source: dict[str, list[str]] = defaultdict(list)
    for k in folders:
        by_source[k.split("/", 1)[0]].append(k)
    out: dict[str, FolderSummary] = {}
    for src, keys in by_source.items():
        with_tracks = [k for k in keys if folders[k].tracks]
        if len(with_tracks) <= max_rows_per_source:
            out.update({k: folders[k] for k in keys})
            continue
        merged = FolderSummary()
        for k in keys:
            f = folders[k]
            merged.tracks += f.tracks
            merged.done += f.done
            merged.other += f.other
            merged.track_bytes += f.track_bytes
        out[f"{src}/* ({len(keys)} folders)"] = merged
    return out
