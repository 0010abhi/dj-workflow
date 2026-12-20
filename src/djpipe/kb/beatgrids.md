---
title: Beatgrids
summary: What a beatgrid is, why the first beat matters, how to fix a grid here once (instead of every time on a cue), and what to do with tracks that drift.
order: 4
icon: 📏
issues: no_beat, tempo_drift
---
# Beatgrids

A **beatgrid** is a ruler laid over the track: one line on every beat, a stronger line on every **bar** (4 beats). Sync, quantize, beat-jumps, loops and the phrase counters on your player all use the grid. When the grid is wrong, they're all wrong:

- **sync** drifts the two tracks apart;
- loops stutter instead of looping cleanly;
- **hot cues** land a little early or late;
- beat-jumps land off the beat;
- phrase counting (16 / 32 bars) is off, so drops come in at the wrong moment.

## The three numbers of a grid

1. **BPM**: the distance between lines. Produced dance music sits on an exact value (124.00, 128.00). A reading like 127.94 usually means the grid is slightly wrong.
2. **First beat**: where the first line sits.
3. **Bar 1 (downbeat)**: which line is "1" of the bar. If it's on beat 2, every phrase counter is off by one beat.

### "My first beat is at -1.3"

DJ software places the first grid line on the first beat it detects. If the track has a **pickup**, a short intro or a bit of silence, the first line can end up **before** 0:00 (a negative time) or off the downbeat. You then fix it with a cue every time you load the track.

Fix it once instead: in the app, open the track's **Beatgrid** tab and

- move **bar 1** onto the first real downbeat (◀ ▶ moves it by one beat, the fine nudge by milliseconds);
- or press **Align audio to grid**. The app writes a corrected copy where bar 1 sits exactly on a bar line of a grid that starts at 0.000:
  - **Pad** (default) adds a tiny bit of silence at the start. Nothing is lost.
  - **Trim** cuts the start so the file begins *on* bar 1. Only offered when what's cut is silence.

The original goes to the **Archive**, with the reason, until you're sure.

## Reading the grid check

The app follows the **kick drum** across the whole track and compares it with a straight grid:

| Verdict | Kick vs grid | Meaning |
|---|---|---|
| **Tight** | within ~10 ms | Machine-made, constant tempo. Sync will hold. |
| **Loose** | 10–25 ms | Fine to mix. Watch long blends. |
| **Off grid** | drifts more | Live drums, tempo changes, an old disco or rock record, or a pitched copy. One straight grid can't fit. |

The **drift curve** under the waveform shows *where* it wanders. A slow curve means the tempo changes; a jumpy one means a live player.

## Off-grid tracks

- **Don't force them.** Warping a live recording onto a grid (time-stretching every beat) costs sound quality and kills the feel.
- Mix them **without sync**, by ear, using the jog wheel and pitch fader. This is the skill sync was invented to replace, and it's worth having.
- In Rekordbox you can set **several grid markers** through the track (dynamic grid). Use it for one or two favourites, not the whole library.
- If a "tight" dance track shows as off grid at an odd BPM (134.4 when the tag says 134), you probably have a **sped-up copy**. Look for the original.

## Half and double tempo

Hip-hop at 87 BPM and drum & bass at 174 share the same lines, just twice as many. If the detected BPM is double or half what you expect, use **×2** or **÷2**. The grid stays correct, and the number matches how you count it.
