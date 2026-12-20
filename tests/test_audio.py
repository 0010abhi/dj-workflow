from __future__ import annotations

import numpy as np
import pytest

from djpipe.audio import beatgrid, loudness, spectral
from tests.conftest import SR, click_track, lowpass, needs_ffmpeg, white_noise


class TestSpectralCeiling:
    def test_full_band_noise_has_high_ceiling(self):
        r = spectral.detect_ceiling(white_noise(20), SR)
        assert r.ceiling_hz > 20000

    @pytest.mark.parametrize("cutoff", [16000, 19000])
    def test_lowpassed_noise_ceiling_matches_cutoff(self, cutoff):
        r = spectral.detect_ceiling(lowpass(white_noise(20), cutoff), SR)
        assert abs(r.ceiling_hz - cutoff) < 800
        assert r.shelf_drop_db > 25  # encoder-style brick wall

    def test_fake_320_is_below_quarantine_threshold(self):
        r = spectral.detect_ceiling(lowpass(white_noise(20), 16000), SR)
        assert r.ceiling_hz < 17000  # default min_spectral_ceiling_hz


class TestClipping:
    def test_clean_signal(self):
        assert spectral.clip_ratio(white_noise(5, amp=0.2)) < 1e-4

    def test_hard_clipped_signal(self):
        x = np.clip(white_noise(5, amp=1.5), -1, 1)
        assert spectral.clip_ratio(x) > 0.05

    def test_isolated_peaks_not_counted(self):
        x = white_noise(5, amp=0.1)
        x[::1000] = 1.0
        assert spectral.clip_ratio(x) == 0.0


class TestBeatgrid:
    def test_steady_tempo(self):
        r = beatgrid.analyse(click_track(60, 124), SR, window_beats=32)
        assert r.bpm == pytest.approx(124, abs=0.5)
        assert r.drift < 0.15

    def test_drifting_tempo_flagged(self):
        r = beatgrid.analyse(click_track(60, 120, 126), SR, window_beats=32)
        assert r.drift > 0.5

    def test_silence_has_no_beat(self):
        r = beatgrid.analyse(np.zeros(SR * 20, dtype=np.float32), SR)
        assert r.bpm is None


def test_loudness_parser():
    stderr = """[Parsed_ebur128_0 @ 0x0] Summary:

  Integrated loudness:
    I:          -9.3 LUFS
    Threshold: -19.4 LUFS

  Loudness range:
    LRA:         4.1 LU

  True peak:
    Peak:        0.4 dBFS"""
    r = loudness.parse_summary(stderr)
    assert (r.integrated_lufs, r.lra_lu, r.true_peak_dbtp) == (-9.3, 4.1, 0.4)


@needs_ffmpeg
def test_loudness_measure_orders_levels(write_wav):
    loud = loudness.measure(write_wav("loud.wav", white_noise(10, amp=0.3)))
    quiet = loudness.measure(write_wav("quiet.wav", white_noise(10, amp=0.03)))
    assert loud.integrated_lufs - quiet.integrated_lufs == pytest.approx(20, abs=1)


class TestGridFitRobustness:
    """Synthetic beat lists: isolates the fitting maths from the tracker."""

    def test_missed_beats_do_not_bend_tempo(self):
        period = 60 / 125
        beats = np.arange(64) * period
        beats = np.delete(beats, [10, 11, 30, 45])  # breakdown gaps
        assert 60 / beatgrid.fit_period(beats, 64) == pytest.approx(125, abs=0.01)

    def test_extra_beats_are_rejected(self):
        period = 60 / 128
        beats = np.sort(np.concatenate([np.arange(64) * period, [5.1, 12.3]]))
        assert 60 / beatgrid.fit_period(beats, 64) == pytest.approx(128, abs=0.01)

    def test_frame_jitter_stays_under_threshold(self):
        rng = np.random.default_rng(0)
        beats = np.arange(250) * (60 / 124) + rng.uniform(-0.012, 0.012, 250)
        bpms = beatgrid.window_bpms(beats, 64)
        assert np.std(bpms) < 0.05
