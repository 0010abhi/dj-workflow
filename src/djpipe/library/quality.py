"""Club / set-upload grading. Pure: measurements in, grades + plain-language issues out.

Two use cases, graded separately, A (best) .. D (replace the file):
  club - a big PA exposes everything: missing highs, clipping, low bitrates.
  set  - a mix you record and upload to YouTube / Mixcloud. The upload is re-encoded anyway,
         so it's more forgiving, but a 128 kbps rip still sounds dull next to proper files
         and the double encode makes it worse.

Each issue caps one or both grades; the final grade is the lowest cap. Issues that only affect
how easy a track is to mix (tempo drift, radio edits) are reported but don't lower quality.
Grading happens at read time, so changing `grading:` in djpipe.yaml re-grades instantly.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from djpipe.core.config import GradingConfig
from djpipe.core.models import LOSSLESS_CODECS

Grade = Literal["A", "B", "C", "D"]
Severity = Literal["bad", "warn", "info"]
ORDER = "ABCD"


@dataclass
class Issue:
    code: str
    severity: Severity
    message: str
    fix: str | None = None
    club_cap: Grade = "A"
    set_cap: Grade = "A"


@dataclass
class QualityReport:
    club: Grade
    set: Grade
    issues: list[Issue] = field(default_factory=list)
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _khz(hz: float) -> str:
    return f"{hz / 1000:.1f} kHz"


def _worst(a: Grade, b: Grade) -> Grade:
    return a if ORDER.index(a) > ORDER.index(b) else b  # type: ignore[return-value]


SUMMARY = {
    "A": "Club-ready",
    "B": "Good",
    "C": "Use with care",
    "D": "Replace this file",
}


def grade(m: dict[str, Any], cfg: GradingConfig | None = None) -> QualityReport:
    """``m``: codec, bitrate (kbps), sample_rate, channels, duration, title + AudioAnalysis fields
    (spectral_ceiling_hz, clip_ratio, lufs_integrated, true_peak_dbtp, loudness_range_lu, bpm,
    bpm_drift, grid_coverage)."""
    c = cfg or GradingConfig()
    issues: list[Issue] = []
    add = issues.append

    codec = (m.get("codec") or "").lower()
    lossless = codec in LOSSLESS_CODECS
    kbps = m.get("bitrate")
    ceiling = m.get("spectral_ceiling_hz")

    # -- high end: the single best predictor of "sounds cheap on a big system"
    if ceiling is not None:
        claim = "lossless" if lossless else (f"{kbps:.0f} kbps" if kbps else "this format")
        high_claim = lossless or (kbps or 0) >= 300
        if ceiling < c.set_min_hz:
            add(Issue("low_band", "bad",
                      f"Audio stops at {_khz(ceiling)}: a low-bitrate or YouTube-rip copy"
                      + (f" re-saved as {claim}" if high_claim else "") + ".",
                      "Get a proper copy: buy/download the lossless or 320 kbps release.",
                      club_cap="D", set_cap="D"))  # fmt: skip
        elif ceiling < c.club_min_hz:
            add(Issue("low_band", "bad",
                      f"Audio stops at {_khz(ceiling)} (~128-160 kbps grade): dull, swirly highs "
                      "on a club system" + (f", even though it claims {claim}" if high_claim else "")
                      + ".",
                      "Replace with a 320 kbps / lossless copy before playing it out.",
                      club_cap="D", set_cap="C"))  # fmt: skip
        elif ceiling < c.club_good_hz:
            add(Issue("mid_band", "warn",
                      f"Audio stops at {_khz(ceiling)} (~192 kbps grade).",
                      "Fine for a recorded set; for a club, a better copy is worth getting.",
                      club_cap="C", set_cap="B"))  # fmt: skip
        elif ceiling < c.full_band_hz:
            add(Issue("near_full_band", "info",
                      f"Audio stops at {_khz(ceiling)} (~256 kbps grade): good, not full band.",
                      club_cap="B"))  # fmt: skip
        if high_claim and ceiling < c.club_good_hz:
            add(Issue("transcode", "bad",
                      f"Labelled {claim} but the audio says otherwise: it was re-encoded from a "
                      "lower-quality file (a 'fake 320').",
                      "Don't trust the bitrate shown in Rekordbox for this one.",
                      club_cap="C" if ceiling >= c.club_min_hz else "D"))  # fmt: skip

    if not lossless and kbps and kbps < c.min_lossy_kbps:
        add(Issue("low_bitrate", "warn", f"Lossy at only {kbps:.0f} kbps: compression artefacts "
                  "(smeared hats, phasey pads) even if the high end looks fine.",
                  "Look for a 320 kbps copy.", club_cap="C", set_cap="B"))  # fmt: skip

    sr = m.get("sample_rate")
    if sr and sr < 44100:
        add(Issue("low_sample_rate", "bad", f"Sample rate {sr / 1000:.0f} kHz (CD is 44.1).",
                  "Replace the file.", club_cap="C", set_cap="C"))  # fmt: skip

    # -- distortion
    clip = m.get("clip_ratio")
    if clip is not None:
        if clip > c.clip_bad:
            add(Issue("clipping", "bad",
                      f"Clipped: {clip * 100:.2f}% of samples are flattened. Distortion that a "
                      "club system makes obvious.",
                      "Find a cleaner master; turning it down won't remove clipping.",
                      club_cap="D", set_cap="C"))  # fmt: skip
        elif clip > c.clip_warn:
            add(Issue("clipping", "warn",
                      f"Some clipping ({clip * 100:.2f}% of samples).",
                      "Listen to the loudest part on good speakers before using it.",
                      club_cap="B"))  # fmt: skip

    tp = m.get("true_peak_dbtp")
    if tp is not None and tp > c.hot_true_peak_dbtp:
        add(Issue("hot_peaks", "info",
                  f"Peaks hit {tp:+.1f} dBTP (over full scale between samples).",
                  "Keep the channel gain below 0 / leave headroom on this one."))  # fmt: skip

    # -- level: mostly a gain-staging note, auto-gain handles it
    lufs = m.get("lufs_integrated")
    if lufs is not None:
        if lufs < c.very_quiet_lufs:
            add(Issue("very_quiet", "warn",
                      f"Very quiet ({lufs:.1f} LUFS; club tracks sit around -10 to -6). Likely an "
                      "old or unmastered file: it will sound weak next to modern tracks.",
                      "Use Rekordbox auto-gain, or master it (djpipe audit --apply with "
                      "auto_master).", club_cap="B", set_cap="B"))  # fmt: skip
        elif lufs < c.quiet_lufs:
            add(Issue("quiet", "info",
                      f"Quieter than most club tracks ({lufs:.1f} LUFS).",
                      "Auto-gain / trim up when mixing it in."))  # fmt: skip

    # -- club-system checks: phase / mono, low end, DC
    bc = m.get("bass_correlation")
    if bc is not None:
        if bc < c.bass_phase_bad:
            add(Issue("bass_phase", "bad",
                      f"Bass is out of phase between left and right (correlation {bc:+.2f}): on "
                      "club systems that sum the low end to mono, the bass cancels out.",
                      "Avoid for club play, or find another version/master.",
                      club_cap="C", set_cap="B"))  # fmt: skip
        elif bc < c.bass_phase_warn:
            add(Issue("bass_phase", "warn",
                      f"Wide, partly out-of-phase bass (correlation {bc:+.2f}): it may lose "
                      "weight on a mono club system.",
                      "Check it in mono (Rekordbox master: mono) before relying on it.",
                      club_cap="B"))  # fmt: skip
    ml = m.get("mono_loss_db")
    if ml is not None and ml < c.mono_loss_warn_db and (bc is None or bc >= c.bass_phase_bad):
        add(Issue("mono_loss", "warn",
                  f"Loses {-ml:.1f} dB when summed to mono: parts of the mix cancel.",
                  "Fine on stereo streams; check it on mono club systems.", club_cap="B"))  # fmt: skip
    sub = m.get("sub_db")
    if sub is not None and sub < c.no_sub_db:
        add(Issue("no_sub", "info",
                  f"Almost no sub-bass below 60 Hz ({sub:.0f} dB under the bass): a rip, old "
                  "master or high-passed file. It will feel thin after a modern track.",
                  "Fine for warm-ups; a proper release usually fixes it."))  # fmt: skip
    dc = m.get("dc_offset")
    if dc is not None and dc > c.dc_offset_warn:
        add(
            Issue("dc_offset", "info", f"DC offset ({dc:.3f}): wastes headroom, can click on cuts.")
        )

    lufs_ = m.get("lufs_integrated")
    lra = m.get("loudness_range_lu")
    if lufs_ is not None and lra is not None and lufs_ > c.squashed_lufs and lra < c.squashed_lra:
        add(Issue("squashed", "info",
                  f"Brickwalled: very loud ({lufs_:.1f} LUFS) with almost no dynamics "
                  f"(LRA {lra:.1f} LU). Fatiguing on a big system and makes the next track feel "
                  "weak.", "Trim its gain a few dB below your other tracks."))  # fmt: skip

    # -- start / end of the file
    lead = m.get("lead_silence_s")
    if lead is not None and lead > c.lead_silence_s:
        add(Issue("lead_silence", "info", f"{lead:.1f} s of silence before the music starts.",
                  "Set the first cue after it (Rekordbox auto-cue does this)."))  # fmt: skip
    end_db = m.get("end_level_db")
    tail = m.get("tail_silence_s")
    if end_db is not None and tail is not None and tail < 0.1 and end_db > c.abrupt_end_db:
        add(Issue("abrupt_end", "warn",
                  "Stops dead at full volume, with no fade or tail: possibly a cut-off "
                  "download.",
                  "Listen to the last 10 seconds; re-download if it's cut mid-bar."))  # fmt: skip

    # -- tags: not audio, but you can't play what you can't find
    junk = re.compile(
        r"www\.|https?:|\.(com|org|net|in|pk|ru|co|me|info)\b|djpunjab|pagalworld|mr-?jatt|"
        r"zippy|mp3|\[\s*\]|\|", re.I)  # fmt: skip
    messy = [k for k in ("title", "artist", "album", "genre") if junk.search(str(m.get(k) or ""))]
    if messy:
        add(Issue("messy_tags", "info",
                  f"Site names / junk in the {', '.join(messy)} tag.",
                  "Clean the tags (edit here, or the LLM tag cleanup step) so it's findable in "
                  "Rekordbox."))  # fmt: skip
    if not m.get("artist") or m.get("meta_source") == "filename":
        add(Issue("no_tags", "info", "No artist/title tags in the file (read from the filename).",
                  "Fill them in so Rekordbox can sort and search it."))  # fmt: skip

    # -- mixability (reported, never lowers the grade)
    bpm = m.get("bpm")
    drift = m.get("bpm_drift")
    if m.get("spectral_ceiling_hz") is not None and bpm is None:
        add(Issue("no_beat", "info", "No steady beat found (beatless, ambient, or live).",
                  "Fine as an intro/outro; you can't beatmatch it."))  # fmt: skip
    elif (
        drift is not None
        and drift > c.drift_note_bpm
        and (m.get("grid_coverage") or 0) >= c.drift_min_coverage
    ):
        # Measured on a 2-minute window; DAW-made tracks can read 0.5+ from tracker noise, so
        # this is a hint to check the grid, not a verdict.
        add(Issue("tempo_drift", "info",
                  f"Tempo may wander (~{drift:.1f} BPM spread): possibly live drums or tempo "
                  "changes.",
                  "Check the beatgrid in Rekordbox before syncing; warp in Ableton if it slides."))  # fmt: skip

    dur = m.get("duration")
    title = (m.get("title") or "").lower()
    if dur and dur < c.short_track_s and not re.search(r"extended|club|original mix|dub", title):
        add(Issue("short", "info",
                  f"Short ({int(dur // 60)}:{int(dur % 60):02d}): probably a radio edit with a "
                  "short intro and outro, harder to mix in and out.",
                  "Look for the Extended / Club mix."))  # fmt: skip

    if (m.get("channels") or 2) == 1:
        add(Issue("mono", "info", "Mono file."))

    club: Grade = "A"
    set_: Grade = "A"
    for i in issues:
        club = _worst(club, i.club_cap)
        set_ = _worst(set_, i.set_cap)
    order = {"bad": 0, "warn": 1, "info": 2}
    issues.sort(key=lambda i: order[i.severity])
    return QualityReport(club, set_, issues, SUMMARY[club])
