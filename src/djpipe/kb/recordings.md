---
title: Your recordings: voice memos to usable takes
summary: How memos get in without duplicates, what each verdict means, and how to record singing and acoustic ideas you can actually use in a track.
order: 10
icon: 🎙️
---
# Your recordings: voice memos to usable takes

Voice memos are where most ideas start: a melody, a hook, a guitar riff. This section keeps
them in one place, **one copy each**, and tells you which takes you can use as they are,
which need some cleanup, and which are ideas you should record again.

## Getting them in (and never twice)

1. In Finder, press **⇧⌘G** and go to
   `~/Library/Group Containers/group.com.apple.VoiceMemos.shared/Recordings`.
2. Select everything (**⌘A**), including `CloudRecordings.db`, and **⌥-drag** it (copy, not
   move) into `~/Music/DJ_Pipeline/08_Recordings/Voice Memos`.
3. Press **Import new memos** in Recordings (or run `djpipe recordings import`).

Do this as often as you like. Each import only adds what's new:

| What happens | How it's recognised | Result |
|---|---|---|
| You copy the whole folder again | identical bytes | skipped |
| Finder made `memo 2.m4a` ("Keep both") | identical bytes | skipped |
| You shared or converted a memo (WhatsApp, AirDrop, mp3) | audio fingerprint + same length | skipped, listed as a copy |
| You trimmed or enhanced a memo in Voice Memos | same Voice Memos id, newer file | **updated**; the older audio goes to `07_Archive` |

A memo with **0 bytes** in the folder is still in iCloud only. Play it once in Voice Memos to
download it, then copy again.

Voice Memos stores your titles encrypted, so recordings show up under their date. Name them
here, set a **kind** (singing, guitar, idea…) and write notes like lyrics or chords.

## The three verdicts

| Verdict | Means | Typical cause |
|---|---|---|
| **Usable as-is** | Clean enough to drop into a project | Quiet room, sensible distance from the phone |
| **Usable after cleanup** | Good take, but needs a fix first | Some background noise, hum, rumble, recorded too quietly |
| **Idea only: re-record** | Keep it as a reference, then record it properly | Clipping (distortion) or the noise is almost as loud as you |

What is checked:

- **Clipping**: the input was louder than the phone could take. Clipped peaks crackle and
  **can't be repaired**. This is the most common problem when singing loud close to the phone.
- **Background noise**: how far the quietest moments (the room, the fan, traffic) sit below
  your performance. 40 dB or more is clean. Under 28 dB you'll hear it. Under 15 dB the
  take is buried.
- **Hum**: a steady 50 Hz (India, Europe) or 60 Hz tone from mains power, chargers or an amp.
  A narrow EQ notch removes it.
- **Rumble**: very low energy from handling, a desk, wind or traffic. A low cut (high-pass)
  removes it.
- **Top end**: phone mics usually reach 15-20 kHz. Much less sounds like a phone call.
- **Key and tempo**: a guess to help you find a beat or a track it fits. Check it by ear.

## Recording better takes on a phone

- **Distance**: about 20-30 cm for singing, aimed slightly off your mouth. Move back for
  loud passages. Closer isn't better: it clips and boosts the bass.
- **Guitar**: point the mic where the neck meets the body, 20-30 cm away, not at the sound hole
  (that's boomy).
- **Room**: a room with soft things (bed, curtains, clothes) beats a bathroom or an empty room.
  Turn off fans and the AC for the take.
- **Phone**: put it on a stand or a pile of books, not in your hand (handling noise), and
  switch on airplane mode (no buzzing).
- **Leave 2 seconds** of silence before and after. That gives noise reduction a sample of
  the room's noise.
- In Voice Memos, set **Audio Quality → Lossless** (Settings → Apps → Voice Memos) for takes you
  might use.

## Cleanup in your DAW

Do these in this order, all on a copy of the file:

1. **Trim** the handling noise at the start and end.
2. **Low cut** at 80-100 Hz for vocals, 60-80 Hz for guitar.
3. **Notch** out hum if it was flagged.
4. **Noise reduction**, gently. Take the noise profile from the silent start. Too much leaves a
   watery, "underwater" sound.
5. **Normalise** or add gain so it peaks around −6 dBFS. Leave the loudness for the mix.

Clipping and a buried take can't be cleaned up. Keep those memos as ideas: they still hold the
melody and the words, and you record them again when the song is ready.
