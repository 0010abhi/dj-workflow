from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from scipy import signal

from djpipe.core.config import Settings

SR = 44100
HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")


def white_noise(seconds: float, sr: int = SR, seed: int = 0, amp: float = 0.3) -> np.ndarray:
    return (np.random.default_rng(seed).standard_normal(int(seconds * sr)) * amp).astype(np.float32)


def lowpass(x: np.ndarray, cutoff_hz: float, sr: int = SR) -> np.ndarray:
    """Steep elliptic low-pass: mimics the brick-wall filter inside MP3/AAC encoders."""
    sos = signal.ellip(12, 0.1, 100, cutoff_hz, "low", fs=sr, output="sos")
    return signal.sosfilt(sos, x).astype(np.float32)


def click_track(
    seconds: float, bpm_start: float, bpm_end: float | None = None, sr: int = SR
) -> np.ndarray:
    """Kick-like clicks with optional linear tempo ramp, over quiet noise."""
    bpm_end = bpm_end or bpm_start
    y = white_noise(seconds, sr, seed=1, amp=0.01)
    kick = np.sin(2 * np.pi * 60 * np.arange(2000) / sr) * np.exp(-np.arange(2000) / 400)
    t = 0.0
    while t < seconds - 0.1:
        i = int(t * sr)
        y[i : i + kick.size] += 0.8 * kick[: y.size - i]
        bpm = bpm_start + (bpm_end - bpm_start) * t / seconds
        t += 60.0 / bpm
    return y


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    s = Settings(root=tmp_path / "DJ_Pipeline")
    s.analysis.workers = 1
    s.analysis.window_s = 60
    s.scan.min_duration_s = 5
    return s


@pytest.fixture
def write_wav(tmp_path: Path):
    def _w(name: str, data: np.ndarray, sr: int = SR, subtype: str = "PCM_16") -> Path:
        p = tmp_path / "src" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        sf.write(p, data, sr, subtype=subtype)
        return p

    return _w
