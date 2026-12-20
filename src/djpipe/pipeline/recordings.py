"""Import voice memos into 08_Recordings/Library, one copy each, then measure them.

Copy the Voice Memos folder into 08_Recordings/Voice Memos as often as you like; every run
only adds what is new. A file is *not* added again when:

- its bytes are already in the library (same file, or Finder's "Keep both" ``name 2.m4a``);
- it is the same recording re-encoded (shared, exported, converted): audio fingerprint and
  length match one we have;
- it is an older version of a memo you have since edited in Voice Memos.

A memo you edited (trimmed, enhanced) keeps its Voice Memos id: the newer audio replaces the
library copy, and the older audio goes to 07_Archive. Each skipped file is remembered with
its reason (rec_copies), so the app can say "3 copies skipped" and why.

The inbox is only ever read: nothing in it is moved, changed or deleted.
"""

from __future__ import annotations

import json
import logging
import shutil
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from djpipe.core.config import Settings
from djpipe.core.paths import PipelinePaths
from djpipe.library import fingerprint, store
from djpipe.library import recordings as rec
from djpipe.library.scanner import content_hash

log = logging.getLogger(__name__)
SKIP_DIRS = {"CaptureRecovery", "CloudRecordings_ckAssets"}
SAME_AUDIO = 0.88  # chromaprint bit agreement: same take re-encoded is ~0.9+, unrelated ~0.5
MIN_FP_S = 6.0  # fingerprints of very short memos are not reliable
INCOMPLETE = (
    "incomplete file (still in iCloud?): play it once in Voice Memos, then copy the folder again"
)


@dataclass
class ImportResult:
    new: list[Path] = field(default_factory=list)
    updated: list[Path] = field(default_factory=list)
    already: int = 0  # seen in an earlier import
    copies: list[tuple[Path, str]] = field(default_factory=list)  # (file, reason) this run
    errors: list[tuple[Path, str]] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "new": len(self.new),
            "updated": len(self.updated),
            "already": self.already,
            "copies": len(self.copies),
            "errors": [f"{p.name}: {e}" for p, e in self.errors],
        }


def audio_files(folder: Path) -> list[Path]:
    out = []
    for p in sorted(folder.rglob("*")):
        rel = p.relative_to(folder).parts
        if any(x in SKIP_DIRS or x.endswith(".composition") or x.startswith(".") for x in rel):
            continue
        if p.is_file() and p.suffix.lower() in rec.AUDIO_EXT and p.stat().st_size > 0:
            out.append(p)
    return out


def _seen(conn, digest: str) -> bool:
    return bool(
        conn.execute("SELECT 1 FROM rec_items WHERE hash=?", (digest,)).fetchone()
        or conn.execute("SELECT 1 FROM rec_copies WHERE hash=?", (digest,)).fetchone()
    )


def _copy(conn, item_id: int, digest: str, src: Path, reason: str) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO rec_copies(hash, item_id, source_path, reason, seen_at) "
        "VALUES (?,?,?,?,?)",
        (digest, item_id, str(src), reason, time.time()),
    )


def _same_audio(conn, fp: list[int] | None, duration: float | None) -> int | None:
    if not fp or not duration or duration < MIN_FP_S:
        return None
    rows = conn.execute(
        "SELECT id, fingerprint FROM rec_items WHERE fingerprint IS NOT NULL "
        "AND duration BETWEEN ? AND ?",
        (duration - 1.0, duration + 1.0),
    ).fetchall()
    for item_id, other in rows:
        if fingerprint.similarity(fp, json.loads(other)) >= SAME_AUDIO:
            return item_id
    return None


def _probe_duration(path: Path) -> float | None:
    from djpipe.library import metadata

    try:
        return metadata.probe(path).duration_s
    except Exception:  # an unreadable file is reported by the analysis step
        return None


def _place(src: Path, dest_dir: Path, rel: Path) -> Path:
    dest = dest_dir / rel
    n = 2
    while dest.exists():
        dest = dest.with_name(f"{dest.stem} ({n}){dest.suffix}")
        n += 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.part")
    shutil.copy2(src, tmp)
    tmp.rename(dest)
    return dest


def import_folder(
    settings: Settings,
    source: Path | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> ImportResult:
    paths = PipelinePaths(settings.root)
    src_dir = (source or paths.recordings_inbox).expanduser()
    conn = store.connect(paths.catalog_db)
    rec.ensure(conn)
    db = rec.read_memo_db(src_dir)
    files = audio_files(src_dir) if src_dir.is_dir() else []
    # oldest first, so of two copies of a take the earlier one is kept
    files.sort(key=lambda p: (rec.memo_info(p, db).recorded_at or "", p.name))
    res = ImportResult()
    for n, src in enumerate(files, 1):
        if progress:
            progress(n, len(files))
        try:
            digest = content_hash(src)
            if _seen(conn, digest):
                res.already += 1
                continue
            info = rec.memo_info(src, db)
            dur = _probe_duration(src)  # the file itself is the truth
            if dur is None:  # an iCloud placeholder or a half-copied file: try again later
                res.errors.append((src, INCOMPLETE))
                continue
            have = (
                conn.execute(
                    "SELECT id, path, recorded_at FROM rec_items WHERE uid=?", (info.uid,)
                ).fetchone()
                if info.uid
                else None
            )
            if have:  # same memo, different audio: you edited it in Voice Memos
                _replace(conn, paths, have, src, digest, dur, res)
                continue
            fp = fingerprint.compute(src)
            twin = _same_audio(conn, fp, dur)
            if twin is not None:
                _copy(conn, twin, digest, src, "same_audio")
                res.copies.append((src, "same_audio"))
                conn.commit()
                continue
            dest = _place(src, paths.recordings_library, rec.library_name(info, digest, src.suffix))
            conn.execute(
                "INSERT INTO rec_items(uid, hash, path, recorded_at, duration, source, "
                "fingerprint, imported_at) VALUES (?,?,?,?,?,?,?,?)",
                (info.uid, digest, str(dest), info.recorded_at, dur, str(src),
                 json.dumps(fp) if fp else None, time.time()),
            )  # fmt: skip
            conn.commit()
            res.new.append(dest)
        except Exception as e:  # one unreadable memo must not stop the import
            log.debug("import failed for %s", src, exc_info=True)
            res.errors.append((src, f"{type(e).__name__}: {e}"))
    conn.close()
    return res


def _replace(conn, paths: PipelinePaths, have, src: Path, digest: str, dur, res) -> None:
    """A newer edit of a memo we have: newest audio wins, the other one is archived.

    "Newer" is the file's modification time: Voice Memos rewrites the file when you edit."""
    item_id, old_path, _ = have
    old = Path(old_path)
    broken = _probe_duration(old) is None if old.is_file() else True
    if not broken and old.stat().st_mtime >= src.stat().st_mtime:
        _copy(conn, item_id, digest, src, "older_edit")  # an older version came in late
        res.copies.append((src, "older_edit"))
        conn.commit()
        return
    if old.is_file():
        rel = old.relative_to(paths.root) if old.is_relative_to(paths.root) else Path(old.name)
        archived = _place(old, paths.archive / time.strftime("%Y-%m-%d"), rel)
        old_hash = conn.execute("SELECT hash FROM rec_items WHERE id=?", (item_id,)).fetchone()[0]
        _copy(conn, item_id, old_hash, archived, "older_edit")
        old.unlink()
    dest = _place(src, old.parent, Path(old.name))
    fp = fingerprint.compute(dest)
    conn.execute(
        "UPDATE rec_items SET hash=?, path=?, duration=?, fingerprint=?, updated_at=?, "
        "analysis=NULL, analysed_at=NULL, error=NULL WHERE id=?",
        (digest, str(dest), dur, json.dumps(fp) if fp else None, time.time(), item_id),
    )
    conn.commit()
    res.updated.append(dest)


def _analyse_one(path: Path) -> tuple[dict | None, str | None]:
    from djpipe.audio import recording

    try:
        return recording.analyse(path), None
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"


def analyse_pending(
    settings: Settings,
    force: bool = False,
    progress: Callable[[int, int], None] | None = None,
    workers: int | None = None,
) -> int:
    paths = PipelinePaths(settings.root)
    conn = store.connect(paths.catalog_db)
    todo = rec.needing_analysis(conn, force)
    if not todo:
        conn.close()
        return 0
    n_workers = max(1, min(workers or settings.analysis.workers, len(todo)))
    done = 0
    if n_workers == 1:
        for item_id, path in todo:
            rec.save_analysis(conn, item_id, *_analyse_one(path))
            done += 1
            if progress:
                progress(done, len(todo))
    else:
        with ProcessPoolExecutor(n_workers) as pool:
            futs = {pool.submit(_analyse_one, p): i for i, p in todo}
            for f in as_completed(futs):
                rec.save_analysis(conn, futs[f], *f.result())
                done += 1
                if progress:
                    progress(done, len(todo))
    conn.close()
    return done
