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
    ArchiveEntry,
    BulkResult,
    BulkTagIn,
    CrateIn,
    Crates,
    Event,
    FixIn,
    GridIn,
    GridState,
    Job,
    KbArticle,
    Library,
    MikImportResult,
    ProductionItem,
    RecCopy,
    Recording,
    RecordingPatch,
    RecordingsImportIn,
    SyncResult,
    TagIn,
    Track,
    TrackPatch,
)
from djpipe.core.config import Settings, load_config
from djpipe.core.paths import PipelinePaths
from djpipe.library import categories, edits, fixes, jobs, kb, production, store
from djpipe.library import recordings as rec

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
            raise HTTPException(404, "not found") from None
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
            "features": {"mik": settings.mik.enabled},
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

    # ------------------------------------------------------------ crates
    @app.get("/api/crates", response_model=Crates, tags=["crates"])
    def crate_counts(conn: Conn):
        """The crate tree (labels) and how many tracks sit in each crate."""
        return {"taxonomy": categories.taxonomy(), "counts": categories.summary(conn)}

    @app.put("/api/tracks/{track_id}/crate", response_model=Track, tags=["crates"])
    def set_crate(track_id: int, body: CrateIn, conn: Conn):
        """Your call: kept as-is by every later `djpipe crates` run."""
        call(lambda: categories.set_crate(conn, track_id, **body.model_dump()))
        return call(store.get_track, conn, track_id, settings.grading)

    @app.delete("/api/tracks/{track_id}/crate", response_model=Track, tags=["crates"])
    def clear_crate(track_id: int, conn: Conn):
        """Hand the track back to the automatic sorter (applies on the next sort)."""
        categories.clear_user_crate(conn, track_id)
        return call(store.get_track, conn, track_id, settings.grading)

    @app.post("/api/crates/sort", response_model=Job, tags=["crates"])
    def sort_crates(conn: Conn):
        """Queue a sort: measure the sound of new tracks, then re-sort everything not set by you."""
        return jobs.enqueue(conn, "crates", None)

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

    # ------------------------------------------------------------ recordings (voice memos)
    @app.get("/api/recordings", response_model=list[Recording], tags=["recordings"])
    def recordings(conn: Conn):
        """Your recordings, newest first, each with its quality verdict."""
        return rec.items(conn)

    @app.patch("/api/recordings/{item_id}", response_model=Recording, tags=["recordings"])
    def patch_recording(item_id: int, body: RecordingPatch, conn: Conn):
        try:
            return rec.update(conn, item_id, body.model_dump(exclude_unset=True))
        except KeyError:
            raise HTTPException(404, "not found") from None
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.get("/api/recordings/{item_id}/copies", response_model=list[RecCopy], tags=["recordings"])
    def recording_copies(item_id: int, conn: Conn):
        """Files that were not imported again because they are this recording."""
        return rec.copies(conn, item_id)

    @app.get("/api/recordings/{item_id}/audio", tags=["recordings"])
    def recording_audio(item_id: int, conn: Conn):
        try:
            return FileResponse(rec.audio_path(conn, item_id))
        except KeyError:
            raise HTTPException(404, "not found") from None

    @app.post("/api/recordings/import", response_model=Job, tags=["recordings"])
    def import_recordings(body: RecordingsImportIn, conn: Conn):
        """Import new memos from 08_Recordings/Voice Memos (worker job); duplicates skipped."""
        return jobs.enqueue(conn, "recordings", None, body.model_dump())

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
        if path.suffix.lower() in (".aif", ".aiff"):  # Chrome/Firefox can't play AIFF
            return FileResponse(proxy(path), media_type="audio/flac")
        return FileResponse(path, media_type=mimetypes.guess_type(path.name)[0] or "audio/mpeg")

    def proxy(path: Path) -> Path:
        """Lossless FLAC copy of an AIFF for the browser player, cached by file identity."""
        import hashlib
        import subprocess

        from djpipe.core import tools

        st = path.stat()
        key = hashlib.sha1(f"{path}|{st.st_size}|{st.st_mtime}".encode()).hexdigest()[:16]
        out = PipelinePaths(settings.root).state_dir / "proxies" / f"{key}.flac"
        if not out.is_file():
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(".part.flac")
            subprocess.run(
                [tools.ffmpeg(), "-v", "error", "-nostdin", "-y", "-i", str(path), "-map",
                 "0:a:0", "-c:a", "flac", str(tmp)],
                check=True, timeout=600,
            )  # fmt: skip
            tmp.rename(out)
        return out

    # ------------------------------------------------------------ beatgrid
    def grid_state(conn: sqlite3.Connection, track_id: int) -> dict:
        call(store.track_path, conn, track_id)  # 404 for unknown tracks
        g = edits.grid(conn, track_id) or {}
        return {**g, "job": jobs.latest(conn, track_id, "grid")}

    @app.get("/api/tracks/{track_id}/grid", response_model=GridState, tags=["beatgrid"])
    def get_grid(track_id: int, conn: Conn):
        """Beatgrid + waveform. Empty until analysed: POST .../grid/analyse, then poll."""
        return grid_state(conn, track_id)

    @app.post("/api/tracks/{track_id}/grid/analyse", response_model=Job, tags=["beatgrid"])
    def analyse_grid(track_id: int, conn: Conn):
        """Queue a whole-track beatgrid analysis (the worker runs it, ~5-10 s)."""
        call(store.track_path, conn, track_id)
        return jobs.enqueue(conn, "grid", track_id)

    @app.put("/api/tracks/{track_id}/grid", response_model=GridState, tags=["beatgrid"])
    def set_grid(track_id: int, body: GridIn, conn: Conn):
        """Save your grid (BPM + bar 1). It wins over the analysis and is logged."""
        call(edits.set_user_grid, conn, track_id, body.bpm, body.downbeat_s)
        return grid_state(conn, track_id)

    @app.delete("/api/tracks/{track_id}/grid", response_model=GridState, tags=["beatgrid"])
    def reset_grid(track_id: int, conn: Conn):
        """Forget your grid edits; back to the analysed grid."""
        call(edits.reset_user_grid, conn, track_id)
        return grid_state(conn, track_id)

    # ------------------------------------------------------------ fixes
    def plan_for(conn: sqlite3.Connection, track_id: int, body: FixIn) -> dict:
        t = call(store.get_track, conn, track_id, settings.grading)
        g = edits.grid(conn, track_id)
        grid_in = None
        if g and g["effective"].get("bpm"):
            grid_in = {**g["effective"], "music_starts_s": g["analysis"].get("music_starts_s")}
        loud = body.loudness.model_dump() if body.loudness else None
        return fixes.plan(t.get("quality"), grid_in, body.align, loud).to_dict()

    @app.post("/api/tracks/{track_id}/fix/plan", tags=["fixes"])
    def fix_plan(track_id: int, body: FixIn, conn: Conn) -> dict:
        """What a fix would do, before anything is rendered. Align needs an analysed grid."""
        return plan_for(conn, track_id, body)

    @app.post("/api/tracks/{track_id}/fix/preview", response_model=Job, tags=["fixes"])
    def fix_preview(track_id: int, body: FixIn, conn: Conn):
        """Render a 30 s before/after preview (A/B) of the fix. Poll the job."""
        call(store.track_path, conn, track_id)
        return jobs.enqueue(conn, "preview", track_id, body.model_dump())

    @app.post("/api/tracks/{track_id}/fix", response_model=Job, tags=["fixes"])
    def fix_apply(track_id: int, body: FixIn, conn: Conn):
        """Write the corrected file (24-bit AIFF), archive the original with the reason,
        re-check quality and the grid. Poll the job."""
        call(store.track_path, conn, track_id)
        if not body.align and not body.loudness:
            raise HTTPException(422, "nothing to fix: choose align and/or loudness")
        return jobs.enqueue(conn, "fix", track_id, body.model_dump())

    @app.get("/api/jobs/{job_id}", response_model=Job, tags=["jobs"])
    def get_job(job_id: int, conn: Conn):
        j = jobs.get(conn, job_id)
        if j is None:
            raise HTTPException(404, "job not found")
        return j

    @app.get("/api/jobs/{job_id}/files/{name}", tags=["jobs"])
    def job_file(job_id: int, name: str):
        """Preview audio written by a job (only that job's own files)."""
        d = (PipelinePaths(settings.root).state_dir / "previews").resolve()
        p = (d / name).resolve()
        if not name.startswith(f"job{job_id}_") or p.parent != d or not p.is_file():
            raise HTTPException(404, "not found")
        return FileResponse(p, media_type="audio/flac")

    # ------------------------------------------------------------ archive
    @app.get("/api/archive", response_model=list[ArchiveEntry], tags=["archive"])
    def archive(conn: Conn, all: bool = False):
        """Originals replaced by corrected files (all=true: also restored / deleted)."""
        return edits.archive_list(conn, include_resolved=all)

    @app.post("/api/archive/{archive_id}/restore", response_model=Job, tags=["archive"])
    def archive_restore(archive_id: int, conn: Conn):
        """Undo a fix: bring the original back (the corrected file is archived)."""
        a = call(edits.archive_entry, conn, archive_id)
        if a["status"] != "archived":
            raise HTTPException(422, f"already {a['status']}")
        return jobs.enqueue(conn, "restore", a["track_id"], {"archive_id": archive_id})

    @app.delete("/api/archive/{archive_id}", response_model=ArchiveEntry, tags=["archive"])
    def archive_delete(archive_id: int, conn: Conn, confirm: bool = False):
        """Delete an archived original for good. Requires confirm=true; cannot be undone."""
        if not confirm:
            raise HTTPException(422, "permanent delete: repeat with confirm=true")
        return call(edits.delete_archived, conn, archive_id)

    # ------------------------------------------------------------ knowledge base
    @app.get("/api/kb", response_model=list[KbArticle], tags=["knowledge"])
    def kb_list():
        return [{**a.__dict__, "body": None} for a in kb.articles()]

    @app.get("/api/kb/{slug}", response_model=KbArticle, tags=["knowledge"])
    def kb_article(slug: str):
        a = kb.article(slug)
        if a is None:
            raise HTTPException(404, "no such article")
        return a.__dict__

    if client_dist and (client_dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=client_dist, html=True), name="client")

    return app
