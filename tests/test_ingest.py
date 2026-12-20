"""Step 0 ingest: track vs sample-pack classification, verified copy, dedupe, re-runs."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import numpy as np
import pytest

from djpipe.core.paths import PipelinePaths
from djpipe.library.classify import Kind, classify, stem_groups
from djpipe.pipeline.ingest import run_ingest
from tests.conftest import white_noise


def _audio(seconds: float, seed: int = 0) -> np.ndarray:
    return white_noise(seconds, seed=seed, amp=0.1)


def test_classify_rules(tmp_path):
    root = tmp_path
    track = root / "Collection/PROGRESSIVE HOUSE/Mark Knight - Rocket Man [Toolroom].mp3"
    assert classify(track, root, 400, 60)[0] == Kind.TRACK  # label in name is fine
    assert classify(root / "Avicii & Sebastien Drums/x.mp3", root, 300, 60)[0] == Kind.TRACK
    assert classify(root / "Pack/Drum Loops 125/x.wav", root, 90, 60)[0] == Kind.SAMPLE
    assert classify(root / "[fadr.com] Stems - Song/Drums.mp3", root, 200, 60)[0] == Kind.SAMPLE
    assert classify(root / "Vox - 151.5bpm - G#min.mp3", root, 100, 60)[0] == Kind.SAMPLE
    assert classify(root / "TR_Bass_125_Am.wav", root, 90, 60)[0] == Kind.SAMPLE
    # long files with a BPM in the name are DJ edits, not loops
    assert classify(root / "Shook (Beatmatch Edit 90 BPM).wav", root, 200, 60)[0] == Kind.TRACK
    assert classify(root / "kick.wav", root, 1.2, 60)[0] == Kind.SHORT
    assert classify(root / "broken.mp3", root, None, 60)[0] == Kind.UNREADABLE
    # folders *above* the source root don't count ("music-sample-packs/…" as a source is the
    # user's explicit choice)
    sub = tmp_path / "Samples"
    assert classify(sub / "Artist - Song.mp3", sub, 300, 60)[0] == Kind.TRACK


def test_ingest_dry_run_then_apply(settings, write_wav, tmp_path):
    good = write_wav("House/Artist - Song.wav", _audio(8, seed=1))
    write_wav("House copy/Artist - Song.wav", _audio(8, seed=1))  # byte-identical
    write_wav("House/One Shots/Big Kick.wav", _audio(8, seed=2))  # sample folder
    write_wav("House/kick.wav", _audio(1, seed=3))  # too short
    write_wav("Factory Packs/Pad.wav", _audio(8, seed=4))  # excluded by default glob
    src = good.parents[1]
    paths = PipelinePaths(settings.root)

    dry = run_ingest(settings, [src])
    assert dry.counts["planned"] == 2
    assert dry.counts[Kind.SAMPLE] == 1 and dry.counts[Kind.SHORT] == 1
    assert dry.counts[Kind.EXCLUDED] == 0, "excluded folders are pruned, not even listed"
    assert dry.manifest_path.is_file()
    assert not any(paths.legacy_inbox.rglob("*.wav")), "dry run must not copy"

    res = run_ingest(settings, [src], apply_changes=True)
    assert res.counts["copied"] == 1 and res.counts["duplicate"] == 1
    copied = [r for r in res.rows if r.status == "copied"][0]
    assert copied.dest_path.is_file()
    assert copied.dest_path.parent.name in ("House", "House copy"), "sub-folders are kept"
    assert copied.dest_path.is_relative_to(paths.legacy_inbox / "src")
    assert good.is_file(), "originals are never touched"
    assert not list(paths.legacy_inbox.rglob("*.part"))
    house = res.folders["src/House"]
    assert house.tracks == 1 and house.all_tracks_ingested and house.other == 2

    # re-run: nothing new to do, new download gets picked up
    write_wav("House/Artist - New One.wav", _audio(8, seed=5))
    again = run_ingest(settings, [src], apply_changes=True)
    assert again.counts["copied"] == 2 and again.counts["duplicate"] == 1
    assert len(list(paths.legacy_inbox.rglob("*.wav"))) == 2


def test_ingest_skips_pipeline_root(settings, write_wav, tmp_path):
    """A source that contains the pipeline root must not re-ingest the inbox itself."""
    settings.root = tmp_path / "src" / "DJ_Pipeline"
    write_wav("Artist - Song.wav", _audio(8))
    run_ingest(settings, [tmp_path / "src"], apply_changes=True)
    again = run_ingest(settings, [tmp_path / "src"], apply_changes=True)
    assert again.counts["copied"] == 1
    assert sum(1 for _ in Path(settings.root).rglob("*.wav")) == 1


def test_stem_groups():
    stems = [(Path(f"/x/Song_Full/{i:02d}_Track.wav"), 214.03) for i in range(5)]
    album = [(Path(f"/x/Album/{i}.mp3"), 200.0 + i * 7) for i in range(5)]
    pair = [(Path("/x/Dupes/a.mp3"), 300.0), (Path("/x/Dupes/a (1).mp3"), 300.0)]
    found = stem_groups(stems + album + pair)
    assert set(found) == {p for p, _ in stems}


def test_ingest_ignores_multitrack_stems(settings, write_wav):
    for i in range(4):
        write_wav(f"Trybes_Full/{i:02d}_Synth.wav", _audio(8, seed=10 + i))
    src = write_wav("Artist - Song.wav", _audio(9, seed=20)).parent
    res = run_ingest(settings, [src])
    assert res.counts["planned"] == 1 and res.counts[Kind.SAMPLE] == 4


def test_converter_rip_reason(tmp_path):
    f = tmp_path / "Song.mp3"
    f.write_bytes(b"ID3\x04" + b"\x00" * 1000 + b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 500)
    kind, reason = classify(f, tmp_path, None, 60)
    assert kind == Kind.UNREADABLE and "converter rip" in reason


@pytest.mark.skipif(not hasattr(os, "chflags"), reason="BSD file flags (macOS)")
def test_ingest_copies_finder_locked_files(settings, write_wav):
    src_file = write_wav("Locked - Track.wav", _audio(8, seed=30))
    os.chflags(src_file, stat.UF_IMMUTABLE)
    try:
        res = run_ingest(settings, [src_file.parent], apply_changes=True)
        assert res.counts["copied"] == 1
        dest = next(r.dest_path for r in res.rows if r.status == "copied")
        assert not os.stat(dest).st_flags & stat.UF_IMMUTABLE, "inbox copy is unlocked"
        assert os.stat(src_file).st_flags & stat.UF_IMMUTABLE, "original keeps its lock"
    finally:
        os.chflags(src_file, 0)


def test_equal_length_copies_of_a_song_are_not_stems(tmp_path):
    from djpipe.library.classify import stem_groups

    stems = [tmp_path / "proj" / n for n in ("07_Loop.wav", "10_Percussion3.wav", "Kick In_3.wav")]
    mp3_copies = [tmp_path / "a" / n for n in ("Rocket Man.mp3", "Rocket Man-1.mp3", "x.mp3")]
    titled = [tmp_path / "b" / f"7A - Tiesto - Cant Get Enough ({i}).aiff" for i in range(3)]
    found = stem_groups([(p, 218.0) for p in stems + mp3_copies + titled])
    assert set(found) == set(stems)


def test_short_acapella_is_kept(tmp_path):
    from djpipe.library.classify import Kind, classify

    f = tmp_path / "Samples" / "acapella" / "Chemical Brothers - Hey Boy, Hey Girl.mp3"
    assert classify(f, tmp_path, 11.0, 60)[0] == Kind.ACAPELLA
    assert classify(tmp_path / "Hands Up Acapella Loop [130 bpm].mp3", tmp_path, 59, 60)[0] == (
        Kind.ACAPELLA
    )
    assert classify(tmp_path / "Siren.wav", tmp_path, 7.0, 60)[0] == Kind.SHORT
