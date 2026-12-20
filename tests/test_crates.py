"""Crates: words, artist votes, sound refinement, your choices kept, API."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from djpipe.api.app import create_app
from djpipe.library import categories as cat
from djpipe.pipeline import crates
from djpipe.pipeline.ingest import run_ingest
from djpipe.worker import runner
from tests.conftest import click_track, needs_ffmpeg, white_noise

ROOT = "/lib/00_Legacy_Inbox"


def guess(path: str, **tags) -> cat.Guess:
    return cat.guess_from_words({"path": f"{ROOT}/{path}", **tags}, ROOT)


@pytest.mark.parametrize(
    ("path", "tags", "want"),
    [
        ("My Music/Bollywood Rooms/Hindi/Haider/Bismil.mp3", {}, ("club_pop", "bollywood", None)),
        ("Mp3/Veer_Vaar-Diljit_Dosanjh[www.MastJatt.Com].mp3", {}, ("club_pop", "punjabi", None)),
        ("x/Kala Chashma (DJ Notorious Remix).mp3", {"genre": "Bollywood Music"},
         ("club_pop", "bollywood", None)),
        ("Collection/HIP HOP : R&B/Drake - One Dance.mp3", {}, ("club_pop", "english", "hip_hop")),
        ("dj-music/[SPOTIFY-DOWNLOADER.COM] AB _ Shiva/Bholenath.mp3", {}, ("trance", None, "shiva")),
        ("dj-music/PSY TRANCE/Vini Vici - Great Spirit.mp3", {}, ("trance", None, "psytrance")),
        ("HOUSE/TECH HOUSE/X - Y.mp3", {}, ("house", None, "tech")),
        ("dj-music/AB _ Melodic Techno/Artbat - Horizon.mp3", {}, ("techno", None, "melodic")),
        ("Infini/ROCK/The Script - For the First Time.mp3", {}, ("other", None, "rock")),
        ("Unknown Artist/Unknown Album/track 01.mp3", {}, ("unsorted", None, None)),
    ],
)
def test_words(path, tags, want):
    g = guess(path, **tags)
    assert (g.family, g.language, g.style) == want, g.reasons
    if g.family != "unsorted":
        assert g.reasons and g.confidence >= 0.5


def test_folder_beats_pool_genre_and_tag_soup_is_ignored():
    soup = "House, Deep House, Electro House, Nu Disco & Indie Dance, Progressive House, Trance"
    assert guess("Unknown Artist/x.mp3", genre=soup).family == "unsorted"
    g = guess("DJ /House | Sundowner/Nora En Pure - Pretoria.mp3", genre="Electro House")
    assert g.family == "house" and g.slot == "sundowner"


def test_folder_naming_several_styles_lets_the_sound_choose():
    g = guess("HOUSE/TECH HOUSE, DEEP HOUSE, FUTURE HOUSE/X - Y.mp3")
    assert g.family == "house" and g.style is None
    assert g.candidates == ["deep", "future", "tech"]
    v = {"perc_share": 0.45, "onset_rate": 5, "flux": 0.03, "centroid_hz": 2000,
         "high_share": 0.04, "sub_share": 0.3, "bass_share": 0.3, "tonal": 0.2,
         "breakdowns": 0.05, "rms_db": -9}
    assert cat.refine_with_sound(g, v, 126, 7).style in g.candidates


def test_remix_or_original_for_club_pop():
    base = "My Music/Bollywood Rooms/"
    assert guess(base + "Kar Gayi Chull (DJ Shilpi Remix).mp3").version == "remix"
    assert guess(base + "Badtameez Dil - Mashup.mp3").version == "remix"
    assert guess(base + "Kar Gayi Chull.mp3").version == "original"
    assert guess(base + "Tum Hi Ho (Original Mix).mp3").version == "original"


def test_sound_sets_slots():
    v = {"perc_share": 0.4, "onset_rate": 5, "flux": 0.03, "centroid_hz": 1600, "high_share": 0.02,
         "sub_share": 0.5, "bass_share": 0.3, "tonal": 0.2, "breakdowns": 0.05, "rms_db": -9}
    hot = cat.refine_with_sound(cat.Guess("techno", style="techno"), v, 134, 8)
    assert hot.slot == "peak_time"
    warm = cat.refine_with_sound(cat.Guess("techno", style="melodic"), v, 124, 6)
    assert warm.slot == "early_night"
    sundown = cat.refine_with_sound(cat.Guess("house", slot="sundowner"), v, 118, 4)
    assert sundown.slot == "sundowner" and sundown.style in ("organic", "deep", "chill")
    assert cat.energy_from_sound(v, 128, -8) is not None


def test_validate_rejects_mismatches():
    with pytest.raises(ValueError):
        cat.validate("techno", "sundowner", None, None, None)
    with pytest.raises(ValueError):
        cat.validate("house", None, "shiva", None, None)
    with pytest.raises(ValueError):
        cat.validate("house", None, None, "punjabi", None)
    cat.validate("club_pop", None, None, "punjabi", "remix")


@needs_ffmpeg
def test_sort_keeps_your_choice_and_api(settings, write_wav):
    write_wav("Techno/Artist A - Hard One.wav", click_track(20, 134))
    write_wav("Bollywood/Artist B - Dil Se (Remix).wav", white_noise(12, seed=3, amp=0.1))
    write_wav("Misc/Artist A - Unknown Thing.wav", click_track(20, 133))
    write_wav("Misc/Artist A - Another.wav", click_track(20, 132))
    run_ingest(settings, [settings.root.parent / "src"], apply_changes=True)
    client = TestClient(create_app(settings))
    client.get("/api/library")  # syncs the library from the ingest

    stats = crates.run_vibe(settings, workers=1)
    assert stats["measured"] == 4 and stats["failed"] == 0
    res = crates.sort_all(settings)
    assert res.total == 4

    lib = {t["filename"]: t for t in client.get("/api/library").json()["tracks"]}
    hard = lib["Artist A - Hard One.wav"]["crate"]
    assert hard["family"] == "techno" and hard["slot"] in ("early_night", "peak_time")
    assert lib["Artist B - Dil Se (Remix).wav"]["crate"]["language"] == "bollywood"
    assert lib["Artist B - Dil Se (Remix).wav"]["crate"]["version"] == "remix"
    # Artist A is filed under Techno once: one vote isn't enough to move their other tracks
    assert lib["Artist A - Unknown Thing.wav"]["crate"]["family"] == "unsorted"

    tid = lib["Artist A - Unknown Thing.wav"]["id"]
    r = client.put(f"/api/tracks/{tid}/crate",
                   json={"family": "house", "style": "tech"})
    assert r.status_code == 200
    c = r.json()["crate"]
    assert (c["family"], c["slot"], c["style"], c["source"]) == ("house", "early_night", "tech", "user")
    bad = client.put(f"/api/tracks/{tid}/crate", json={"family": "techno", "slot": "sundowner"})
    assert bad.status_code == 422

    crates.sort_all(settings)  # a re-sort never touches your call
    again = client.get(f"/api/tracks/{tid}").json()["crate"]
    assert again["source"] == "user" and again["style"] == "tech"

    counts = client.get("/api/crates").json()
    assert "house" in counts["taxonomy"]["styles"]
    assert sum(c["count"] for c in counts["counts"]) == 4

    job = client.post("/api/crates/sort").json()
    assert job["kind"] == "crates"
    done = runner.run_once(settings)
    assert done and done["status"] == "done", done

    client.delete(f"/api/tracks/{tid}/crate")
    assert client.get(f"/api/tracks/{tid}").json()["crate"]["source"] == "auto"
