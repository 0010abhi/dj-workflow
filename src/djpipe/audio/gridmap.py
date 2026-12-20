"""Whole-track beatgrid + waveform, for the grid editor.

The quality analysis (beatgrid.py) only measures a window in the middle of the track. The
editor needs the whole track: where every beat is, where bar 1 starts, and how far the real
beats wander from a straight grid.

  first_beat_s  first grid beat at or after 0 s
  downbeat_s    the beat we think is "1" of a bar: the first beat where the music is really in
                (DJ edits start on bar 1); the user can move it by a beat
  off_grid      how tight a constant grid fits: median distance (ms) from the kicks to the grid,
                and "wander": how far the drift curve strays over time. Produced tracks sit
                within a few ms; live drums or tempo changes wander -> verdict off_grid.
  waveform      N buckets of peak level + low/mid/high energy (Rekordbox-style colouring)
"""

from __future__ import annotations

import librosa
import numpy as np

from djpipe.audio import loader
from djpipe.audio.beatgrid import BEAT_SR, HOP, _fold, fit_grid, refine_beats

KICK_HOP = 64  # 2.9 ms resolution for the grid search
# How late this onset detector (24 mel bands < 180 Hz, hop 64 @ 22.05 kHz) peaks after a kick's
# attack. Measured on synthetic kicks (tests/test_grid_fix.py); waveform-based attack detection
# was tried and is unreliable on real mixes (bass tails, hats), a fixed calibration is not.
ONSET_LAG_S = 0.009
WAVE_POINTS = 1600
CURVE_BUCKET_S = 6.0  # drift is measured per ~6 s (about 3 bars at 128 BPM)
TIGHT_MS, LOOSE_MS = 10.0, 25.0  # median error and drift; 10 ms ~ half a 32nd at 128 BPM


def _waveform(y: np.ndarray, n: int) -> dict:
    """Peak + 3-band energy per bucket, all scaled 0..1."""
    spec = np.abs(librosa.stft(y, n_fft=2048, hop_length=512))
    freqs = librosa.fft_frequencies(sr=BEAT_SR, n_fft=2048)
    bands = [spec[(freqs >= lo) & (freqs < hi)].sum(axis=0) for lo, hi in
             ((20, 200), (200, 2500), (2500, 11025))]  # fmt: skip
    frames = spec.shape[1]
    edges = np.linspace(0, frames, n + 1).astype(int)
    sedges = np.linspace(0, y.size, n + 1).astype(int)
    peak = np.array(
        [
            np.abs(y[a:b]).max() if b > a else 0.0
            for a, b in zip(sedges[:-1], sedges[1:], strict=True)
        ]
    )
    out = {"peak": np.round(np.clip(peak, 0, 1), 3).tolist()}
    for name, band in zip(("low", "mid", "high"), bands, strict=True):
        v = np.array(
            [band[a:b].mean() if b > a else 0.0 for a, b in zip(edges[:-1], edges[1:], strict=True)]
        )
        out[name] = np.round(v / (v.max() or 1), 3).tolist()
    return out


def _fold_score(t: np.ndarray, env: np.ndarray, bpm: float, bins: int = 96) -> tuple[float, float]:
    """Sharpness of the envelope folded over one beat at this tempo, and the peak phase (s)."""
    period = 60.0 / bpm
    ph = (t % period) / period
    hist = np.bincount((ph * bins).astype(int) % bins, weights=env, minlength=bins)
    hist = hist + 0.5 * (np.roll(hist, 1) + np.roll(hist, -1))  # tolerate +-1 bin jitter
    k = int(np.argmax(hist))
    a, b, c = hist[k - 1], hist[k], hist[(k + 1) % bins]
    d = a - 2 * b + c
    frac = k + (float(np.clip(0.5 * (a - c) / d, -0.5, 0.5)) if d else 0.0)
    return float(b / (hist.mean() or 1e-9)), (frac + 0.5) / bins * period


def _best_grid(
    t: np.ndarray, env: np.ndarray, rough: float, hint: float | None = None
) -> tuple[float, float, float]:
    """Search tempo +-2 BPM around the rough estimate (coarse, then fine); prefer a whole or
    half BPM when it fits (almost) as well: produced tracks sit on exact tempos."""
    cands = np.arange(rough - 2, rough + 2, 0.02)
    scores = [_fold_score(t, env, b)[0] for b in cands]
    best = float(cands[int(np.argmax(scores))])
    fine = np.arange(best - 0.03, best + 0.03, 0.002)
    fs = [_fold_score(t, env, b)[0] for b in fine]
    best = float(fine[int(np.argmax(fs))])
    top, phase = _fold_score(t, env, best)
    # exact tempos first: the file's own BPM tag, then the nearest whole and half BPM
    snaps = [h for h in (hint, round(best), round(best * 2) / 2) if h and abs(h - best) <= 0.75]
    for snap in dict.fromkeys(snaps):
        s_snap, ph_snap = _fold_score(t, env, snap)
        if s_snap >= 0.93 * top:
            return float(snap), ph_snap, s_snap
    return best, phase, top


def analyse(path, bpm_hint: float | None = None) -> dict:
    y = loader.decode(path, sample_rate=BEAT_SR, channels=1)[:, 0].astype(np.float32)
    dur = y.size / BEAT_SR
    out: dict = {"duration_s": round(dur, 3), "waveform": _waveform(y, WAVE_POINTS)}

    # 1. rough tempo from librosa's tracker (whole-track, folded into the DJ range)
    onset = librosa.onset.onset_strength(y=y, sr=BEAT_SR, hop_length=HOP, aggregate=np.median)
    _, frames = librosa.beat.beat_track(
        onset_envelope=onset, sr=BEAT_SR, hop_length=HOP, start_bpm=124.0, units="frames"
    )
    frames = np.asarray(frames, dtype=int)
    if frames.size < 16:
        return out | {"bpm": None, "reason": "no steady beat found"}
    beats = refine_beats(onset, frames, max(2, int(float(np.median(np.diff(frames))) / 4)))
    g = fit_grid(beats)
    if g is None:
        return out | {"bpm": None, "reason": "no steady beat found"}
    raw_bpm = 60.0 / g.period
    rough = _fold(raw_bpm)

    # 2. exact grid from the kick: fold the low-band onset envelope over one beat for every
    #    candidate tempo; the sharpest fold is the tempo, its peak is the phase
    kick = librosa.onset.onset_strength(
        y=y, sr=BEAT_SR, hop_length=KICK_HOP, n_mels=24, fmax=180, aggregate=np.mean
    )
    kick = np.maximum(kick - np.median(kick), 0)
    t = np.arange(kick.size) * KICK_HOP / BEAT_SR
    hint = bpm_hint if bpm_hint and 60 <= bpm_hint <= 200 else None
    if hint:  # the tag also decides the octave: 87 vs 174 for hip-hop
        for h in (hint, hint * 2, hint / 2):
            if abs(h - rough) <= 2:
                rough = hint
                break
    bpm, phase, score = _best_grid(t, kick, rough, hint)
    period = 60.0 / bpm
    # the onset envelope peaks a few ms *after* a kick starts; grid lines go on the attack
    first = (phase - ONSET_LAG_S) % period
    if first > period - 0.002:
        first -= period
    first = max(first, 0.0)

    # bar 1: first grid beat where the music is in (RMS within 20 dB of the track body)
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=HOP)[0]
    body = np.percentile(rms, 80) or 1e-9
    loud = np.flatnonzero(20 * np.log10(np.maximum(rms, 1e-9) / body) > -20)
    start_t = loud[0] * HOP / BEAT_SR if loud.size else 0.0
    k = max(0, int(np.ceil((start_t - first - period * 0.25) / period)))
    downbeat = first + k * period

    # 3. how well does a straight grid fit? find the kick peak near every grid beat
    win = int(period / 8 * BEAT_SR / KICK_HOP)
    strong = np.percentile(kick, 90)
    grid_t = np.arange(first, dur, period)
    resid_l, time_l = [], []
    for gt in grid_t:
        c = int(round((gt + ONSET_LAG_S) * BEAT_SR / KICK_HOP))
        lo, hi = max(0, c - win), min(kick.size, c + win + 1)
        if hi - lo < 3:
            continue
        k_ = lo + int(np.argmax(kick[lo:hi]))
        if kick[k_] < strong:
            continue  # no kick here (breakdown): says nothing about the grid
        frac = float(k_)
        if 0 < k_ < kick.size - 1:
            a, b, c2 = kick[k_ - 1], kick[k_], kick[k_ + 1]
            d = a - 2 * b + c2
            if d:
                frac = k_ + float(np.clip(0.5 * (a - c2) / d, -0.5, 0.5))
        resid_l.append(frac * KICK_HOP / BEAT_SR - ONSET_LAG_S - gt)
        time_l.append(gt)
    resid = np.asarray(resid_l)
    times = np.asarray(time_l)
    r_ms = np.abs(resid) * 1000
    curve = []
    t_edges = np.linspace(0, dur, max(16, int(dur / CURVE_BUCKET_S)) + 1)
    for a, b in zip(t_edges[:-1], t_edges[1:], strict=True):
        m = (times >= a) & (times < b)
        curve.append(round(float(np.median(resid[m]) * 1000), 1) if m.sum() >= 4 else None)
    p50 = float(np.median(r_ms)) if r_ms.size >= 16 else None
    p90 = float(np.percentile(r_ms, 90)) if r_ms.size >= 16 else None
    coverage = r_ms.size / max(1, grid_t.size)
    # wander: how far the beats drift from the grid over time (per ~2 s bucket, robust)
    pts = np.abs([c for c in curve if c is not None])
    wander = float(np.percentile(pts, 80)) if pts.size >= 8 else None
    if p50 is None or wander is None:
        verdict = "unknown"
    elif p50 <= TIGHT_MS and wander <= TIGHT_MS:
        verdict = "tight"
    elif p50 <= LOOSE_MS and wander <= LOOSE_MS:
        verdict = "loose"
    else:
        verdict = "off_grid"

    return out | {
        "bpm": round(bpm, 3),
        "raw_bpm": round(raw_bpm, 3),
        "period_s": round(period, 6),
        "first_beat_s": round(first, 4),
        "downbeat_s": round(downbeat, 4),
        "music_starts_s": round(float(start_t), 3),
        "off_grid_p50_ms": round(p50, 1) if p50 is not None else None,
        "off_grid_p90_ms": round(p90, 1) if p90 is not None else None,
        "wander_ms": round(wander, 1) if wander is not None else None,
        "coverage": round(coverage, 3),
        "verdict": verdict,
        "drift_curve_ms": curve,
        "kicks_checked": int(r_ms.size),
        "fit_score": round(score, 3),
    }
