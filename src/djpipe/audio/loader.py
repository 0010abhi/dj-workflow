"""Decode any supported format to float32 PCM through ffmpeg (one code path for mp3/m4a/flac/aiff/wav)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from djpipe.core import tools


def decode(
    path: Path,
    sample_rate: int = 44100,
    channels: int = 2,
    start_s: float = 0.0,
    duration_s: float | None = None,
) -> np.ndarray:
    """Return array shaped (n_samples, channels), float32, nominal range [-1, 1]."""
    cmd = [tools.ffmpeg(), "-v", "error", "-nostdin"]
    if start_s > 0:
        cmd += ["-ss", f"{start_s:.3f}"]
    cmd += ["-i", str(path)]
    if duration_s:
        cmd += ["-t", f"{duration_s:.3f}"]
    cmd += ["-map", "0:a:0", "-ac", str(channels), "-ar", str(sample_rate), "-f", "f32le", "-"]
    proc = subprocess.run(cmd, capture_output=True, timeout=600, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg decode failed: {proc.stderr.decode(errors='replace')[:300]}")
    pcm = np.frombuffer(proc.stdout, dtype=np.float32)
    if pcm.size == 0:
        raise RuntimeError("decoded zero samples")
    return pcm[: pcm.size - pcm.size % channels].reshape(-1, channels)


def analysis_window(duration_s: float | None, window_s: float) -> tuple[float, float | None]:
    """Centre a window on the track: skips intros/outros, which are often sparse."""
    if not duration_s or duration_s <= window_s:
        return 0.0, None
    return (duration_s - window_s) / 2.0, window_s
