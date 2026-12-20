---
title: How this pipeline works
summary: The steps from scattered downloads to a clean, graded, set-ready library, and which ones are optional.
order: 1
icon: 🧭
---
# How this pipeline works

The pipeline turns music scattered over Downloads folders and old drives into **one clean library** you can trust in a club. Each step is safe: files are **copied** (never moved) and checked byte by byte, and any file the app corrects keeps its original in an **archive** until you delete it.

## The steps

| # | Step | Command | What it does | Needed? |
|---|------|---------|--------------|---------|
| 1 | **Gather** | `djpipe ingest -s <folder>` then `--apply` | Finds DJ tracks (not sample packs, stems or short clips), copies them into `00_Legacy_Inbox`, skips identical files | Yes |
| 2 | **Production** | `djpipe production <folder> --apply` | Copies DAW projects, sample folders and notes into `06_Production`, structure intact | Optional |
| 3 | **Quality check** | `djpipe quality` | Measures every track (real high end, bitrate, loudness, peaks, clipping, bass phase, edges) and gives a **Club** and a **Sets** grade, A–D | Yes |
| 4 | **Report** | `djpipe report` | Summary + `club_ready.m3u8`, `needs_review.m3u8`, `replace_list.csv` in `05_Exports` | Recommended |
| 5 | **Curate** (app) | `djpipe serve` | Review duplicates and variants, tag, rate, colour | Yes |
| 6 | **Beatgrid & fixes** (app) | Track → *Beatgrid* / *Fix* tabs | Check the grid, correct it, align the audio, fix loudness | Per track |
| 7 | **Keys & energy** | `djpipe mik analyse` | Hands tracks to Mixed In Key and reads key, energy and cue points back | **Optional** |

## Without Mixed In Key

Mixed In Key is a paid app, and the pipeline does not need it. Turn it off in `djpipe.yaml`:

```yaml
mik:
  enabled: false
```

Then:

- keys come from the files' own tags (most stores and DJ pools tag them) and from Rekordbox's own analysis later;
- the Energy column and the Mixed In Key panels are hidden;
- everything else (gathering, quality, duplicates, beatgrids, fixes, reports) works the same.

## Folders

| Folder | Holds |
|---|---|
| `00_Legacy_Inbox/` | Your gathered DJ tracks (one subfolder per source) |
| `05_Exports/` | Reports, playlists, manifests |
| `06_Production/` | Projects, samples, course notes |
| `07_Archive/` | Originals replaced by a corrected file, by date. Delete when sure. |
| `.djpipe/catalog.db` | The library: tags, grades, grids, history |

## How the app is built

- **API** (`djpipe serve`, port 8765): reads and writes the library and queues work. It stays light.
- **Worker**: a separate process that does the heavy audio work (beatgrids, previews, fixes). `djpipe serve` starts one for you; `djpipe worker` runs one on its own.
- **Knowledge base**: these articles. The same text is meant for the AI assistant layer to read, so you and it work from the same rules.
