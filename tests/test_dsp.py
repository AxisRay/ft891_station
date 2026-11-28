"""Offline synthetic IQ tests; no device or network connection is opened."""
import importlib.util
import unittest

AVAILABLE = all(importlib.util.find_spec(module) for module in ("numpy", "scipy"))


@unittest.skipUnless(AVAILABLE, "requires NumPy and SciPy")
class DSPTests(unittest.TestCase):
    def tone(self, mode, side=1, rate=192000, rf_offset=0):
        import numpy as np
        from backend.dsp import Demodulator
        t = np.arange(rate) / rate
        if mode == "AM":
            iq = 1 + .5 * np.sin(2 * np.pi * 1000 * t)
        elif mode == "FM":
            iq = np.exp(2j * np.sin(2 * np.pi * 1000 * t))
        elif mode == "CW":
            iq = np.ones(rate, dtype=complex)
        else:
            iq = np.exp(side * 2j * np.pi * 1000 * t)
        iq = iq * np.exp(2j * np.pi * rf_offset * t)
        demod = Demodulator(rate, mode, {"AM": 6000, "FM": 12000, "CW": 500}.get(mode, 2400))
        chunks = [demod.process(iq[i:i + 9371], frequency_offset=rf_offset) for i in range(0, len(iq), 9371)]
        audio = np.concatenate(chunks)
        self.assertLess(abs(len(audio) - 24000), 3)
        self.assertTrue(np.isfinite(audio).all())
        usable = audio[len(audio)//2:].astype(float)
        peak = np.argmax(abs(np.fft.rfft(usable * np.hanning(len(usable))))) * 24000 / len(usable)
        self.assertLess(abs(peak - (700 if mode == "CW" else 1000)), 8)
        return audio

    def test_five_modes_and_streaming_sample_count(self):
        for mode in ("USB", "LSB", "AM", "FM", "CW"):
            with self.subTest(mode=mode):
                self.tone(mode, -1 if mode == "LSB" else 1)

    def test_fft_frequency_axis(self):
        import numpy as np
        from backend.dsp import spectrum, NFFT
        rate = 192000
        frame = spectrum(np.exp(2j * np.pi * 12000 * np.arange(NFFT) / rate), rate, 7100000)
        index = int(np.argmax(frame["bins"]))
        frequency = frame["center"] - rate/2 + index*rate/len(frame["bins"])
        self.assertLess(abs(frequency - 7112000), 50)

    def test_hardware_rate_streaming(self):
        for mode in ('USB', 'LSB', 'CW', 'AM', 'FM'):
            with self.subTest(mode=mode):
                self.tone(mode, -1 if mode == 'LSB' else 1, rate=768000)

    def test_shared_radio_audio_tracks_frequency_away_from_sdr_center(self):
        for mode in ('USB', 'LSB', 'CW', 'AM', 'FM'):
            with self.subTest(mode=mode):
                self.tone(mode, -1 if mode == 'LSB' else 1, rate=768000, rf_offset=23000)
