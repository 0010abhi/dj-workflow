"""Request/response models for the library API.

These are the contract with client/: `npm run gen:api` there turns the OpenAPI schema FastAPI
builds from these classes into TypeScript types, so the two sides can't drift apart.
"""

from __future__ import annotations

from typing import Literal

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
    preferred: bool = Field(False, description="You chose this copy with 'Keep this one'")
    versions: Versions | None = Field(None, description="Only in /api/library responses")


class TagCount(BaseModel):
    tag: str
    count: int


class Library(BaseModel):
    tracks: list[Track]
    vocab: dict[str, list[TagCount]] = Field(description="category -> tags in use")
    colors: list[Color]
    root: str


class Event(BaseModel):
    id: int
    track_id: int
    ts: float
    actor: Literal["pipeline", "user"]
    kind: Literal[
        "ingested", "duplicate", "edited", "tagged", "untagged", "analysed", "mik", "kept"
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
