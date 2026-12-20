"""Tempo + beatgrid stability (PRD Phase 1, step 4).

drift = robust spread (1.4826 * MAD) of tempo fitted independently over sliding 64-beat windows.

Lessons from real tracks, each baked in below:
  * librosa's tracker lays beats on its *own* tempo grid, up to ~1/2 beat off the transients
    -> snap every beat to the strongest onset peak within +-1/4 beat, with sub-frame interpolation
  * trackers miss/insert beats in breakdowns -> index beats by grid position round((t-t0)/T),
    not by count, and drop beats > T/4 off the line
  * dhol/vocal breakdowns shift the strongest hits off the kick (a *phase jump*, not drift); a
    single global grid misreads that as error, so each window fits its own offset and the spread
    is median-based so one bad window can't dominate
  * coverage = share of grid slots with an on-grid beat; below ~0.6 the measurement is unreliable

Measured noise floor on DAW-quantised tracks is ~0.01-0.1 BPM, so the PRD's 0.05 BPM threshold
is below what audio beat tracking can resolve; the default gate is 0.15 BPM (see djpipe.yaml).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import librosa
import numpy as np

BEAT_SR = 22050
HOP = 256
MIN_COVERAGE = 0.6  # beats on >= 60% of grid slots, else the grid is "unstable"


@dataclass
class BeatResult:
    bpm: float | None
    drift: float | None  # robust spread of windowed tempos, BPM (informational)
    beat_count: int
    window_bpms: list[float] = field(default_factory=list)
    grid_coverage: float | None = None  # fraction of grid slots with an on-grid beat


def _fold(bpm: float, lo: float = 78.0, hi: float = 180.0) -> float:
    while bpm < lo:
        bpm *= 2
    while bpm > hi:
        bpm /= 2
    return bpm


@dataclass
class GridFit:
    period: float
    offset: float
    idx: np.ndarray
    resid: np.ndarray
    keep: np.ndarray

    @property
    def coverage(self) -> float:
        slots = self.idx[self.keep].max() - self.idx[self.keep].min() + 1
        return float(self.keep.sum() / slots) if slots > 0 else 0.0


def fit_grid(times: np.ndarray, period: float | None = None, iters: int = 4) -> GridFit | None:
    """Robust constant-tempo grid fit: t ~= offset + period * idx."""
    if times.size < 8:
        return None
    period = period or float(np.median(np.diff(times)))
    if period <= 0:
        return None
    keep = np.ones(times.size, dtype=bool)
    offset = float(times[0])
    for _ in range(iters):
        idx = np.round((times - offset) / period)
        if keep.sum() < 8:
            return None
        period, offset = (float(v) for v in np.polyfit(idx[keep], times[keep], 1))
        resid = times - (offset + period * idx)
        keep = np.abs(resid) < period / 4
    idx = np.round((times - offset) / period)
    resid = times - (offset + period * idx)
    return GridFit(period, offset, idx, resid, keep)


def fit_period(times: np.ndarray, slots: int) -> float | None:
    """Period of one window, or None if too few on-grid beats to trust it."""
    g = fit_grid(times)
    if g is None or g.keep.sum() < max(8, MIN_COVERAGE * slots):
        return None
    return g.period


def window_bpms(beats: np.ndarray, window_beats: int) -> list[float]:
    if beats.size < 8:
        return []
    est = float(np.median(np.diff(beats)))
    span, out = window_beats * est, []
    start = float(beats[0])
    while True:
        p = fit_period(beats[(beats >= start) & (beats < start + span)], window_beats)
        if p:
            out.append(60.0 / p)
        start += span / 2
        if start + span > beats[-1] + est / 2:
            break
    return out


def refine_beats(onset: np.ndarray, frames: np.ndarray, radius: int) -> np.ndarray:
    """Sub-frame beat times. librosa's tracker places beats on its own tempo grid, which can sit
    up to ~1/2 beat away from the actual transients; snap each beat to the strongest onset peak
    within +-radius frames, then interpolate a parabola through that peak.
    """
    out = np.empty(frames.size)
    n = onset.size
    for i, f in enumerate(frames):
        lo, hi = max(1, f - radius), min(n - 1, f + radius + 1)
        k = lo + int(np.argmax(onset[lo:hi])) if hi > lo else int(f)
        frac = float(k)
        if 0 < k < n - 1:
            a, b, c = onset[k - 1], onset[k], onset[k + 1]
            denom = a - 2 * b + c
            if denom != 0:
                frac = k + float(np.clip(0.5 * (a - c) / denom, -0.5, 0.5))
        out[i] = frac
    return np.unique(out) * HOP / BEAT_SR  # two beats may snap to one peak


def analyse(mono: np.ndarray, sr: int, window_beats: int = 64) -> BeatResult:
    y = librosa.resample(mono, orig_sr=sr, target_sr=BEAT_SR) if sr != BEAT_SR else mono
    onset = librosa.onset.onset_strength(y=y, sr=BEAT_SR, hop_length=HOP, aggregate=np.median)
    _, frames = librosa.beat.beat_track(
        onset_envelope=onset, sr=BEAT_SR, hop_length=HOP, start_bpm=124.0, units="frames"
    )
    frames = np.asarray(frames, dtype=int)
    if frames.size < 16:
        return BeatResult(None, None, int(frames.size))
    period_frames = float(np.median(np.diff(frames)))
    beats = refine_beats(onset, frames, radius=max(2, int(period_frames / 4)))

    g = fit_grid(beats)
    if g is None:
        return BeatResult(None, None, int(beats.size))
    raw_bpm = 60.0 / g.period
    bpm = _fold(raw_bpm)
    scale = bpm / raw_bpm

    wb = [b * scale for b in window_bpms(beats, min(window_beats, beats.size))]
    drift = None
    if len(wb) > 1:
        drift = float(1.4826 * np.median(np.abs(np.asarray(wb) - np.median(wb))))

    return BeatResult(
        bpm=round(bpm, 2),
        drift=round(drift, 4) if drift is not None else None,
        beat_count=int(beats.size),
        window_bpms=wb,
        grid_coverage=round(g.coverage, 3),
    )
