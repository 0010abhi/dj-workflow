"""Library report: where the collection stands after `djpipe quality` (and MIK).

Writes, into 05_Exports/:
  library_report.md     the summary below, readable anywhere
  replace_list.csv      unique tracks graded D for club: look for a better copy
  club_ready.m3u8       unique tracks graded A/B for club (drop into Rekordbox/any player)
  needs_review.m3u8     unique tracks graded C
"""

from __future__ import annotations

import csv
import sqlite3
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from djpipe.core.config import GradingConfig


@dataclass
class Report:
    total_files: int = 0
    unique: int = 0
    hidden_duplicates: int = 0
    duplicate_songs: int = 0
    variant_songs: int = 0
    acapellas: int = 0
    club: Counter = field(default_factory=Counter)
    sets: Counter = field(default_factory=Counter)
    issues: Counter = field(default_factory=Counter)
    issue_text: dict = field(default_factory=dict)
    not_analysed: int = 0
    errors: int = 0
    mik: int = 0
    files: dict[str, Path] = field(default_factory=dict)


def build(tracks: list[dict]) -> tuple[Report, list[dict]]:
    r = Report(total_files=len(tracks))
    dj = [t for t in tracks if t.get("kind", "track") == "track"]
    r.acapellas = len(tracks) - len(dj)
    unique = [t for t in dj if not (t.get("versions") or {}).get("duplicate_of")]
    r.unique = len(unique)
    r.hidden_duplicates = len(dj) - len(unique)
    r.duplicate_songs = sum(1 for t in unique if (t.get("versions") or {}).get("duplicates"))
    r.variant_songs = len(
        {t["versions"]["song_id"] for t in unique if (t.get("versions") or {}).get("variants")}
    )
    for t in unique:
        q = t.get("quality")
        if (t.get("mik") or {}).get("by_mik"):
            r.mik += 1
        if not q:
            r.not_analysed += 1
            continue
        if q.get("error"):
            r.errors += 1
            continue
        r.club[q["club"]] += 1
        r.sets[q["set"]] += 1
        for i in q.get("issues", []):
            if i["severity"] != "info":
                r.issues[i["code"]] += 1
                r.issue_text.setdefault(i["code"], i["message"])
    return r, unique


def _m3u(path: Path, tracks: list[dict]) -> None:
    lines = ["#EXTM3U"]
    for t in tracks:
        name = f"{t.get('artist') or ''} - {t.get('title') or ''}".strip(" -")
        lines += [f"#EXTINF:{int(t.get('duration') or 0)},{name}", t["path"]]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write(r: Report, unique: list[dict], exports: Path) -> Report:
    exports.mkdir(parents=True, exist_ok=True)
    grade = lambda t: (t.get("quality") or {}).get("club")  # noqa: E731
    key = lambda t: ((t.get("artist") or "").lower(), (t.get("title") or "").lower())  # noqa: E731
    ready = sorted((t for t in unique if grade(t) in ("A", "B")), key=key)
    review = sorted((t for t in unique if grade(t) == "C"), key=key)
    replace = sorted((t for t in unique if grade(t) == "D"), key=key)

    r.files["club_ready"] = exports / "club_ready.m3u8"
    r.files["needs_review"] = exports / "needs_review.m3u8"
    r.files["replace_list"] = exports / "replace_list.csv"
    r.files["report"] = exports / "library_report.md"
    _m3u(r.files["club_ready"], ready)
    _m3u(r.files["needs_review"], review)
    with r.files["replace_list"].open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["artist", "title", "club", "sets", "main problem", "fix", "path"])
        for t in replace:
            q = t["quality"]
            first = next((i for i in q["issues"] if i["severity"] == "bad"), q["issues"][0])
            w.writerow([t.get("artist"), t.get("title"), q["club"], q["set"], first["message"],
                        first.get("fix"), t["path"]])  # fmt: skip

    graded = sum(r.club.values()) or 1
    pct = lambda n: f"{100 * n / graded:.0f}%"  # noqa: E731
    md = [
        f"# Library report — {time.strftime('%Y-%m-%d %H:%M')}",
        "",
        "## Collection",
        f"- {r.unique} unique DJ tracks ({r.hidden_duplicates} duplicate copies hidden behind "
        f"{r.duplicate_songs} songs; {r.variant_songs} songs with several versions)",
        f"- {r.acapellas} acapellas",
        f"- Mixed In Key: {r.mik} of {r.unique} unique tracks analysed",
        "",
        "## Club grades (unique tracks)",
        *(f"- **{g}**: {r.club[g]} ({pct(r.club[g])})" for g in "ABCD"),
        f"- not analysed: {r.not_analysed} · analysis failed: {r.errors}",
        "",
        "## Set grades (YouTube / Mixcloud)",
        *(f"- **{g}**: {r.sets[g]}" for g in "ABCD"),
        "",
        "## Most common problems",
        *(f"- {n} × {r.issue_text[c]} (`{c}`)" for c, n in r.issues.most_common(12)),
        "",
        "## Files",
        f"- {len(ready)} club-ready → `{r.files['club_ready'].name}`",
        f"- {len(review)} to listen to → `{r.files['needs_review'].name}`",
        f"- {len(replace)} to replace → `{r.files['replace_list'].name}`",
    ]
    r.files["report"].write_text("\n".join(md) + "\n", encoding="utf-8")
    return r


def run(conn: sqlite3.Connection, exports: Path, grading: GradingConfig | None) -> Report:
    from djpipe.library import store

    tracks = store.library_with_versions(conn, grading)
    r, unique = build(tracks)
    return write(r, unique, exports)
