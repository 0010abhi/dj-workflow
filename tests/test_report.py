from djpipe.library import report


def _t(i, club=None, kind="track", dup_of=None, variants=(), duplicates=()):
    q = None
    if club:
        bad = {"severity": "bad", "code": "low_band", "message": "dull", "fix": "rebuy"}
        q = {"club": club, "set": club, "error": None, "issues": [bad] if club == "D" else []}
    v = {"song_id": f"s{i}", "duplicate_of": dup_of, "duplicates": list(duplicates),
         "variants": list(variants)}  # fmt: skip
    return {"id": i, "path": f"/m/{i}.mp3", "artist": "A", "title": str(i), "duration": 300,
            "kind": kind, "quality": q, "mik": None, "versions": v}  # fmt: skip


def test_report_counts_unique_tracks_only(tmp_path):
    tracks = [
        _t(1, "A", duplicates=[2]),
        _t(2, "D", dup_of=1, duplicates=[1]),  # hidden duplicate: not counted, not listed
        _t(3, "D"),
        _t(4, "C", variants=[5]),
        _t(5, None, variants=[4]),
        _t(6, "A", kind="acapella"),
    ]
    r, unique = report.build(tracks)
    assert (r.unique, r.hidden_duplicates, r.acapellas) == (4, 1, 1)
    assert (r.duplicate_songs, r.not_analysed) == (1, 1)
    assert r.club == {"A": 1, "C": 1, "D": 1}
    report.write(r, unique, tmp_path)
    assert "/m/1.mp3" in (tmp_path / "club_ready.m3u8").read_text()
    replace = (tmp_path / "replace_list.csv").read_text()
    assert "/m/3.mp3" in replace and "/m/2.mp3" not in replace
