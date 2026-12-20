"""Duplicates vs variants, for the library view.

  song      same main artist + same base title (junk, "feat.", track numbers stripped)
  version   the mix label: "", "extended mix", "radio edit", "artbat remix", "vip", ...
            ("Original Mix" counts as no label)
  duplicate same song + same version + same length (within tolerance): keep the best copy
  variant   same song, different version (or an unlabelled different-length edit): never a
            duplicate; listed together so you can pick the one that fits the set

Pure: works on the track dicts from store.list_tracks; nothing is moved or deleted.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

VERSION_WORDS = re.compile(
    r"\b(remix|rmx|mix|edit|re-?edit|vip|bootleg|boot|rework|re-?work|flip|mash-?up|dub|"
    r"extended|radio|club|instrumental|inst|acapella|a ?cappella|version|refix|remake|cover|"
    r"live|reprise|clean|dirty|explicit|redrum|remaster(ed)?|intro|outro|tool)\b",
    re.I,
)
FEAT = re.compile(r"\b(feat\.?|ft\.?|featuring)\s", re.I)
JUNK = re.compile(
    r"www\.|https?:|\.(com|org|net|in|pk|ru|co|me|info|fm|se)\b|\b(320|256|128)\s?kbps|"
    r"free\s*download|official\s*(music\s*)?(video|audio)|lyric|full\s*song|mp3",
    re.I,
)
BRACKETS = re.compile(r"[\(\[\{]([^\)\]\}]*)[\)\]\}]")
URL_TOKEN = re.compile(
    r"\b(via\s+)?\S*(www\.|https?:|\.(com|org|net|in|pk|ru|co|me|info|fm|se|ng)\b)\S*", re.I
)
REMIXY = re.compile(r"remix|rmx|edit|flip|mash|bootleg|rework|refix|vip|mix\b", re.I)
TRACK_NO = re.compile(r"^\s*(\d{1,3}|[A-D]\d)\s*[-_.)\s]\s+")
ARTIST_SPLIT = re.compile(r"\s*(?:,|&|\+|/|;|\bfeat\.?|\bft\.?|\bvs\.?|\bx\b|\band\b)\s*", re.I)

CANON = [
    (re.compile(r"^(original( mix)?|main mix|album version|original version)$"), ""),
    (re.compile(r"^radio( edit| mix| version)?$"), "radio edit"),
    (re.compile(r"^extended( mix| version| edit)?$"), "extended mix"),
    (re.compile(r"^club( mix| edit)?$"), "club mix"),
    (re.compile(r"^(instrumental|inst)( mix| version)?$"), "instrumental"),
    (re.compile(r"^(acapella|a cappella)$"), "acapella"),
]


def _norm(s: str) -> str:
    s = s.lower().replace("&", " and ")
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


@dataclass(frozen=True)
class Parsed:
    artist: str  # normalised main artist ("" when unknown)
    song: str  # normalised base title
    version: str  # canonical version key ("" = original / unlabelled)
    label: str  # human version label as written ("Extended Mix", "Artbat Remix")


def parse(title: str | None, artist: str | None) -> Parsed:
    t = (title or "").strip()
    t = t.split("|")[0]  # "Song | ZAMUSIC.ORG"
    t = TRACK_NO.sub("", t)
    labels: list[str] = []
    a = artist or ""

    def take(m: re.Match) -> str:
        inner = m.group(1).strip()
        if JUNK.search(inner) or FEAT.match(inner + " ") or not inner:
            return " "
        if VERSION_WORDS.search(inner):
            labels.append(inner)
            return " "
        return m.group(0)  # part of the title, e.g. "Habits (Stay High)"

    t = BRACKETS.sub(take, t)
    t = URL_TOKEN.sub(" ", t)
    # trailing " - Extended Mix" / " - DJ X Remix" / " - www.site.in"
    parts = [p.strip() for p in re.split(r"\s+[-–—]\s+", t) if p.strip()]
    while len(parts) > 1 and (
        JUNK.search(parts[-1])
        or VERSION_WORDS.search(parts[-1])
        or (a and _norm(parts[-1]) == _norm(a))  # "Song (Remix) - DJ X" with artist DJ X
    ):
        last = parts.pop()
        if not JUNK.search(last) and _norm(last) != _norm(a):
            labels.insert(0, last)
    if len(parts) > 1 and not a:  # "Artist - Title" left in the title tag
        a, parts = parts[0], parts[1:]
    elif len(parts) > 1 and _norm(parts[0]) == _norm(a):  # artist repeated in the title
        parts = parts[1:]
    t = " ".join(parts)
    t = FEAT.split(t)[0]

    label = " ".join(labels).strip()
    version = _norm(label)
    for pat, canon in CANON:
        if pat.match(version):
            version = canon
            break
    main_artist = _norm(ARTIST_SPLIT.split(a)[0]) if a else ""
    return Parsed(main_artist, _norm(t), version, label)


def _rank(t: dict) -> tuple:
    """Higher = better copy to keep."""
    q = t.get("quality") or {}
    m = q.get("measurements") or {}
    grade = q.get("club")
    grade_score = {"A": 4, "B": 3, "C": 2, "D": 1}.get(grade, 2.5) if not q.get("error") else 0
    lossless = (m.get("codec") or t.get("codec") or "").startswith(("flac", "pcm", "alac"))
    return (
        bool(t.get("preferred")),  # "Keep this one" in the app always wins
        grade_score,
        round((m.get("spectral_ceiling_hz") or 0) / 500),
        lossless,
        m.get("bitrate") or t.get("bitrate") or 0,
        bool((t.get("mik") or {}).get("by_mik")),
        t.get("rating") or 0,
        len(t.get("tags") or []),
        t.get("size") or 0,
    )


def group(tracks: list[dict], duration_tol_s: float = 3.0) -> dict[int, dict]:
    """Return {track_id: versions-info} for every track.

    versions-info = {song_id, version, label, duplicate_of, duplicates, variants}
      duplicate_of  id of the kept copy when this track is a lesser duplicate, else None
      duplicates    other copies of exactly this version (kept copy included)
      variants      the kept copy of each *other* version of the same song
    """
    tracks_all, tracks = tracks, [t for t in tracks if t.get("kind", "track") == "track"]
    parsed = {t["id"]: parse(t.get("title"), t.get("artist")) for t in tracks}
    by_id = {t["id"]: t for t in tracks}

    # 1. songs
    songs: dict[tuple[str, str], list[int]] = defaultdict(list)
    loose: list[int] = []
    for tid, p in parsed.items():
        if len(p.song) < 3:
            continue
        if p.artist:
            songs[(p.artist, p.song)].append(tid)
        else:
            loose.append(tid)
    by_title: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for key in songs:
        by_title[key[1]].append(key)
    for tid in loose:  # no artist: join the song only when the title is unambiguous
        song = parsed[tid].song
        keys = by_title.get(song, [])
        if len(keys) == 1 and len(song.split()) >= 2:
            songs[keys[0]].append(tid)

    info: dict[int, dict] = {
        t["id"]: {
            "song_id": None,
            "version": parsed[t["id"]].version if t["id"] in parsed else "",
            "label": parsed[t["id"]].label if t["id"] in parsed else "",
            "duplicate_of": None,
            "duplicates": [],
            "variants": [],
        }  # fmt: skip
        for t in tracks_all
    }
    # Same-titled remixes by different artists ("Chaleya (Remix) - DJ Kapil" / "... - DJ Magic
    # Mike") are variants of one song. Merge them for the variants list only.
    merged: dict[tuple[str, str], tuple[str, str]] = {}
    for song, keys in by_title.items():
        remixed = [k for k in keys if any(REMIXY.search(parsed[i].label) for i in songs[k])]
        if len(remixed) > 1 and len(song) >= 4:
            for k in remixed:
                merged[k] = ("*", song)
    families_ids: dict[tuple[str, str], list[int]] = defaultdict(list)
    for key, ids in songs.items():
        families_ids[merged.get(key, key)].extend(ids)

    for (artist, song), ids in families_ids.items():
        if len(ids) < 2:
            continue
        song_id = f"{artist}|{song}"
        # 2. takes: same artist + same version label + same length (within tolerance)
        by_version: dict[tuple[str, str], list[int]] = defaultdict(list)
        for tid in ids:
            by_version[(parsed[tid].artist, parsed[tid].version)].append(tid)
        takes: list[list[int]] = []
        for vids in by_version.values():
            vids.sort(key=lambda i: by_id[i].get("duration") or 0)
            cur = [vids[0]]
            for tid in vids[1:]:
                prev = by_id[cur[-1]].get("duration") or 0
                if abs((by_id[tid].get("duration") or 0) - prev) <= duration_tol_s:
                    cur.append(tid)
                else:
                    takes.append(cur)
                    cur = [tid]
            takes.append(cur)
        # 3. best copy per take; variants = best of the other takes
        keepers = [max(take, key=lambda i: _rank(by_id[i])) for take in takes]
        for take, keeper in zip(takes, keepers, strict=True):
            others = [k for k in keepers if k != keeper]
            for tid in take:
                d = info[tid]
                d["song_id"] = song_id
                d["variants"] = others
                if len(take) > 1:
                    d["duplicates"] = [i for i in take if i != tid]
                    d["duplicate_of"] = None if tid == keeper else keeper
    return info
