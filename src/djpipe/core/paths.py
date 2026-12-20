"""The PRD §3.1 directory architecture, in one place."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

GENRE_CRATES = (
    "Melodic_House",
    "Melodic_Techno",
    "Indian_Remixes",
    "Trance_Progressive_Uplifting",
)


@dataclass(frozen=True)
class PipelinePaths:
    root: Path

    @property
    def legacy_inbox(self) -> Path:
        return self.root / "00_Legacy_Inbox"

    @property
    def remix_queue(self) -> Path:
        return self.root / "00_Remix_Queue"

    @property
    def raw_downloads(self) -> Path:
        return self.root / "01_Raw_Downloads"

    @property
    def needs_ableton(self) -> Path:
        return self.root / "02_Needs_Ableton"

    @property
    def ready_for_mik(self) -> Path:
        return self.root / "03_Ready_For_MIK"

    @property
    def master_crate(self) -> Path:
        return self.root / "04_Master_Crate"

    @property
    def quarantine(self) -> Path:
        return self.master_crate / "Quarantine_LowQuality"

    @property
    def exports(self) -> Path:
        return self.root / "05_Exports"

    @property
    def production(self) -> Path:
        """Production material (DAW projects, sample packs, notes), copied as whole folders."""
        return self.root / "06_Production"

    @property
    def recordings(self) -> Path:
        """Your own recordings (voice memos: ideas, singing, acoustic takes)."""
        return self.root / "08_Recordings"

    @property
    def recordings_inbox(self) -> Path:
        """Drop folder: copy the Voice Memos 'Recordings' folder here, as often as you like."""
        return self.recordings / "Voice Memos"

    @property
    def recordings_library(self) -> Path:
        """One copy of each recording, renamed by date; filled by `djpipe recordings import`."""
        return self.recordings / "Library"

    @property
    def archive(self) -> Path:
        return self.root / "07_Archive"

    @property
    def duplicates_archive(self) -> Path:
        # Not in the PRD tree; PRD says "archive duplicates" without naming a folder.
        return self.root / "99_Duplicates_Archive"

    @property
    def templates(self) -> Path:
        return self.root / "templates"

    @property
    def state_dir(self) -> Path:
        return self.root / ".djpipe"

    @property
    def catalog_db(self) -> Path:
        return self.state_dir / "catalog.db"

    @property
    def reference_master(self) -> Path:
        return self.templates / "reference_master.wav"

    def all_dirs(self) -> list[Path]:
        return [
            self.legacy_inbox,
            self.remix_queue,
            self.raw_downloads,
            self.needs_ableton,
            self.ready_for_mik,
            self.master_crate,
            *(self.master_crate / g for g in GENRE_CRATES),
            self.quarantine,
            self.exports,
            self.production,
            self.recordings,
            self.recordings_inbox,
            self.recordings_library,
            self.duplicates_archive,
            self.templates,
            self.state_dir,
        ]

    def ensure(self) -> list[Path]:
        created = []
        for d in self.all_dirs():
            if not d.exists():
                d.mkdir(parents=True, exist_ok=True)
                created.append(d)
        return created
