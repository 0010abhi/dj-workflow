"""Crates: where a track sits in your sets (library side: no audio code here).

    Club Pop     Bollywood / Hindi / Punjabi / English  x  Remix (play it) / Original (remix it)
    House        Sundowner: Organic, Chill, Deep
                 Early Night: Melodic, Progressive, Tech, Electro, Big Room, Future
    Techno       Early Night (low-moderate energy) / Peak Time (high energy)
    Trance       Shiva, Psytrance, Trance
    Other        Hip Hop, Bass (dubstep/trap/D&B), Rock, Downtempo, Spiritual, Other
    Unsorted     nothing to go on yet: pick one, or let the energy/vibe pass suggest

How a crate is chosen, strongest signal first:
 1. you set it (source = 'user'): never overwritten
 2. words: the folder you kept it in, the genre tag, the title, known artists
 3. sound (lib_vibe + tempo + energy): slot and style inside House / Techno, Remix vs Original
    can't be heard, so that stays a words-only call

lib_vibe       per-track sound features from audio.vibe (worker), per file version
lib_crate      the crate per track, with why and how sure
"""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from djpipe.library.store import NotFound, add_event

SCHEMA = """
CREATE TABLE IF NOT EXISTS lib_vibe (
    track_id    INTEGER PRIMARY KEY REFERENCES lib_tracks(id) ON DELETE CASCADE,
    file_size   INTEGER,
    analysed_at REAL NOT NULL,
    data        TEXT,                 -- JSON from audio.vibe.features
    error       TEXT
);
CREATE TABLE IF NOT EXISTS lib_crate (
    track_id    INTEGER PRIMARY KEY REFERENCES lib_tracks(id) ON DELETE CASCADE,
    family      TEXT NOT NULL,        -- club_pop | house | techno | trance | other | unsorted
    slot        TEXT,                 -- sundowner | early_night | peak_time (electronic)
    style       TEXT,                 -- organic | deep | tech | shiva | hip_hop ...
    language    TEXT,                 -- bollywood | hindi | punjabi | english (club pop)
    version     TEXT,                 -- remix | original
    energy      REAL,                 -- 1-10: Mixed In Key's, else estimated from the sound
    energy_src  TEXT,                 -- mik | sound
    confidence  REAL NOT NULL,        -- 0-1
    source      TEXT NOT NULL,        -- auto | user
    reasons     TEXT NOT NULL,        -- JSON list of short strings
    updated_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_crate_family ON lib_crate(family, slot, style);
"""


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


# ------------------------------------------------------------------------------ taxonomy
FAMILIES = {
    "club_pop": "Club Pop",
    "house": "House",
    "techno": "Techno",
    "trance": "Trance",
    "other": "Other",
    "unsorted": "Unsorted",
}
SLOTS = {"sundowner": "Sundowner", "early_night": "Early Night", "peak_time": "Peak Time"}
LANGUAGES = {"bollywood": "Bollywood", "hindi": "Hindi", "punjabi": "Punjabi", "english": "English"}
VERSIONS = {"remix": "Remix", "original": "Original"}
STYLES = {
    "house": {
        "organic": ("Organic House", "sundowner"),
        "chill": ("Chill House", "sundowner"),
        "deep": ("Deep House", "sundowner"),
        "melodic": ("Melodic House", "early_night"),
        "progressive": ("Progressive House", "early_night"),
        "tech": ("Tech House", "early_night"),
        "electro": ("Electro House", "early_night"),
        "big_room": ("Big Room", "early_night"),
        "future": ("Future House", "early_night"),
    },
    "techno": {"melodic": ("Melodic Techno", None), "techno": ("Techno", None)},
    "trance": {
        "shiva": ("Shiva Trance", None),
        "psytrance": ("Psytrance", None),
        "trance": ("Trance", None),
    },
    "other": {
        "hip_hop": ("Hip Hop / R&B", None),
        "bass": ("Bass (Dubstep / Trap / D&B)", None),
        "rock": ("Rock", None),
        "downtempo": ("Downtempo / Chill", None),
        "spiritual": ("Mantra / Devotional", None),
        "other": ("Other", None),
    },
}
FAMILY_SLOTS = {
    "house": ("sundowner", "early_night"),
    "techno": ("early_night", "peak_time"),
}


def style_label(family: str, style: str | None) -> str | None:
    if not style:
        return None
    return STYLES.get(family, {}).get(style, (style.replace("_", " ").title(), None))[0]


def taxonomy() -> dict:
    """Everything the client needs to draw the crate tree and the pickers."""
    return {
        "families": FAMILIES,
        "slots": SLOTS,
        "languages": LANGUAGES,
        "versions": VERSIONS,
        "family_slots": {k: list(v) for k, v in FAMILY_SLOTS.items()},
        "styles": {
            fam: [{"id": k, "label": v[0], "slot": v[1]} for k, v in st.items()]
            for fam, st in STYLES.items()
        },
    }


# ------------------------------------------------------------------------- word signals
@dataclass
class Guess:
    family: str = "unsorted"
    slot: str | None = None
    style: str | None = None
    language: str | None = None
    version: str | None = None
    confidence: float = 0.0
    reasons: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)  # styles the words allow


def _rx(*words: str) -> re.Pattern:
    return re.compile(r"(?<![a-z])(" + "|".join(words) + r")(?![a-z])", re.I)


# order matters inside each list: first match wins. (pattern, family, style, slot)
GENRE_RULES: list[tuple[re.Pattern, str, str | None]] = [
    (_rx(r"shiva", r"shiv", r"mahadev", r"bholenath", r"har har", r"bam bam", r"om namah"),
     "trance", "shiva"),
    (_rx(r"psy[ -]?trance", r"psytrance", r"psy", r"goa", r"full[ -]?on", r"psychedelic"),
     "trance", "psytrance"),
    (_rx(r"trance", r"uplifting"), "trance", "trance"),
    (_rx(r"melodic techno", r"ab _ melodic techno"), "techno", "melodic"),
    (_rx(r"organic house", r"organic", r"afro house", r"ethnic house"), "house", "organic"),
    (_rx(r"sundowner", r"sunset"), "house", "sundowner"),  # a slot, not a style
    (_rx(r"chill house", r"chillout house", r"lounge house", r"house relax"), "house", "chill"),
    (_rx(r"deep house", r"deep tech", r"deephouse"), "house", "deep"),
    (_rx(r"melodic house", r"melodic house & techno", r"indie dance", r"afterhours?"),
     "house", "melodic"),
    (_rx(r"tech house", r"minimal/tech house", r"minimal", r"tech-house"), "house", "tech"),
    (_rx(r"big room", r"bigroom", r"dutch"), "house", "big_room"),
    (_rx(r"electro house", r"electro", r"complextro", r"fidget"), "house", "electro"),
    (_rx(r"future house", r"bass house", r"g-house"), "house", "future"),
    (_rx(r"progressive house", r"progressive", r"ab _ progressive"), "house", "progressive"),
    (_rx(r"techno", r"hard techno", r"peak time", r"industrial"), "techno", "techno"),
    (_rx(r"nu disco", r"disco", r"funky house", r"soulful", r"house", r"house music"),
     "house", None),
    (_rx(r"dubstep", r"trap", r"future bass", r"drum ?(&|and|n) ?bass", r"d ?& ?b", r"dnb",
         r"riddim", r"moombah?ton", r"bass music"), "other", "bass"),
    (_rx(r"downtempo", r"chill ?out", r"ambient", r"lo-?fi", r"lounge"), "other", "downtempo"),
    (_rx(r"mantra", r"bhajan", r"devotional", r"kirtan", r"aarti", r"chant"), "other", "spiritual"),
    (_rx(r"rock", r"metal", r"alternative", r"grunge", r"punk", r"blues", r"indie rock"),
     "other", "rock"),
]
# Words that say "English pop / club music" rather than a DJ sub-genre.
ENGLISH_POP = _rx(r"pop", r"dance", r"hip[ -]?hop", r"r ?& ?b", r"rnb", r"rap", r"latin",
                  r"reggaeton", r"dancehall", r"reggae", r"top 40", r"commercial", r"club",
                  r"edm", r"dance \| club", r"curate/pop")
HIP_HOP = _rx(r"hip[ -]?hop", r"r ?& ?b", r"rnb", r"rap", r"trap rap", r"drill")

PUNJABI = _rx(
    r"punjabi", r"jatt", r"mastjatt", r"pendujatt", r"pendu ?jatt", r"riskyjatt", r"djpunjab",
    r"diljit", r"dosanjh", r"sidhu moose ?wala", r"moose ?wala", r"ap dhillon", r"karan aujla",
    r"harrdy sandhu", r"hardy sandhu", r"guru randhawa", r"jasmine sandlas", r"shubh",
    r"imran khan", r"jazzy b", r"bohemia", r"garry sandhu", r"ammy virk", r"gippy grewal",
    r"sukhe", r"parmish verma", r"mankirt aulakh", r"b praak", r"jassie gill", r"babbal rai",
    r"amrit maan", r"gurnam bhullar", r"jass manak", r"r nait", r"tegi pannu",
    r"gurinder gill", r"shinda kahlon", r"ikky", r"yo yo honey singh", r"honey singh",
    r"dhol", r"bhangra", r"mista baaz", r"jaz dhami", r"sharry mann", r"mr-jatt",
)
BOLLYWOOD = _rx(
    r"bollywood", r"songspk", r"songs\.pk", r"downloadming", r"djmaza", r"raagwap", r"raagjatt",
    r"songsmp3", r"pagalworld", r"feature film", r"movie songs?", r"hindi film",
    r"bollywood rooms", r"128 ?kbps", r"320 ?kbps",
    r"arijit singh", r"shreya ghoshal", r"atif aslam", r"vishal[ -]shekhar", r"pritam",
    r"shankar[ -]ehsaan[ -]loy", r"a\.? ?r\.? rahman", r"sunidhi chauhan", r"neha kakkar",
    r"mohit chauhan", r"sonu nigam", r"mika singh", r"benny dayal",
    r"amit trivedi", r"tanishk bagchi", r"jubin nautiyal", r"armaan malik", r"badshah",
    r"vishal dadlani", r"salim[ -]sulaiman", r"sachin[ -]jigar", r"ajay[ -]atul",
)
HINDI = _rx(r"hindi", r"indipop", r"indi pop", r"indian pop", r"desi", r"commercial hindi",
            r"commercial-edm\(in\)", r"raftaar", r"emiway", r"prateek kuhad",
            r"lucky ali", r"gully boy")
# Indian-language hints in the title itself (common romanised Hindi/Punjabi words).
DESI_WORDS = _rx(
    r"dil", r"pyaar", r"pyar", r"ishq", r"mohabbat", r"tera", r"teri", r"mera", r"meri", r"tujhe",
    r"tumhe", r"jaan", r"sajna", r"soniye", r"kudi", r"munda", r"nachle", r"nach", r"balle",
    r"yaar", r"yaara", r"zindagi", r"saiyaan", r"mahi", r"dhol", r"rabba", r"kehna", r"jind",
    r"chunari", r"ghungroo", r"lehenga", r"gaddi", r"naina", r"raatan", r"sanu", r"tainu", r"ve",
)

REMIX = re.compile(
    r"\b(remix|rmx|re-?edit|edit|bootleg|mash-?up|rework|refix|vip|flip|club mix|dub mix"
    r"|extended mix|dj [a-z]|transition|cover|version|mix)\b",
    re.I,
)
ORIGINAL = re.compile(r"\b(original mix|original version|radio edit|album version|clean)\b", re.I)


def _folders(path: str, root: str | None) -> list[str]:
    p = Path(path)
    parts = list(p.parent.parts)
    if root:
        with contextlib.suppress(ValueError):
            parts = list(p.parent.relative_to(root).parts)
    # drop the container folders every track shares
    skip = {"00_legacy_inbox", "01_inbox", "dj collection", "music", "my music", "mp3",
            "downloads", "downloads backup", "backup 2024", "contents", "backup pd",
            "unknown album", "unknownalbum", "unknown artist", "unknownartist", "dj ",
            "dj", "dj-music", "collection"}
    return [d for d in parts if d.strip().lower() not in skip]


def guess_from_words(t: dict, root: str | None = None) -> Guess:
    """Family / style / language / version from everything written about the track."""
    g = Guess()
    genre = (t.get("genre") or "").strip()
    folders = _folders(t["path"], root)
    title = " ".join(x for x in (t.get("artist"), t.get("title"), Path(t["path"]).stem) if x)
    album = t.get("album") or ""
    comment = t.get("comment") or ""
    # tag soup from download pools ("house, deep house, electro house, ..., trance") says nothing
    genre_is_list = genre.count(",") >= 3
    sources = [
        ("folder", " / ".join(reversed(folders)), 0.6),  # your own filing beats pool tags
        ("genre", "" if genre_is_list else genre, 0.55),
        ("title", title + " " + album, 0.45),
        ("comment", comment, 0.3),
    ]

    indian = None  # (language, where, word)
    for where, text, _ in sources:
        if not text:
            continue
        for lang, rx in (("punjabi", PUNJABI), ("bollywood", BOLLYWOOD), ("hindi", HINDI)):
            m = rx.search(text)
            if m:
                indian = (lang, where, m.group(0))
                break
        if indian:
            break

    electronic = None  # (family, style, where, word)
    other_hit = None
    for where, text, _ in sources:
        if not text:
            continue
        for rx, fam, style in GENRE_RULES:
            m = rx.search(text)
            if m:
                hit = (fam, style, where, m.group(0))
                if fam == "other":
                    other_hit = other_hit or hit
                elif electronic is None or (
                    electronic[1] is None and style and fam == electronic[0]
                    and (not g.candidates or style in g.candidates)
                ):
                    # a folder like "TECH HOUSE, DEEP HOUSE, FUTURE HOUSE" names several
                    # styles: keep them all as candidates and let the sound choose
                    spans = [(st, m2.span()) for r2, f2, st in GENRE_RULES
                             if f2 == hit[0] and st and st != "sundowner"
                             for m2 in [r2.search(text)] if m2]
                    # "psy trance" is one style, not psytrance + trance: drop matches that sit
                    # inside a longer one
                    many = [st for st, (a, b) in spans
                            if not any(a2 <= a and b <= b2 and (a2, b2) != (a, b)
                                       for _, (a2, b2) in spans)]
                    if len(set(many)) > 1:
                        g.candidates = sorted(set(many))
                        hit = (hit[0], None, where, m.group(0))
                    electronic = hit
                break

    english = None
    for where, text, _ in sources:
        if text and ENGLISH_POP.search(text):
            english = (where, ENGLISH_POP.search(text).group(0))
            break

    if indian is None and DESI_WORDS.search(Path(t["path"]).stem) and not electronic:
        hits = {w.lower() for w in DESI_WORDS.findall(Path(t["path"]).stem)}
        if len(hits) >= 2:
            indian = ("hindi", "title", ", ".join(sorted(hits)))

    if indian:
        lang, where, word = indian
        g.family, g.language = "club_pop", lang
        g.confidence = 0.8 if where in ("folder", "genre") else 0.6
        g.reasons.append(f"{LANGUAGES[lang]}: '{word}' in the {where}")
        if electronic and electronic[0] in ("trance",) and electronic[1] == "shiva":
            g.family, g.style, g.language = "trance", "shiva", None
            g.reasons = [f"Shiva: '{electronic[3]}' in the {electronic[2]}"]
    elif electronic:
        fam, style, where, word = electronic
        g.family, g.style = fam, style
        if style == "sundowner":
            g.style, g.slot = None, "sundowner"
        elif fam == "house" and style:
            g.slot = STYLES["house"][style][1]
        g.confidence = 0.8 if where in ("folder", "genre") else 0.6
        if g.candidates:
            names = ", ".join(style_label(fam, c) for c in g.candidates)
            g.reasons.append(f"the {where} says one of {names}: the sound picks which")
        else:
            g.reasons.append(f"'{word}' in the {where}")
        if style is None:
            g.confidence = 0.6
    elif other_hit:
        fam, style, where, word = other_hit
        if style == "bass" or style == "rock" or style == "downtempo" or style == "spiritual":
            g.family, g.style = "other", style
            g.confidence = 0.75 if where in ("folder", "genre") else 0.55
            g.reasons.append(f"'{word}' in the {where}")
    elif english:
        where, word = english
        g.family, g.language = "club_pop", "english"
        g.confidence = 0.7 if where in ("folder", "genre") else 0.5
        g.reasons.append(f"English club/pop: '{word}' in the {where}")
        if HIP_HOP.search(genre + " " + " ".join(folders)):
            g.style = "hip_hop"

    if g.family == "club_pop":
        stem = Path(t["path"]).stem + " " + (t.get("title") or "")
        if ORIGINAL.search(stem):
            g.version = "original"
        elif REMIX.search(stem) or re.search(r"remix", genre + " ".join(folders), re.I):
            g.version = "remix"
            g.reasons.append("remix/edit in the name")
        else:
            g.version = "original"
    return g


# ----------------------------------------------------------------------- sound signals
def energy_from_sound(v: dict, bpm: float | None, lufs: float | None,
                      model: dict | None = None) -> float | None:
    """1-10 energy from the vibe features. ``model`` is a least-squares fit against your
    Mixed In Key energies (fit_energy); without one, a hand-set blend."""
    if not v:
        return None
    x = _energy_inputs(v, bpm, lufs)
    if model:
        w = model["weights"]
        e = model["bias"] + sum(w[k] * x[k] for k in w)
    else:
        e = (5 + 2.2 * (x["loud"]) + 1.8 * x["drive"] + 1.2 * x["perc"] + 1.0 * x["bright"]
             + 0.8 * x["tempo"] - 1.2 * x["breaks"])
    return round(min(10.0, max(1.0, e)), 1)


def _energy_inputs(v: dict, bpm: float | None, lufs: float | None) -> dict:
    """Features scaled to roughly -1..1 around a typical club track."""
    return {
        "loud": ((lufs if lufs is not None else v["rms_db"] - 4) + 9) / 4,
        "drive": (v["flux"] - 0.025) / 0.012,
        "perc": (v["perc_share"] - 0.3) / 0.15,
        "bright": (v["centroid_hz"] - 2200) / 900,
        "tempo": ((bpm or 120) - 124) / 8,
        "busy": (v["onset_rate"] - 4) / 1.5,
        "breaks": (v["breakdowns"] - 0.1) / 0.1,
        "sub": (v["sub_share"] - 0.35) / 0.12,
    }


def fit_energy(rows: list[tuple[dict, float | None, float | None, float]]) -> dict | None:
    """Least squares: vibe features -> Mixed In Key energy. Returns weights, bias, r, n."""
    import numpy as np

    rows = [r for r in rows if r[0] and r[3]]
    if len(rows) < 40:
        return None
    keys = list(_energy_inputs(rows[0][0], 120, -9).keys())
    X = np.array([[_energy_inputs(v, b, lu)[k] for k in keys] for v, b, lu, _ in rows])
    y = np.array([e for *_, e in rows], dtype=float)
    A = np.hstack([X, np.ones((len(X), 1))])
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    pred = A @ coef
    r = float(np.corrcoef(pred, y)[0, 1])
    mae = float(np.abs(pred.clip(1, 10) - y).mean())
    return {"weights": dict(zip(keys, map(float, coef[:-1]), strict=False)), "bias": float(coef[-1]),
            "r": round(r, 3), "mae": round(mae, 2), "n": len(rows)}


def refine_with_sound(g: Guess, v: dict | None, bpm: float | None, energy: float | None) -> Guess:
    """Fill slot / style inside House and Techno from tempo, energy and the vibe features."""
    if g.family == "house":
        if g.style is None and v:
            g.style, why = _house_style(v, bpm, energy, g.slot)
            if g.candidates and g.style not in g.candidates:
                g.style, why = g.candidates[0], "first of the styles your folder names"
            g.slot = STYLES["house"][g.style][1]
            g.reasons.append(f"sounds like {style_label('house', g.style)}: {why}")
            g.confidence = min(g.confidence, 0.5)
        elif g.style is None:
            slow = bpm is not None and bpm < 121 or energy is not None and energy <= 5
            g.slot = "sundowner" if slow else "early_night"
            g.reasons.append(f"{SLOTS[g.slot]} by tempo/energy")
            g.confidence = min(g.confidence, 0.45)
    elif g.family == "techno":
        hot = (energy is not None and energy >= 7) or (bpm is not None and bpm >= 132)
        if g.style == "melodic" and not (energy is not None and energy >= 8):
            hot = False
        g.slot = "peak_time" if hot else "early_night"
        bits = []
        if energy is not None:
            bits.append(f"energy {energy:g}")
        if bpm:
            bits.append(f"{bpm:.0f} BPM")
        g.reasons.append(f"{SLOTS[g.slot]}: " + ", ".join(bits) if bits else SLOTS[g.slot])
    return g


def _house_style(v: dict, bpm: float | None, energy: float | None,
                 slot: str | None = None) -> tuple[str, str]:
    b = bpm or 124
    e = energy or 6
    dark = v["centroid_hz"] < 1900 and v["high_share"] < 0.03
    if slot == "sundowner" or slot is None and b < 121 and e <= 5:
        if v["perc_share"] > 0.32 and v["tonal"] < 0.35:
            return "organic", f"{b:.0f} BPM, energy {e:g}, hand-percussion heavy"
        if dark or v["sub_share"] > 0.42:
            return "deep", f"{b:.0f} BPM, energy {e:g}, dark with a rolling low end"
        return "chill", f"{b:.0f} BPM, energy {e:g}, soft"
    if b < 123 and dark:
        return "deep", f"{b:.0f} BPM, dark with a rolling low end"
    if e >= 7.5 and v["centroid_hz"] > 2600 and v["breakdowns"] > 0.08:
        return "big_room", f"energy {e:g}, bright, big breakdowns"
    if e >= 7 and v["centroid_hz"] > 2400:
        return "electro", f"energy {e:g}, bright and driving"
    if v["perc_share"] > 0.35 and v["tonal"] < 0.32:
        return "tech", f"{b:.0f} BPM, drum-led, little melody"
    if v["tonal"] >= 0.32:
        return "melodic", f"{b:.0f} BPM, a clear chord/melody line"
    return "progressive", f"{b:.0f} BPM, building, melodic-ish"


# ------------------------------------------------------------------------------ storage
CRATE_COLS = ("family", "slot", "style", "language", "version", "energy", "energy_src",
              "confidence", "source", "reasons", "updated_at")


def save_vibe(conn: sqlite3.Connection, track_id: int, file_size: int | None,
              data: dict | None, error: str | None = None) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO lib_vibe(track_id, file_size, analysed_at, data, error) "
        "VALUES (?,?,?,?,?)",
        (track_id, file_size, time.time(), json.dumps(data) if data else None, error),
    )


def vibe_todo(conn: sqlite3.Connection, force: bool = False) -> list[tuple[int, str, float]]:
    q = ("SELECT t.id, t.path, t.duration FROM lib_tracks t LEFT JOIN lib_vibe v "
         "ON v.track_id = t.id WHERE t.kind = 'track'")
    if not force:
        q += " AND (v.track_id IS NULL OR v.file_size IS NOT t.size)"
    return [tuple(r) for r in conn.execute(q + " ORDER BY t.id")]


def save_crate(conn: sqlite3.Connection, track_id: int, g: Guess, energy: float | None,
               energy_src: str | None, source: str = "auto") -> None:
    conn.execute(
        "INSERT OR REPLACE INTO lib_crate(track_id, family, slot, style, language, version, "
        "energy, energy_src, confidence, source, reasons, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (track_id, g.family, g.slot, g.style, g.language, g.version, energy, energy_src,
         round(g.confidence, 2), source, json.dumps(g.reasons), time.time()),
    )


def crates(conn: sqlite3.Connection) -> dict[int, dict]:
    ensure(conn)
    out = {}
    for r in conn.execute(f"SELECT track_id, {', '.join(CRATE_COLS)} FROM lib_crate"):
        d = dict(zip(("track_id", *CRATE_COLS), r, strict=False))
        d["reasons"] = json.loads(d["reasons"] or "[]")
        d["style_label"] = style_label(d["family"], d["style"])
        out[d.pop("track_id")] = d
    return out


def crate(conn: sqlite3.Connection, track_id: int) -> dict | None:
    return crates_for(conn, [track_id]).get(track_id)


def crates_for(conn: sqlite3.Connection, ids: list[int]) -> dict[int, dict]:
    all_ = crates(conn) if len(ids) > 50 else None
    if all_ is not None:
        return {i: all_[i] for i in ids if i in all_}
    ensure(conn)
    out = {}
    for tid in ids:
        r = conn.execute(f"SELECT {', '.join(CRATE_COLS)} FROM lib_crate WHERE track_id = ?",
                         (tid,)).fetchone()
        if r:
            d = dict(zip(CRATE_COLS, r, strict=False))
            d["reasons"] = json.loads(d["reasons"] or "[]")
            d["style_label"] = style_label(d["family"], d["style"])
            out[tid] = d
    return out


def validate(family: str, slot: str | None, style: str | None, language: str | None,
             version: str | None) -> None:
    if family not in FAMILIES:
        raise ValueError(f"unknown crate '{family}'")
    if slot and slot not in FAMILY_SLOTS.get(family, ()):
        raise ValueError(f"'{slot}' is not a slot of {FAMILIES[family]}")
    if (style and style not in STYLES.get(family, {})
            and not (family == "club_pop" and style == "hip_hop")):
        raise ValueError(f"'{style}' is not a style of {FAMILIES[family]}")
    if language and (family != "club_pop" or language not in LANGUAGES):
        raise ValueError(f"language '{language}' only applies to Club Pop")
    if version and version not in VERSIONS:
        raise ValueError(f"unknown version '{version}'")


def set_crate(conn: sqlite3.Connection, track_id: int, family: str, slot: str | None = None,
              style: str | None = None, language: str | None = None,
              version: str | None = None) -> dict:
    """Your call: stored as source='user' and never changed by `djpipe crates` again."""
    ensure(conn)
    if not conn.execute("SELECT 1 FROM lib_tracks WHERE id = ?", (track_id,)).fetchone():
        raise NotFound(f"track {track_id}")
    if family == "house" and style and not slot:
        slot = STYLES["house"][style][1]
    validate(family, slot, style, language, version)
    old = crate(conn, track_id)
    g = Guess(family, slot, style, language, version, 1.0, ["set by you"])
    save_crate(conn, track_id, g, old and old["energy"], old and old["energy_src"], "user")
    add_event(conn, track_id, "crate", "Crate: " + crate_path(asdict(g)))
    conn.commit()
    return crate(conn, track_id)


def clear_user_crate(conn: sqlite3.Connection, track_id: int) -> None:
    """Hand the track back to the automatic sorter (next `djpipe crates` run)."""
    conn.execute("UPDATE lib_crate SET source = 'auto', confidence = 0 WHERE track_id = ?",
                 (track_id,))
    conn.commit()


def crate_path(c: dict) -> str:
    fam = c["family"]
    bits = [FAMILIES.get(fam, fam)]
    if fam == "club_pop":
        bits += [LANGUAGES.get(c.get("language") or "", "?"), VERSIONS.get(c.get("version") or "", "")]
    else:
        if c.get("slot"):
            bits.append(SLOTS[c["slot"]])
        if c.get("style"):
            bits.append(style_label(fam, c["style"]))
    return " › ".join(b for b in bits if b)


def summary(conn: sqlite3.Connection) -> list[dict]:
    """Counts per crate path for the sidebar tree."""
    ensure(conn)
    rows = conn.execute(
        "SELECT c.family, c.slot, c.style, c.language, c.version, COUNT(*) "
        "FROM lib_crate c JOIN lib_tracks t ON t.id = c.track_id WHERE t.kind = 'track' "
        "GROUP BY 1,2,3,4,5"
    ).fetchall()
    return [dict(zip(("family", "slot", "style", "language", "version", "count"), r, strict=False))
            for r in rows]
