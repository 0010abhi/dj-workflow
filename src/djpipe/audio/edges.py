"""Start / end of the file: dead air, and endings that stop dead (often a truncated download).

The main analysis only decodes a window from the middle of the track, so this decodes just the
first and last few seconds, at a low sample rate (cheap).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from djpipe.audio import loader

EDGE_S = 20.0
SR = 11025
FRAME_S = 0.05
SILENCE_DB = -50.0  # RMS below this (dBFS) counts as silence


@dataclass
class EdgeResult:
    lead_silence_s: float | None
    tail_silence_s: float | None
    end_level_db: float | None  # RMS of the last 0.5 s of audio, relative to the track body


def frame_db(mono: np.ndarray, sr: int, frame_s: float = FRAME_S) -> np.ndarray:
    n = max(1, int(sr * frame_s))
    usable = mono[: mono.size - mono.size % n]
    if usable.size == 0:
        return np.array([-200.0])
    rms = np.sqrt((usable.reshape(-1, n).astype(np.float64) ** 2).mean(axis=1))
    return 20.0 * np.log10(rms + 1e-10)


def measure_edges(head: np.ndarray, tail: np.ndarray, sr: int, body_db: float) -> EdgeResult:
    """``head``/``tail``: mono audio from the start / end. ``body_db``: RMS dBFS of the track body."""
    h = frame_db(head, sr)
    t = frame_db(tail, sr)
    loud_h = np.nonzero(h > SILENCE_DB)[0]
    loud_t = np.nonzero(t > SILENCE_DB)[0]
    lead = (loud_h[0] if loud_h.size else h.size) * FRAME_S
    trail = ((t.size - 1 - loud_t[-1]) if loud_t.size else t.size) * FRAME_S
    end_level = None
    if loud_t.size:
        last = t[max(0, loud_t[-1] - 9) : loud_t[-1] + 1]  # last 0.5 s before any silence
        end_level = round(float(10 * np.log10(np.mean(10 ** (last / 10)))) - body_db, 1)
    return EdgeResult(round(float(lead), 2), round(float(trail), 2), end_level)


def analyse(path: Path, duration_s: float, body_db: float) -> EdgeResult:
    head = loader.decode(path, sample_rate=SR, channels=1, duration_s=EDGE_S)[:, 0]
    start = max(0.0, duration_s - EDGE_S)
    tail = loader.decode(path, sample_rate=SR, channels=1, start_s=start)[:, 0]
    return measure_edges(head, tail, SR, body_db)
