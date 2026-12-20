"""Stereo / low-end checks that matter on club systems.

Many club rigs sum the low end (or everything) to mono. Content that is out of phase between
left and right cancels when summed: the bass vanishes on the dancefloor even though it sounds
fine on headphones. We measure:

  correlation       L/R correlation over the whole band (+1 mono, 0 unrelated, <0 out of phase)
  bass_correlation  the same below 150 Hz, where phase problems hurt most
  mono_loss_db      level change when summed to mono (0 for mono, about -3 for wide, very
                    negative when parts cancel)
  sub_db            sub-bass (30-60 Hz) level relative to the bass band (60-250 Hz)
  dc_offset         largest per-channel mean (wastes headroom, can click on cuts)
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import signal


@dataclass
class StereoResult:
    correlation: float | None
    bass_correlation: float | None
    mono_loss_db: float | None
    sub_db: float | None
    dc_offset: float


def _corr(l: np.ndarray, r: np.ndarray) -> float | None:  # noqa: E741
    denom = float(np.sqrt(np.dot(l, l) * np.dot(r, r)))
    if denom < 1e-9:
        return None
    return float(np.dot(l, r) / denom)


def _band_db(power: np.ndarray, freqs: np.ndarray, lo: float, hi: float) -> float:
    band = power[(freqs >= lo) & (freqs < hi)]
    return 10.0 * float(np.log10(band.mean() + 1e-20)) if band.size else -200.0


def analyse(pcm: np.ndarray, sr: int) -> StereoResult:
    """``pcm`` shaped (n, 2) float32."""
    dc = float(np.abs(pcm.mean(axis=0)).max()) if pcm.size else 0.0
    if pcm.ndim != 2 or pcm.shape[1] < 2 or pcm.shape[0] < sr:
        return StereoResult(None, None, None, None, dc)
    x = pcm - pcm.mean(axis=0)  # judge phase without DC
    left, right = x[:, 0].astype(np.float64), x[:, 1].astype(np.float64)

    corr = _corr(left, right)
    sos = signal.butter(4, 150, "low", fs=sr, output="sos")
    bass_corr = _corr(signal.sosfilt(sos, left), signal.sosfilt(sos, right))

    side_energy = (np.dot(left, left) + np.dot(right, right)) / 2
    mid = (left + right) / 2
    mono_loss = (
        10.0 * float(np.log10(np.dot(mid, mid) / side_energy + 1e-12))
        if side_energy > 1e-9
        else None
    )

    # Sub vs bass from a Welch spectrum of the mono sum
    freqs, power = signal.welch(mid, fs=sr, nperseg=16384)
    sub = _band_db(power, freqs, 30, 60) - _band_db(power, freqs, 60, 250)

    def rnd(v: float | None, n: int = 3) -> float | None:
        return None if v is None else round(v, n)

    return StereoResult(rnd(corr), rnd(bass_corr), rnd(mono_loss, 2), round(sub, 1), round(dc, 5))
