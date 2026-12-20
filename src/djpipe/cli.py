"""`djpipe` command line interface."""

from __future__ import annotations

import contextlib
import shutil
from importlib import resources
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn, TimeRemainingColumn
from rich.table import Table

from djpipe import __version__
from djpipe.core import tools
from djpipe.core.config import CONFIG_FILENAME, load_config
from djpipe.core.logging import setup_logging
from djpipe.core.paths import PipelinePaths

app = typer.Typer(help="Autonomous local-first DJ pipeline.", no_args_is_help=True)
llm_app = typer.Typer(help="Local LLM (Ollama) setup and checks.", no_args_is_help=True)
app.add_typer(llm_app, name="llm")
mik_app = typer.Typer(
    help="Mixed In Key: what's analysed, what isn't, read results back.", no_args_is_help=True
)
app.add_typer(mik_app, name="mik")
rec_app = typer.Typer(help="Your own recordings (voice memos): import once each, check quality.")
app.add_typer(rec_app, name="recordings")


@mik_app.callback()
def _mik_enabled() -> None:
    """Mixed In Key is optional: with `mik: enabled: false` these commands step aside."""
    if not load_config().mik.enabled:
        console.print(
            "Mixed In Key is turned off (mik.enabled: false in djpipe.yaml). Everything else "
            "in the pipeline works without it; see the 'How this pipeline works' article."
        )
        raise typer.Exit(0)


console = Console()

ConfigOpt = Annotated[Path | None, typer.Option("--config", "-c", help="Path to djpipe.yaml")]


@app.callback()
def _main(
    verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False,
) -> None:
    setup_logging(verbose)


@app.command()
def version() -> None:
    """Print version."""
    console.print(__version__)


@app.command()
def init(config: ConfigOpt = None) -> None:
    """Create the DJ_Pipeline folder tree and a starter djpipe.yaml."""
    settings = load_config(config)
    paths = PipelinePaths(settings.root)
    created = paths.ensure()
    cfg_path = settings.root / CONFIG_FILENAME
    if not cfg_path.exists():
        example = resources.files("djpipe").joinpath("data/djpipe.example.yaml")
        cfg_path.write_text(example.read_text())
        console.print(f"[green]wrote[/] {cfg_path}")
    for d in created:
        console.print(f"[green]created[/] {d}")
    console.print(f"Pipeline root: [bold]{settings.root}[/]")
    console.print(
        f"Drop tracks into [bold]{paths.legacy_inbox}[/] or run "
        "[bold]djpipe audit --source <folder>[/]"
    )


@app.command()
def doctor(config: ConfigOpt = None) -> None:
    """Check external tools, the pipeline tree, and the local LLM."""
    from djpipe.audio import mastering
    from djpipe.llm.client import OllamaClient

    settings = load_config(config)
    t = Table("check", "status", "detail")

    def row(name: str, ok: bool | None, detail: str) -> None:
        mark = {True: "[green]ok[/]", False: "[red]missing[/]", None: "[yellow]optional[/]"}[ok]
        t.add_row(name, mark, detail)

    row("ffmpeg", bool(tools.which("ffmpeg")), tools.which("ffmpeg") or "brew install ffmpeg")
    row("ffprobe", bool(tools.which("ffprobe")), tools.which("ffprobe") or "brew install ffmpeg")
    row(
        "fpcalc (chromaprint)",
        True if tools.which("fpcalc") else None,
        tools.which("fpcalc") or "brew install chromaprint  (better dedupe)",
    )
    row(
        "matchering",
        True if mastering.available() else None,
        "installed" if mastering.available() else "uv pip install 'djpipe\\[master]'",
    )
    row("pipeline root", settings.root.exists(), str(settings.root))

    with OllamaClient(settings.llm) as c:
        v = c.version()
        row(
            "ollama server",
            bool(v),
            f"v{v} at {settings.llm.host}" if v else "start the Ollama app or `ollama serve`",
        )
        if v:
            has = c.has_model()
            row(f"model {settings.llm.model}", has, "ready" if has else "djpipe llm setup")
    console.print(t)


@app.command()
def ingest(
    source: Annotated[
        list[Path] | None,
        typer.Option("--source", "-s", help="Folder(s) to gather from. Default: ingest.sources"),
    ] = None,
    apply: Annotated[
        bool, typer.Option("--apply", help="Copy the tracks. Without it: plan + manifest only.")
    ] = False,
    show_ignored: Annotated[
        bool, typer.Option("--show-ignored", help="Also list folders with no DJ tracks.")
    ] = False,
    config: ConfigOpt = None,
) -> None:
    """Step 0: gather DJ tracks (not sample packs) from your folders into 00_Legacy_Inbox."""
    from djpipe.pipeline.ingest import collapse_folders, run_ingest

    settings = load_config(config)
    with Progress(
        TextColumn("[bold]{task.description}"), BarColumn(), MofNCompleteColumn(), console=console
    ) as bar:
        tasks: dict[str, int] = {}

        def progress(stage: str, done: int, total: int) -> None:
            if stage not in tasks:
                tasks[stage] = bar.add_task(stage, total=total)
            bar.update(tasks[stage], completed=done, total=total)

        result = run_ingest(settings, source, apply_changes=apply, progress=progress)

    t = Table("folder", "DJ tracks", "in inbox", "size", "left alone", "originals")
    for name, f in collapse_folders(result.folders).items():
        if not f.tracks and not show_ignored:
            continue
        mark = "[green]all copied[/]" if f.all_tracks_ingested else ""
        if not f.tracks:
            mark = "[dim]no tracks[/]"
        t.add_row(
            name, str(f.tracks), str(f.done), f"{f.track_bytes / 1e9:.2f} GB", str(f.other), mark
        )
    console.print(t)
    console.print("  ".join(f"{k}: [bold]{v}[/]" for k, v in sorted(result.counts.items())))
    console.print(f"Manifest: [bold]{result.manifest_path}[/]")
    if not apply:
        console.print(
            f"[yellow]Dry run[/]: would copy {result.counts.get('planned', 0)} tracks "
            f"({result.bytes_to_copy / 1e9:.1f} GB, before removing identical files). "
            "Re-run with --apply."
        )
    else:
        console.print(
            "'all copied' folders have every DJ track verified in the inbox; "
            "'left alone' files (samples, short clips) were not copied."
        )
        from djpipe.library import store

        conn = store.connect(PipelinePaths(settings.root).catalog_db)
        added = store.sync_from_ingest(conn)
        conn.close()
        console.print(f"Library: {added} new tracks. Browse them with [bold]djpipe serve[/].")


@app.command()
def report(config: ConfigOpt = None) -> None:
    """Sum up the library: grades, problems, duplicates; writes playlists + replace list."""
    from djpipe.library import report as rep
    from djpipe.library import store

    settings = load_config(config)
    paths = PipelinePaths(settings.root)
    conn = store.connect(paths.catalog_db)
    r = rep.run(conn, paths.exports, settings.grading)
    conn.close()
    console.print(r.files["report"].read_text(encoding="utf-8"))
    console.print(f"Written to [bold]{paths.exports}[/]")


@app.command()
def production(
    folders: Annotated[
        list[Path], typer.Argument(help="Project / sample folders (or note files) to bring over")
    ],
    apply: Annotated[bool, typer.Option("--apply", help="Copy. Without it: plan only.")] = False,
    config: ConfigOpt = None,
) -> None:
    """Copy production material (DAW projects, sample packs, notes) into 06_Production,
    whole folders with structure intact. Hash-verified; the source is never changed."""
    from djpipe.pipeline import production as prod

    settings = load_config(config)
    missing = [f for f in folders if not f.expanduser().exists()]
    if missing:
        raise typer.BadParameter(f"not found (drive not mounted?): {missing[0]}")
    with Progress(
        TextColumn("[bold]copy"), BarColumn(), MofNCompleteColumn(), console=console
    ) as bar:
        task = bar.add_task("copy", total=None)
        result = prod.run(
            settings, folders, apply, lambda d, n: bar.update(task, completed=d, total=n)
        )
    for path, why in result.skipped:
        console.print(f"[dim]skip[/] {path.name}: {why}")
    dest = PipelinePaths(settings.root).production
    if not apply:
        console.print(
            f"[yellow]Dry run[/]: would copy {len(result.files)} files "
            f"({result.bytes / 1e9:.2f} GB) into {dest}. Re-run with --apply."
        )
        return
    console.print(
        f"copied: [bold]{result.copied}[/]  already there: {result.already}  "
        f"errors: [bold red]{len(result.errors)}[/]  →  {dest}"
    )
    for path, err in result.errors[:20]:
        console.print(f"[red]error[/] {path}: {err}")


@app.command()
def quality(
    limit: Annotated[
        int | None, typer.Option("--limit", "-n", help="Only the next N tracks (trial runs).")
    ] = None,
    force: Annotated[
        bool, typer.Option("--force", help="Re-analyse tracks that were already checked.")
    ] = False,
    workers: Annotated[int | None, typer.Option("--workers", "-w")] = None,
    config: ConfigOpt = None,
) -> None:
    """Grade library tracks for club play and for recorded sets (YouTube / Mixcloud)."""
    import time

    from djpipe.pipeline.quality_run import run_quality

    settings = load_config(config)
    if workers:
        settings.analysis.workers = workers
    for missing in ("ffmpeg", "ffprobe"):
        if not tools.which(missing):
            console.print(f"[red]{missing} not found.[/] brew install ffmpeg")
            raise typer.Exit(1)

    t0 = time.monotonic()
    with Progress(
        TextColumn("[bold]analysing"),
        BarColumn(),
        MofNCompleteColumn(),
        TimeRemainingColumn(),
        TextColumn("[dim]{task.fields[current]}"),
        console=console,
    ) as bar:
        task = bar.add_task("quality", total=None, current="")

        def progress(done: int, total: int, label: str) -> None:
            bar.update(task, completed=done, total=total, current=label[:50])

        try:
            res = run_quality(settings, limit=limit, force=force, progress=progress)
        except KeyboardInterrupt:
            console.print("[yellow]Stopped.[/] Finished tracks are saved; re-run to continue.")
            raise typer.Exit(130) from None

    done = res.analysed + res.cached + res.failed
    console.print(
        f"Checked {done} tracks in {time.monotonic() - t0:.0f}s "
        f"({res.analysed} analysed, {res.cached} from the audit cache, {res.failed} failed)."
    )
    if not res.club:
        return
    labels = {"A": "Club-ready", "B": "Good", "C": "Use with care", "D": "Replace"}
    t = Table("grade", "club", "sets (YouTube / Mixcloud)", title="Whole library")
    for g in "ABCD":
        t.add_row(f"{g}  {labels[g]}", str(res.club.get(g, 0)), str(res.sets.get(g, 0)))
    console.print(t)
    if res.issues:
        i = Table("issue", "tracks", title="Most common problems")
        for code, n in res.issues.most_common(8):
            i.add_row(code.replace("_", " "), str(n))
        console.print(i)
    console.print("See every track's grade and fixes in the app: [bold]djpipe serve[/]")


@app.command()
def serve(
    port: Annotated[int, typer.Option("--port", "-p")] = 8765,
    open_browser: Annotated[bool, typer.Option("--open/--no-open")] = True,
    quiet: Annotated[
        bool, typer.Option("--quiet", "-q", help="Hide the per-request log lines.")
    ] = False,
    worker: Annotated[
        bool, typer.Option("--worker/--no-worker", help="Also run a worker for heavy jobs.")
    ] = True,
    config: ConfigOpt = None,
) -> None:
    """Open the library web app (http://127.0.0.1:8765): browse, play, tag, see each track's trail."""
    import atexit
    import subprocess
    import sys
    import threading
    import webbrowser

    import uvicorn

    from djpipe.api.app import create_app

    settings = load_config(config)
    dist = Path(__file__).resolve().parents[2] / "client" / "dist"
    with console.status("Syncing library (first run reads every file's tags)..."):
        api = create_app(settings, client_dist=dist)
    url = f"http://127.0.0.1:{port}"
    if not (dist / "index.html").is_file():
        console.print(
            "[yellow]client not built[/]: run [bold]npm install && npm run build[/] in client/, "
            "or [bold]npm run dev[/] there for live reload (proxies /api to this server)."
        )
    if worker:  # its own process: heavy audio work never blocks the API
        cmd = [sys.executable, "-m", "djpipe.cli", "worker"]
        if config:
            cmd += ["--config", str(config)]
        proc = subprocess.Popen(cmd)
        atexit.register(proc.terminate)
        console.print(f"Worker started (pid {proc.pid}) for beatgrids, previews and fixes.")
    console.print(f"Library at [bold]{url}[/]  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(api, host="127.0.0.1", port=port, log_level="warning" if quiet else "info")


@app.command("worker")
def worker_cmd(config: ConfigOpt = None) -> None:
    """Run the job worker on its own (beatgrids, previews, fixes, restores). `serve` starts one."""
    import logging

    from djpipe.worker.runner import run_forever

    logging.basicConfig(level=logging.INFO, format="%(asctime)s worker  %(message)s",
                        datefmt="%H:%M:%S")  # fmt: skip
    with contextlib.suppress(KeyboardInterrupt):
        run_forever(load_config(config))


@app.command()
def crates(
    sound: Annotated[bool, typer.Option("--sound/--no-sound",
                                        help="Measure how tracks sound first (resumable).")] = True,
    force: Annotated[bool, typer.Option("--force", help="Re-measure every track's sound.")] = False,
    limit: Annotated[int | None, typer.Option("--limit", "-n", help="Measure only N tracks.")] = None,
    workers: Annotated[int, typer.Option("--workers", "-w")] = 4,
    config: ConfigOpt = None,
) -> None:
    """Sort the library into crates for sets: Club Pop (Bollywood/Hindi/Punjabi/English,
    remix/original), House (Sundowner/Early Night + style), Techno (Early Night/Peak Time),
    Trance, Other. Crates you set in the app are never changed."""
    from djpipe.pipeline import crates as crates_run

    settings = load_config(config)
    if sound:
        with Progress(TextColumn("[bold]sound"), BarColumn(), MofNCompleteColumn(),
                      console=console) as bar:
            task = bar.add_task("sound", total=None)

            def tick(done: int, total: int) -> None:
                bar.update(task, completed=done, total=total)

            st = crates_run.run_vibe(settings, force=force, progress=tick, workers=workers,
                                     limit=limit)
        console.print(f"sound measured: {st['measured']}  failed: {st['failed']}")
    res = crates_run.sort_all(settings)
    d = res.to_dict()
    console.print(f"[bold]{d['total']} tracks sorted[/bold]")
    for fam, n in sorted(d["by_family"].items(), key=lambda x: -x[1]):
        console.print(f"  {fam:<10} {n}")
    console.print("placed by: " + ", ".join(f"{k} {v}" for k, v in d["by_source"].items()))
    if d["energy_model"]:
        em = d["energy_model"]
        console.print(f"energy from sound vs Mixed In Key: r={em['r']}  "
                      f"typical miss ±{em['mae']} on {em['n']} tracks")
    for name, acc in (("crate", d["sound_family_accuracy"]),
                      ("house style", d["house_style_accuracy"])):
        if acc:
            console.print(f"sound -> {name}: right {acc['all']:.0%} overall, "
                          f"{(acc['when_used'] or 0):.0%} when the neighbours agree "
                          f"({acc['coverage']:.0%} of tracks)")


@app.command()
def grid(
    limit: Annotated[int | None, typer.Option("--limit", "-n", help="Only N tracks.")] = None,
    force: Annotated[bool, typer.Option("--force", help="Re-analyse every track.")] = False,
    workers: Annotated[int, typer.Option("--workers", "-w")] = 4,
    config: ConfigOpt = None,
) -> None:
    """Beatgrid check for the whole library: finds off-grid tracks (live drums, tempo drift,
    pitched copies). Results show in the app's Beatgrid tab and the 'Off grid' filter."""
    from collections import Counter
    from concurrent.futures import ProcessPoolExecutor, as_completed

    from djpipe.audio import gridmap
    from djpipe.library import edits, store

    settings = load_config(config)
    conn = store.connect(PipelinePaths(settings.root).catalog_db)
    edits.ensure(conn)
    done = {r[0]: r[1] for r in conn.execute("SELECT track_id, file_size FROM lib_grid")}
    todo = [
        (r[0], Path(r[1]), r[2])
        for r in conn.execute("SELECT id, path, bpm FROM lib_tracks WHERE kind = 'track'")
        if force or r[0] not in done
    ]
    todo = [t for t in todo if t[1].is_file()][: limit or None]
    verdicts: Counter = Counter()
    with (
        Progress(
            TextColumn("[bold]grid"), BarColumn(), MofNCompleteColumn(), console=console
        ) as bar,
        ProcessPoolExecutor(max_workers=workers) as pool,
    ):
        task = bar.add_task("grid", total=len(todo))
        futs = {pool.submit(gridmap.analyse, p, bpm): (tid, p) for tid, p, bpm in todo}
        for f in as_completed(futs):
            tid, p = futs[f]
            try:
                data = f.result()
                edits.save_grid(conn, tid, p.stat().st_size, data)
                verdicts[data.get("verdict") or "no beat"] += 1
            except Exception as e:  # one bad file must not stop the run
                verdicts["error"] += 1
                console.print(f"[red]error[/] {p.name}: {e}")
            bar.advance(task)
    conn.close()
    console.print("  ".join(f"{k}: [bold]{v}[/]" for k, v in verdicts.most_common()))


@app.command()
def audit(
    source: Annotated[
        list[Path] | None,
        typer.Option(
            "--source", "-s", help="Folder(s) to audit. Default: 00_Legacy_Inbox + 01_Raw_Downloads"
        ),
    ] = None,
    apply: Annotated[
        bool, typer.Option("--apply", help="Actually copy/move files. Without it: report only.")
    ] = False,
    move: Annotated[
        bool, typer.Option("--move", help="Move instead of copy (only with --apply).")
    ] = False,
    llm: Annotated[
        bool | None, typer.Option("--llm/--no-llm", help="Clean untagged names with the local LLM.")
    ] = None,
    workers: Annotated[int | None, typer.Option("--workers", "-w")] = None,
    limit: Annotated[
        int | None, typer.Option("--limit", "-n", help="Only the first N files (trial runs).")
    ] = None,
    config: ConfigOpt = None,
) -> None:
    """Phase 1: scan, dedupe, quality-gate and route your library. Non-destructive by default."""
    from djpipe.pipeline.audit import run_audit

    settings = load_config(config)
    if workers:
        settings.analysis.workers = workers
    if move:
        settings.routing.mode = "move"
    for missing in ("ffmpeg", "ffprobe"):
        if not tools.which(missing):
            console.print(f"[red]{missing} not found.[/] brew install ffmpeg")
            raise typer.Exit(1)

    with Progress(
        TextColumn("[bold]{task.description}"),
        BarColumn(),
        MofNCompleteColumn(),
        TimeRemainingColumn(),
        console=console,
    ) as bar:
        tasks: dict[str, int] = {}

        def progress(stage: str, done: int, total: int) -> None:
            if stage not in tasks:
                tasks[stage] = bar.add_task(stage, total=total)
            bar.update(tasks[stage], completed=done)

        result = run_audit(
            settings, source, apply_changes=apply, use_llm=llm, limit=limit, progress=progress
        )

    t = Table("result", "count")
    for k, v in sorted(result.summary.items()):
        t.add_row(k, str(v))
    for k, v in result.routing.items():
        t.add_row(f"files {k}", str(v))
    console.print(t)
    console.print(f"Report: [bold]{result.report_path}[/]")
    if not apply:
        console.print("[yellow]Dry run[/]: nothing was copied or moved. Re-run with --apply.")


@app.command()
def status(config: ConfigOpt = None) -> None:
    """Show catalog counts and folder sizes."""
    from djpipe.pipeline.catalog import Catalog

    settings = load_config(config)
    paths = PipelinePaths(settings.root)
    if not paths.catalog_db.exists():
        console.print("No catalog yet. Run [bold]djpipe audit[/].")
        raise typer.Exit()
    cat = Catalog(paths.catalog_db)
    t = Table("verdict", "tracks")
    for k, v in sorted(cat.counts().items(), key=lambda kv: str(kv[0])):
        t.add_row(str(k), str(v))
    cat.close()
    console.print(t)


@app.command("api-schema", hidden=True)
def api_schema() -> None:
    """Print the library API's OpenAPI schema (client/ generates its TypeScript types from it)."""
    import json

    from djpipe.api.app import create_app
    from djpipe.core.config import Settings

    print(json.dumps(create_app(Settings(), sync=False).openapi(), indent=1))


# ---------------------------------------------------------------- mik subcommands
def _lib(settings):
    from djpipe.library import store

    conn = store.connect(PipelinePaths(settings.root).catalog_db)
    store.sync_from_ingest(conn)
    return store, conn


@mik_app.command("import")
def mik_import(
    force: Annotated[bool, typer.Option("--force", help="Re-read every file.")] = False,
    config: ConfigOpt = None,
) -> None:
    """Read key / energy / cue points that Mixed In Key wrote into the inbox files."""
    settings = load_config(config)
    store, conn = _lib(settings)
    with Progress(TextColumn("[bold]reading tags"), BarColumn(), MofNCompleteColumn(),
                  console=console) as bar:  # fmt: skip
        task = bar.add_task("mik", total=None)
        stats = store.import_mik(
            conn, force=force, progress=lambda d, t: bar.update(task, completed=d, total=t)
        )
    total = conn.execute("SELECT COUNT(*) FROM lib_tracks").fetchone()[0]
    with_mik = conn.execute("SELECT COUNT(*) FROM lib_mik WHERE by_mik = 1").fetchone()[0]
    conn.close()
    console.print(
        f"Read {stats['read']} files ({stats['unchanged']} unchanged). "
        f"[bold]{with_mik}[/] of {total} tracks have Mixed In Key results"
        f" ({stats['new_results']} new this time)."
    )


@mik_app.command("todo")
def mik_todo(
    include_bad: Annotated[
        bool, typer.Option("--include-bad", help="Also list grade-D (replace) tracks.")
    ] = False,
    config: ConfigOpt = None,
) -> None:
    """Write a playlist of tracks Mixed In Key hasn't analysed yet, to drag into MIK."""
    settings = load_config(config)
    store, conn = _lib(settings)
    store.import_mik(conn)  # make sure "already analysed" is current
    todo = store.mik_todo(conn, () if include_bad else ("D",), settings.grading)
    conn.close()
    out = PipelinePaths(settings.root).exports / "mik_todo.m3u8"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("#EXTM3U\n" + "".join(f"{t['path']}\n" for t in todo), encoding="utf-8")
    console.print(f"[bold]{len(todo)}[/] tracks still need Mixed In Key → [bold]{out}[/]")
    if todo:
        console.print(
            "In Mixed In Key: drag that .m3u8 file (or the 00_Legacy_Inbox folder) into the window,\n"
            "let it finish, then run [bold]djpipe mik import[/]."
        )


@mik_app.command("analyse")
def mik_analyse(
    limit: Annotated[int | None, typer.Option("--limit", "-n", help="Only N tracks.")] = None,
    batch: Annotated[int, typer.Option("--batch", help="Files handed to MIK at once.")] = 20,
    include_bad: Annotated[
        bool, typer.Option("--include-bad", help="Also analyse grade-D (replace) tracks.")
    ] = False,
    config: ConfigOpt = None,
) -> None:
    """Let Mixed In Key analyse every inbox track it hasn't seen, hands-free (macOS)."""
    import time

    from djpipe.integrations import mixedinkey

    settings = load_config(config)
    try:
        app_path = mixedinkey.find_app()
    except mixedinkey.MikUnavailable as e:
        console.print(f"[red]{e}[/]")
        raise typer.Exit(1) from None
    store, conn = _lib(settings)
    store.import_mik(conn)
    todo = store.mik_todo(conn, () if include_bad else ("D",), settings.grading)
    # best quality first: those are the tracks you'll actually play
    order = {"A": 0, "B": 1, "C": 2, "D": 3}
    todo.sort(key=lambda t: order.get((t["quality"] or {}).get("club") or "", 4))
    if limit:
        todo = todo[:limit]
    if not todo:
        console.print("Nothing to do: every track has Mixed In Key results.")
        return
    console.print(
        f"Handing [bold]{len(todo)}[/] tracks to {app_path.name} in batches of {batch}. "
        "It writes key / energy / cues into the inbox copies. Ctrl+C stops after saving."
    )
    t0 = time.monotonic()
    with Progress(TextColumn("[bold]Mixed In Key"), BarColumn(), MofNCompleteColumn(),
                  TimeRemainingColumn(), TextColumn("[dim]{task.fields[current]}"),
                  console=console) as bar:  # fmt: skip
        task = bar.add_task("mik", total=len(todo), current="")

        def progress(done: int, total: int, p) -> None:
            bar.update(task, completed=done, current=p.name[:50] if p else "timed out")

        try:
            run = mixedinkey.analyse(
                [Path(t["path"]) for t in todo], batch=batch, progress=progress
            )
        except KeyboardInterrupt:
            run = None
            console.print("[yellow]Stopped.[/] Importing what's finished…")
    stats = store.import_mik(conn)
    conn.close()
    if run is not None:
        console.print(
            f"Done in {(time.monotonic() - t0) / 60:.1f} min: {len(run.done)} analysed, "
            f"{len(run.timed_out)} timed out (re-run to retry)."
        )
    console.print(f"Imported {stats['new_results']} new results into the library.")


# ---------------------------------------------------------------- llm subcommands
@llm_app.command("setup")
def llm_setup(
    model: Annotated[str | None, typer.Option(help="Override model name")] = None,
    config: ConfigOpt = None,
) -> None:
    """Verify Ollama is running and pull the configured model."""
    from djpipe.llm.client import OllamaClient

    settings = load_config(config)
    if model:
        settings.llm.model = model
    if not shutil.which("ollama"):
        console.print("[red]Ollama not installed.[/] brew install --cask ollama  (or ollama.com)")
        raise typer.Exit(1)
    with OllamaClient(settings.llm) as c:
        if not c.version():
            console.print("[red]Ollama server not running.[/] Run: open -a Ollama")
            raise typer.Exit(1)
        if c.has_model():
            console.print(f"[green]{settings.llm.model} already installed[/]")
            return
        with Progress(TextColumn("{task.description}"), BarColumn(), console=console) as bar:
            task = bar.add_task(f"pulling {settings.llm.model}", total=None)
            for ev in c.pull():
                bar.update(
                    task,
                    description=ev.get("status", ""),
                    total=ev.get("total"),
                    completed=ev.get("completed"),
                )
    console.print(f"[green]{settings.llm.model} ready[/]")


@llm_app.command("test")
def llm_test(
    name: Annotated[
        str, typer.Argument(help="A messy filename to parse")
    ] = "03. Artbat_-_Horizon_(Extended Mix)_[www.freedjmusic.net]_320kbps",
    config: ConfigOpt = None,
) -> None:
    """Round-trip a structured-output request through the local model."""
    import time

    from djpipe.llm.client import OllamaClient
    from djpipe.llm.tasks import parse_track_name

    settings = load_config(config)
    with OllamaClient(settings.llm) as c:
        t0 = time.perf_counter()
        parsed = parse_track_name(c, name)
        dt = time.perf_counter() - t0
    console.print_json(parsed.model_dump_json())
    console.print(f"[dim]{settings.llm.model} - {dt:.1f}s[/]")


if __name__ == "__main__":
    app()


@rec_app.command("import")
def recordings_import(
    source: Annotated[
        Path | None,
        typer.Option("--from", help="Folder to import (default: 08_Recordings/Voice Memos)."),
    ] = None,
    analyse: Annotated[bool, typer.Option(help="Measure the new recordings afterwards.")] = True,
    config: ConfigOpt = None,
) -> None:
    """Copy new voice memos into 08_Recordings/Library, one copy each. Safe to re-run:
    files already imported, re-encoded copies and older edits are skipped (and remembered)."""
    from djpipe.pipeline import recordings as recp

    settings = load_config(config)
    with Progress(TextColumn("[bold]{task.description}"), BarColumn(), MofNCompleteColumn(),
                  console=console) as bar:  # fmt: skip
        task = bar.add_task("import", total=None)
        r = recp.import_folder(
            settings, source, lambda d, n: bar.update(task, completed=d, total=n)
        )
    console.print(
        f"new: [bold green]{len(r.new)}[/]  updated (edited in Voice Memos): {len(r.updated)}  "
        f"already in library: {r.already}  copies skipped: [bold]{len(r.copies)}[/]  "
        f"errors: [bold red]{len(r.errors)}[/]"
    )
    for p, why in r.copies[:20]:
        console.print(f"[dim]copy[/] {p.name}: {why.replace('_', ' ')}")
    for p, err in r.errors[:20]:
        console.print(f"[red]error[/] {p.name}: {err}")
    if analyse:
        recordings_analyse(force=False, config=config)


@rec_app.command("analyse")
def recordings_analyse(
    force: Annotated[bool, typer.Option("--force", help="Measure everything again.")] = False,
    config: ConfigOpt = None,
) -> None:
    """Measure recordings: clipping, background noise, hum, rumble, level, key and tempo."""
    from djpipe.library import recordings as rec
    from djpipe.library import store
    from djpipe.pipeline import recordings as recp

    settings = load_config(config)
    with Progress(TextColumn("[bold]{task.description}"), BarColumn(), MofNCompleteColumn(),
                  console=console) as bar:  # fmt: skip
        task = bar.add_task("analyse", total=None)
        n = recp.analyse_pending(
            settings, force, lambda d, t: bar.update(task, completed=d, total=t)
        )
    conn = store.connect(PipelinePaths(settings.root).catalog_db)
    items = rec.items(conn)
    conn.close()
    counts: dict[str, int] = {}
    for it in items:
        v = (it["assessment"] or {}).get("verdict", "unknown")
        counts[v] = counts.get(v, 0) + 1
    console.print(f"measured {n}. Library: {len(items)} recordings  " + "  ".join(
        f"{rec.VERDICT_LABEL[k]}: [bold]{v}[/]" for k, v in sorted(counts.items())))  # fmt: skip
