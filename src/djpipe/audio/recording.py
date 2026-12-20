"""Measure a recording (voice memo, vocal, acoustic take) for production use.

Different questions from a DJ track: is it clean (clipping, background noise, hum, rumble)?
Is it loud enough? Where does the take start and end? Roughly what is it (key, tempo, a
guess at voice vs. instrument)? The verdict built on this is ``library.recordings.assess``.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from djpipe.audio import loader, loudness, spectral

SR = 44100
FRAME_S, HOP_S = 0.050, 0.025
KEYS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
# Krumhansl-Kessler key profiles
MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def _db(x: np.ndarray | float) -> np.ndarray | float:
    return 20 * np.log10(np.maximum(x, 1e-10))


def frame_rms_db(mono: np.ndarray, sr: int) -> np.ndarray:
    n, hop = int(FRAME_S * sr), int(HOP_S * sr)
    if len(mono) < n:
        return np.array([float(_db(np.sqrt(np.mean(mono**2) + 1e-20)))])
    idx = np.arange(0, len(mono) - n + 1, hop)
    sq = np.concatenate([[0.0], np.cumsum(mono.astype(np.float64) ** 2)])
    return _db(np.sqrt(np.maximum(sq[idx + n] - sq[idx], 0) / n)).astype(np.float32)


def noise_and_signal(rms_db: np.ndarray) -> tuple[float, float]:
    """Background = the quietest 5% of moments (pauses), performance = the loudest 5%."""
    live = rms_db[rms_db > -90]
    if live.size == 0:
        return -120.0, -120.0
    return float(np.percentile(live, 5)), float(np.percentile(live, 95))


def edges(rms_db: np.ndarray, noise_db: float, signal_db: float) -> tuple[float, float]:
    """Seconds before the take starts / after it ends (handling noise counts as silence)."""
    gate = max(noise_db + 6, signal_db - 30)
    on = np.flatnonzero(rms_db > gate)
    if on.size == 0:
        return 0.0, 0.0
    return float(on[0] * HOP_S), float((len(rms_db) - 1 - on[-1]) * HOP_S)


def hum(mono: np.ndarray, sr: int, rms_db: np.ndarray, noise_db: float) -> tuple[float, float]:
    """(prominence dB, Hz) of mains hum, measured in the quietest moments where it shows."""
    hop = int(HOP_S * sr)
    quiet = np.flatnonzero(rms_db <= noise_db + 3)
    n_fft = 1 << 15  # ~1.3 Hz bins
    chunks = [mono[i * hop : i * hop + n_fft] for i in quiet[:: max(1, len(quiet) // 40)]]
    chunks = [c for c in chunks if len(c) == n_fft]
    if not chunks:
        chunks = [mono[i : i + n_fft] for i in range(0, max(1, len(mono) - n_fft), n_fft)][:20]
        chunks = [c for c in chunks if len(c) == n_fft]
    if not chunks:
        return 0.0, 0.0
    win = np.hanning(n_fft)
    spec = np.mean([np.abs(np.fft.rfft(c * win)) ** 2 for c in chunks], axis=0)
    freqs = np.fft.rfftfreq(n_fft, 1 / sr)
    best = (0.0, 0.0)
    for base in (50.0, 60.0):
        proms = []
        for h in (1, 2, 3):
            f = base * h
            peak = spec[(freqs > f - 1.5) & (freqs < f + 1.5)].max()
            around = spec[
                ((freqs > f - 12) & (freqs < f - 4)) | ((freqs > f + 4) & (freqs < f + 12))
            ]
            proms.append(10 * np.log10(peak / (np.median(around) + 1e-20)))
        p = float(np.mean(sorted(proms)[-2:]))  # hum shows on at least two harmonics
        if p > best[0]:
            best = (p, base)
    return best


def rumble_db(mono: np.ndarray, sr: int) -> float:
    """Energy below 60 Hz vs. everything, in the louder half of the take (dB)."""
    freqs, spec_db = spectral.long_term_spectrum(mono, sr)
    power = 10 ** (spec_db / 10)
    return float(10 * np.log10(power[freqs < 60].sum() / (power.sum() + 1e-20) + 1e-12))


def musical(mono: np.ndarray, sr: int) -> dict:
    """Key, tempo and a guess at what it is. Guesses: the user labels the kind."""
    import librosa

    y = librosa.resample(mono, orig_sr=sr, target_sr=22050)
    out: dict = {"key": None, "key_confidence": None, "tempo": None, "pulse": None}
    harm, perc = librosa.effects.hpss(y)
    e_h, e_p = float(np.sum(harm**2)), float(np.sum(perc**2))
    out["harmonic_ratio"] = round(e_h / (e_h + e_p + 1e-20), 3)

    chroma = librosa.feature.chroma_stft(y=harm, sr=22050, n_fft=4096, tuning=0.0).mean(axis=1)
    if chroma.sum() > 0:
        scores = []
        for i in range(12):
            for mode, prof in (("", MAJOR), ("m", MINOR)):
                scores.append((float(np.corrcoef(chroma, np.roll(prof, i))[0, 1]), KEYS[i] + mode))
        scores.sort(reverse=True)
        conf = scores[0][0]
        out["key_confidence"] = round(conf, 2)
        if conf >= 0.5:
            out["key"] = scores[0][1]

    env = librosa.onset.onset_strength(y=y, sr=22050)
    if len(env) > 200:
        ac = librosa.autocorrelate(env - env.mean())
        ac = ac / (ac[0] + 1e-20)
        lags = np.arange(len(ac))
        bpm = 60 * 22050 / 512 / np.maximum(lags, 1)
        band = (bpm >= 60) & (bpm <= 180)
        if band.any():
            k = lags[band][np.argmax(ac[band])]
            out["pulse"] = round(float(ac[k]), 2)
            if ac[k] >= 0.3:
                out["tempo"] = round(float(60 * 22050 / 512 / k), 1)

    hr, pulse = out["harmonic_ratio"], out["pulse"] or 0
    if hr >= 0.6 and pulse >= 0.3:
        out["guess"] = "music with a beat"
    elif hr >= 0.6:
        out["guess"] = "tonal: singing or instrument"
    elif pulse >= 0.3:
        out["guess"] = "rhythmic / percussive"
    else:
        out["guess"] = "speech or sounds"
    return out


CHUNK_S = 300.0  # long memos (rehearsals, jams) are measured 5 minutes at a time
SPECTRUM_S = 120.0  # spectrum, hum and musical guesses use the busiest stretch


def _channels(path: Path) -> int:
    """1 or 2. Decode in the file's own layout: ffmpeg's mono->stereo upmix is 3 dB down,
    which would hide clipping and misread the peak of a mono memo."""
    from djpipe.library import metadata

    try:
        return 1 if (metadata.probe(path).channels or 2) == 1 else 2
    except Exception:
        return 2


def analyse(path: Path) -> dict:
    loud = loudness.measure(path)  # streams the whole file in ffmpeg; no memory cost here
    ch = _channels(path)
    rms_parts: list[np.ndarray] = []
    peak, clipped, hot, n_total, lr = 0.0, 0.0, 0.0, 0, 0.0
    start = 0.0
    while True:
        try:
            pcm = loader.decode(
                path, sample_rate=SR, channels=ch, start_s=start, duration_s=CHUNK_S
            )
        except RuntimeError:
            if start == 0:
                raise
            break  # past the end
        n = len(pcm)
        peak = max(peak, float(np.abs(pcm).max()))
        clipped += spectral.clip_ratio(pcm) * n
        hot += float(np.count_nonzero(np.abs(pcm) >= 0.98))
        if ch == 2:
            lr = max(lr, float(np.abs(pcm[:, 0] - pcm[:, 1]).max()))
        rms_parts.append(frame_rms_db(pcm.mean(axis=1), SR))
        n_total += n
        if n < CHUNK_S * SR - SR:
            break
        start += CHUNK_S
        del pcm
    dur = n_total / SR
    rms = np.concatenate(rms_parts)
    noise_db, signal_db = noise_and_signal(rms)
    lead, tail = edges(rms, noise_db, signal_db)

    # the busiest stretch (loudest window of frames) stands for the take
    win = int(SPECTRUM_S / HOP_S)
    if len(rms) > win:
        energy = np.convolve(10 ** (rms / 10), np.ones(win), mode="valid")
        at = float(np.argmax(energy) * HOP_S)
        mono = loader.decode(path, SR, 1, start_s=at, duration_s=SPECTRUM_S)[:, 0]
        rms_win = frame_rms_db(mono, SR)
    else:
        mono = loader.decode(path, SR, 1)[:, 0]
        rms_win = rms
    hum_db, hum_hz = hum(mono, SR, rms_win, noise_db)
    ceil = spectral.detect_ceiling(mono, SR)
    m = {
        "duration": round(dur, 2),
        "peak_dbfs": round(float(_db(peak)), 1),
        "clip_ratio": round(clipped / max(n_total, 1), 6),
        "hot_ratio": round(hot / max(ch * n_total, 1), 6),
        "noise_db": round(noise_db, 1),
        "signal_db": round(signal_db, 1),
        "snr_db": round(signal_db - noise_db, 1),
        "hum_db": round(hum_db, 1),
        "hum_hz": hum_hz,
        "rumble_db": round(rumble_db(mono, SR), 1),
        "ceiling_hz": round(ceil.ceiling_hz, 0),
        "lufs": loud.integrated_lufs,
        "true_peak_dbtp": loud.true_peak_dbtp,
        "lra": loud.lra_lu,
        "lead_silence_s": round(lead, 1),
        "tail_silence_s": round(tail, 1),
        "stereo": bool(lr > 1e-3),
    }
    if dur >= 3:
        m.update(musical(mono, SR))
    return m
