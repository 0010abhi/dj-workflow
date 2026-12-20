"""Render a corrected copy of a track with ffmpeg, then check it.

Chain:  [pad | trim]  ->  gain  ->  4x-oversampled look-ahead limiter (true-peak safe)
Output: AIFF, 24-bit PCM, the source's sample rate, tags + artwork carried over (ID3 in AIFF,
which Rekordbox and CDJs read). Decoding an MP3 to PCM is exact, so the only change to the
audio is the one we asked for: no extra generation of lossy encoding.

After rendering, loudness and true peak are measured on the result; if a peak still pokes
above the ceiling (rare: inter-sample peaks after downsampling), the gain is lowered by the
overshoot and the file is rendered once more.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from djpipe.audio import loudness
from djpipe.core import tools

OVERSAMPLE = 4
LIMITER_MARGIN_DB = 0.3  # limiter aims a little under the ceiling; true peak lands under it


@dataclass
class RenderResult:
    path: Path
    lufs: float | None
    true_peak_dbtp: float | None
    lra: float | None
    passes: int


def sample_rate(path: Path) -> int:
    out = subprocess.run(
        [tools.ffprobe(), "-v", "error", "-select_streams", "a:0", "-show_entries",
         "stream=sample_rate", "-of", "json", str(path)],
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    try:
        return int(json.loads(out.stdout)["streams"][0]["sample_rate"])
    except (KeyError, IndexError, ValueError):
        return 44100


def _filters(sr: int, pad_s: float, trim_s: float, gain_db: float, ceiling_dbtp: float | None,
             start_s: float | None, length_s: float | None) -> str:  # fmt: skip
    f: list[str] = []
    if trim_s > 0:
        f.append(f"atrim=start={trim_s:.6f},asetpts=PTS-STARTPTS")
    if pad_s > 0:
        ms = pad_s * 1000
        f.append(f"adelay=delays={ms:.3f}:all=1")
    if abs(gain_db) >= 0.01:
        f.append(f"volume={gain_db:.3f}dB")
    if ceiling_dbtp is not None:
        lin = 10 ** ((ceiling_dbtp - LIMITER_MARGIN_DB) / 20)
        f.append(
            f"aresample={sr * OVERSAMPLE},"
            f"alimiter=limit={max(lin, 0.0625):.5f}:attack=1:release=60:level=false:latency=true,"
            f"aresample={sr}"
        )
    if start_s is not None:
        f.append(f"atrim=start={start_s:.3f}:duration={length_s or 30:.3f},asetpts=PTS-STARTPTS")
    return ",".join(f) or "anull"


def render(
    src: Path,
    dest: Path,
    pad_s: float = 0.0,
    trim_s: float = 0.0,
    gain_db: float = 0.0,
    ceiling_dbtp: float | None = None,
    preview: tuple[float, float] | None = None,
) -> RenderResult:
    """Write dest (.aiff for the real thing, .flac for previews). preview=(start_s, length_s)
    renders only that window (of the *corrected* timeline)."""
    sr = sample_rate(src)
    dest.parent.mkdir(parents=True, exist_ok=True)
    is_preview = preview is not None
    codec = ["-c:a", "flac"] if dest.suffix == ".flac" else ["-c:a", "pcm_s24be"]
    tags = [] if is_preview else ["-map_metadata", "0", "-write_id3v2", "1", "-id3v2_version", "3"]
    passes = 0
    while True:
        passes += 1
        af = _filters(sr, pad_s, trim_s, gain_db, ceiling_dbtp,
                      preview[0] if preview else None, preview[1] if preview else None)  # fmt: skip
        maps = ["-map", "0:a:0"]
        if not is_preview and dest.suffix == ".aiff":
            maps += ["-map", "0:v?", "-c:v", "copy", "-disposition:v", "attached_pic"]
        cmd = [tools.ffmpeg(), "-v", "error", "-nostdin", "-y", "-i", str(src), *maps,
               "-af", af, "-ar", str(sr), *codec, *tags, str(dest)]  # fmt: skip
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900, check=False)
        if proc.returncode != 0 and "0:v" in " ".join(maps):
            # some cover art can't go into AIFF: retry without it rather than fail the fix
            cmd = [c for c in cmd if c not in ("0:v?", "-c:v", "copy", "-disposition:v",
                                               "attached_pic")]  # fmt: skip
            cmd = [c for i, c in enumerate(cmd) if not (c == "-map" and cmd[i + 1] != "0:a:0")]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg render failed: {proc.stderr[-400:]}")
        m = loudness.measure(dest)
        over = (m.true_peak_dbtp or -99) - ceiling_dbtp if ceiling_dbtp is not None else 0
        if over > 0.05 and passes < 3 and not is_preview:
            gain_db -= over + 0.1
            continue
        return RenderResult(dest, m.integrated_lufs, m.true_peak_dbtp, m.lra_lu, passes)
