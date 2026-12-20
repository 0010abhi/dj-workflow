# djpipe runbook: how to run and test each step

A living document: every step we build gets its "how to run it" and "how to check it" here,
at each layer: **CLI**, **API** (curl / browser docs), **client** (the React app), and
**automated tests**.

```
client/  (React, :5173 dev / :8765 built)  ──HTTP──▶  djpipe serve  (FastAPI, :8765)
                                                          │ reads/writes
CLI: djpipe ingest / audit / ...  ──────────────────▶  ~/Music/DJ_Pipeline/.djpipe/catalog.db
agents (Phase 2, own worker process)  ──────────────▶  (same DB: jobs + results + activity)
```

All commands run from the repo root unless they say `cd client`. Activate the venv once per
terminal (`source .venv/bin/activate`) or prefix commands with `.venv/bin/`.

---

## 0. One-time setup

```bash
uv venv --python 3.12 && uv pip install -e ".[dev]"   # Python side (API included)
cd client && npm install && npm run build && cd ..   # React app
djpipe init                                           # pipeline folders + djpipe.yaml
djpipe doctor                                         # ffmpeg, ffprobe, ollama, ...
```

Your config: `~/Music/DJ_Pipeline/djpipe.yaml`. Folder sources for step 1 are under `ingest:`.

---

## 1. Ingest: gather DJ tracks into `00_Legacy_Inbox`

Copies (never moves) tracks from `ingest.sources`; leaves sample packs, stems, short clips and
broken files where they are. Re-runs only handle new/changed files.

### CLI

```bash
djpipe ingest                      # dry run: table by folder + manifest, copies nothing
djpipe ingest --show-ignored       # also list folders with no DJ tracks
djpipe ingest -s ~/Downloads/NewStuff   # just one folder (instead of ingest.sources)
djpipe ingest --apply              # copy, verify each copy by hash, skip identical files
```

**Check it worked**

- The table's `originals` column says **all copied** for a folder once every DJ track from it
  is verified in the inbox. "left alone" files (samples, short clips) were *not* copied:
  look at them before deleting a whole folder.
- Manifest of every file and every decision:
  `~/Music/DJ_Pipeline/05_Exports/ingest_manifest.csv`
  (columns: status, kind, reason, minutes, source_path, inbox_path, sha1).
  Open it in Numbers/Excel and filter `status`:
  `copied` / `duplicate` (safe: content is in the inbox) · `ignored` (see `reason`) · `error`.
- Nothing half-copied: `find ~/Music/DJ_Pipeline/00_Legacy_Inbox -name '*.part'` prints nothing.

**Tune it**: wrong folder picked up → add a glob to `ingest.exclude` in djpipe.yaml
(e.g. `"*pixabay*"`). New download folder → add it to `ingest.sources`.

**Known leftovers** (from the first run, Dec 2026): 33 files in `dj-music` are broken
YouTube-converter rips (M4A inside `.mp3`). They're `ignored` with that reason in the manifest:
re-download proper copies.

### Automated tests

```bash
.venv/bin/pytest tests/test_ingest.py -q
```

Covers: track vs sample/stem/loop rules, dry run copies nothing, verified copy, dedupe,
re-runs, Finder-locked files, pipeline root not re-ingested.

---

## 2. Library app: browse, play, tag, see where each track came from

### Start it

```bash
djpipe serve                       # API + built client at http://127.0.0.1:8765 (opens browser)
djpipe serve --no-open -p 9000     # other port, no browser
djpipe serve -q                    # without the per-request log lines
```

The terminal shows one line per request (e.g. `POST /api/tracks/12/tags 200`), so you can
watch exactly what the client does. Stop with Ctrl+C. "Address already in use" means another
copy is running: `lsof -nP -iTCP:8765 -sTCP:LISTEN` shows it.

On start it syncs the library from the ingest results (first time reads every file's tags,
~20 s for 2.5k tracks). After `djpipe ingest --apply` the sync runs automatically.

**Developing the client** (live reload): keep `djpipe serve --no-open` running, then

```bash
cd client && npm run dev           # http://localhost:5173, proxies /api to :8765
```

### API (no client needed)

Interactive docs, try every endpoint in the browser: **http://127.0.0.1:8765/api/docs**

```bash
API=http://127.0.0.1:8765/api
curl -s $API/library | jq '.tracks | length'                  # all tracks + tags + origins
curl -s $API/library | jq '.tracks[0] | {id, artist, title, origins}'
curl -s $API/tracks/1 | jq                                    # one track
curl -s $API/tracks/1/events | jq '.[].summary'               # its activity trail
curl -s "$API/events?limit=20" | jq '.[] | [.actor, .summary]'  # library-wide feed

# tag / edit (each call adds an activity entry)
curl -s -X POST $API/tracks/1/tags -H 'content-type: application/json' \
     -d '{"category":"Vibe","tag":"Peak Time"}' | jq .tags
curl -s -X DELETE "$API/tracks/1/tags?category=Vibe&tag=Peak%20Time" | jq .tags
curl -s -X PATCH $API/tracks/1 -H 'content-type: application/json' \
     -d '{"genre":"Melodic House","rating":4,"color":"blue"}' | jq '{genre,rating,color}'
curl -s -X POST $API/tags/bulk -H 'content-type: application/json' \
     -d '{"track_ids":[1,2,3],"category":"Situation","tag":"Warm-up"}' | jq '.tracks | length'

# audio streaming with seeking (expect 206 and 1000 bytes)
curl -s -o /dev/null -w '%{http_code} %{size_download}\n' -H 'Range: bytes=0-999' $API/tracks/1/audio
curl -s -X POST $API/sync                                     # pick up new ingests
```

Validation is enforced by the FastAPI models (`src/djpipe/api/schemas.py`): e.g. rating 9 or
color "beige" → HTTP 422 with the reason.

### Client: manual check-list

| Do this | Expect |
|---|---|
| Open http://127.0.0.1:8765 | Track table with the total count in the header |
| Click a folder in **Source Folders** | Only tracks that came from there; path shown under the title |
| Click a track | Right panel: cover, rating, colors, tag editor, fields |
| Type a tag under **Vibe**, Enter | Chip appears; tag shows in sidebar **My Tags** with a count; **Untagged** drops by 1 |
| Click a star / a color dot | Saved; click the same star again to clear |
| Edit Genre, Enter | Saved; **Activity** tab shows "Set genre to …" |
| **Origin** tab | Inbox path + every original location (copied / identical copies) |
| Double-click a row, or Enter | Plays; Space pauses; seek bar works |
| ⌘-click / Shift-click several rows | Bulk bar: add/remove one tag on all of them |
| Sidebar **Activity** | Feed of pipeline (blue) and your (green) events; click one to jump to the track |
| Stop the server, reload | "Could not reach the library API" with how to start it |

Where it's stored: tags, ratings, colors and edits live in the library tables of
`catalog.db` (`lib_tracks`, `lib_tags`, `lib_events`). They are **not** written into the audio
files yet. The Rekordbox export step will map them: rating → Rating, color → Colour,
comment → Comments, genre → Genre, My Tags (category/tag) → My Tag.

Peek at the DB directly:

```bash
sqlite3 ~/Music/DJ_Pipeline/.djpipe/catalog.db \
  "select category, tag, count(*) from lib_tags group by 1,2;"
sqlite3 ~/Music/DJ_Pipeline/.djpipe/catalog.db \
  "select datetime(ts,'unixepoch','localtime'), actor, summary from lib_events order by ts desc limit 10;"
```

### Automated tests

```bash
.venv/bin/pytest tests/test_api.py -q      # API + store (sync, tags, edits, trail, audio Range)
cd client && npm run build                 # type-check + build the client
```

`test_api_layer_stays_light` guards the layering: the API must not import audio analysis,
the LLM client or the agent layer.

### When you change the API models

```bash
cd client && npm run gen:api               # schemas.py -> openapi.json -> src/api/schema.d.ts
npm run build                              # TypeScript now flags any client code that broke
```

CI fails if `client/openapi.json` is out of date with the Python models.

---

## 3. Audit (quality gate, dedupe, routing): Phase 1, existing

```bash
djpipe audit --limit 20                    # dry run on the inbox: report only
djpipe audit --apply                       # copy into 02_/03_/04_ folders
djpipe status
```

Report: `~/Music/DJ_Pipeline/05_Exports/audit_report.csv`. *(Library-app integration of audit
results comes next.)*

---

## Everything at once

```bash
.venv/bin/ruff check src tests && .venv/bin/pytest -q && (cd client && npm run build)
```

## Duplicates and variants

The rules live in `src/djpipe/library/versions.py`. Nothing is moved or deleted.

- **Same song**: same main artist and same base title. Site junk, `feat.`, track numbers and `(Original Mix)` are ignored.
- **Duplicate**: same song, same version label, and length within ±3 s (`dedupe.duration_tolerance_s`).
  - The best copy is kept, ranked in this order: your pick, then club grade, then high end, lossless, bitrate, MIK-analysed, rating.
  - The other copies are hidden from **All Tracks** and listed under **Duplicates**.
- **Variant**: same song, different version (Extended, Radio, any remix, VIP, edit), or same-titled remixes by different DJs. Variants all stay in All Tracks and are grouped under **Variants**.

**Client**
- **Duplicates** view: play each copy, then press **Keep this one** if your ears disagree with the pick.
- **Versions** tab in the detail panel: shows the linked copies and variants for any track.
- Folder view: still shows every file that is physically in the folder.

**API**
- `GET /api/library`: each track carries `versions {song_id, version, label, duplicate_of, duplicates, variants}`.
- `POST /api/tracks/{id}/keep`: makes that copy the kept one. It is stored in `lib_prefs` and logged as a `kept` event.

## Adding an external SSD

1. Plug the drive in. It mounts under `/Volumes/<Name>`.
2. Dry run: `djpipe ingest -s "/Volumes/<Name>"`. This only reports: tracks to copy, duplicates, and samples left alone.
3. Copy: `djpipe ingest -s "/Volumes/<Name>" --apply`. This copies into `00_Legacy_Inbox/<Name>/...`, verifies each copy, and syncs the library.
4. To include the drive on every run, add it to `ingest.sources` in `djpipe.yaml`. A source that isn't mounted is skipped with a warning.

## Acapellas

Files whose name or folder says acapella (or `acappella`, `vocals only`) are copied like tracks. In the library they have `kind = "acapella"`.

- They are listed in the **Acapellas** view.
- They are kept out of All Tracks and the duplicate checks.

## Production material

```bash
djpipe production "/Volumes/<Drive>/Music Production Archive" "/path/Some Notes.xlsx"           # dry run
djpipe production "/Volumes/<Drive>/Music Production Archive" "/path/Some Notes.xlsx" --apply
```

**What it copies**
- Whole folders, with their structure intact, into `06_Production/<Drive or Mac>/<folder>/`. Logic and Ableton projects open from there.
- Every file is hash-verified, and the file record goes into the `prod_files` table.
- Re-running only copies what changed.

**What it skips**
- `._*` and `.DS_Store` files.
- Zips of a folder that is already unpacked next to them.
- Acapella folders: use `djpipe ingest` for those.

**Where to see it**
- **Production** view in the client: Logic and Ableton projects, User Library, sample folders (click to preview), notes, and zips.
- API: `GET /api/production` and `GET /api/production/audio?path=<rel>`. Only files under 06_Production are served.

## Library report

`djpipe report` writes the following to `05_Exports/` and also prints the summary:

| File | Contents |
|---|---|
| `library_report.md` | Unique/duplicate/variant/acapella counts, club and set grade breakdown, most common problems, MIK coverage |
| `club_ready.m3u8` | Unique tracks graded A/B for club. Import it into Rekordbox, or open it in any player. |
| `needs_review.m3u8` | Unique tracks graded C. Listen to these before you use them. |
| `replace_list.csv` | Unique tracks graded D, each with its main problem and fix. Look for a better copy. |

All counts are for unique DJ tracks only: hidden duplicates and acapellas are left out.

Typical order after a big import: `djpipe ingest --apply`, then `djpipe quality`, then `djpipe report`. After that, review the Duplicates view in the app.

## Beatgrids, fixes and the archive

### Services
`djpipe serve` starts two processes:
- **the API**, which stays light;
- **a worker** (`djpipe worker`), which does the heavy audio work.

They talk through the `jobs` table in catalog.db. Use `djpipe serve --no-worker` and run `djpipe worker` separately if you want them apart, for example in Docker later.

### CLI
```bash
djpipe grid                 # beatgrid check for every track (resumable); --force to redo, -n N to try
djpipe worker               # run the job worker alone
```

### Grid analysis
The analysis lives in `audio/gridmap.py`:
1. librosa's tracker gives a rough tempo.
2. The exact grid comes from the **kick**: the low-band onset is folded over one beat for every candidate tempo ±2 BPM. Whole and half BPMs, and the file's BPM tag, are preferred when they fit, and the tag also decides the octave (87 vs 174).
3. Phase is calibrated for the detector's 9 ms lag (`ONSET_LAG_S`).

The verdict compares the median kick-to-grid distance and the drift over ~6 s windows:
- **tight**: 10 ms or less
- **loose**: 25 ms or less
- **off_grid**: more than that

### API
| Call | Does |
|---|---|
| `GET /api/tracks/{id}/grid` | analysis + waveform + your grid + latest job |
| `POST /api/tracks/{id}/grid/analyse` | queue analysis → job |
| `PUT /api/tracks/{id}/grid` `{bpm, downbeat_s}` | your grid (logged as a `grid` event) |
| `DELETE /api/tracks/{id}/grid` | back to the analysed grid |
| `POST /api/tracks/{id}/fix/plan` `{align: pad\|trim, loudness: {target_lufs, ceiling_dbtp, max_limit_db}}` | what would happen; nothing is rendered |
| `POST /api/tracks/{id}/fix/preview` | 30 s A/B FLACs → `GET /api/jobs/{id}/files/{name}` |
| `POST /api/tracks/{id}/fix` | corrected 24-bit AIFF; the original goes to `07_Archive/<date>/…`; quality and grid are re-checked |
| `GET /api/jobs/{id}` | poll a job |
| `GET /api/archive` · `POST /api/archive/{id}/restore` · `DELETE /api/archive/{id}?confirm=true` | archive |
| `GET /api/kb` · `GET /api/kb/{slug}` | knowledge base (`src/djpipe/kb/*.md`) |

AIFF tracks play in the browser through a cached FLAC proxy (`.djpipe/proxies/`).

### Client checklist
1. Select a track and press **📏 Beatgrid & fix**. The analysis runs on first open.
2. Check the overview and the drift strip: green means on the grid, yellow and red mean drift.
3. **Play view** with "Click on beats" on: the clicks should land on the kicks.
4. Move bar 1 (◀ beat / ±10 ms / ±1 / Set at playhead), adjust BPM (×2, ×½, Whole), then **Save grid**. The Activity tab shows a `grid` event.
5. Fix: tick Align and/or Loudness. The plan updates; then **Preview A/B**, switch A and B while it plays, and **Apply**.
6. **Archive** shows the original with the reason. Try **Restore original**, and **Delete for good…** (it asks twice).
7. **📖** (top left) opens the knowledge book. A "📖 Why does this matter?" link under an issue on the Quality tab opens the right article.
8. With `mik: enabled: false` in djpipe.yaml, the Energy column, filters and MIK panels disappear, and `djpipe mik …` steps aside.

## Recordings (voice memos)

Your own takes live in `08_Recordings/`, apart from the DJ library:
- `Voice Memos/` is the drop folder. It is only ever read.
- `Library/<year>/<date time> <hash>.m4a` holds one copy of each recording.

### Getting memos in
macOS blocks apps from reading the Voice Memos folder, but Finder can:
1. Press ⇧⌘G in Finder and go to `~/Library/Group Containers/group.com.apple.VoiceMemos.shared/Recordings`.
2. Press ⌘A and ⌥-drag everything, including `CloudRecordings.db*`, into `08_Recordings/Voice Memos`.
3. Run `djpipe recordings import`, or press **Import new memos** in the app (a worker job).

Re-copying and re-importing is always safe:

| Case | Detected by | Result |
|---|---|---|
| Same file again / Finder "Keep both" `x 2.m4a` | sha256 | `already` |
| Shared/converted copy of a take | chromaprint ≥ 0.88 and length ±1 s (memos ≥ 6 s) | `copies` (`same_audio`) |
| Memo edited in Voice Memos | same `ZUNIQUEID`, newer mtime | `updated`; the old audio goes to `07_Archive/<date>/08_Recordings/…` |
| An old version arriving late | same id, older mtime | `copies` (`older_edit`) |
| 0-byte / tiny file (still in iCloud) | ffprobe can't read it | error, not imported; it imports once it has been downloaded and copied again |

Memo titles are stored encrypted in `CloudRecordings.db`, so recordings are named by date. Rename them and set their kind in the app.

### Quality
`djpipe recordings analyse [--force]`, in `audio/recording.py`, measures:
- **Clipping:** runs at full scale.
- **Background vs. performance:** the 5th vs 95th percentile of 50 ms RMS.
- **Hum:** 50/60 Hz harmonics against their neighbours, measured in the quiet parts.
- **Rumble:** energy below 60 Hz.
- **Top end, LUFS / true peak, silence at the start and end.**
- **Key, tempo and a type guess:** from the busiest 2 minutes.

Files are decoded in their own channel layout. Mono→stereo in ffmpeg is 3 dB down and would hide clipping. Long memos are read 5 minutes at a time.

The verdict comes from `library/recordings.assess`:
- **Usable as-is**
- **Usable after cleanup:** noise SNR < 28 dB, hum, rumble, or too quiet.
- **Idea only:** clipped, or SNR < 15 dB.

### API
`GET /api/recordings` · `PATCH /api/recordings/{id}` `{title, kind, notes}` · `GET /api/recordings/{id}/audio` · `GET /api/recordings/{id}/copies` · `POST /api/recordings/import` → job `recordings`.

### Checklist
1. Open 🎙 **Recordings** and check the counts per verdict.
2. Play a memo, give it a name (Enter saves it), and set its kind.
3. Expand a memo to see its problems and fixes, measurements and notes.
4. Copy the Voice Memos folder in again and press **Import**: you should see `0 new`.
5. 📖 *Your recordings* explains the verdicts and how to record better takes.

## Crates (sorting for sets)

Every track in the library gets a crate (`lib_crate`):

| Crate | Split by |
|---|---|
| **Club Pop** | language (Bollywood / Hindi / Punjabi / English) × Remix / Original |
| **House** | slot (Sundowner / Early Night) × style |
| **Techno** | Early Night / Peak Time |
| **Trance** | Shiva / Psytrance / Trance |
| **Other** | Hip Hop / Bass / Rock / Downtempo / Mantra |
| **Unsorted** | — |

```bash
djpipe crates -w 6          # 1) measure sound (lib_vibe, resumable, ~1 s/track/worker) 2) sort
djpipe crates --no-sound    # re-sort only, a few seconds
```

### Order of signals (`pipeline/crates.py`)
1. **Yours** (`source='user'`): never overwritten. A re-sort only refreshes its energy.
2. **Words** (`library/categories.guess_from_words`):
   - The folder comes before the genre tag, then the title and artist lists.
   - Pool "tag soup" (genres with 4+ commas) is ignored.
   - A folder naming several styles becomes `candidates`.
3. **Artist votes:** at least 2 tracks and a 70% majority among confidently placed tracks.
4. **Sound:** 15 nearest neighbours on standardised `lib_vibe` features plus BPM, LUFS and LRA, trained on the word-placed tracks.
   - Used only when 9 of the 15 agree, with confidence ≤ 0.45.
   - The run prints its leave-one-out accuracy.
5. **Slot and style:**
   - House style comes from neighbours among style-labelled House tracks, limited by the candidates and the slot. Hand rules are the fallback.
   - Techno is Peak Time when energy ≥ 7 or BPM ≥ 132.

**Energy:**
- Mixed In Key where present.
- Otherwise a least-squares model on the vibe features, fitted to your MIK tracks. The run prints `r` and the typical miss.

`audio/vibe.py` takes the middle 90 s, mono at 22.05 kHz, and measures:
- STFT (hop 1024)
- HPSS below 5.5 kHz
- onset rate
- flux
- centroid
- band shares
- chroma peakiness (`tuning=0`, because numba crashes here)
- breakdown share

### API
- `GET /api/crates`: taxonomy and counts
- `PUT /api/tracks/{id}/crate` `{family, slot, style, language, version}`: validated, 422 on a mismatch
- `DELETE /api/tracks/{id}/crate`: back to automatic
- `POST /api/crates/sort`: job `crates`
- Tracks carry `crate` in `/api/library`.

### Checklist
1. Sidebar → **Crates (for sets)**: open House › Sundowner and play a few tracks.
2. **✋ Guesses to check:** play each one, then press **✓ Right** or **✎ Move**.
3. After 20–30 corrections, press **↻ Sort again**. Artist votes and the sound neighbours learn from your corrections.
4. 📖 *Crates* explains the crates and how to build an energy arc from them.
