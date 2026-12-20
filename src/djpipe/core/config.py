"""Typed configuration loaded from YAML with sane defaults.

Resolution order (first hit wins):
  1. explicit path passed to ``load_config``
  2. $DJPIPE_CONFIG
  3. <root>/djpipe.yaml   (root from $DJPIPE_ROOT or ~/Music/DJ_Pipeline)
  4. built-in defaults
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator

DEFAULT_ROOT = Path("~/Music/DJ_Pipeline")
CONFIG_FILENAME = "djpipe.yaml"


class ScanConfig(BaseModel):
    extensions: list[str] = [".mp3", ".wav", ".aiff", ".aif", ".flac", ".m4a"]
    min_duration_s: float = 60.0

    @field_validator("extensions")
    @classmethod
    def _normalise(cls, v: list[str]) -> list[str]:
        return [e.lower() if e.startswith(".") else f".{e.lower()}" for e in v]


class IngestConfig(BaseModel):
    """Where DJ tracks are gathered from, and what to leave alone (sample packs etc.)."""

    sources: list[Path] = [Path("~/Downloads")]
    # Case-insensitive globs matched against the full path; matching files/folders are ignored.
    exclude: list[str] = [
        "*/Factory Packs/*",
        "*/User Library/*",
        "*/Ableton/Live Recordings/*",
        "*/.Trash/*",
    ]

    @field_validator("sources", mode="before")
    @classmethod
    def _expand_sources(cls, v: list) -> list[Path]:
        return [Path(p).expanduser() for p in v]


class AnalysisConfig(BaseModel):
    workers: int = Field(default=4, ge=1)
    sample_rate: int = Field(default=44100, ge=32000)
    window_s: float = Field(default=120.0, gt=10)


class QualityConfig(BaseModel):
    min_spectral_ceiling_hz: float = 17000.0
    warn_spectral_ceiling_hz: float = 19000.0
    ceiling_drop_db: float = 60.0
    clip_ratio_quarantine: float = 0.002
    max_bpm_drift: float = 0.15  # PRD says 0.05; below the measurable noise floor
    min_grid_coverage: float = 0.6  # below this, drift is reported but not acted on
    bpm_window_beats: int = Field(default=64, ge=8)
    min_lufs: float = -13.0


class GradingConfig(BaseModel):
    """Club / set-upload grades (A best .. D replace). Spectral ceiling = where the audio's real
    high end stops: true 320 kbps / lossless ~20 kHz, 256 ~19, 192 ~18, 128 / YouTube rips ~16."""

    full_band_hz: float = 19500.0  # club A needs this
    club_good_hz: float = 18500.0  # club B
    club_min_hz: float = 17000.0  # club C; below = D (dull, swirly highs on a big system)
    set_good_hz: float = 17000.0  # set upload A/B boundary
    set_min_hz: float = 15500.0  # set upload C; below = D
    min_lossy_kbps: float = 192.0  # lossy files below this cap club at C
    clip_warn: float = 0.0005  # share of samples in clipped runs: audible on big systems
    clip_bad: float = 0.002
    quiet_lufs: float = -13.0  # integrated; modern club tracks sit around -10 to -6
    very_quiet_lufs: float = -16.0
    hot_true_peak_dbtp: float = 1.0  # intersample overs above this can distort DJ gear
    short_track_s: float = 210.0  # under 3:30 is usually a radio edit: little intro to mix
    drift_note_bpm: float = 1.0  # tempo spread worth a "check the grid" note
    drift_min_coverage: float = 0.8  # ...only when the beat tracker was confident
    bass_phase_bad: float = 0.0  # bass L/R correlation below this cancels in mono
    bass_phase_warn: float = 0.5
    mono_loss_warn_db: float = -4.5  # level drop when summed to mono
    no_sub_db: float = -24.0  # sub (30-60 Hz) this far under the bass band = cut / thin
    dc_offset_warn: float = 0.01
    lead_silence_s: float = 2.0
    abrupt_end_db: float = -6.0  # last 0.5 s within this of the body level + no fade = cut off
    squashed_lufs: float = -6.0  # louder than this...
    squashed_lra: float = 3.0  # ...with less loudness range than this = brickwalled


class DedupeConfig(BaseModel):
    duration_tolerance_s: float = 3.0
    fingerprint_similarity: float = Field(default=0.85, ge=0.5, le=1.0)


class RoutingConfig(BaseModel):
    mode: Literal["copy", "move"] = "copy"
    auto_master: bool = False


class MikConfig(BaseModel):
    """Mixed In Key is optional. Without it, keys come from file tags and the analysis, and
    the energy column / MIK panels are hidden in the app."""

    enabled: bool = True


class LLMConfig(BaseModel):
    enabled: bool = False
    host: str = "http://localhost:11434"
    model: str = "qwen2.5:7b"
    timeout_s: float = 120.0
    temperature: float = 0.1


class Settings(BaseModel):
    root: Path = DEFAULT_ROOT
    scan: ScanConfig = ScanConfig()
    ingest: IngestConfig = IngestConfig()
    analysis: AnalysisConfig = AnalysisConfig()
    quality: QualityConfig = QualityConfig()
    grading: GradingConfig = GradingConfig()
    dedupe: DedupeConfig = DedupeConfig()
    routing: RoutingConfig = RoutingConfig()
    llm: LLMConfig = LLMConfig()
    mik: MikConfig = MikConfig()

    @field_validator("root", mode="before")
    @classmethod
    def _expand(cls, v: str | Path) -> Path:
        return Path(v).expanduser().resolve()


def _default_root() -> Path:
    return Path(os.environ.get("DJPIPE_ROOT", DEFAULT_ROOT)).expanduser().resolve()


def find_config_file(explicit: Path | None = None) -> Path | None:
    candidates = [explicit, os.environ.get("DJPIPE_CONFIG"), _default_root() / CONFIG_FILENAME]
    for c in candidates:
        if c and Path(c).expanduser().is_file():
            return Path(c).expanduser()
    return None


def load_config(path: Path | None = None) -> Settings:
    data: dict = {}
    cfg_file = find_config_file(path)
    if cfg_file:
        data = yaml.safe_load(cfg_file.read_text()) or {}
    if "DJPIPE_ROOT" in os.environ:
        data["root"] = os.environ["DJPIPE_ROOT"]
    data.setdefault("root", str(_default_root()))
    return Settings.model_validate(data)
