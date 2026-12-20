---
title: Crates: sorting your library for sets
summary: The crates (Club Pop, House, Techno, Trance), how each track gets placed, how sure the sorter is, and how to correct it in one click.
order: 11
icon: 🗃️
---
# Crates: sorting your library for sets

A set is built from crates, not from genres on a tag. Each crate says **when in the night** a
track works and **what it is**. The sidebar's *Crates* section shows them as a tree.

| Crate | Inside it | What it's for |
|---|---|---|
| 🎤 **Club Pop** | Bollywood · Hindi · Punjabi · English, each split into **Remixes** and **Originals** | India's club pop. Play the remixes. The originals are your remix candidates. |
| 🏠 **House › Sundowner** | Organic · Chill · Deep | Sunset and warm-up: 115-122 BPM, low to mid energy |
| 🏠 **House › Early Night** | Melodic · Progressive · Tech · Electro · Big Room · Future | Building the floor: 122-128 BPM |
| ⚙ **Techno** | Early Night (energy up to 6) · Peak Time (7+, or 132+ BPM) | Drive and peak |
| 🌀 **Trance** | Shiva · Psytrance · Trance | Your Shiva crate stays its own |
| ◇ **Other** | Hip Hop, Bass (dubstep/trap/D&B), Rock, Downtempo, Mantra | Kept, out of the way |

## How a track gets placed

The sorter works through these signals in order and stops at the first one that answers:

1. **You.** Anything you set with *Move to another crate* is never changed again.
2. **Words.**
   - The folder you kept it in. Your own filing is trusted most, so a folder called
     `House | Sundowner` counts for more than a download site's genre tag.
   - Then the genre tag, the title and well-known artist names: Diljit, AP Dhillon, Arijit Singh and so on.
   - A folder that names several styles, like `TECH HOUSE, DEEP HOUSE, FUTURE HOUSE`, only narrows the choice. The sound picks which one.
3. **Artist votes.** If you filed two or more tracks by an artist in the same crate, their unfiled
   tracks follow. "70% of your tracks by them" is the bar.
4. **Sound.** Each track's middle 90 seconds are measured:
   - drums vs. melody
   - brightness
   - low end
   - busyness
   - breakdowns
   - tempo and loudness

   A track with no words is compared with the 15 most similar tracks you have already filed. The sorter
   only guesses when 9 or more of those 15 agree. These guesses show in *italics*, and **✋ Guesses to check** lists them.

Remix vs. original can't be heard, so it comes from the name. "Remix", "edit", "mashup", "bootleg" or "DJ …" in the name means a remix. "Original Mix" or "Radio Edit" means an original.

## Energy

Energy is **Mixed In Key's** where you have it. Elsewhere it is estimated from the sound by a
small model fitted on your Mixed In Key tracks. The run prints how close that estimate gets
(for example "typical miss ±1.1"). Estimated values show as *est.* in the crate box.

The energy decides:
- Techno's Early Night or Peak Time
- Sundowner vs. Early Night for House tracks that have no style

## Correcting it

- Open a track. The crate box says where it is and **why**.
- **✎ Move to another crate:** pick the crate, then its slot or language and its style. You only need to do this once.
- **✓ Right** keeps a guess as your own choice, so it leaves *Guesses to check*.
- **↻ Sort again** in the sidebar measures new tracks and re-sorts everything you haven't set yourself.
  Each correction also teaches the artist votes and the sound neighbours. Sorting
  again after a batch of corrections makes the remaining guesses better.

## Building a set from crates

- **Sundowner → Early Night → Peak** is an energy arc. Start in *House › Sundowner*, move
  through *Early Night* styles, and finish in *Techno › Peak Time* or *Trance*.
- For an Indian club night, mix *Club Pop › Remixes* with *House › Early Night (Tech / Big Room)*.
  Keep tempo steps small: ±3 BPM, or a half/double-time transition.
- Keys still matter inside a crate. See *Keys & energy* for harmonic mixing.

```bash
djpipe crates              # measure new tracks' sound, then sort (resumable)
djpipe crates --no-sound   # re-sort only (seconds)
```
