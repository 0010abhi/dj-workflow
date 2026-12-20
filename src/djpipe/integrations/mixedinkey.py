"""Drive Mixed In Key without clicking: hand it files, wait for its tags, report results.

MIK has no API or AppleScript dictionary, but it registers as an opener for audio files, so
`open -a "Mixed In Key 8" a.mp3 b.mp3` queues them exactly like a drag-and-drop, and it
analyses them automatically. It writes key / energy / cue points into each file; we detect
completion by watching for its markers (see library/mik.py).

This is the tool an agent calls ("get key + energy for these tracks"). It only touches the
files you pass in, which should be inbox copies, never originals.
"""

from __future__ import annotations

import glob
import platform
import subprocess
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from djpipe.library import mik

POLL_S = 3.0


class MikUnavailable(RuntimeError):
    pass


def find_app() -> Path:
    if platform.system() != "Darwin":
        raise MikUnavailable("Mixed In Key runs on macOS only (not inside Docker)")
    apps = sorted(glob.glob("/Applications/Mixed In Key*.app"), reverse=True)
    if not apps:
        raise MikUnavailable("Mixed In Key is not installed in /Applications")
    return Path(apps[0])


@dataclass
class MikRun:
    done: dict[Path, mik.MikData] = field(default_factory=dict)
    timed_out: list[Path] = field(default_factory=list)


def _finished(p: Path, before: float) -> mik.MikData | None:
    try:
        if p.stat().st_mtime == before:
            return None
    except FileNotFoundError:
        return None
    data = mik.read(p)
    return data if data.by_mik else None


def analyse(
    paths: Iterable[Path],
    batch: int = 20,
    stall_s: float = 150.0,
    progress: Callable[[int, int, Path | None], None] | None = None,
) -> MikRun:
    """Analyse ``paths`` with Mixed In Key, ``batch`` files at a time. A batch ends when every file
    has MIK's tags, or when MIK has finished nothing for ``stall_s`` (it silently skips some
    files, e.g. very long non-music audio). Safe to interrupt: finished files keep their tags."""
    app = find_app()
    todo = [Path(p) for p in paths]
    run = MikRun()
    for start in range(0, len(todo), batch):
        chunk = todo[start : start + batch]
        before = {p: p.stat().st_mtime for p in chunk if p.exists()}
        # -g: don't steal focus every batch
        subprocess.run(["open", "-g", "-a", str(app), *map(str, before)], check=True)
        waiting = dict(before)
        last_progress = time.monotonic()
        while waiting and time.monotonic() - last_progress < stall_s:
            time.sleep(POLL_S)
            for p in list(waiting):
                if (data := _finished(p, waiting[p])) is not None:
                    run.done[p] = data
                    del waiting[p]
                    last_progress = time.monotonic()
                    if progress:
                        progress(len(run.done) + len(run.timed_out), len(todo), p)
        run.timed_out += list(waiting)
        if progress and waiting:
            progress(len(run.done) + len(run.timed_out), len(todo), None)
    return run
