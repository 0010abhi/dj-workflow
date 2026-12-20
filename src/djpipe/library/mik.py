"""Read Mixed In Key results back out of the audio files.

Mixed In Key has no API or command line; it writes its analysis into each file's tags:
  key      TKEY (ID3) / initialkey, usually Camelot ("8A"), sometimes musical ("Am")
  energy   TXXX:EnergyLevel (1-10), and/or "8A - Energy 6" in the comment
  cues     GEOB "CuePoints": base64 JSON {"source": "mixedinkey", "cues": [{"time": ms, ...}]}
So the workflow is: MIK analyses the inbox copies -> `djpipe mik import` reads the tags.
"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import mutagen
from mutagen.id3 import ID3, ID3NoHeaderError

CAMELOT = re.compile(r"\b(1[0-2]|[1-9])([AB])\b")
ENERGY_IN_TEXT = re.compile(r"energy\s*[:\-]?\s*(10|[1-9])\b", re.I)

# Musical key -> Camelot (minor = A, major = B)
_MUSICAL = {
    "Abm": "1A", "G#m": "1A", "B": "1B", "Cb": "1B",
    "Ebm": "2A", "D#m": "2A", "F#": "2B", "Gb": "2B",
    "Bbm": "3A", "A#m": "3A", "Db": "3B", "C#": "3B",
    "Fm": "4A", "Ab": "4B", "G#": "4B",
    "Cm": "5A", "Eb": "5B", "D#": "5B",
    "Gm": "6A", "Bb": "6B", "A#": "6B",
    "Dm": "7A", "F": "7B",
    "Am": "8A", "C": "8B",
    "Em": "9A", "G": "9B",
    "Bm": "10A", "D": "10B",
    "F#m": "11A", "Gbm": "11A", "A": "11B",
    "Dbm": "12A", "C#m": "12A", "E": "12B",
}  # fmt: skip


def to_camelot(key: str | None) -> str | None:
    if not key:
        return None
    k = key.strip()
    if m := CAMELOT.search(k):
        return f"{m.group(1)}{m.group(2)}"
    k = k.replace("min", "m").replace("maj", "").replace(" ", "").replace("♯", "#")
    k = k.replace("♭", "b")
    return _MUSICAL.get(k[:1].upper() + k[1:]) if k else None


@dataclass
class MikData:
    key: str | None = None  # Camelot
    energy: int | None = None  # 1-10
    cues: list[dict] = field(default_factory=list)  # [{"time_s": float, "name": str}]
    by_mik: bool = False  # True when MIK's own markers were found (cues / EnergyLevel)

    @property
    def found(self) -> bool:
        return bool(self.key or self.energy or self.cues)

    def to_dict(self) -> dict:
        return asdict(self)


def _id3(path: Path, out: MikData, texts: list[str]) -> None:
    try:
        tags = ID3(path)
    except (ID3NoHeaderError, Exception):
        return
    for f in tags.getall("TKEY"):
        out.key = out.key or to_camelot(str(f))
    for f in tags.getall("TXXX"):
        desc = (f.desc or "").lower()
        if "energy" in desc:
            try:
                out.energy = int(str(f.text[0]).strip())
                out.by_mik = True
            except (ValueError, IndexError):
                pass
        elif "key" in desc:
            out.key = out.key or to_camelot(str(f.text[0]))
    for f in tags.getall("GEOB"):
        if f.desc != "CuePoints":
            continue
        try:
            data = json.loads(base64.b64decode(f.data))
        except (ValueError, json.JSONDecodeError):
            continue
        out.by_mik = out.by_mik or data.get("source") == "mixedinkey"
        out.cues = [
            {"time_s": round(c.get("time", 0) / 1000, 3), "name": c.get("name") or ""}
            for c in data.get("cues", [])
        ]
    texts += [str(f) for f in tags.getall("COMM")]


def read(path: Path) -> MikData:
    out = MikData()
    texts: list[str] = []
    if path.suffix.lower() in (".mp3", ".wav", ".aif", ".aiff"):
        _id3(path, out, texts)
    else:  # flac / m4a: free-form tags
        try:
            f = mutagen.File(path)
        except Exception:
            f = None
        for k, v in (getattr(f, "tags", None) or {}).items():
            name = str(k).lower()
            val = str(v[0] if isinstance(v, list) and v else v)
            if "initialkey" in name or name.endswith(":key") or name == "key":
                out.key = out.key or to_camelot(val)
            elif "energy" in name:
                try:
                    out.energy = int(val.strip())
                    out.by_mik = True
                except ValueError:
                    pass
            elif "comment" in name or name == "©cmt":
                texts.append(val)
    if out.energy is None:  # MIK's "8A - Energy 6" comment format
        for t in texts:
            if m := ENERGY_IN_TEXT.search(t):
                out.energy = int(m.group(1))
                out.key = out.key or to_camelot(t)
                break
    if out.energy is not None and not 1 <= out.energy <= 10:
        out.energy = None
    return out
