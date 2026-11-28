"""Synthetic IQ verifies display latency/resolution; never imports hardware."""
import unittest
import numpy as np
from backend.dsp import FT8Spectrum, FT8_DISPLAY_NFFT, NFFT


class FT8DisplayTests(unittest.TestCase):
    def test_short_window_emits_a_coarser_frame_at_the_right_rf_frequency(self):
        dial, rate = 14074000, 48000
        iq = np.exp(2j * np.pi * 1000 * np.arange(FT8_DISPLAY_NFFT) / rate).astype(np.complex64)
        frame = FT8Spectrum().process(iq, rate, dial, dial)
        self.assertIsNotNone(frame)
        self.assertLess(FT8_DISPLAY_NFFT, NFFT)
        self.assertEqual(len(frame['bins']), 4096)
        peak = frame['center'] - frame['sample_rate'] / 2 + np.argmax(frame['bins']) * frame['sample_rate'] / len(frame['bins'])
        self.assertLess(abs(peak - (dial + 1000)), 12)

    def test_every_block_is_fed_even_when_not_rendering(self):
        view = FT8Spectrum()
        iq = np.ones(FT8_DISPLAY_NFFT // 2, dtype=np.complex64)
        self.assertIsNone(view.process(iq, 48000, 14074000, 14074000, render=False))
        self.assertIsNotNone(view.process(iq, 48000, 14074000, 14074000))

    def test_retuning_discards_old_samples(self):
        view = FT8Spectrum()
        view.process(np.ones(4096, dtype=np.complex64), 48000, 14074000, 14074000)
        self.assertIsNone(view.process(np.ones(2048, dtype=np.complex64), 48000, 7074000, 7074000))
