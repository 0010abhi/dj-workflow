"""Job handlers + the polling loop."""

from __future__ import annotations

import logging
import time
import traceback
from pathlib import Path

from djpipe.audio import gridmap, render
from djpipe.core.config import Settings
from djpipe.core.paths import PipelinePaths
from djpipe.library import edits, fixes, jobs, metadata, store
from djpipe.library.scanner import content_hash

log = logging.getLogger("djpipe.worker")


def _ctx(settings: Settings):
    paths = PipelinePaths(settings.root)
    conn = store.connect(paths.catalog_db)
    edits.ensure(conn)
    jobs.ensure(conn)
    return paths, conn


# ---------------------------------------------------------------- handlers
def do_grid(conn, settings: Settings, job: dict) -> dict:
    t = store.get_track(conn, job["track_id"], settings.grading)
    path = Path(t["path"])
    data = gridmap.analyse(path, t.get("bpm"))
    edits.save_grid(conn, t["id"], path.stat().st_size, data)
    return {k: data.get(k) for k in ("bpm", "downbeat_s", "verdict", "wander_ms")}


def _plan(conn, settings: Settings, job: dict) -> tuple[dict, fixes.FixPlan, dict | None]:
    t = store.get_track(conn, job["track_id"], settings.grading)
    p = job["params"]
    g = edits.grid(conn, t["id"])
    if p.get("align") and (g is None or g["stale"]):
        do_grid(conn, settings, job)
        g = edits.grid(conn, t["id"])
    grid_for_plan = None
    if g and g["effective"].get("bpm"):
        grid_for_plan = {
            "bpm": g["effective"]["bpm"],
            "period_s": g["effective"]["period_s"],
            "downbeat_s": g["effective"]["downbeat_s"],
            "music_starts_s": g["analysis"].get("music_starts_s"),
        }
    plan = fixes.plan(t.get("quality"), grid_for_plan, p.get("align"), p.get("loudness"))
    return t, plan, g


def _ops(plan: fixes.FixPlan) -> dict:
    a, lo = plan.align, plan.loudness
    return {
        "pad_s": a.pad_s if a else 0.0,
        "trim_s": a.trim_s if a else 0.0,
        "gain_db": lo.gain_db if lo else 0.0,
        "ceiling_dbtp": lo.ceiling_dbtp if lo and (lo.limit_db > 0 or lo.gain_db > 0) else None,
    }


def do_preview(conn, settings: Settings, job: dict) -> dict:
    t, plan, _ = _plan(conn, settings, job)
    paths = PipelinePaths(settings.root)
    out_dir = paths.state_dir / "previews"
    src = Path(t["path"])
    ops = _ops(plan)
    shift = ops["pad_s"] - ops["trim_s"]
    dur = t.get("duration") or 240
    # align: hear the start; loudness: hear the body of the track
    start = 0.0 if plan.align and plan.align.mode != "none" else max(0.0, dur * 0.4)
    length = float(job["params"].get("length_s", 30))
    a = out_dir / f"job{job['id']}_original.flac"
    b = out_dir / f"job{job['id']}_fixed.flac"
    render.render(src, a, preview=(max(0.0, start - shift), length))
    rb = render.render(src, b, preview=(start, length), **ops)
    return {"original": a.name, "fixed": b.name, "start_s": start, "plan": plan.to_dict(),
            "fixed_lufs": rb.lufs, "fixed_peak_dbtp": rb.true_peak_dbtp}  # fmt: skip


def _describe(plan: fixes.FixPlan) -> str:
    parts = []
    if plan.align and plan.align.mode == "pad":
        parts.append(f"bar 1 aligned to the grid (+{plan.align.pad_s:.3f} s silence)")
    if plan.align and plan.align.mode == "trim":
        parts.append(f"start trimmed to bar 1 (-{plan.align.trim_s:.3f} s)")
    if plan.loudness and abs(plan.loudness.gain_db) >= 0.1:
        lo = plan.loudness
        parts.append(f"level {lo.gain_db:+.1f} dB, peaks under {lo.ceiling_dbtp:.1f} dBTP")
    return "; ".join(parts) or "no change"


def _requalify(conn, settings: Settings, track_id: int, path: Path) -> None:
    from djpipe.core.models import Verdict
    from djpipe.pipeline.analyze import analyse_file
    from djpipe.pipeline.quality_run import measurements

    rec = analyse_file(path, settings)
    if rec.verdict in (Verdict.ERROR, Verdict.SKIPPED):
        why = rec.error or "; ".join(rec.reasons) or "analysis failed"
        store.save_quality(conn, track_id, None, error=why)
    else:
        store.save_quality(conn, track_id, measurements(rec), grading=settings.grading)


def do_fix(conn, settings: Settings, job: dict) -> dict:
    t, plan, g = _plan(conn, settings, job)
    if not plan.changes_anything:
        return {"changed": False, "plan": plan.to_dict(), "message": "Nothing to change."}
    src = Path(t["path"])
    dest = src.with_suffix(".aiff")
    if dest == src or dest.exists():
        dest = src.with_name(f"{src.stem} (fixed).aiff")
        n = 2
        while dest.exists():
            dest = src.with_name(f"{src.stem} (fixed {n}).aiff")
            n += 1
    part = dest.with_name(f".{dest.stem}.part.aiff")
    ops = _ops(plan)
    try:
        r = render.render(src, part, **ops)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    what = _describe(plan)
    reason = f"Replaced by a corrected version ({what})."
    archived = edits.archive_original(
        conn, settings.root, t["id"], src, dest, reason, {"plan": plan.to_dict(), "ops": ops}
    )
    part.rename(dest)
    meta = metadata.probe(dest)
    edits.replace_track_file(
        conn, t["id"], src, dest,
        {"codec": meta.codec, "bitrate": meta.bitrate_kbps, "duration": meta.duration_s},
        content_hash(dest), dest.stat().st_size,
    )  # fmt: skip
    # your grid moves with the audio
    shift = ops["pad_s"] - ops["trim_s"]
    if g and g["user"] and shift:
        conn.execute(
            "UPDATE lib_grid_user SET downbeat_s = downbeat_s + ? WHERE track_id = ?",
            (shift, t["id"]),
        )
    store.add_event(
        conn, t["id"], "fixed",
        f"Corrected: {what}. Now {dest.name}"
        + (f" ({r.lufs:.1f} LUFS, peak {r.true_peak_dbtp:.1f} dBTP)" if r.lufs else "")
        + f". Original archived to {archived.parent.name}/.",
        {"plan": plan.to_dict(), "new_path": str(dest), "archived_path": str(archived)},
    )  # fmt: skip
    conn.commit()
    _requalify(conn, settings, t["id"], dest)
    do_grid(conn, settings, job)
    return {"changed": True, "new_path": str(dest), "archived_path": str(archived),
            "lufs": r.lufs, "peak_dbtp": r.true_peak_dbtp, "plan": plan.to_dict()}  # fmt: skip


def do_restore(conn, settings: Settings, job: dict) -> dict:
    """Undo a fix: the archived original comes back, the corrected file goes to the archive."""
    a = edits.archive_entry(conn, job["params"]["archive_id"])
    if a["status"] != "archived" or not a["exists"]:
        raise RuntimeError("this original is no longer in the archive")
    tid = a["track_id"]
    t = store.get_track(conn, tid, settings.grading)
    current, original, archived = (
        Path(t["path"]),
        Path(a["original_path"]),
        Path(a["archived_path"]),
    )
    if original.exists():
        raise RuntimeError(f"something already exists at {original}")
    edits.archive_original(conn, settings.root, tid, current, original,
                           "Undone: the original was restored.", {"restore_of": a["id"]})  # fmt: skip
    original.parent.mkdir(parents=True, exist_ok=True)
    archived.rename(original)
    conn.execute(
        "UPDATE lib_archive SET status='restored', resolved_at=? WHERE id=?",
        (time.time(), a["id"]),
    )
    meta = metadata.probe(original)
    edits.replace_track_file(
        conn, tid, current, original,
        {"codec": meta.codec, "bitrate": meta.bitrate_kbps, "duration": meta.duration_s},
        content_hash(original), original.stat().st_size,
    )  # fmt: skip
    ops = (a["operations"] or {}).get("ops") or {}
    shift = (ops.get("pad_s") or 0) - (ops.get("trim_s") or 0)
    if shift:
        conn.execute(
            "UPDATE lib_grid_user SET downbeat_s = MAX(0, downbeat_s - ?) WHERE track_id = ?",
            (shift, tid),
        )
    store.add_event(conn, tid, "restored",
                    f"Original restored ({original.name}); the corrected file was archived.",
                    {"archive_id": a["id"]})  # fmt: skip
    conn.commit()
    _requalify(conn, settings, tid, original)
    do_grid(conn, settings, {**job, "track_id": tid})
    return {"restored": str(original)}


def do_recordings(conn, settings: Settings, job: dict) -> dict:
    """Import new voice memos (duplicates skipped), then measure what is new."""
    from djpipe.pipeline import recordings as recp

    r = recp.import_folder(settings)
    out = r.to_dict()
    if job["params"].get("analyse", True):
        out["analysed"] = recp.analyse_pending(settings, workers=2)
    return out


def do_crates(conn, settings: Settings, job: dict) -> dict:
    """Measure the sound of tracks not measured yet, then re-sort (your crates are kept)."""
    from djpipe.pipeline import crates as cr

    vibe = cr.run_vibe(settings, workers=2)
    return {"sound": vibe, **cr.sort_all(settings).to_dict()}


HANDLERS = {
    "grid": do_grid,
    "fix": do_fix,
    "preview": do_preview,
    "restore": do_restore,
    "recordings": do_recordings,
    "crates": do_crates,
}


# ---------------------------------------------------------------- loop
def run_once(settings: Settings, conn=None) -> dict | None:
    """Run one queued job, if any. Returns the finished job."""
    own = conn is None
    if own:
        _, conn = _ctx(settings)
    try:
        job = jobs.claim(conn)
        if job is None:
            return None
        log.info("job %s: %s track %s", job["id"], job["kind"], job["track_id"])
        try:
            result = HANDLERS[job["kind"]](conn, settings, job)
            jobs.finish(conn, job["id"], result)
            log.info("job %s done", job["id"])
        except Exception as e:  # report, keep the worker alive
            conn.rollback()
            log.warning("job %s failed: %s\n%s", job["id"], e, traceback.format_exc(limit=3))
            jobs.finish(conn, job["id"], error=str(e) or e.__class__.__name__)
        return jobs.get(conn, job["id"])
    finally:
        if own:
            conn.close()


def run_forever(settings: Settings, idle_s: float = 1.0) -> None:
    _, conn = _ctx(settings)
    if n := jobs.fail_stale(conn):
        log.info("marked %d interrupted job(s) as failed", n)
    log.info("worker ready")
    while True:
        if run_once(settings, conn) is None:
            time.sleep(idle_s)
