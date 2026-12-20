"""Container/stream properties and tags via ffprobe; filename fallback parsing."""

from __future__ import annotations

import json
import re
from pathlib import Path

from djpipe.core import tools
from djpipe.core.models import TrackMeta


def _f(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _i(v) -> int | None:
    f = _f(v)
    return int(f) if f is not None else None


def probe(path: Path) -> TrackMeta:
    proc = tools.run(
        [
            tools.ffprobe(),
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            "-select_streams",
            "a:0",
            str(path),
        ],
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {proc.stderr.strip()[:300]}")
    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams") or []
    if not streams:
        raise RuntimeError("no audio stream")
    s, fmt = streams[0], data.get("format", {})

    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    tags.update({k.lower(): v for k, v in (s.get("tags") or {}).items() if k.lower() not in tags})

    bitrate = _f(s.get("bit_rate")) or _f(fmt.get("bit_rate"))
    bit_depth = _i(s.get("bits_per_raw_sample")) or _i(s.get("bits_per_sample")) or None

    meta = TrackMeta(
        codec=s.get("codec_name"),
        bitrate_kbps=round(bitrate / 1000, 1) if bitrate else None,
        sample_rate=_i(s.get("sample_rate")),
        channels=_i(s.get("channels")),
        bit_depth=bit_depth or None,
        duration_s=_f(s.get("duration")) or _f(fmt.get("duration")),
        artist=_clean(tags.get("artist") or tags.get("album_artist")),
        title=_clean(tags.get("title")),
        album=_clean(tags.get("album")),
        genre=_clean(tags.get("genre")),
        year=_year(tags.get("date") or tags.get("year") or tags.get("tdrc")),
        bpm_tag=_f(tags.get("tbpm") or tags.get("bpm")),
        key_tag=_clean(tags.get("tkey") or tags.get("initialkey") or tags.get("key")),
    )
    if not (meta.artist and meta.title):
        a, t = parse_filename(path.stem)
        meta.artist = meta.artist or a
        meta.title = meta.title or t
        meta.meta_source = "filename"
    return meta


def _year(v: str | None) -> int | None:
    m = re.search(r"\b(19[5-9]\d|20\d\d)\b", str(v or ""))
    return int(m.group(1)) if m else None


def _clean(v: str | None) -> str | None:
    if v is None:
        return None
    v = str(v).strip()
    return v or None


_JUNK = re.compile(
    r"(\[[^\]]*(www\.|\.com|\.net|free\s*download|320|kbps)[^\]]*\])"
    r"|(\((?:[^)]*(www\.|\.com|free\s*download|320\s*kbps|official\s*(audio|video)))[^)]*\))",
    re.I,
)
_TRACKNO = re.compile(r"^\s*(\d{1,3}|[A-D]\d)\s*[-_.)\s]\s*")


def parse_filename(stem: str) -> tuple[str | None, str | None]:
    """'01. Artist - Title (Extended Mix) [www.site.com]' -> ('Artist', 'Title (Extended Mix)')."""
    s = _JUNK.sub("", stem)
    s = s.replace("_", " ")
    s = _TRACKNO.sub("", s)
    s = re.sub(r"\s+", " ", s).strip(" -")
    for sep in (" - ", " – ", " — ", " -", "- "):
        if sep in s:
            artist, title = s.split(sep, 1)
            return (artist.strip() or None, title.strip() or None)
    return (None, s or None)


_NORM_DROP = re.compile(
    r"\b(original|extended|radio|club|edit|mix|version|remaster(ed)?|feat\.?|ft\.?)\b", re.I
)


def normalise_key(artist: str | None, title: str | None) -> str:
    """Loose identity key for dedupe: lowercase, no punctuation, no mix-type noise.

    Keeps remixer names, so 'X (Artbat Remix)' and 'X (Original Mix)' stay distinct.
    """
    text = f"{artist or ''} {title or ''}".lower()
    text = _NORM_DROP.sub(" ", text)
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(sorted(set(text.split())))
