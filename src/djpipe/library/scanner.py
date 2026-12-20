"""Recursive audio file discovery (PRD Phase 1, step 1)."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Iterator
from pathlib import Path

SKIP_DIR_NAMES = {".djpipe", "__MACOSX", ".Trash"}


def iter_audio_files(roots: Iterable[Path], extensions: Iterable[str]) -> Iterator[Path]:
    exts = {e.lower() for e in extensions}
    seen: set[Path] = set()
    for root in roots:
        root = Path(root).expanduser()
        if root.is_file():
            candidates: Iterable[Path] = [root]
        else:
            candidates = sorted(root.rglob("*"))
        for p in candidates:
            if any(part in SKIP_DIR_NAMES for part in p.parts):
                continue
            # macOS AppleDouble files ("._track.mp3") are not audio
            if p.name.startswith("._") or not p.is_file():
                continue
            if p.suffix.lower() not in exts:
                continue
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                yield rp


def content_hash(path: Path, chunk: int = 1 << 20) -> str:
    """sha1 of the full file: catches byte-identical copies cheaply."""
    h = hashlib.sha1()
    with path.open("rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()
