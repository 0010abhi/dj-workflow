"""audit_report.csv (PRD Phase 1, step 6)."""

from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path

from djpipe.core.models import TrackRecord

COLUMNS = [
    "source_path",
    "artist",
    "title",
    "meta_source",
    "codec",
    "bitrate_kbps",
    "sample_rate",
    "bit_depth",
    "duration_s",
    "spectral_ceiling_hz",
    "shelf_drop_db",
    "clip_ratio",
    "bpm",
    "bpm_drift",
    "grid_coverage",
    "lufs_integrated",
    "true_peak_dbtp",
    "verdict",
    "needs_ableton",
    "needs_master",
    "duplicate_of",
    "destination",
    "reasons",
    "error",
]


def _row(r: TrackRecord) -> dict:
    m, a = r.meta, r.analysis
    return {
        "source_path": str(r.path),
        "artist": m.artist,
        "title": m.title,
        "meta_source": m.meta_source,
        "codec": m.codec,
        "bitrate_kbps": m.bitrate_kbps,
        "sample_rate": m.sample_rate,
        "bit_depth": m.bit_depth,
        "duration_s": round(m.duration_s, 1) if m.duration_s else None,
        "spectral_ceiling_hz": a.spectral_ceiling_hz,
        "shelf_drop_db": a.shelf_drop_db,
        "clip_ratio": a.clip_ratio,
        "bpm": a.bpm,
        "bpm_drift": a.bpm_drift,
        "grid_coverage": a.grid_coverage,
        "lufs_integrated": a.lufs_integrated,
        "true_peak_dbtp": a.true_peak_dbtp,
        "verdict": r.verdict.value if r.verdict else None,
        "needs_ableton": r.needs_ableton,
        "needs_master": r.needs_master,
        "duplicate_of": str(r.duplicate_of or ""),
        "destination": "; ".join(str(p) for p in [r.destination, *r.extra_copies] if p),
        "reasons": " | ".join(r.reasons),
        "error": r.error,
    }


def write_csv(records: list[TrackRecord], out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for r in sorted(records, key=lambda r: str(r.path).lower()):
            w.writerow(_row(r))
    return out


def summarise(records: list[TrackRecord]) -> dict[str, int]:
    c = Counter(r.verdict.value if r.verdict else "unknown" for r in records)
    c["needs_ableton"] = sum(r.needs_ableton for r in records)
    c["needs_master"] = sum(r.needs_master for r in records)
    c["total"] = len(records)
    return dict(c)
