"""Local HTTP API for the library web app (client/). Binds to localhost only: it serves your files.

Run with `djpipe serve`; interactive docs at /api/docs. In development the Vite dev server in
client/ proxies /api here. Request/response shapes live in ``schemas.py``.
"""

# No `from __future__ import annotations`: FastAPI resolves these hints at route creation, and
# the `Conn` dependency below is local to create_app.
import mimetypes
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from djpipe.api.schemas import (
    BulkResult,
    BulkTagIn,
    Event,
    Library,
    MikImportResult,
    ProductionItem,
    SyncResult,
    TagIn,
    Track,
    TrackPatch,
)
from djpipe.core.config import Settings, load_config
from djpipe.core.paths import PipelinePaths
from djpipe.library import production, store

mimetypes.add_type("audio/aiff", ".aif")
mimetypes.add_type("audio/aiff", ".aiff")
mimetypes.add_type("audio/flac", ".flac")
mimetypes.add_type("audio/mp4", ".m4a")


def create_app(
    settings: Settings | None = None, client_dist: Path | None = None, sync: bool = True
) -> FastAPI:
    settings = settings or load_config()
    db_path = PipelinePaths(settings.root).catalog_db
    app = FastAPI(
        title="djpipe library",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )

    if sync:  # pick up anything ingested since the last start
        conn = store.connect(db_path)
        try:
            store.sync_from_ingest(conn)
        finally:
            conn.close()

    def db() -> Iterator[sqlite3.Connection]:
        conn = store.connect(db_path)
        try:
            yield conn
        finally:
            conn.close()

    Conn = Annotated[sqlite3.Connection, Depends(db)]

    def call(fn: Callable, *args):
        try:
            return fn(*args)
        except store.NotFound:
            raise HTTPException(404, "track not found") from None
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.get("/api/library", response_model=Library, tags=["library"])
    def library(conn: Conn):
        """Everything the app needs on load: all tracks (with tags + origins) and tag vocabulary."""
        return {
            "tracks": store.library_with_versions(
                conn, settings.grading, settings.dedupe.duration_tolerance_s
            ),
            "vocab": store.tag_vocabulary(conn),
            "colors": store.COLORS,
            "root": str(settings.root),
        }

    @app.post("/api/sync", response_model=SyncResult, tags=["library"])
    def sync(conn: Conn):
        """Add tracks ingested since the server started."""
        return {"added": store.sync_from_ingest(conn)}

    @app.post("/api/mik/import", response_model=MikImportResult, tags=["library"])
    def mik_import(conn: Conn):
        """Re-read Mixed In Key's key / energy / cue tags from files changed since last time."""
        return store.import_mik(conn)

    @app.get("/api/tracks/{track_id}", response_model=Track, tags=["tracks"])
    def get_track(track_id: int, conn: Conn):
        return call(store.get_track, conn, track_id, settings.grading)

    @app.patch("/api/tracks/{track_id}", response_model=Track, tags=["tracks"])
    def patch_track(track_id: int, body: TrackPatch, conn: Conn):
        """Edit fields; every change is written to the track's activity trail."""
        return call(store.update_track, conn, track_id, body.model_dump(exclude_unset=True))

    @app.post("/api/tracks/{track_id}/tags", response_model=Track, tags=["tags"])
    def add_tag(track_id: int, body: TagIn, conn: Conn):
        return call(store.add_tag, conn, track_id, body.category, body.tag)

    @app.delete("/api/tracks/{track_id}/tags", response_model=Track, tags=["tags"])
    def remove_tag(track_id: int, category: str, tag: str, conn: Conn):
        return call(store.remove_tag, conn, track_id, category, tag)

    @app.get("/api/production", response_model=list[ProductionItem], tags=["production"])
    def production_items():
        """Projects, sample folders and notes copied with `djpipe production`."""
        from dataclasses import asdict

        return [asdict(i) for i in production.items(settings)]

    @app.get("/api/production/audio", tags=["production"])
    def production_audio(path: str):
        """Stream a sample from 06_Production (nothing outside it is served)."""
        try:
            return FileResponse(production.resolve(settings, path))
        except FileNotFoundError:
            raise HTTPException(404, "not found") from None

    @app.post("/api/tracks/{track_id}/keep", response_model=Library, tags=["tracks"])
    def keep(track_id: int, conn: Conn):
        """Keep this copy in All Tracks instead of its duplicates (your listening wins)."""
        call(
            store.keep_copy, conn, track_id, settings.grading, settings.dedupe.duration_tolerance_s
        )
        return library(conn)

    @app.post("/api/tags/bulk", response_model=BulkResult, tags=["tags"])
    def bulk_tag(body: BulkTagIn, conn: Conn):
        """Add or remove one tag on many tracks (multi-select in the app)."""
        fn = store.add_tag if body.action == "add" else store.remove_tag
        return {"tracks": [call(fn, conn, t, body.category, body.tag) for t in body.track_ids]}

    @app.get("/api/tracks/{track_id}/events", response_model=list[Event], tags=["activity"])
    def track_events(track_id: int, conn: Conn):
        call(store.track_path, conn, track_id)  # 404 for unknown tracks
        return store.events(conn, track_id)

    @app.get("/api/events", response_model=list[Event], tags=["activity"])
    def all_events(conn: Conn, limit: int = 200):
        """Library-wide activity feed, newest first."""
        return store.events(conn, limit=max(1, min(limit, 1000)))

    @app.get(
        "/api/tracks/{track_id}/audio",
        response_class=FileResponse,
        tags=["tracks"],
        responses={200: {"content": {"audio/*": {}}}},
    )
    def audio(track_id: int, conn: Conn):
        """Stream the inbox file. Supports Range requests so the player can seek."""
        path = call(store.track_path, conn, track_id)
        if not path.is_file():
            raise HTTPException(404, "file is gone from the inbox")
        return FileResponse(path, media_type=mimetypes.guess_type(path.name)[0] or "audio/mpeg")

    if client_dist and (client_dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=client_dist, html=True), name="client")

    return app
