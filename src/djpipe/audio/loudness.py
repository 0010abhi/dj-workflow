"""EBU R128 integrated loudness via ffmpeg's ebur128 filter (PRD Phase 1, step 5)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from djpipe.core import tools


@dataclass
class LoudnessResult:
    integrated_lufs: float | None
    lra_lu: float | None
    true_peak_dbtp: float | None


def _grab(pattern: str, text: str) -> float | None:
    m = re.search(pattern, text)
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:  # "-inf" for silence
        return None


def parse_summary(stderr: str) -> LoudnessResult:
    summary = stderr.rsplit("Summary:", 1)[-1]
    return LoudnessResult(
        integrated_lufs=_grab(r"I:\s+(-?[\d.]+|-inf)\s+LUFS", summary),
        lra_lu=_grab(r"LRA:\s+(-?[\d.]+)\s+LU", summary),
        true_peak_dbtp=_grab(r"Peak:\s+(-?[\d.]+|-inf)\s+dBFS", summary),
    )


def measure(path: Path) -> LoudnessResult:
    proc = tools.run(
        [
            tools.ffmpeg(),
            "-nostats",
            "-nostdin",
            "-hide_banner",
            "-i",
            str(path),
            "-map",
            "0:a:0",
            "-af",
            "ebur128=peak=true",
            "-f",
            "null",
            "-",
        ],
        timeout=600,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ebur128 failed: {proc.stderr[-300:]}")
    return parse_summary(proc.stderr)
