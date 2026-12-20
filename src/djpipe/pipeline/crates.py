"""`djpipe crates`: sort every track into a crate for building sets.

Two steps:
  1. vibe   - measure how each track sounds (audio.vibe, worker processes, resumable)
  2. sort   - combine, strongest first:
       your choice (never touched)
       words: folder / genre tag / title / known artists          (library.categories)
       artist votes: an artist you filed under House pulls their other tracks with them
       sound: nearest neighbours among the tracks the words already placed. Checked first by
              cross-validation; used only for tracks nothing else could place, and marked as
              a guess
     then slot and style inside House and Techno from tempo, energy and sound.

Energy (1-10) is Mixed In Key's where you have it, otherwise estimated from the sound with a
model fitted on your Mixed In Key tracks.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from djpipe.core.config import Settings
from djpipe.core.paths import PipelinePaths
from djpipe.library import categories as cat
from djpipe.library import store

log = logging.getLogger(__name__)
Progress = Callable[[int, int], None]

VIBE_KEYS = ("perc_share", "onset_rate", "flux", "centroid_hz", "high_share", "sub_share",
             "bass_share", "tonal", "breakdowns", "rms_db")
K = 15
SOUND_MIN_SHARE = 0.6      # at least 9 of 15 neighbours agree before sound places a track
SOUND_MAX_CONF = 0.45
TRAIN_MIN_CONF = 0.6


# ----------------------------------------------------------------------------- step 1
def _vibe_one(path: str, duration: float | None) -> tuple[dict | None, str | None]:
    from djpipe.audio import vibe

    try:
        return vibe.analyse(Path(path), duration), None
    except Exception as e:  # one bad file must not stop the run
        return None, str(e)[:300]


def run_vibe(settings: Settings, force: bool = False, progress: Progress | None = None,
             workers: int | None = None, limit: int | None = None) -> dict:
    paths = PipelinePaths(settings.root)
    conn = store.connect(paths.catalog_db)
    cat.ensure(conn)
    todo = cat.vibe_todo(conn, force)
    if limit:
        todo = todo[:limit]
    sizes = dict(conn.execute("SELECT id, size FROM lib_tracks").fetchall())
    stats = {"measured": 0, "failed": 0, "total": len(todo)}
    n = max(1, min(workers or settings.analysis.workers, len(todo) or 1))
    try:
        with ProcessPoolExecutor(n) as pool:
            futs = {pool.submit(_vibe_one, p, d): tid for tid, p, d in todo}
            for i, f in enumerate(as_completed(futs), 1):
                data, err = f.result()
                cat.save_vibe(conn, futs[f], sizes.get(futs[f]), data, err)
                stats["failed" if err else "measured"] += 1
                if i % 25 == 0:
                    conn.commit()
                if progress:
                    progress(i, len(todo))
        conn.commit()
    finally:
        conn.close()
    return stats


# ----------------------------------------------------------------------------- step 2
@dataclass
class SortResult:
    total: int = 0
    by_family: Counter = field(default_factory=Counter)
    by_source: Counter = field(default_factory=Counter)   # user | words | artist | sound | none
    energy_model: dict | None = None
    sound_family_accuracy: dict | None = None
    house_style_accuracy: dict | None = None
    kept_yours: int = 0

    def to_dict(self) -> dict:
        return {
            "total": self.total,
            "by_family": dict(self.by_family),
            "by_source": dict(self.by_source),
            "energy_model": self.energy_model,
            "sound_family_accuracy": self.sound_family_accuracy,
            "house_style_accuracy": self.house_style_accuracy,
            "kept_yours": self.kept_yours,
        }


ARTIST_SPLIT = re.compile(r"\s*(?:,|&|/|;|\bfeat\.?|\bft\.?|\bx\b|\band\b|\bvs\.?)\s*", re.I)


def artists_of(t: dict) -> list[str]:
    a = t.get("artist") or ""
    if not a:
        stem = Path(t["path"]).stem
        if " - " in stem:
            a = stem.split(" - ")[0]
    a = re.sub(r"^\[?[\w.-]*downloader\.com\]?\s*", "", a, flags=re.I)
    a = re.sub(r"^\d+[\s.-]+", "", a)
    out = []
    for name in ARTIST_SPLIT.split(a):
        name = name.strip(" .").lower()
        if len(name) >= 3 and name not in {"various artists", "unknown artist", "va"}:
            out.append(name)
    return out


def _load(conn) -> list[dict]:
    q = conn.execute(
        "SELECT t.id, t.path, t.artist, t.title, t.album, t.genre, t.comment, t.bpm AS tag_bpm, "
        "q.measurements, v.data AS vibe, m.energy AS mik_energy, g.bpm AS grid_bpm, "
        "u.bpm AS user_bpm "
        "FROM lib_tracks t "
        "LEFT JOIN lib_quality q ON q.track_id = t.id "
        "LEFT JOIN lib_vibe v ON v.track_id = t.id "
        "LEFT JOIN lib_mik m ON m.track_id = t.id "
        "LEFT JOIN lib_grid g ON g.track_id = t.id "
        "LEFT JOIN lib_grid_user u ON u.track_id = t.id "
        "WHERE t.kind = 'track'"
    )
    out = []
    for r in q:
        d = dict(r)
        meas = json.loads(d.pop("measurements") or "{}")
        d["vibe"] = json.loads(d["vibe"]) if d["vibe"] else None
        d["bpm"] = d["user_bpm"] or d["grid_bpm"] or meas.get("bpm") or d["tag_bpm"]
        d["lufs"] = meas.get("lufs_integrated")
        d["lra"] = meas.get("loudness_range_lu")
        out.append(d)
    return out


def _vector(t: dict) -> list[float] | None:
    v = t["vibe"]
    if not v:
        return None
    bpm = t["bpm"] or 120
    while bpm > 150:  # 170 D&B and 85 hip-hop are the same pulse as far as a mix is concerned
        bpm /= 2
    while bpm < 75:
        bpm *= 2
    return [*(float(v[k]) for k in VIBE_KEYS), bpm,
            t["lufs"] if t["lufs"] is not None else v["rms_db"] - 4,
            t["lra"] if t["lra"] is not None else 6.0]


class Neighbours:
    """k-nearest neighbours on standardised features: small, explainable, no training step."""

    def __init__(self, X: np.ndarray, y: list[str]) -> None:
        self.mu, self.sd = X.mean(axis=0), X.std(axis=0) + 1e-9
        self.X = (X - self.mu) / self.sd
        self.y = np.array(y)

    def vote(self, x: np.ndarray, k: int = K, skip: int | None = None,
             allowed: set[str] | None = None) -> tuple[str, float, int]:
        d = np.linalg.norm(self.X - (x - self.mu) / self.sd, axis=1)
        if skip is not None:
            d[skip] = np.inf
        if allowed is not None:
            d[~np.isin(self.y, list(allowed))] = np.inf
        idx = np.argsort(d)[:k]
        c = Counter(self.y[idx])
        label, n = c.most_common(1)[0]
        return label, n / k, n

    def accuracy(self, sample: int = 600, seed: int = 7, min_share: float = 0.0) -> dict:
        """Leave-one-out on a sample: how often the neighbours name the right crate, overall
        and when at least ``min_share`` of them agree (the only case the sorter acts on)."""
        rng = np.random.default_rng(seed)
        idx = rng.choice(len(self.y), min(sample, len(self.y)), replace=False)
        hits = sure = sure_hits = 0
        for i in idx:
            label, share, _ = self.vote(self.X[i] * self.sd + self.mu, skip=i)
            ok = label == self.y[i]
            hits += ok
            if share >= min_share:
                sure += 1
                sure_hits += ok
        return {"all": round(hits / len(idx), 3),
                "when_used": round(sure_hits / sure, 3) if sure else None,
                "coverage": round(sure / len(idx), 3)}


def sort_all(settings: Settings, progress: Progress | None = None) -> SortResult:
    paths = PipelinePaths(settings.root)
    conn = store.connect(paths.catalog_db)
    cat.ensure(conn)
    res = SortResult()
    root = str(paths.legacy_inbox)
    try:
        tracks = _load(conn)
        yours = {r[0] for r in conn.execute("SELECT track_id FROM lib_crate WHERE source='user'")}
        res.total = len(tracks)

        # energy: MIK where present, else the sound model fitted on MIK tracks
        res.energy_model = cat.fit_energy(
            [(t["vibe"], t["bpm"], t["lufs"], t["mik_energy"]) for t in tracks]
        )
        for t in tracks:
            if t["mik_energy"]:
                t["energy"], t["energy_src"] = float(t["mik_energy"]), "mik"
            else:
                e = cat.energy_from_sound(t["vibe"], t["bpm"], t["lufs"], res.energy_model)
                t["energy"], t["energy_src"] = e, ("sound" if e is not None else None)

        # 1. words
        for t in tracks:
            t["guess"] = cat.guess_from_words(t, root)
            t["how"] = "words" if t["guess"].family != "unsorted" else None

        # 2. artist votes from the tracks the words placed confidently
        votes: dict[str, Counter] = defaultdict(Counter)
        for t in tracks:
            g = t["guess"]
            if t["how"] == "words" and g.confidence >= TRAIN_MIN_CONF:
                for a in artists_of(t):
                    votes[a][(g.family, g.language, g.style if g.family != "club_pop" else None)] += 1
        for t in tracks:
            if t["how"]:
                continue
            for a in artists_of(t):
                c = votes.get(a)
                if not c:
                    continue
                (fam, lang, style), n = c.most_common(1)[0]
                total = sum(c.values())
                if n >= 2 and n / total >= 0.7:
                    g = t["guess"]
                    g.family, g.language, g.style = fam, lang, style
                    if fam == "house" and style:
                        g.slot = cat.STYLES["house"][style][1]
                    g.confidence = 0.55
                    g.reasons = [f"artist '{a}' is in {cat.FAMILIES[fam]} for {n} of your "
                                 f"{total} tracks by them"]
                    if fam == "club_pop":
                        g.version = cat.guess_from_words(
                            {**t, "genre": "pop"}, root).version
                    t["how"] = "artist"
                    break

        # 3. sound: neighbours among confidently placed tracks
        train = [t for t in tracks if t["how"] == "words" and t["guess"].confidence >= TRAIN_MIN_CONF
                 and _vector(t) is not None]
        fam_nn = None
        if len(train) >= 100:
            fam_nn = Neighbours(np.array([_vector(t) for t in train]),
                                [t["guess"].family for t in train])
            res.sound_family_accuracy = fam_nn.accuracy(min_share=SOUND_MIN_SHARE)
            pop = [t for t in train if t["guess"].family == "club_pop"]
            lang_nn = Neighbours(np.array([_vector(t) for t in pop]),
                                 [t["guess"].language for t in pop]) if len(pop) >= 60 else None
            for t in tracks:
                vec = _vector(t)
                if t["how"] or vec is None:
                    continue
                x = np.array(vec)
                fam, share, n = fam_nn.vote(x)
                if share < SOUND_MIN_SHARE:
                    continue
                g = t["guess"]
                g.family = fam
                g.confidence = round(min(SOUND_MAX_CONF, 0.2 + share * 0.3), 2)
                g.reasons = [f"guess from the sound: {n} of the {K} most similar tracks you "
                             f"filed are {cat.FAMILIES[fam]}"]
                if fam == "club_pop":
                    if lang_nn:
                        lang, ls, ln = lang_nn.vote(x)
                        if ls >= 0.7:
                            g.language = lang
                            g.reasons.append(f"sounds {cat.LANGUAGES[lang]} ({ln} of {K})")
                    g.version = cat.guess_from_words({**t, "genre": "pop"}, root).version
                elif fam in ("trance", "other"):
                    g.style = None
                t["how"] = "sound"

        # 4. slot and style inside House / Techno
        house_train = [t for t in tracks if t["how"] == "words" and t["guess"].family == "house"
                       and t["guess"].style and _vector(t) is not None]
        style_nn = None
        if len(house_train) >= 60:
            style_nn = Neighbours(np.array([_vector(t) for t in house_train]),
                                  [t["guess"].style for t in house_train])
            res.house_style_accuracy = style_nn.accuracy(min_share=0.4)
        for t in tracks:
            g = t["guess"]
            if g.family == "house" and g.style is None and style_nn and _vector(t) is not None:
                allowed = set(g.candidates) or None
                if g.slot:
                    in_slot = {k for k, (_, s) in cat.STYLES["house"].items() if s == g.slot}
                    allowed = (allowed & in_slot if allowed else in_slot) or in_slot
                style, share, n = style_nn.vote(np.array(_vector(t)), allowed=allowed)
                if share >= 0.4:
                    g.style = style
                    g.slot = cat.STYLES["house"][style][1]
                    g.reasons.append(f"sounds like your {cat.style_label('house', style)} "
                                     f"({n} of the {K} most similar)")
                    g.confidence = min(g.confidence, 0.5)
            cat.refine_with_sound(g, t["vibe"], t["bpm"], t["energy"])

        # 5. save (your choices stay; their energy is refreshed)
        for i, t in enumerate(tracks, 1):
            if t["id"] in yours:
                res.kept_yours += 1
                res.by_source["user"] += 1
                conn.execute("UPDATE lib_crate SET energy=?, energy_src=? WHERE track_id=?",
                             (t["energy"], t["energy_src"], t["id"]))
                fam = conn.execute("SELECT family FROM lib_crate WHERE track_id=?",
                                   (t["id"],)).fetchone()[0]
                res.by_family[fam] += 1
                continue
            g = t["guess"]
            if g.family == "unsorted":
                g.reasons = ["nothing in the folder, tags or title says what it is, and the "
                             "sound is between crates"]
            cat.save_crate(conn, t["id"], g, t["energy"], t["energy_src"])
            res.by_family[g.family] += 1
            res.by_source[t["how"] or "none"] += 1
            if progress and i % 200 == 0:
                progress(i, len(tracks))
        conn.commit()
        return res
    finally:
        conn.close()
