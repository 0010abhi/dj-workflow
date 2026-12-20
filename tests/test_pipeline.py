"""End-to-end Phase 1 on synthetic files (needs ffmpeg)."""

from __future__ import annotations

import numpy as np

from djpipe.core.models import Verdict
from djpipe.core.paths import PipelinePaths
from djpipe.pipeline.audit import run_audit
from tests.conftest import click_track, lowpass, needs_ffmpeg, white_noise


def _music(seconds=40, bpm=124, bpm_end=None, cutoff=None, gain=1.0, seed=7):
    y = click_track(seconds, bpm, bpm_end) + white_noise(seconds, amp=0.05, seed=seed)
    if cutoff:
        y = lowpass(y, cutoff)
    return np.clip(y * gain, -0.99, 0.99).astype(np.float32)


@needs_ffmpeg
def test_audit_routes_files(settings, write_wav, tmp_path):
    good = write_wav("Good Artist - Good Track.wav", _music())
    write_wav("copy/Good Artist - Good Track.wav", _music())  # same content, other folder
    fake = write_wav(
        "Fake Artist - Fake 320.wav", _music(seconds=55, bpm=122, cutoff=15500, seed=99)
    )
    src = good.parent

    dry = run_audit(settings, [src])
    by_name = {r.path.name: r for r in dry.records}
    assert by_name["Fake Artist - Fake 320.wav"].verdict == Verdict.LOW_QUALITY
    assert sum(r.verdict == Verdict.DUPLICATE for r in dry.records) == 1
    assert dry.report_path.is_file()
    paths = PipelinePaths(settings.root)
    assert not any(paths.ready_for_mik.iterdir()), "dry run must not copy"

    result = run_audit(settings, [src], apply_changes=True)
    assert (paths.ready_for_mik / good.name).is_file()
    assert (paths.quarantine / fake.name).is_file()
    assert good.is_file() and fake.is_file(), "copy mode keeps sources"
    assert result.routing["copied"] == 2


@needs_ffmpeg
def test_second_run_uses_cache(settings, write_wav):
    src = write_wav("A - B.wav", _music()).parent
    run_audit(settings, [src])
    calls = []
    run_audit(settings, [src], progress=lambda s, d, t: calls.append(s))
    assert "analyse" not in calls
