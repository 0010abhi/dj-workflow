"""Plan corrections before rendering them. Pure: numbers in, plan out (the API shows it, the
worker renders it).

Align to grid
  pad   add silence at the start so bar 1 lands exactly on a bar line of a grid that starts
        at 0.000 s. Nothing is lost. Default.
  trim  cut everything before bar 1, so the file starts exactly on the downbeat. Only offered
        when what is cut is (near) silence: never chops a pickup or an intro.

Loudness
  Gain towards a target loudness (LUFS) with a true-peak ceiling, so the track never hits the
  red on a mixer's meter. Any peak above the ceiling goes through a transparent look-ahead
  limiter; if reaching the target would need more than `max_limit_db` of limiting, the gain
  is held back instead (squashing a track to make it loud does more harm than a quieter
  track). A track already louder than the ceiling allows is only turned *down*.

What cannot be fixed (and the plan says so): lost high frequencies (low bitrate, fake 320),
clipping that is already baked into the file, and an unstable tempo.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

DEFAULT_TARGET_LUFS = -9.0
DEFAULT_CEILING_DBTP = -1.0
DEFAULT_MAX_LIMIT_DB = 3.0


@dataclass
class AlignPlan:
    mode: str  # pad | trim | none
    pad_s: float = 0.0
    trim_s: float = 0.0
    new_downbeat_s: float = 0.0
    note: str = ""


@dataclass
class LoudnessPlan:
    gain_db: float
    limit_db: float  # how much the limiter will pull the loudest peaks down
    expected_lufs: float
    expected_peak_dbtp: float
    target_lufs: float
    ceiling_dbtp: float
    note: str = ""


@dataclass
class FixPlan:
    align: AlignPlan | None = None
    loudness: LoudnessPlan | None = None
    cannot_fix: list[str] = field(default_factory=list)
    output: str = "AIFF, 24-bit, original sample rate (no re-encoding loss)"

    @property
    def changes_anything(self) -> bool:
        a = self.align is not None and self.align.mode != "none"
        lo = self.loudness is not None and (
            abs(self.loudness.gain_db) >= 0.1 or self.loudness.limit_db > 0
        )
        return a or lo

    def to_dict(self) -> dict:
        d = asdict(self)
        d["changes_anything"] = self.changes_anything
        return d


def plan_align(
    downbeat_s: float, period_s: float, music_starts_s: float | None, mode: str = "pad"
) -> AlignPlan:
    bar = 4 * period_s
    off = downbeat_s % bar
    if off < 0.002 or bar - off < 0.002:
        return AlignPlan("none", note="Bar 1 already sits on a bar line of a grid from 0:00.")
    if mode == "trim":
        before = music_starts_s if music_starts_s is not None else 0.0
        if before < downbeat_s - 0.05:
            return AlignPlan(
                "none",
                note=f"Not trimmed: there is music before bar 1 ({before:.2f} s vs "
                f"{downbeat_s:.2f} s). Use 'pad' to keep it.",
            )
        return AlignPlan(
            "trim",
            trim_s=round(downbeat_s, 4),
            new_downbeat_s=0.0,
            note=f"Cuts the first {downbeat_s:.3f} s (silence) so the file starts on bar 1.",
        )
    pad = bar - off
    return AlignPlan(
        "pad",
        pad_s=round(pad, 4),
        new_downbeat_s=round(downbeat_s + pad, 4),
        note=f"Adds {pad:.3f} s of silence at the start: bar 1 moves to "
        f"{downbeat_s + pad:.3f} s, exactly on a bar line, so a grid starting at 0.000 fits.",
    )


def plan_loudness(
    lufs: float,
    true_peak_dbtp: float,
    target_lufs: float = DEFAULT_TARGET_LUFS,
    ceiling_dbtp: float = DEFAULT_CEILING_DBTP,
    max_limit_db: float = DEFAULT_MAX_LIMIT_DB,
    lra: float | None = None,
) -> LoudnessPlan:
    want = target_lufs - lufs
    if want <= 0:
        # already at/over target: only make sure peaks stay below the ceiling
        gain = min(0.0, ceiling_dbtp - true_peak_dbtp)
        note = f"Already loud ({lufs:.1f} LUFS). " + (
            f"Turned down {-gain:.1f} dB so peaks stay under {ceiling_dbtp:.1f} dBTP."
            if gain < 0
            else "Peaks are below the ceiling: nothing to do."
        )
        return LoudnessPlan(round(gain, 2), 0.0, round(lufs + gain, 1),
                            round(true_peak_dbtp + gain, 1), target_lufs, ceiling_dbtp, note)  # fmt: skip
    limit = max(0.0, true_peak_dbtp + want - ceiling_dbtp)
    gain = want
    note = f"Raises {want:.1f} dB to {target_lufs:.1f} LUFS"
    if limit > max_limit_db:
        gain = want - (limit - max_limit_db)
        limit = max_limit_db
        note = (
            f"Raises {gain:.1f} dB (not the full {want:.1f}): reaching {target_lufs:.1f} LUFS "
            f"would need more than {max_limit_db:.0f} dB of limiting, which flattens the kick"
        )
    if limit > 0:
        note += f"; the loudest peaks are limited by up to {limit:.1f} dB."
    else:
        note += "; no limiting needed (pure gain, completely transparent)."
    if lra is not None and lra < 3:
        note += " Note: the track is already very compressed."
    # the limiter only touches peaks: loudness rises by roughly the gain
    expected = lufs + gain - 0.15 * limit
    return LoudnessPlan(round(gain, 2), round(limit, 2), round(expected, 1),
                        round(min(true_peak_dbtp + gain, ceiling_dbtp), 1), target_lufs,
                        ceiling_dbtp, note)  # fmt: skip


def cannot_fix(issue_codes: list[str]) -> list[str]:
    msgs = {
        "low_band": "Missing high frequencies (low-quality source): no processing brings "
        "them back. Find a better copy.",
        "mid_band": "Slightly limited high end (~192 kbps grade): can't be restored.",
        "transcode": "A 'fake 320' stays a low-quality file: find the real thing.",
        "low_bitrate": "Low bitrate artefacts can't be removed.",
        "clipping": "Clipping already in the file stays (lowering the level stops *new* "
        "distortion on the mixer, but the flattened peaks remain).",
    }
    return [msgs[c] for c in issue_codes if c in msgs]


def plan(
    quality: dict | None,
    grid: dict | None,
    align_mode: str | None = None,
    loudness: dict | None = None,
) -> FixPlan:
    """Build the plan from stored analysis. `loudness` = {target_lufs, ceiling_dbtp,
    max_limit_db} or None to leave the level alone; align_mode pad|trim or None."""
    p = FixPlan()
    m = (quality or {}).get("measurements") or {}
    if align_mode and grid and grid.get("bpm"):
        p.align = plan_align(
            grid["downbeat_s"], grid["period_s"], grid.get("music_starts_s"), align_mode
        )
    if loudness is not None:
        lufs, tp = m.get("lufs_integrated"), m.get("true_peak_dbtp")
        if lufs is None or tp is None:
            p.cannot_fix.append("Loudness not measured yet: run the quality check first.")
        else:
            p.loudness = plan_loudness(
                lufs,
                tp,
                loudness.get("target_lufs", DEFAULT_TARGET_LUFS),
                loudness.get("ceiling_dbtp", DEFAULT_CEILING_DBTP),
                loudness.get("max_limit_db", DEFAULT_MAX_LIMIT_DB),
                m.get("loudness_range_lu"),
            )
    p.cannot_fix += cannot_fix([i["code"] for i in (quality or {}).get("issues", [])])
    return p
