"""How a track feels: the numbers behind energy and house/techno sub-styles.

One 90 s window from the middle of the track (past the intro), mono, 22.05 kHz. Everything is
plain STFT maths: librosa's tuning estimator and CQT crash on this machine (numba), so chroma
uses ``tuning=0``.

    perc_share     how much of the sound is drums (HPSS energy split)       tech/techno high
    onset_rate     hits per second                                         busy vs. sparse
    flux           how much the spectrum changes frame to frame             drive
    centroid_hz    brightness                                              big room bright,
    high_share     energy above 4 kHz (hats, leads, noise)                 deep/organic dark
    sub_share      energy below 60 Hz; bass_share 60-250 Hz                 rolling low end
    tonal          how clearly one chord/key dominates (chroma peakiness)   melodic
    breakdowns     share of 1 s windows 8 dB+ under the loud part           builds & drops
    rms_db         average level of the window
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from djpipe.audio.loader import analysis_window, decode

SR = 22050
WINDOW_S = 90.0
N_FFT = 2048
HOP = 1024
HPSS_BINS = 512  # HPSS below ~5.5 kHz only: median filters are the slow part


def _band(power: np.ndarray, freqs: np.ndarray, lo: float, hi: float) -> float:
    m = (freqs >= lo) & (freqs < hi)
    return float(power[m].sum())


def features(mono: np.ndarray, sr: int = SR) -> dict:
    import librosa

    y = mono.astype(np.float32)
    if y.size < sr * 5:
        raise ValueError("too short for vibe analysis")
    spec = np.abs(librosa.stft(y, n_fft=N_FFT, hop_length=HOP))
    power = spec**2
    freqs = librosa.fft_frequencies(sr=sr, n_fft=N_FFT)
    band_power = power.sum(axis=1)
    total = float(band_power.sum()) or 1e-12

    harm, perc = librosa.decompose.hpss(spec[:HPSS_BINS], kernel_size=(9, 17))
    h_e, p_e = float((harm**2).sum()), float((perc**2).sum())

    env = librosa.onset.onset_strength(S=librosa.amplitude_to_db(spec, ref=np.max), sr=sr)
    peaks = librosa.util.peak_pick(env, pre_max=3, post_max=3, pre_avg=10, post_avg=10,
                                   delta=float(env.std() * 0.5), wait=4)
    dur = y.size / sr

    centroid = librosa.feature.spectral_centroid(S=spec, sr=sr)[0]
    chroma = librosa.feature.chroma_stft(S=power, sr=sr, tuning=0.0)
    cmean = chroma.mean(axis=1)
    tonal = float((cmean.max() - cmean.mean()) / (cmean.mean() + 1e-9))

    frame_db = 10 * np.log10(power.sum(axis=0) + 1e-12)
    per_s = max(1, int(round(sr / HOP)))
    n = frame_db.size // per_s
    sec_db = frame_db[: n * per_s].reshape(n, per_s).mean(axis=1) if n else frame_db
    loud = float(np.percentile(sec_db, 90))
    flux = np.sqrt((np.diff(spec, axis=1).clip(min=0) ** 2).sum(axis=0))

    return {
        "perc_share": round(p_e / (h_e + p_e + 1e-12), 3),
        "onset_rate": round(len(peaks) / dur, 2),
        "flux": round(float(flux.mean() / (spec.sum(axis=0).mean() + 1e-9)), 4),
        "centroid_hz": round(float(np.median(centroid)), 1),
        "high_share": round(_band(band_power, freqs, 4000, sr / 2) / total, 4),
        "sub_share": round(_band(band_power, freqs, 20, 60) / total, 4),
        "bass_share": round(_band(band_power, freqs, 60, 250) / total, 4),
        "tonal": round(tonal, 3),
        "breakdowns": round(float((sec_db < loud - 8).mean()), 3),
        "rms_db": round(float(10 * np.log10(np.mean(y**2) + 1e-12)), 2),
    }


def analyse(path: Path, duration_s: float | None = None) -> dict:
    start, length = analysis_window(duration_s, WINDOW_S)
    pcm = decode(path, sample_rate=SR, channels=1, start_s=start, duration_s=length)
    return features(pcm[:, 0])
