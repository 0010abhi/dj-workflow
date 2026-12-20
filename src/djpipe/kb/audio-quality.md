---
title: File quality: bitrate, high end and fake 320s
summary: Why a 128 kbps file sounds bad on a club system, how the app detects it, and why it can't be fixed.
order: 3
icon: 🎧
issues: low_band, mid_band, near_full_band, transcode, low_bitrate, low_sample_rate
---
# File quality: bitrate, high end and fake 320s

On headphones or a laptop, a 128 kbps MP3 and a WAV can sound alike. On a club system with proper tweeters, at volume, they don't. The cheap file has **dull, swirly hi-hats**, **smeared reverb** and a **thin, phasey** top end, and it sounds worse every time it follows a good file.

## What the app measures

- **Real high end (spectral ceiling).** MP3 encoders throw away high frequencies to save space. The app finds where the audio *actually* stops:

| Stops at | Means | Club |
|---|---|---|
| ~20 kHz | Lossless or a good 320 | ✓ |
| ~19 kHz | 256–320 kbps | ✓ |
| ~18 kHz | ~192 kbps | so-so |
| ~16 kHz | 128–160 kbps | ✗ dull on big systems |

- **Bitrate.** Lossy below 192 kbps gets artefacts even when the high end looks fine.
- **Fake 320 (transcode).** A file labelled 320 kbps whose audio stops at 16 kHz was **re-encoded from a 128**. The label lies, the audio doesn't.
- **Sample rate.** Anything under 44.1 kHz is a red flag (22 kHz = old rip).

## Can it be fixed?

**No.** Once frequencies are thrown away, nothing brings them back. "Upscaling" or exciters just add fake fizz. The only fix is a **better source**:

1. Buy it: lossless (WAV / AIFF / FLAC) or 320 kbps MP3.
2. A DJ record pool.
3. The artist or label: many give lossless promos.

`replace_list.csv` lists every grade D file with its main problem, so you can work through it.

## Formats for DJs

| Format | Quality | Tags | CDJs / Rekordbox |
|---|---|---|---|
| **AIFF** | Lossless | ✓ (art too) | Everything. The safe choice |
| WAV | Lossless | Poor tag support | Everything, but tags get lost |
| FLAC | Lossless, smaller | ✓ | Newer players only |
| MP3 320 | Very good | ✓ | Everything |
| AAC / M4A | Good | ✓ | Most |

That's why the app saves corrected files as **24-bit AIFF**: no new quality loss, tags kept, plays everywhere.
