"""Voice memos: imported once each (whatever gets copied in again), and graded for use."""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from djpipe.api.app import create_app
from djpipe.audio import recording
from djpipe.core import tools
from djpipe.core.paths import PipelinePaths
from djpipe.library import recordings as rec
from djpipe.library import store
from djpipe.pipeline import recordings as recp
from djpipe.worker.runner import run_once
from tests.conftest import SR, needs_ffmpeg

needs_fpcalc = pytest.mark.skipif(not tools.fpcalc(), reason="fpcalc not installed")


def _melody(seconds: float, seed: int, noise: float = 0.0005, amp: float = 0.4) -> np.ndarray:
    """A sung-ish line: notes with vibrato and pauses, over a quiet room."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * SR)) / SR
    notes = rng.choice([220, 247, 262, 294, 330, 349, 392], size=int(seconds * 2) + 1)
    f = notes[(t * 2).astype(int)] * (1 + 0.005 * np.sin(2 * np.pi * 5 * t))
    phase = 2 * np.pi * np.cumsum(f) / SR
    env = (np.sin(np.pi * ((t * 2) % 1)) ** 2) * ((t * 2).astype(int) % 4 != 3)
    x = amp * env * (np.sin(phase) + 0.3 * np.sin(2 * phase))
    return (x + noise * rng.standard_normal(len(t))).astype(np.float32)


def _m4a(path: Path, x: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    wav = path.with_suffix(".tmp.wav")
    sf.write(wav, x, SR)
    subprocess.run([tools.ffmpeg(), "-v", "error", "-y", "-i", str(wav), "-c:a", "aac", "-b:a",
                    "128k", str(path)], check=True)  # fmt: skip
    wav.unlink()
    return path


def _memo_db(folder: Path, rows: list[tuple[str, str, float]]) -> None:
    """A minimal CloudRecordings.db: (filename, uid, seconds since 2001-01-01)."""
    c = sqlite3.connect(folder / "CloudRecordings.db")
    c.execute(
        "CREATE TABLE ZCLOUDRECORDING (ZPATH TEXT, ZUNIQUEID TEXT, ZDATE REAL, ZDURATION REAL)"
    )
    c.executemany("INSERT INTO ZCLOUDRECORDING VALUES (?,?,?,10)", rows)
    c.commit()
    c.close()


def test_assess_verdicts():
    clean = {"duration": 30, "peak_dbfs": -6, "clip_ratio": 0, "hot_ratio": 0, "snr_db": 45,
             "hum_db": 2, "rumble_db": -30, "ceiling_hz": 16000}  # fmt: skip
    assert rec.assess(clean).verdict == "ready"
    assert rec.assess({**clean, "snr_db": 22}).verdict == "cleanup"
    assert rec.assess({**clean, "hum_db": 15, "hum_hz": 50}).issues[0].code == "hum"
    assert rec.assess({**clean, "clip_ratio": 0.01}).verdict == "idea"
    assert rec.assess({**clean, "snr_db": 10}).verdict == "idea"
    assert rec.assess(None).verdict == "unknown"


def test_memo_names_map_to_the_voice_memos_db(tmp_path: Path):
    db = {"20220707 025259-47A256BF.m4a": rec.MemoInfo("U1", "2022-07-06T21:22:59+00:00", 14.2)}
    # Finder's "Keep both" copy still resolves to the same memo
    assert rec.memo_info(Path("20220707 025259-47A256BF 2.m4a"), db).uid == "U1"
    unknown = rec.memo_info(Path("20230101 101010-AAAAAAAA.m4a"), db)
    assert unknown.uid is None and unknown.recorded_at.startswith("2023-01-01T10:10:10")


@needs_ffmpeg
def test_analyse_flags_clipping_and_noise(write_wav):
    clean = recording.analyse(write_wav("clean.wav", _melody(12, 1)))
    assert rec.assess(clean).verdict == "ready", rec.assess(clean)
    assert clean["snr_db"] > 40 and clean["clip_ratio"] == 0
    clipped = recording.analyse(write_wav("clip.wav", np.clip(_melody(12, 2, amp=3.0), -1, 1)))
    assert "clipped" in {i.code for i in rec.assess(clipped).issues}
    noisy = recording.analyse(write_wav("noisy.wav", _melody(12, 3, noise=0.08)))
    assert rec.assess(noisy).verdict in ("cleanup", "idea")
    assert noisy["snr_db"] < clean["snr_db"] - 20


@needs_ffmpeg
@needs_fpcalc
def test_import_twice_adds_each_memo_once(settings, tmp_path: Path):
    paths = PipelinePaths(settings.root)
    inbox = paths.recordings_inbox
    a = _m4a(inbox / "20220707 025259-47A256BF.m4a", _melody(20, 1))
    b = _m4a(inbox / "20220715 033207-AABAA47B.m4a", _melody(25, 2))
    _memo_db(inbox, [(a.name, "UID-A", 678_835_379.0), (b.name, "UID-B", 679_528_327.0)])

    r1 = recp.import_folder(settings)
    assert (len(r1.new), r1.already, len(r1.copies)) == (2, 0, 0)
    lib = sorted(p.name for p in paths.recordings_library.rglob("*.m4a"))
    assert lib[0].startswith("2022-07-0") and len(lib) == 2

    # the whole folder copied in again, plus Finder's "Keep both" duplicate
    shutil.copy2(a, inbox / "20220707 025259-47A256BF 2.m4a")
    r2 = recp.import_folder(settings)
    assert (len(r2.new), r2.already) == (0, 3)

    # the same take, shared/converted to another format: caught by its fingerprint
    subprocess.run([tools.ffmpeg(), "-v", "error", "-i", str(b), "-b:a", "96k",
                    str(inbox / "shared from phone.mp3")], check=True)  # fmt: skip
    r3 = recp.import_folder(settings)
    assert len(r3.new) == 0 and [why for _, why in r3.copies] == ["same_audio"]

    # memo A edited (trimmed) in Voice Memos: same id, newer file -> updated, old archived
    _m4a(a, _melody(20, 1)[: SR * 15])
    os.utime(a, (a.stat().st_atime, a.stat().st_mtime + 60))
    r4 = recp.import_folder(settings)
    assert len(r4.updated) == 1 and not r4.new
    assert list((paths.archive).rglob("*.m4a")), "older audio kept in 07_Archive"

    conn = store.connect(paths.catalog_db)
    items = rec.items(conn)
    assert len(items) == 2
    a_item = next(i for i in items if i["uid"] == "UID-A")
    assert a_item["updated_at"] and a_item["duration"] < 16
    assert {c["reason"] for c in rec.copies(conn, a_item["id"])} == {"older_edit"}
    conn.close()
    assert inbox.joinpath(a.name).is_file(), "the inbox is never changed"


@needs_ffmpeg
def test_api_import_job_and_edit(settings):
    paths = PipelinePaths(settings.root)
    _m4a(paths.recordings_inbox / "20240101 120000-ABCDEF01.m4a", _melody(10, 4))
    client = TestClient(create_app(settings))
    job = client.post("/api/recordings/import", json={"analyse": True}).json()
    assert job["kind"] == "recordings"
    done = run_once(settings)
    assert done["status"] == "done", done
    assert done["result"]["new"] == 1 and done["result"]["analysed"] == 1
    items = client.get("/api/recordings").json()
    assert items[0]["assessment"]["verdict"] in ("ready", "cleanup")
    rid = items[0]["id"]
    r = client.patch(f"/api/recordings/{rid}", json={"title": "Hook idea", "kind": "singing"})
    assert r.json()["title"] == "Hook idea" and r.json()["kind"] == "singing"
    assert client.patch(f"/api/recordings/{rid}", json={"kind": "banjo"}).status_code == 422
    assert client.get(f"/api/recordings/{rid}/audio").status_code == 200
    assert client.get("/api/kb/recordings").status_code == 200
