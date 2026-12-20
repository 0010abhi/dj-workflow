"""Tell finished DJ tracks apart from sample-pack material (loops, one-shots, stems, kits).

Cheap signals only, no audio decoding: duration from the container header, folder names
and filename patterns. Folder words are matched on directory names, never on the track
filename, so labels such as "[Toolroom]" or an artist called "Drums" don't trip it.
"""

from __future__ import annotations

import fnmatch
import re
from enum import StrEnum
from pathlib import Path

import mutagen

from djpipe.core import tools

ACAPELLA = re.compile(r"a\s?cc?app?ell?a|accapella|\bvocals? only\b", re.I)

COPIED_KINDS = ("track", "acapella")
ACAPELLA_MIN_S = 3.0


def _is_acapella(path: Path, source_root: Path) -> bool:
    try:
        dirs = path.parent.relative_to(source_root).parts
    except ValueError:
        dirs = path.parent.parts
    return bool(ACAPELLA.search(path.stem) or any(ACAPELLA.search(d) for d in dirs))


class Kind(StrEnum):
    TRACK = "track"
    ACAPELLA = "acapella"  # DJ tool: copied like a track, listed apart from All Tracks
    SAMPLE = "sample"
    SHORT = "short"
    EXCLUDED = "excluded"
    UNREADABLE = "unreadable"


SAMPLE_DIR = re.compile(
    r"\b(samples?|sample[ _-]?packs?|loops?|one[ _-]?shots?|oneshots|kits?|construction[ _-]?kits?"
    r"|stems|multisamples|presets|sfx|foley|drum[ _-]?(loops|hits|kits|shots))\b",
    re.IGNORECASE,
)
# "151.5bpm", "125 BPM"
BPM_IN_NAME = re.compile(r"\b\d{2,3}(\.\d)?\s?bpm\b", re.IGNORECASE)
# loop-pack style "TR_Loop_125_Am.wav" / "Bass 128 F#min"
BPM_KEY_IN_NAME = re.compile(r"[ _-]\d{2,3}[ _-][A-G][#b]?(m|min|maj)?(?=[ _.-]|$)")


def is_excluded(path: Path, patterns: list[str]) -> str | None:
    s = str(path).lower()
    for pat in patterns:
        p = pat.lower()
        # "*/Foo/*" should also match the folder "…/Foo" itself (so os.walk can prune it)
        if fnmatch.fnmatch(s, p) or fnmatch.fnmatch(s + "/", p):
            return pat
    return None


# Loops are short; a long file with "124bpm" in its name is usually a DJ edit.
MAX_LOOP_S = 150.0
# This many files in one folder with the same length (to 0.1 s) = a multitrack stem export.
STEM_GROUP_MIN = 3


def _ffprobe_duration(path: Path) -> float | None:
    exe = tools.which("ffprobe")
    if not exe:
        return None
    proc = tools.run(
        [exe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        timeout=60,
    )
    try:
        return float(proc.stdout.strip())
    except ValueError:
        return None


def duration_s(path: Path) -> float | None:
    """Container-header duration via mutagen (fast); ffprobe for files mutagen can't parse."""
    try:
        f = mutagen.File(path)
        length = getattr(getattr(f, "info", None), "length", None)
        if length:
            return float(length)
    except Exception:
        pass
    return _ffprobe_duration(path)


def _why_unreadable(path: Path) -> str:
    try:
        with path.open("rb") as f:
            head = f.read(4096)
    except OSError as e:
        return f"cannot open: {e}"
    if head.startswith(b"ID3") and b"ftyp" in head:
        return "broken converter rip (M4A inside a tagged .mp3): re-download a proper copy"
    if not head.strip(b"\x00"):
        return "file is empty/zeroed"
    return "could not read duration (corrupt or unsupported)"


def classify(
    path: Path, source_root: Path, duration: float | None, min_duration_s: float
) -> tuple[Kind, str]:
    """Return (kind, human-readable reason)."""
    if duration is None:
        return Kind.UNREADABLE, _why_unreadable(path)
    # Acapellas are often short phrases ("Hey Boy, Hey Girl", 11 s): no length minimum
    if duration >= ACAPELLA_MIN_S and _is_acapella(path, source_root):
        return Kind.ACAPELLA, "acapella"
    if duration < min_duration_s:
        return Kind.SHORT, f"{duration:.0f}s < {min_duration_s:.0f}s"
    try:
        dirs = path.parent.relative_to(source_root).parts
    except ValueError:
        dirs = path.parent.parts
    for d in dirs:
        if m := SAMPLE_DIR.search(d):
            return Kind.SAMPLE, f"folder '{d}' looks like a sample pack ({m.group(0)})"
    stem = path.stem
    if duration < MAX_LOOP_S and (BPM_IN_NAME.search(stem) or BPM_KEY_IN_NAME.search(stem)):
        return Kind.SAMPLE, "short file with BPM/key in filename (loop)"
    return Kind.TRACK, f"{duration / 60:.1f} min"


def stem_groups(items: list[tuple[Path, float]]) -> dict[Path, int]:
    """Files (path, duration) that sit in a folder with >= STEM_GROUP_MIN equally long files.
    Returns {path: group size}."""
    groups: dict[tuple[Path, float], list[Path]] = {}
    for p, d in items:
        groups.setdefault((p.parent, round(d, 1)), []).append(p)
    return {p: len(g) for g in groups.values() if _looks_like_stems(g) for p in g}


STEM_EXT = {".wav", ".aif", ".aiff", ".flac"}


def _looks_like_stems(files: list[Path]) -> bool:
    """Equal length alone isn't enough: a folder with 3 copies of one song (or a release in
    several formats) has that too. Stems are uncompressed bounces with part names
    ("07_Loop.wav", "Kick In_3.wav"), not "Artist - Title" names."""
    if len(files) < STEM_GROUP_MIN:
        return False
    if not all(f.suffix.lower() in STEM_EXT for f in files):
        return False
    titled = sum(" - " in f.stem for f in files)
    return titled * 2 < len(files)
