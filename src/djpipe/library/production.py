"""Browse 06_Production (filled by ``djpipe production``): projects, sample folders, notes.
Read-only, safe for the API layer."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from djpipe.core.config import Settings
from djpipe.core.paths import PipelinePaths

AUDIO = {".wav", ".aif", ".aiff", ".mp3", ".flac", ".m4a", ".ogg", ".alac"}


@dataclass
class Item:
    path: str  # relative to 06_Production
    name: str
    kind: str  # logic_project | ableton_project | ableton_library | samples | notes | archive
    source: str
    size: int
    files: int
    modified: float
    audio: list[str]  # relative paths of previewable audio inside (samples only)


def _kind_of_dir(d: Path) -> str | None:
    if d.suffix == ".logicx":
        return "logic_project"
    if d.name == "User Library":
        return "ableton_library"
    try:
        if any(f.suffix == ".als" for f in d.iterdir()):
            return "ableton_project"
    except OSError:
        return None
    return None


def _stats(d: Path) -> tuple[int, int, float]:
    size = files = 0
    newest = 0.0
    for f in d.rglob("*"):
        if f.is_file() and not f.name.startswith("._") and f.name != ".DS_Store":
            st = f.stat()
            size += st.st_size
            files += 1
            newest = max(newest, st.st_mtime)
    return size, files, newest


def items(settings: Settings) -> list[Item]:
    """What's in 06_Production, as projects / sample folders / notes."""
    base = PipelinePaths(settings.root).production
    if not base.is_dir():
        return []
    out: list[Item] = []

    def add(p: Path, kind: str, audio: list[str] | None = None) -> None:
        rel = p.relative_to(base)
        if p.is_dir():
            size, files, mod = _stats(p)
        else:
            st = p.stat()
            size, files, mod = st.st_size, 1, st.st_mtime
        out.append(Item(str(rel), p.name, kind, rel.parts[0], size, files, mod, audio or []))

    def visit(d: Path) -> None:
        if kind := _kind_of_dir(d):
            add(d, kind)
            return
        entries = sorted(e for e in d.iterdir() if not e.name.startswith(("._", ".DS_Store")))
        audio = [e for e in entries if e.is_file() and e.suffix.lower() in AUDIO]
        if audio:
            out.append(
                Item(
                    str(d.relative_to(base)),
                    d.name,
                    "samples",
                    d.relative_to(base).parts[0],
                    sum(a.stat().st_size for a in audio),
                    len(audio),
                    max(a.stat().st_mtime for a in audio),
                    [str(a.relative_to(base)) for a in audio],
                )  # fmt: skip
            )
        for e in entries:
            if e.is_dir():
                visit(e)
            elif e.suffix.lower() in {".zip", ".rar", ".7z"}:
                add(e, "archive")
            elif e.suffix.lower() in {".xlsx", ".xls", ".docx", ".pdf", ".txt", ".md", ".csv"}:
                add(e, "notes")

    for src in sorted(base.iterdir()):
        if src.is_dir():
            visit(src)
    return out


def resolve(settings: Settings, rel: str) -> Path:
    """A file inside 06_Production; refuses anything outside it."""
    base = PipelinePaths(settings.root).production.resolve()
    p = (base / rel).resolve()
    if not p.is_relative_to(base) or not p.is_file():
        raise FileNotFoundError(rel)
    return p
