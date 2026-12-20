"""Reference mastering with matchering (optional extra: `djpipe[master]`)."""

from __future__ import annotations

from pathlib import Path


def available() -> bool:
    try:
        import matchering  # noqa: F401
    except ImportError:
        return False
    return True


def master(target: Path, reference: Path, out_wav: Path) -> Path:
    import matchering as mg

    if not reference.is_file():
        raise FileNotFoundError(f"reference master missing: {reference}")
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    mg.process(target=str(target), reference=str(reference), results=[mg.pcm24(str(out_wav))])
    return out_wav
