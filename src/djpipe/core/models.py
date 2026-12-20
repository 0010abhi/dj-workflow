"""Domain models shared across pipeline stages."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field

# Bump whenever analysis code changes what it measures: invalidates cached catalog entries.
ANALYSIS_VERSION = 4  # 4: stereo/phase, sub-bass, DC, start/end checks

LOSSLESS_CODECS = {
    "flac",
    "alac",
    "pcm_s16le",
    "pcm_s24le",
    "pcm_s32le",
    "pcm_f32le",
    "pcm_s16be",
    "pcm_s24be",
    "pcm_s32be",
    "pcm_f32be",
}


class Verdict(StrEnum):
    CERTIFIED = "certified"  # -> 03_Ready_For_MIK
    LOW_QUALITY = "low_quality"  # -> Quarantine_LowQuality
    DUPLICATE = "duplicate"  # -> 99_Duplicates_Archive
    SKIPPED = "skipped"  # too short / unreadable
    ERROR = "error"


class TrackMeta(BaseModel):
    """What the file *says* about itself (container + tags)."""

    codec: str | None = None
    bitrate_kbps: float | None = None
    sample_rate: int | None = None
    channels: int | None = None
    bit_depth: int | None = None
    duration_s: float | None = None
    artist: str | None = None
    title: str | None = None
    album: str | None = None
    genre: str | None = None
    year: int | None = None
    bpm_tag: float | None = None
    key_tag: str | None = None
    meta_source: str = "tags"  # tags | filename | llm

    @property
    def is_lossless(self) -> bool:
        return (self.codec or "").lower() in LOSSLESS_CODECS


class AudioAnalysis(BaseModel):
    """What the audio *actually* is (measured)."""

    spectral_ceiling_hz: float | None = None
    shelf_drop_db: float | None = None  # steepness of the cliff at the ceiling
    clip_ratio: float | None = None
    bpm: float | None = None
    bpm_drift: float | None = None  # robust spread of windowed tempo, in BPM
    grid_coverage: float | None = None  # share of beat slots on-grid (trust in bpm_drift)
    beat_count: int | None = None
    lufs_integrated: float | None = None
    loudness_range_lu: float | None = None
    true_peak_dbtp: float | None = None
    # club-system checks (v4)
    stereo_correlation: float | None = None
    bass_correlation: float | None = None  # < 0: bass cancels on mono club rigs
    mono_loss_db: float | None = None
    sub_db: float | None = None  # 30-60 Hz vs 60-250 Hz
    dc_offset: float | None = None
    lead_silence_s: float | None = None
    tail_silence_s: float | None = None
    end_level_db: float | None = None  # last 0.5 s vs body; near 0 = stops dead


class TrackRecord(BaseModel):
    path: Path
    size_bytes: int
    mtime: float
    content_hash: str | None = None
    fingerprint: list[int] | None = Field(default=None, repr=False)
    meta: TrackMeta = TrackMeta()
    analysis: AudioAnalysis = AudioAnalysis()

    verdict: Verdict | None = None
    reasons: list[str] = []
    needs_ableton: bool = False
    needs_master: bool = False
    duplicate_of: Path | None = None
    destination: Path | None = None
    extra_copies: list[Path] = []
    error: str | None = None

    @property
    def cache_key(self) -> str:
        return f"v{ANALYSIS_VERSION}|{self.path}|{self.size_bytes}|{self.mtime:.0f}"
