"""Decide where every file goes (plan), then optionally do it (apply). Never deletes anything.

CERTIFIED    -> 03_Ready_For_MIK/         (+ copy to 02_Needs_Ableton/ if beatgrid drifts)
LOW_QUALITY  -> 04_Master_Crate/Quarantine_LowQuality/
DUPLICATE    -> 99_Duplicates_Archive/    (move mode only; copy mode leaves the source alone)
SKIPPED/ERROR stay where they are.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from djpipe.audio import mastering
from djpipe.core.config import Settings
from djpipe.core.models import TrackRecord, Verdict
from djpipe.core.paths import PipelinePaths

log = logging.getLogger(__name__)


def plan(records: list[TrackRecord], paths: PipelinePaths, settings: Settings) -> None:
    move = settings.routing.mode == "move"
    for r in records:
        r.destination, r.extra_copies = None, []
        if r.verdict == Verdict.CERTIFIED:
            r.destination = paths.ready_for_mik / r.path.name
            if r.needs_ableton:
                r.extra_copies.append(paths.needs_ableton / r.path.name)
        elif r.verdict == Verdict.LOW_QUALITY:
            r.destination = paths.quarantine / r.path.name
        elif r.verdict == Verdict.DUPLICATE and move:
            r.destination = paths.duplicates_archive / r.path.name


def _unique(dest: Path) -> Path:
    if not dest.exists():
        return dest
    for n in range(2, 10_000):
        cand = dest.with_name(f"{dest.stem} ({n}){dest.suffix}")
        if not cand.exists():
            return cand
    raise FileExistsError(dest)


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def apply(records: list[TrackRecord], paths: PipelinePaths, settings: Settings) -> dict[str, int]:
    paths.ensure()
    move = settings.routing.mode == "move"
    want_master = settings.routing.auto_master and mastering.available()
    if settings.routing.auto_master and not want_master:
        log.warning(
            "auto_master is on but matchering isn't installed: pip install 'djpipe[master]'"
        )
    if want_master and not paths.reference_master.is_file():
        log.warning("auto_master skipped: put a reference track at %s", paths.reference_master)
        want_master = False

    stats = {"copied": 0, "moved": 0, "mastered": 0, "failed": 0}
    for r in records:
        if r.destination is None or _same_file(r.path, r.destination):
            continue
        src = r.path
        try:
            for extra in r.extra_copies:
                shutil.copy2(src, _unique(extra))
                stats["copied"] += 1

            if want_master and r.needs_master and r.verdict == Verdict.CERTIFIED:
                out = _unique(r.destination.with_name(f"{r.destination.stem} (Mastered).wav"))
                mastering.master(src, paths.reference_master, out)
                r.reasons.append(f"mastered -> {out.name}")
                stats["mastered"] += 1

            dest = _unique(r.destination)
            if move:
                shutil.move(src, dest)
                stats["moved"] += 1
            else:
                shutil.copy2(src, dest)
                stats["copied"] += 1
            r.destination = dest
        except Exception as e:
            stats["failed"] += 1
            r.reasons.append(f"routing failed: {e}")
            log.error("could not route %s: %s", src, e)
    return stats
