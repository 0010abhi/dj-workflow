"""Library store + HTTP API: sync from ingest, origins, tagging, edits, activity trail, audio."""

from __future__ import annotations

import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from djpipe.api.app import create_app
from djpipe.pipeline.ingest import run_ingest
from tests.conftest import white_noise


@pytest.fixture
def client(settings, write_wav):
    a = write_wav("House/Artist A - Track One.wav", white_noise(8, seed=1, amp=0.1))
    write_wav("Backup/Artist A - Track One.wav", white_noise(8, seed=1, amp=0.1))  # identical
    write_wav("House/Artist B - Track Two.wav", white_noise(8, seed=2, amp=0.1))
    run_ingest(settings, [a.parents[1]], apply_changes=True)
    return TestClient(create_app(settings))


def _by_title(lib, needle):
    return next(t for t in lib["tracks"] if needle in (t["title"] or t["filename"]))


def test_library_lists_tracks_with_origins(client):
    lib = client.get("/api/library").json()
    assert len(lib["tracks"]) == 2, "identical copy is one track"
    one = _by_title(lib, "Track One")
    assert {o["status"] for o in one["origins"]} == {"copied", "duplicate"}
    assert {o["folder"] for o in one["origins"]} == {"src/House", "src/Backup"}
    assert "Vibe" in lib["vocab"] and "pink" in lib["colors"]

    trail = client.get(f"/api/tracks/{one['id']}/events").json()
    assert {e["kind"] for e in trail} == {"ingested", "duplicate"}
    assert all(e["actor"] == "pipeline" for e in trail)


def test_sync_is_idempotent(client):
    assert client.post("/api/sync").json() == {"added": 0}
    lib = client.get("/api/library").json()
    tid = lib["tracks"][0]["id"]
    assert len(client.get(f"/api/tracks/{tid}/events").json()) >= 1
    before = len(client.get("/api/events").json())
    client.post("/api/sync")
    assert len(client.get("/api/events").json()) == before


def test_tagging_and_trail(client):
    tid = client.get("/api/library").json()["tracks"][0]["id"]
    t = client.post(f"/api/tracks/{tid}/tags", json={"category": "Vibe", "tag": "Peak"}).json()
    assert t["tags"] == [{"category": "Vibe", "tag": "Peak"}]
    # adding twice is a no-op, and doesn't add a second trail entry
    client.post(f"/api/tracks/{tid}/tags", json={"category": "Vibe", "tag": "Peak"})
    vocab = client.get("/api/library").json()["vocab"]
    assert vocab["Vibe"] == [{"tag": "Peak", "count": 1}]

    t = client.delete(f"/api/tracks/{tid}/tags", params={"category": "Vibe", "tag": "Peak"}).json()
    assert t["tags"] == []
    kinds = [e["kind"] for e in client.get(f"/api/tracks/{tid}/events").json()]
    assert kinds.count("tagged") == 1 and kinds.count("untagged") == 1
    assert client.get(f"/api/tracks/{tid}/events").json()[0]["actor"] == "user"


def test_bulk_tag(client):
    ids = [t["id"] for t in client.get("/api/library").json()["tracks"]]
    r = client.post(
        "/api/tags/bulk", json={"track_ids": ids, "category": "Situation", "tag": "Warm-up"}
    )
    assert all(t["tags"] for t in r.json()["tracks"])


def test_edit_fields(client):
    tid = client.get("/api/library").json()["tracks"][0]["id"]
    t = client.patch(
        f"/api/tracks/{tid}", json={"genre": "Melodic House", "rating": 4, "color": "blue"}
    )
    assert t.status_code == 200
    t = t.json()
    assert (t["genre"], t["rating"], t["color"]) == ("Melodic House", 4, "blue")
    summaries = [e["summary"] for e in client.get(f"/api/tracks/{tid}/events").json()]
    assert any("genre" in s and "Melodic House" in s for s in summaries)

    assert client.patch(f"/api/tracks/{tid}", json={"rating": 9}).status_code == 422
    assert client.patch(f"/api/tracks/{tid}", json={"color": "beige"}).status_code == 422
    assert client.patch("/api/tracks/99999", json={"rating": 1}).status_code == 404


def test_audio_supports_range(client):
    tid = client.get("/api/library").json()["tracks"][0]["id"]
    full = client.get(f"/api/tracks/{tid}/audio")
    assert full.status_code == 200 and full.headers["content-type"].startswith("audio/")
    part = client.get(f"/api/tracks/{tid}/audio", headers={"Range": "bytes=100-199"})
    assert part.status_code == 206 and len(part.content) == 100


def test_openapi_has_typed_models(client):
    schemas = client.get("/api/openapi.json").json()["components"]["schemas"]
    assert {"Track", "Library", "Event", "TrackPatch", "Tag", "Origin"} <= set(schemas)


def test_api_layer_stays_light():
    """The API is its own service: it must not pull in audio analysis or the agent layer."""
    code = (
        "import sys, djpipe.api.app; "
        "bad = [m for m in sys.modules if m.split('.')[0] in ('librosa', 'numba', 'langgraph') "
        "or m.startswith(('djpipe.audio', 'djpipe.agents', 'djpipe.pipeline', 'djpipe.llm'))]; "
        "print(','.join(bad))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "", f"API imports heavy layers: {out.stdout}"
