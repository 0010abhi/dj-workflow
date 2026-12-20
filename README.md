# djpipe — Autonomous Local-First DJ Pipeline

Implements the [Vision & PRD v2.0](docs/PRD_v2.pdf). Current status: **Phase 1 — library audit,
dedupe & quality gate**, plus the local LLM layer (Ollama `qwen2.5:7b`).

## Setup (macOS, Intel or Apple Silicon)

```bash
brew install ffmpeg chromaprint        # chromaprint (fpcalc) is optional, improves dedupe
uv venv --python 3.12 && uv pip install -e ".[dev]"
# optional reference mastering:  uv pip install -e ".[master]"

open -a Ollama                          # start the local LLM server
.venv/bin/djpipe llm setup              # pulls qwen2.5:7b (~4.7 GB)
.venv/bin/djpipe init                   # creates ~/Music/DJ_Pipeline + djpipe.yaml
.venv/bin/djpipe doctor                 # checks everything
```

Install as a global command instead: `uv tool install -e .` → `djpipe ...`

## Step by step

**How to run and test every step (CLI, API, client): [docs/RUNBOOK.md](docs/RUNBOOK.md).**

```bash
djpipe ingest            # dry run: find DJ tracks (not sample packs) in ingest.sources
djpipe ingest --apply    # copy them into 00_Legacy_Inbox (verified, deduped, originals untouched)
djpipe serve             # library app at http://127.0.0.1:8765: browse, play, tag, origin, activity
```

The library app is `client/` (React + Vite) on top of the library API in `src/djpipe/api/`
(FastAPI, its own process; it never imports the audio or agent layers).

## Phase 1 usage

```bash
djpipe audit --source ~/Music/SomeFolder --limit 20   # dry run: analyse + CSV report only
djpipe audit --source ~/Music/SomeFolder --apply      # copy into the pipeline folders
djpipe audit --apply --move                           # move (from 00_Legacy_Inbox)
djpipe audit --llm                                    # clean untagged filenames with qwen2.5
djpipe status
```

Nothing is ever deleted. Default mode is **copy**; your source library is untouched.

| Check | How | Routes to |
|---|---|---|
| Fake 320 / transcode | long-term FFT spectrum, ceiling < 17 kHz | `04_Master_Crate/Quarantine_LowQuality/` |
| Clipping | flat-topped full-scale runs > 0.2% | Quarantine |
| Beatgrid drift | robust spread of 64-beat windowed tempo > 0.15 BPM (if grid coverage ≥ 60%) | copy → `02_Needs_Ableton/` |
| Loudness | ffmpeg `ebur128` < -13 LUFS | flagged / auto-master (matchering) |
| Duplicates | sha1, artist+title+duration, chromaprint | best copy kept; rest → `99_Duplicates_Archive/` (move mode) |
| Pass | — | `03_Ready_For_MIK/` |

Report: `05_Exports/audit_report.csv`. Analysis is cached in `.djpipe/catalog.db`, so re-runs
only analyse new/changed files and threshold changes in `djpipe.yaml` apply instantly.

## Layout

```
src/djpipe/
  core/      config (YAML → pydantic), PRD folder tree, models, tool discovery
  library/   scanner, ffprobe metadata, chromaprint, dedupe
  audio/     ffmpeg decoder, spectral ceiling + clipping, beatgrid, loudness, mastering
  pipeline/  analyse → gate → dedupe → route → report, SQLite catalog, orchestrator
  llm/       raw Ollama client (schema-constrained JSON + self-correcting retries), tasks
  agents/    Phase 2+: LangGraph agents that use the modules above as tools
  cli.py     `djpipe` entrypoint
deploy/      launchd job for nightly batch audits (./deploy/install_launchd.sh)
.github/     CI: lint + tests
tests/       synthetic-audio unit tests
```

## Development

```bash
.venv/bin/pytest            # ffmpeg/ollama-dependent tests skip if unavailable
.venv/bin/ruff check src tests
```
