"""Beatgrid analysis, fix planning, and the fix -> archive -> restore round trip (through the
API + worker, on a temporary library)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from djpipe.api.app import create_app
from djpipe.audio import gridmap
from djpipe.library import fixes
from djpipe.pipeline.ingest import run_ingest
from djpipe.worker.runner import run_once
from tests.conftest import SR, click_track, needs_ffmpeg


def _late_start(seconds: float, bpm: float, offset_s: float, amp: float = 1.0) -> np.ndarray:
    """A kick track whose first beat is `offset_s` in: bar 1 is off a grid from 0."""
    y = np.concatenate([np.zeros(int(offset_s * SR), np.float32), click_track(seconds, bpm)])
    return (y * amp).astype(np.float32)


# ---------------------------------------------------------------- pure planning
def test_align_plan_pads_to_a_bar_line():
    period = 60 / 128
    p = fixes.plan_align(downbeat_s=0.3, period_s=period, music_starts_s=0.3)
    assert p.mode == "pad"
    assert p.new_downbeat_s == pytest.approx(4 * period, abs=1e-3)  # lands on bar line 2
    assert fixes.plan_align(4 * period, period, 0.0).mode == "none"  # already aligned


def test_trim_refuses_to_cut_music():
    p = fixes.plan_align(downbeat_s=1.0, period_s=0.5, music_starts_s=0.2, mode="trim")
    assert p.mode == "none" and "music before bar 1" in p.note
    ok = fixes.plan_align(downbeat_s=1.0, period_s=0.5, music_starts_s=1.0, mode="trim")
    assert ok.mode == "trim" and ok.trim_s == 1.0


def test_loudness_plan_never_overlimits_and_turns_hot_tracks_down():
    quiet = fixes.plan_loudness(lufs=-16, true_peak_dbtp=-1.0, target_lufs=-9, max_limit_db=3)
    assert quiet.limit_db == 3 and quiet.gain_db == pytest.approx(3.0)  # held back, not +7
    clean = fixes.plan_loudness(lufs=-14, true_peak_dbtp=-8, target_lufs=-9)
    assert clean.gain_db == 5 and clean.limit_db == 0  # pure gain
    hot = fixes.plan_loudness(lufs=-6, true_peak_dbtp=1.3)
    assert hot.gain_db == pytest.approx(-2.3) and hot.expected_peak_dbtp <= -1.0


def test_plan_names_what_cannot_be_fixed():
    p = fixes.plan({"measurements": {}, "issues": [{"code": "transcode"}]}, None)
    assert any("fake 320" in m for m in p.cannot_fix)


# ---------------------------------------------------------------- audio
@needs_ffmpeg
def test_grid_finds_tempo_and_bar_one(write_wav):
    p = write_wav("late.wav", _late_start(40, 128, 0.3))
    g = gridmap.analyse(p)
    assert g["bpm"] == 128
    assert g["downbeat_s"] == pytest.approx(0.3, abs=0.005)
    assert g["verdict"] == "tight"
    assert len(g["waveform"]["peak"]) == gridmap.WAVE_POINTS


@needs_ffmpeg
def test_grid_flags_tempo_drift(write_wav):
    p = write_wav("ramp.wav", click_track(60, 120, 126))  # +6 BPM over a minute
    assert gridmap.analyse(p)["verdict"] == "off_grid"


# ---------------------------------------------------------------- round trip
@needs_ffmpeg
def test_fix_archives_original_and_restore_brings_it_back(settings, write_wav):
    src = write_wav("House/DJ X - Late Start.wav", _late_start(40, 128, 0.3, amp=0.25))
    run_ingest(settings, [src.parent], apply_changes=True)
    api = TestClient(create_app(settings))
    t = api.get("/api/library").json()["tracks"][0]
    original = Path(t["path"])

    # grid: queue -> worker -> analysed
    job = api.post(f"/api/tracks/{t['id']}/grid/analyse").json()
    assert job["status"] == "queued"
    assert run_once(settings)["status"] == "done"
    g = api.get(f"/api/tracks/{t['id']}/grid").json()
    assert g["effective"]["bpm"] == 128 and g["analysis"]["verdict"] == "tight"

    # your grid wins and is logged
    g = api.put(f"/api/tracks/{t['id']}/grid", json={"bpm": 128, "downbeat_s": 0.3}).json()
    assert g["effective"]["source"] == "you"

    # loudness needs a measured level: pretend the quality check ran
    from djpipe.library import store

    conn = store.connect(settings.root / ".djpipe" / "catalog.db")
    store.save_quality(conn, t["id"], {"lufs_integrated": -20.0, "true_peak_dbtp": -9.0,
                                       "codec": "pcm_s16le"})  # fmt: skip
    conn.close()

    body = {"align": "pad", "loudness": {"target_lufs": -12}}
    plan = api.post(f"/api/tracks/{t['id']}/fix/plan", json=body).json()
    assert plan["align"]["mode"] == "pad" and plan["changes_anything"]

    api.post(f"/api/tracks/{t['id']}/fix", json=body)
    done = run_once(settings)
    assert done["status"] == "done", done["error"]
    fixed = Path(done["result"]["new_path"])
    assert fixed.suffix == ".aiff" and fixed.is_file() and not original.exists()

    t2 = api.get(f"/api/tracks/{t['id']}").json()
    assert t2["path"] == str(fixed)
    assert t2["origins"], "where it came from survives the fix"
    arch = api.get("/api/archive").json()
    assert len(arch) == 1 and arch[0]["original_path"] == str(original)
    assert "corrected version" in arch[0]["reason"] and arch[0]["exists"]

    # the user's grid moved with the audio: bar 1 now on a bar line
    g = api.get(f"/api/tracks/{t['id']}/grid").json()
    bar = 4 * 60 / 128
    assert g["effective"]["downbeat_s"] % bar == pytest.approx(0, abs=0.01)

    kinds = [e["kind"] for e in api.get(f"/api/tracks/{t['id']}/events").json()]
    assert "fixed" in kinds and "grid" in kinds

    # undo
    api.post(f"/api/archive/{arch[0]['id']}/restore")
    assert run_once(settings)["status"] == "done"
    assert original.is_file() and not fixed.exists()
    assert api.get(f"/api/tracks/{t['id']}").json()["path"] == str(original)
    assert api.get("/api/archive").json()[0]["replaced_by"] == str(original)

    # permanent delete needs confirm
    aid = api.get("/api/archive").json()[0]["id"]
    assert api.delete(f"/api/archive/{aid}").status_code == 422
    assert api.delete(f"/api/archive/{aid}?confirm=true").json()["status"] == "deleted"


def test_knowledge_base_lists_articles(settings):
    api = TestClient(create_app(settings, sync=False))
    arts = api.get("/api/kb").json()
    slugs = [a["slug"] for a in arts]
    assert slugs[0] == "pipeline" and "beatgrids" in slugs
    issue_codes = {c for a in arts for c in a["issues"]}
    assert {"clipping", "low_band", "bass_phase"} <= issue_codes
    assert "mik:" in api.get("/api/kb/pipeline").json()["body"]
    assert api.get("/api/kb/nope").status_code == 404
