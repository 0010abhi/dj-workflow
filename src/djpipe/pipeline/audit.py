"""Phase 1 orchestrator: scan -> analyse (cached, parallel) -> enrich -> gate -> dedupe -> route -> report."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from djpipe.core.config import Settings
from djpipe.core.models import TrackRecord, Verdict
from djpipe.core.paths import PipelinePaths
from djpipe.library import dedupe, scanner
from djpipe.pipeline import gate, report, router
from djpipe.pipeline.analyze import analyse_file, new_record
from djpipe.pipeline.catalog import Catalog

log = logging.getLogger(__name__)

Progress = Callable[[str, int, int], None]  # (stage, done, total)


@dataclass
class AuditResult:
    records: list[TrackRecord]
    summary: dict[str, int]
    report_path: Path
    routing: dict[str, int] = field(default_factory=dict)


def _noop(stage: str, done: int, total: int) -> None:
    pass


def enrich_with_llm(records: list[TrackRecord], settings: Settings, progress: Progress) -> int:
    """Use the local LLM to clean artist/title for files whose tags were missing."""
    from djpipe.llm.client import LLMError, OllamaClient
    from djpipe.llm.tasks import display_title, parse_track_name

    todo = [r for r in records if r.meta.meta_source == "filename" and r.verdict != Verdict.ERROR]
    if not todo:
        return 0
    done = 0
    with OllamaClient(settings.llm) as client:
        if not client.version():
            log.warning("LLM enrichment skipped: Ollama not reachable at %s", settings.llm.host)
            return 0
        for i, r in enumerate(todo, 1):
            try:
                parsed = parse_track_name(client, r.path.stem)
                r.meta.artist = parsed.artist or r.meta.artist
                r.meta.title = display_title(parsed)
                r.meta.meta_source = "llm"
                done += 1
            except LLMError as e:
                log.warning("LLM could not parse %s: %s", r.path.name, e)
            progress("llm", i, len(todo))
    return done


def run_audit(
    settings: Settings,
    sources: list[Path] | None = None,
    apply_changes: bool = False,
    use_llm: bool | None = None,
    limit: int | None = None,
    progress: Progress = _noop,
) -> AuditResult:
    paths = PipelinePaths(settings.root)
    paths.ensure()
    sources = sources or [paths.legacy_inbox, paths.raw_downloads]

    files = list(scanner.iter_audio_files(sources, settings.scan.extensions))
    if limit:
        files = files[:limit]

    catalog = Catalog(paths.catalog_db)
    run_id = catalog.start_run(sources, apply_changes)
    try:
        records: list[TrackRecord] = []
        pending: list[Path] = []
        for f in files:
            cached = catalog.cached(new_record(f))
            if cached:
                records.append(cached)
            else:
                pending.append(f)
        log.info("%d files found, %d cached, %d to analyse", len(files), len(records), len(pending))

        total, done = len(pending), 0
        workers = min(settings.analysis.workers, max(1, total))
        if workers == 1:
            for f in pending:
                records.append(analyse_file(f, settings))
                done += 1
                progress("analyse", done, total)
        elif total:
            with ProcessPoolExecutor(max_workers=workers) as pool:
                futures = {pool.submit(analyse_file, f, settings): f for f in pending}
                for fut in as_completed(futures):
                    records.append(fut.result())
                    done += 1
                    progress("analyse", done, total)

        # Persist raw measurements before decisions, so a crash later doesn't lose the work
        catalog.upsert(records)

        if use_llm if use_llm is not None else settings.llm.enabled:
            enrich_with_llm(records, settings, progress)

        for r in records:
            gate.evaluate(r, settings.quality)
        dedupe.resolve(records, settings.dedupe)
        router.plan(records, paths, settings)

        routing: dict[str, int] = {}
        if apply_changes:
            routing = router.apply(records, paths, settings)

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_path = report.write_csv(records, paths.exports / f"audit_report_{stamp}.csv")
        report.write_csv(records, paths.exports / "audit_report.csv")  # latest, stable name

        summary = report.summarise(records)
        catalog.upsert(records)
        catalog.finish_run(run_id, json.dumps({**summary, **routing}))
        return AuditResult(records, summary, report_path, routing)
    finally:
        catalog.close()
