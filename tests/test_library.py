from __future__ import annotations

from pathlib import Path

import pytest

from djpipe.core.config import DedupeConfig
from djpipe.core.models import AudioAnalysis, TrackMeta, TrackRecord, Verdict
from djpipe.library import dedupe, scanner
from djpipe.library.metadata import normalise_key, parse_filename


@pytest.mark.parametrize(
    "stem,expected",
    [
        ("01. Artbat - Horizon (Extended Mix)", ("Artbat", "Horizon (Extended Mix)")),
        ("Anyma_-_Eternity_[www.free-edm.com]", ("Anyma", "Eternity")),
        ("A3 Tale Of Us - Monument (Free Download)", ("Tale Of Us", "Monument")),
        ("just a title", (None, "just a title")),
    ],
)
def test_parse_filename(stem, expected):
    assert parse_filename(stem) == expected


def test_normalise_key_ignores_mix_noise_but_keeps_remixer():
    a = normalise_key("Artbat", "Horizon (Original Mix)")
    assert a == normalise_key("ARTBAT", "Horizon")
    assert a != normalise_key("Artbat", "Horizon (Anyma Remix)")


def test_scanner_filters_extensions_and_junk(tmp_path: Path):
    (tmp_path / "a").mkdir()
    for name in ["a/x.mp3", "a/y.FLAC", "a/._x.mp3", "a/cover.jpg", "z.m4a"]:
        (tmp_path / name).write_bytes(b"0")
    found = {p.name for p in scanner.iter_audio_files([tmp_path], [".mp3", ".flac", ".m4a"])}
    assert found == {"x.mp3", "y.FLAC", "z.m4a"}


def _rec(name, artist="A", title="T", dur=300.0, codec="mp3", kbps=320, ceil=20000, h=None):
    return TrackRecord(
        path=Path(f"/lib/{name}"),
        size_bytes=1,
        mtime=0,
        content_hash=h or name,
        meta=TrackMeta(artist=artist, title=title, duration_s=dur, codec=codec, bitrate_kbps=kbps),
        analysis=AudioAnalysis(spectral_ceiling_hz=ceil),
        verdict=Verdict.CERTIFIED,
    )


class TestDedupe:
    cfg = DedupeConfig()

    def test_flac_beats_mp3(self):
        recs = [_rec("a.mp3"), _rec("a.flac", codec="flac", kbps=900)]
        assert dedupe.resolve(recs, self.cfg) == 1
        assert recs[0].verdict == Verdict.DUPLICATE
        assert recs[0].duplicate_of == recs[1].path

    def test_real_320_beats_fake_lossless(self):
        recs = [
            _rec("fake.wav", codec="pcm_s16le", kbps=1411, ceil=16000),
            _rec("real.mp3", ceil=20000),
        ]
        dedupe.resolve(recs, self.cfg)
        assert recs[0].verdict == Verdict.DUPLICATE

    def test_different_durations_are_different_edits(self):
        recs = [_rec("radio.mp3", dur=200), _rec("extended.mp3", dur=400)]
        assert dedupe.resolve(recs, self.cfg) == 0

    def test_identical_bytes_always_grouped(self):
        recs = [_rec("x.mp3", artist="?", h="same"), _rec("copy.mp3", artist="B", h="same")]
        assert dedupe.resolve(recs, self.cfg) == 1
