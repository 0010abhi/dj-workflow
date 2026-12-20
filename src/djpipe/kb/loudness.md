---
title: Loudness, peaks and the red light
summary: LUFS vs peak, why the meter hits red, gain staging on a mixer, and what the Loudness fix does and doesn't do.
order: 5
icon: 🔊
issues: quiet, very_quiet, hot_peaks, clipping, squashed
---
# Loudness, peaks and the red light

## Two different things

- **Loudness (LUFS)** is how loud a track *feels*, averaged over time. Club tracks sit around **-10 to -6 LUFS**. Old records and unmastered tracks can be -16 or lower.
- **Peak (dBTP, true peak)** is the single highest point of the waveform, including peaks *between* samples that only appear when the audio is played back. Anything **above 0 dBTP clips** somewhere in the chain.

A track can be quiet *and* peak high (a punchy, dynamic mix), or loud *and* peak low (heavily limited). You want **enough loudness** with **peaks safely under 0**.

## Why the mixer goes red

The channel meter shows level after the **trim / gain** knob. Red means you're pushing the mixer's input past what it handles cleanly. The sound gets harsh, the limiter on the master starts pumping, and on a big system the sound engineer turns you down.

**Gain staging**, the habit:

1. Set the **trim** of each channel so the loudest part sits in the **upper green or low orange**. Never red.
2. Use the **channel fader** to balance, not the trim.
3. Keep the **master** out of red too. If everything is too quiet, ask for more amp, don't push the mixer.
4. Re-trim on every new track. Tracks differ by 10 dB or more.

Tracks with very different loudness make step 4 hard. That's what the Loudness fix helps with.

## What the Loudness fix does

1. Applies **gain** towards a target (default **-9 LUFS**, a safe club level).
2. Keeps **true peaks under -1 dBTP**, so the file never contributes to red on its own. Peaks above it go through a gentle look-ahead **limiter**, running at 4× the sample rate so in-between peaks are caught too.
3. **Won't over-limit.** If reaching the target needs more than 3 dB of limiting, it stops short. Squashing a track flattens the kick and the energy you were trying to gain.
4. A track that's **already too hot** (peaks over the ceiling) is only turned **down**.
5. Saves a **24-bit AIFF**, so there's no extra lossy encoding. The original goes to the archive.

Always **listen to the preview** (A/B) before saving.

## What it can't do

- **Clipping that is already in the file** (flattened waveform tops) stays. Turning it down stops *new* distortion, but the damage is baked in. Find a better copy.
- **An over-compressed (squashed) track** won't get its punch back.
- **Matching tracks perfectly.** Your ears and the trim knob still do the last 1–2 dB.

## Quick reference

| Situation | Do |
|---|---|
| Old track at -16 LUFS | Loudness fix to -9, preview, save |
| New track at -5 LUFS with peaks over 0 | Fix turns it down to keep peaks under -1. Consider a better master |
| Track clips (grade issue *clipping*) | Find a better source. Meanwhile keep its trim lower |
| Every track hits red | Lower all trims a notch; the master is your headroom |
