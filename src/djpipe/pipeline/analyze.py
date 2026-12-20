"""Per-file analysis. Pure function of (path, settings) so it runs safely in worker processes."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

from djpipe.audio import beatgrid, edges, loader, loudness, spectral, stereo
from djpipe.core.config import Settings
from djpipe.core.models import AudioAnalysis, TrackRecord, Verdict
from djpipe.library import fingerprint, metadata
from djpipe.library.scanner import content_hash

log = logging.getLogger(__name__)


def new_record(path: Path) -> TrackRecord:
    st = path.stat()
    return TrackRecord(path=path, size_bytes=st.st_size, mtime=st.st_mtime)


def analyse_file(path: Path, settings: Settings) -> TrackRecord:
    rec = new_record(path)
    try:
        rec.content_hash = content_hash(path)
        rec.meta = metadata.probe(path)

        dur = rec.meta.duration_s or 0
        if dur < settings.scan.min_duration_s:
            rec.verdict = Verdict.SKIPPED
            rec.reasons.append(f"shorter than {settings.scan.min_duration_s:.0f}s")
            return rec

        sr = settings.analysis.sample_rate
        start, length = loader.analysis_window(dur, settings.analysis.window_s)
        pcm = loader.decode(path, sample_rate=sr, channels=2, start_s=start, duration_s=length)
        mono = pcm.mean(axis=1)

        spec = spectral.detect_ceiling(mono, sr, drop_db=settings.quality.ceiling_drop_db)
        beats = beatgrid.analyse(mono, sr, window_beats=settings.quality.bpm_window_beats)
        loud = loudness.measure(path)
        st = stereo.analyse(pcm, sr)
        body_db = float(20 * np.log10(np.sqrt(np.mean(mono.astype(np.float64) ** 2)) + 1e-10))
        try:
            ed = edges.analyse(path, dur, body_db)
        except RuntimeError:  # a file that can't be decoded to the end is itself a finding
            ed = edges.EdgeResult(None, None, None)

        rec.analysis = AudioAnalysis(
            spectral_ceiling_hz=round(spec.ceiling_hz, 1),
            shelf_drop_db=round(spec.shelf_drop_db, 1),
            clip_ratio=round(spectral.clip_ratio(pcm), 6),
            bpm=beats.bpm,
            bpm_drift=beats.drift,
            grid_coverage=beats.grid_coverage,
            beat_count=beats.beat_count,
            lufs_integrated=loud.integrated_lufs,
            loudness_range_lu=loud.lra_lu,
            true_peak_dbtp=loud.true_peak_dbtp,
            stereo_correlation=st.correlation,
            bass_correlation=st.bass_correlation,
            mono_loss_db=st.mono_loss_db,
            sub_db=st.sub_db,
            dc_offset=st.dc_offset,
            lead_silence_s=ed.lead_silence_s,
            tail_silence_s=ed.tail_silence_s,
            end_level_db=ed.end_level_db,
        )
        rec.fingerprint = fingerprint.compute(path)
    except Exception as e:  # one bad file must never kill a 5,000-track audit
        rec.verdict = Verdict.ERROR
        rec.error = f"{type(e).__name__}: {e}"
        log.debug("analysis failed for %s", path, exc_info=True)
    return rec
