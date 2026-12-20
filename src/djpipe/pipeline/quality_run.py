"""`djpipe quality`: measure every library track (spectral ceiling, clipping, loudness, tempo) and
store the measurements for club / set-upload grading.

Heavy work (ffmpeg decode, FFT, beat tracking, EBU R128) runs in worker processes, reusing the
audit's analysis and its cache in catalog.db. Results are saved per track as they finish, so an
interrupted run resumes where it stopped. Grades are computed at read time (library/quality.py).
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from djpipe.core.config import Settings
from djpipe.core.models import TrackRecord, Verdict
from djpipe.core.paths import PipelinePaths
from djpipe.library import store
from djpipe.pipeline.analyze import analyse_file, new_record
from djpipe.pipeline.catalog import Catalog

log = logging.getLogger(__name__)
Progress = Callable[[int, int, str], None]  # done, total, label of the track just finished


@dataclass
class QualityRunResult:
    analysed: int = 0
    cached: int = 0
    failed: int = 0
    club: Counter = field(default_factory=Counter)
    sets: Counter = field(default_factory=Counter)
    issues: Counter = field(default_factory=Counter)


def measurements(rec: TrackRecord) -> dict:
    m = rec.meta
    return {
        "codec": m.codec,
        "bitrate": m.bitrate_kbps,
        "sample_rate": m.sample_rate,
        "channels": m.channels,
        "bit_depth": m.bit_depth,
        "duration": m.duration_s,
        **rec.analysis.model_dump(),
    }


def _noop(done: int, total: int, label: str) -> None:
    pass


def run_quality(
    settings: Settings,
    limit: int | None = None,
    force: bool = False,
    progress: Progress = _noop,
) -> QualityRunResult:
    paths = PipelinePaths(settings.root)
    conn = store.connect(paths.catalog_db)
    catalog = Catalog(paths.catalog_db)
    result = QualityRunResult()
    try:
        store.sync_from_ingest(conn)
        todo = store.tracks_needing_quality(conn, force=force)
        if limit:
            todo = todo[:limit]
        total = len(todo)

        def save(tid: int, rec: TrackRecord) -> None:
            if rec.verdict in (Verdict.ERROR, Verdict.SKIPPED):
                result.failed += 1
                why = rec.error or "; ".join(rec.reasons) or "analysis failed"
                store.save_quality(conn, tid, None, error=why)
            else:
                store.save_quality(conn, tid, measurements(rec), grading=settings.grading)
            progress(result.analysed + result.cached + result.failed, total, rec.path.name)

        # The audit may already have measured some of these files.
        pending: list[tuple[int, Path]] = []
        for tid, path in todo:
            cached = None if force else catalog.cached(new_record(path))
            if cached and cached.analysis.spectral_ceiling_hz is not None:
                result.cached += 1
                save(tid, cached)
            else:
                pending.append((tid, path))

        workers = min(settings.analysis.workers, max(1, len(pending)))
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(analyse_file, p, settings): tid for tid, p in pending}
            try:
                for fut in as_completed(futures):
                    rec = fut.result()
                    catalog.upsert([rec])  # share with `djpipe audit`
                    if rec.verdict not in (Verdict.ERROR, Verdict.SKIPPED):
                        result.analysed += 1
                    save(futures[fut], rec)
            except KeyboardInterrupt:
                pool.shutdown(cancel_futures=True)
                raise

        for t in store.list_tracks(conn, settings.grading):
            q = t["quality"]
            if not q or q["error"]:
                continue
            result.club[q["club"]] += 1
            result.sets[q["set"]] += 1
            for i in q["issues"]:
                if i["severity"] != "info":
                    result.issues[i["code"]] += 1
        return result
    finally:
        catalog.close()
        conn.close()
