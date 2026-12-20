"""Request/response models for the library API.

These are the contract with client/: `npm run gen:api` there turns the OpenAPI schema FastAPI
builds from these classes into TypeScript types, so the two sides can't drift apart.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Color = Literal["pink", "red", "orange", "yellow", "green", "aqua", "blue", "purple"]


# ---------------------------------------------------------------- responses
class Tag(BaseModel):
    category: str = Field(description="My Tag column, e.g. Vibe / Situation")
    tag: str


class Origin(BaseModel):
    """A place on disk this track was found (the copied original, or identical duplicates)."""

    path: str
    folder: str = Field(description="Source folder name + sub-folders, e.g. 'dj-music/DJ /HOUSE'")
    status: Literal["copied", "duplicate"]


Grade = Literal["A", "B", "C", "D"]


class QualityIssue(BaseModel):
    code: str = Field(description="e.g. low_band, transcode, clipping, bass_phase, abrupt_end")
    severity: Literal["bad", "warn", "info"]
    message: str
    fix: str | None = None
    club_cap: Grade = Field(description="Best club grade this issue allows")
    set_cap: Grade = Field(description="Best set-upload grade this issue allows")


class Quality(BaseModel):
    """Club / set-upload grades, computed from stored measurements with djpipe.yaml `grading:`."""

    analysed_at: float
    error: str | None = None
    club: Grade | None = Field(None, description="A club-ready .. D replace the file")
    set: Grade | None = Field(None, description="Same scale, for YouTube / Mixcloud sets")
    summary: str
    issues: list[QualityIssue] = []
    measurements: dict = Field(default_factory=dict, description="Raw analysis numbers")


class Cue(BaseModel):
    time_s: float
    name: str = ""


class Mik(BaseModel):
    """What Mixed In Key wrote into the file."""

    key: str | None = Field(None, description="Camelot, e.g. 8A")
    energy: int | None = Field(None, ge=1, le=10)
    cues: list[Cue] = []
    by_mik: bool = Field(description="MIK's own markers were found (not just a key tag)")


class Versions(BaseModel):
    """How this file relates to others of the same song (see library/versions.py)."""

    song_id: str | None = Field(None, description="Same value = same song")
    version: str = Field(description="Canonical version key; '' = original / unlabelled")
    label: str = Field(description="Version as written, e.g. 'Extended Mix'")
    duplicate_of: int | None = Field(
        None, description="Kept copy, when this is a lesser duplicate (hidden in All Tracks)"
    )
    duplicates: list[int] = Field([], description="Other copies of exactly this version")
    variants: list[int] = Field([], description="Kept copy of each other version of the song")


class GridSummary(BaseModel):
    verdict: Literal["tight", "loose", "off_grid", "unknown"] | None = None
    bpm: float | None = None
    wander_ms: float | None = None
    edited: bool = Field(False, description="You set the grid yourself")


Family = Literal["club_pop", "house", "techno", "trance", "other", "unsorted"]


class Crate(BaseModel):
    """Club Pop > language > Remix/Original; House/Techno > slot > style; Trance/Other > style."""

    family: Family
    slot: Literal["sundowner", "early_night", "peak_time"] | None = None
    style: str | None = None
    style_label: str | None = None
    language: Literal["bollywood", "hindi", "punjabi", "english"] | None = None
    version: Literal["remix", "original"] | None = None
    energy: float | None = Field(None, description="1-10")
    energy_src: Literal["mik", "sound"] | None = None
    confidence: float = Field(description="0-1; under 0.5 is a guess worth checking")
    source: Literal["auto", "user"]
    reasons: list[str] = []
    updated_at: float


class CrateIn(BaseModel):
    family: Family
    slot: Literal["sundowner", "early_night", "peak_time"] | None = None
    style: str | None = None
    language: Literal["bollywood", "hindi", "punjabi", "english"] | None = None
    version: Literal["remix", "original"] | None = None


class CrateCount(BaseModel):
    family: Family
    slot: str | None = None
    style: str | None = None
    language: str | None = None
    version: str | None = None
    count: int


class Crates(BaseModel):
    taxonomy: dict[str, Any]
    counts: list[CrateCount]


class Track(BaseModel):
    id: int
    path: str = Field(description="The file in 00_Legacy_Inbox")
    filename: str
    sha1: str | None = None
    size: int | None = None
    duration: float | None = None
    artist: str | None = None
    title: str | None = None
    album: str | None = None
    genre: str | None = None
    year: int | None = None
    bpm: float | None = None
    musical_key: str | None = None
    codec: str | None = None
    bitrate: float | None = None
    meta_source: str | None = Field(None, description="tags | filename | llm")
    comment: str | None = None
    rating: int = Field(0, ge=0, le=5)
    color: Color | None = None
    added_at: float
    updated_at: float
    tags: list[Tag] = []
    origins: list[Origin] = []
    quality: Quality | None = Field(None, description="null until `djpipe quality` ran")
    mik: Mik | None = Field(None, description="null until `djpipe mik import` ran")
    kind: Literal["track", "acapella"] = Field("track", description="acapellas are kept apart")
    grid: GridSummary | None = Field(None, description="Beatgrid check, once analysed")
    preferred: bool = Field(False, description="You chose this copy with 'Keep this one'")
    crate: Crate | None = Field(None, description="Where it sits in your sets (djpipe crates)")
    versions: Versions | None = Field(None, description="Only in /api/library responses")


class TagCount(BaseModel):
    tag: str
    count: int


class Library(BaseModel):
    tracks: list[Track]
    vocab: dict[str, list[TagCount]] = Field(description="category -> tags in use")
    colors: list[Color]
    root: str
    features: Features


class Event(BaseModel):
    id: int
    track_id: int
    ts: float
    actor: Literal["pipeline", "user"]
    kind: Literal[
        "ingested",
        "duplicate",
        "edited",
        "tagged",
        "untagged",
        "analysed",
        "mik",
        "kept",
        "grid",
        "fixed",
        "restored",
        "archived",
    ]
    summary: str
    detail: dict | None = None
    artist: str | None = None
    title: str | None = None


class SyncResult(BaseModel):
    added: int


class MikImportResult(BaseModel):
    read: int
    unchanged: int
    with_mik: int
    new_results: int
    missing: int


class BulkResult(BaseModel):
    tracks: list[Track]


# ---------------------------------------------------------------- requests
class TrackPatch(BaseModel):
    """Only the fields you send are changed; send null to clear one."""

    artist: str | None = None
    title: str | None = None
    album: str | None = None
    genre: str | None = None
    year: int | None = Field(None, ge=1900, le=2100)
    bpm: float | None = Field(None, gt=0, lt=300)
    musical_key: str | None = None
    comment: str | None = None
    rating: int | None = Field(None, ge=0, le=5)
    color: Color | None = None


class TagIn(BaseModel):
    category: str = Field(min_length=1, max_length=40)
    tag: str = Field(min_length=1, max_length=60)


class BulkTagIn(TagIn):
    track_ids: list[int] = Field(min_length=1)
    action: Literal["add", "remove"] = "add"


class ProductionItem(BaseModel):
    """A project, sample folder, archive or note in 06_Production."""

    path: str = Field(description="Relative to 06_Production; id for audio previews")
    name: str
    kind: Literal[
        "logic_project", "ableton_project", "ableton_library", "samples", "notes", "archive"
    ]
    source: str = Field(description="Where it came from: a drive name, or Mac")
    size: int
    files: int
    modified: float
    audio: list[str] = Field([], description="Previewable audio files (samples folders)")


class Features(BaseModel):
    mik: bool = Field(description="Mixed In Key enabled (mik.enabled in djpipe.yaml)")


class RecIssue(BaseModel):
    code: str
    severity: Literal["bad", "warn", "info"]
    message: str
    fix: str | None = None


class RecAssessment(BaseModel):
    verdict: Literal["ready", "cleanup", "idea", "unknown"]
    label: str
    summary: str
    issues: list[RecIssue]


RecKind = Literal["idea", "singing", "guitar", "instrument", "sample", "speech", "other"]


class Recording(BaseModel):
    """One of your own recordings (a voice memo), imported once."""

    id: int
    uid: str | None = Field(description="Voice Memos' id; the same when you edit the memo there")
    hash: str
    path: str
    filename: str
    recorded_at: str | None
    duration: float | None
    title: str | None
    kind: RecKind | None
    notes: str | None
    source: str | None
    imported_at: float
    updated_at: float | None
    analysed_at: float | None
    error: str | None
    copies: int = Field(description="Files seen in imports and not added again (duplicates)")
    measurements: dict[str, Any] | None
    assessment: RecAssessment | None


class RecordingPatch(BaseModel):
    title: str | None = None
    kind: RecKind | Literal[""] | None = None
    notes: str | None = None


class RecCopy(BaseModel):
    source_path: str
    reason: Literal["same_file", "same_audio", "older_edit"]
    seen_at: float


class RecordingsImportIn(BaseModel):
    analyse: bool = True


class Job(BaseModel):
    """Work done by the worker process (the API only queues it)."""

    id: int
    kind: Literal["grid", "fix", "preview", "restore", "recordings", "crates"]
    track_id: int | None
    params: dict[str, Any]
    status: Literal["queued", "running", "done", "error"]
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: float
    started_at: float | None = None
    finished_at: float | None = None


class GridIn(BaseModel):
    bpm: float = Field(ge=40, le=250)
    downbeat_s: float = Field(ge=0, description="Where bar 1 starts, seconds")


class GridState(BaseModel):
    analysis: dict[str, Any] | None = Field(
        None, description="audio.gridmap output: bpm, downbeat, verdict, drift, waveform"
    )
    analysed_at: float | None = None
    stale: bool = Field(False, description="The file changed since the analysis")
    user: dict[str, Any] | None = Field(None, description="Your grid, when you set one")
    effective: dict[str, Any] | None = Field(None, description="Grid in use: yours or analysed")
    job: Job | None = Field(None, description="Latest grid job (poll it while running)")


class LoudnessIn(BaseModel):
    target_lufs: float = Field(-9.0, ge=-16, le=-5)
    ceiling_dbtp: float = Field(-1.0, ge=-3, le=-0.1)
    max_limit_db: float = Field(3.0, ge=0, le=6)


class FixIn(BaseModel):
    align: Literal["pad", "trim"] | None = Field(None, description="Align bar 1 to the grid")
    loudness: LoudnessIn | None = Field(None, description="Loudness / peak correction")


class ArchiveEntry(BaseModel):
    id: int
    track_id: int | None
    artist: str | None = None
    title: str | None = None
    original_path: str
    archived_path: str
    replaced_by: str | None
    reason: str
    operations: dict[str, Any]
    archived_at: float
    status: Literal["archived", "restored", "deleted"]
    resolved_at: float | None = None
    size: int | None = None
    exists: bool


class KbArticle(BaseModel):
    slug: str
    title: str
    summary: str
    order: int
    icon: str
    issues: list[str] = Field([], description="Quality issue codes this article explains")
    body: str | None = Field(None, description="Markdown; only in /api/kb/{slug}")


Library.model_rebuild()
