"""Spectral ceiling detection: catches upsampled/transcoded 'fake 320' files (PRD Phase 1, step 3).

Lossy encoders low-pass the signal (128 kbps MP3 ~ 16 kHz, YouTube AAC ~ 16 kHz). Re-encoding to
320 kbps or WAV cannot restore that band, so the long-term spectrum shows a hard shelf at the
original cutoff. We measure:
  * ceiling_hz  - highest frequency still within `drop_db` of the 1-10 kHz reference level
  * shelf_db    - how steep the cliff at that ceiling is (natural roll-off is gentle; encoders are a wall)
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

N_FFT = 8192


@dataclass
class SpectralResult:
    ceiling_hz: float
    shelf_drop_db: float
    freqs: np.ndarray
    spectrum_db: np.ndarray


def long_term_spectrum(
    mono: np.ndarray, sr: int, n_fft: int = N_FFT
) -> tuple[np.ndarray, np.ndarray]:
    hop = n_fft // 2
    if mono.size < n_fft:
        mono = np.pad(mono, (0, n_fft - mono.size))
    n_frames = 1 + (mono.size - n_fft) // hop
    idx = np.arange(n_fft)[None, :] + hop * np.arange(n_frames)[:, None]
    frames = mono[idx] * np.hanning(n_fft)[None, :].astype(np.float32)

    # Average only the louder half of frames so breakdowns/silence don't dilute the highs
    rms = np.sqrt((frames**2).mean(axis=1))
    loud = frames[rms >= np.median(rms)] if n_frames > 4 else frames
    power = (np.abs(np.fft.rfft(loud, axis=1)) ** 2).mean(axis=0)
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
    return freqs, 10.0 * np.log10(power + 1e-20)


def _smooth(x: np.ndarray, bins: int) -> np.ndarray:
    if bins <= 1:
        return x
    k = np.ones(bins) / bins
    return np.convolve(x, k, mode="same")


def detect_ceiling(mono: np.ndarray, sr: int, drop_db: float = 60.0) -> SpectralResult:
    freqs, db = long_term_spectrum(mono, sr)
    bin_hz = freqs[1] - freqs[0]
    sm = _smooth(db, max(1, int(50 / bin_hz)))  # light: wide smoothing blurs the wall upward

    ref_band = (freqs >= 1000) & (freqs <= 10000)
    ref = float(np.mean(sm[ref_band]))
    valid = (sm > ref - drop_db) & (freqs >= 1000) & (freqs <= sr / 2 - 200)
    above = np.nonzero(valid)[0]
    ceiling = float(freqs[above[-1]]) if above.size else 0.0

    below_band = (freqs >= ceiling - 1500) & (freqs < ceiling - 300)
    above_band = (freqs > ceiling + 300) & (freqs <= min(ceiling + 1500, sr / 2 - 50))
    if below_band.any() and above_band.any():
        shelf = float(np.mean(db[below_band]) - np.mean(db[above_band]))
    else:
        shelf = 0.0  # ceiling sits at Nyquist: no cliff to measure
    return SpectralResult(ceiling, shelf, freqs, db)


def clip_ratio(pcm: np.ndarray, threshold: float = 0.999, min_run: int = 3) -> float:
    """Fraction of samples inside flat-topped runs at full scale (true digital clipping).

    Single full-scale samples are normal in loud masters; runs of >= `min_run` are squared-off waves.
    """
    if pcm.ndim == 1:
        pcm = pcm[:, None]
    total, clipped = pcm.size, 0
    for ch in pcm.T:
        mask = np.abs(ch) >= threshold
        if not mask.any():
            continue
        padded = np.concatenate(([0], mask.astype(np.int8), [0]))
        edges = np.diff(padded)
        starts, ends = np.nonzero(edges == 1)[0], np.nonzero(edges == -1)[0]
        runs = ends - starts
        clipped += int(runs[runs >= min_run].sum())
    return clipped / total if total else 0.0
