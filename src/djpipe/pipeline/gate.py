"""The quality gate: turns measurements into a verdict + routing flags. No I/O here."""

from __future__ import annotations

from djpipe.core.config import QualityConfig
from djpipe.core.models import TrackRecord, Verdict


def evaluate(rec: TrackRecord, q: QualityConfig) -> TrackRecord:
    if rec.verdict in (Verdict.ERROR, Verdict.SKIPPED):
        return rec

    a, m = rec.analysis, rec.meta
    reasons: list[str] = []
    low_quality = False

    if a.spectral_ceiling_hz is not None:
        claim = "lossless" if m.is_lossless else f"{m.bitrate_kbps or '?'} kbps"
        if a.spectral_ceiling_hz < q.min_spectral_ceiling_hz:
            low_quality = True
            reasons.append(
                f"spectral ceiling {a.spectral_ceiling_hz / 1000:.1f} kHz (claims {claim}): "
                "likely low-bitrate transcode"
            )
        elif a.spectral_ceiling_hz < q.warn_spectral_ceiling_hz:
            reasons.append(
                f"warn: ceiling {a.spectral_ceiling_hz / 1000:.1f} kHz (~192 kbps grade)"
            )

    if a.clip_ratio is not None and a.clip_ratio > q.clip_ratio_quarantine:
        low_quality = True
        reasons.append(f"clipped: {a.clip_ratio * 100:.2f}% of samples in flat-topped runs")

    if a.bpm is None:
        reasons.append("warn: no stable beat detected")
    elif a.grid_coverage is not None and a.grid_coverage < q.min_grid_coverage:
        reasons.append(
            f"warn: beatgrid uncertain (coverage {a.grid_coverage:.0%}); check grid manually"
        )
    elif a.bpm_drift is not None and a.bpm_drift > q.max_bpm_drift:
        rec.needs_ableton = True
        reasons.append(f"BPM drift {a.bpm_drift:.3f} > {q.max_bpm_drift} -> needs warping")

    if not low_quality and a.lufs_integrated is not None and a.lufs_integrated < q.min_lufs:
        rec.needs_master = True
        reasons.append(f"quiet: {a.lufs_integrated:.1f} LUFS < {q.min_lufs}")

    rec.verdict = Verdict.LOW_QUALITY if low_quality else Verdict.CERTIFIED
    if low_quality:
        rec.needs_ableton = rec.needs_master = False
    rec.reasons = reasons + rec.reasons
    return rec
