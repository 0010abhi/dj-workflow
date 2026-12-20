"""Production material: DAW projects, sample packs, loops, notes.

Unlike DJ tracks these are copied as whole folders with their structure intact (a Logic or
Ableton project only opens if its files stay where the project expects them), into
``06_Production/<source>/<folder>/``. Every file is hash-verified; nothing at the source is
changed. Skipped on purpose:
  * macOS litter (``._*``, ``.DS_Store``)
  * zips that sit next to a folder with the same name (already unpacked)
  * acapella folders: those go into the DJ library itself (``djpipe ingest``)
"""

from __future__ import annotations

import re
import sqlite3
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from djpipe.core.config import Settings
from djpipe.core.paths import PipelinePaths
from djpipe.library.classify import ACAPELLA
from djpipe.library.scanner import content_hash
from djpipe.pipeline.ingest import _copy_verified

SCHEMA = """
CREATE TABLE IF NOT EXISTS prod_files (
    source_path TEXT PRIMARY KEY,
    dest_path   TEXT NOT NULL,
    size        INTEGER NOT NULL,
    mtime       REAL NOT NULL,
    sha1        TEXT,
    status      TEXT NOT NULL,   -- copied | error
    reason      TEXT,
    updated_at  REAL NOT NULL
);
"""


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def source_label(folder: Path) -> str:
    parts = folder.resolve().parts
    return parts[2] if len(parts) > 2 and parts[1] == "Volumes" else "Mac"


@dataclass
class ProductionPlan:
    files: list[tuple[Path, Path, int]] = field(default_factory=list)  # src, dest, size
    skipped: list[tuple[Path, str]] = field(default_factory=list)
    copied: int = 0
    already: int = 0
    errors: list[tuple[Path, str]] = field(default_factory=list)

    @property
    def bytes(self) -> int:
        return sum(s for _, _, s in self.files)


def _walk(folder: Path, skipped: list[tuple[Path, str]]) -> Iterator[Path]:
    try:
        entries = sorted(folder.iterdir())
    except OSError as e:
        skipped.append((folder, str(e)))
        return
    dirs = {_key(e.name) for e in entries if e.is_dir()}
    for e in entries:
        if e.name.startswith("._") or e.name == ".DS_Store":
            continue
        if e.is_dir() and not e.is_symlink():
            if ACAPELLA.search(e.name):
                skipped.append((e, "acapellas go into the DJ library (djpipe ingest)"))
                continue
            yield from _walk(e, skipped)
        elif e.is_file():
            if e.suffix.lower() == ".zip" and _key(e.stem) in dirs:
                skipped.append((e, "zip of the folder next to it (already unpacked)"))
                continue
            yield e


def plan(settings: Settings, folders: list[Path]) -> ProductionPlan:
    out = ProductionPlan()
    base = PipelinePaths(settings.root).production
    for folder in folders:
        folder = folder.expanduser().resolve()
        if folder.is_file():  # loose notes, e.g. "Producing Tracks.xlsx"
            dest = base / source_label(folder) / "Notes" / folder.name
            out.files.append((folder, dest, folder.stat().st_size))
            continue
        dest_root = base / source_label(folder) / folder.name
        for f in _walk(folder, out.skipped):
            out.files.append((f, dest_root / f.relative_to(folder), f.stat().st_size))
    return out


def run(
    settings: Settings,
    folders: list[Path],
    apply_changes: bool = False,
    progress: Callable[[int, int], None] | None = None,
) -> ProductionPlan:
    paths = PipelinePaths(settings.root)
    out = plan(settings, folders)
    if not apply_changes:
        return out
    paths.production.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(paths.catalog_db)
    conn.executescript(SCHEMA)
    for i, (src, dest, size) in enumerate(out.files, 1):
        mtime = src.stat().st_mtime
        prev = conn.execute(
            "SELECT size, mtime, status, dest_path FROM prod_files WHERE source_path = ?",
            (str(src),),
        ).fetchone()
        if prev and prev[:3] == (size, mtime, "copied") and Path(prev[3]).is_file():
            out.already += 1
        else:
            try:
                sha1 = content_hash(src)
                if dest.exists() and content_hash(dest) == sha1:
                    out.already += 1
                else:
                    _copy_verified(src, dest, sha1)
                    out.copied += 1
                row = (str(src), str(dest), size, mtime, sha1, "copied", None, time.time())
            except OSError as e:
                out.errors.append((src, str(e)))
                row = (str(src), str(dest), size, mtime, None, "error", str(e), time.time())
            conn.execute("INSERT OR REPLACE INTO prod_files VALUES (?,?,?,?,?,?,?,?)", row)
            conn.commit()
        if progress:
            progress(i, len(out.files))
    conn.close()
    return out
