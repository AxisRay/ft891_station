"""Streaming FFT and receive-only AM/FM/SSB/CW demodulator."""
import numpy as np
from scipy import signal, fft

NFFT = 32768
FFT_WINDOW = np.hanning(NFFT).astype(np.float32)
FFT_WINDOW_SUM = FFT_WINDOW.sum()
FT8_DISPLAY_NFFT = 4096
FT8_DISPLAY_WINDOW = np.hanning(FT8_DISPLAY_NFFT).astype(np.float32)
FT8_DISPLAY_WINDOW_SUM = FT8_DISPLAY_WINDOW.sum()
AUDIO_RATE = 24000


class Demodulator:
    def __init__(self, rate, mode, width):
        self.rate, self.mode, self.width = rate, mode, width
        self.step = max(1, round(rate / 48000))
        self.offset = 0
        self.previous = 1 + 0j
        # A fixed starting level suppresses weak HF signals for tens of seconds
        # after each retune. Initialize from the first actual audio block.
        self.level = None
        # FM phase detection needs double precision near deep signal nulls.
        self.complex_dtype = np.complex128 if mode == 'FM' else np.complex64
        filter_dtype = np.float64 if mode == 'FM' else np.float32
        intermediate = rate / self.step
        # Remove frequencies that would alias before narrowing the passband.
        # Running the long narrow filter at RF rate cannot keep up on the Pi.
        self.coarse = signal.firwin(16 * self.step + 1, intermediate * .4, fs=rate).astype(filter_dtype)
        self.coarse_state = np.zeros(len(self.coarse) - 1, dtype=self.complex_dtype)
        self.mixer_key = None
        self.mixer = None
        transition = max(60, min(width / 4, 400))
        taps = min(65537, int(4 * intermediate / transition) | 1)
        self.rf = signal.firwin(taps, min(width / 2, intermediate / 2 - 1000),
                                fs=intermediate, window=("kaiser", 7.5)).astype(filter_dtype)
        self.rf_state = np.zeros(len(self.rf) - 1, dtype=self.complex_dtype)
        self.rf_fft = {}
        intermediate = rate / self.step
        # Continuous anti-alias filtering before audio-rate interpolation.
        audio_cutoff = min(10000, width / 2) if mode == "AM" else (
            min(4000, width / 4) if mode == "FM" else
            700 + width / 2 if mode == "CW" else 200 + width)
        self.resample_filter = signal.firwin(161, min(audio_cutoff, 10000, intermediate * .4), fs=intermediate)
        self.audio_state = np.zeros(160)
        self.audio_index = 0
        self.next_audio_at = 0.0
        self.last_audio = 0.0
        self.dc = signal.butter(2, 80, "highpass", fs=AUDIO_RATE, output="sos")
        self.dc_state = np.zeros((len(self.dc), 2))

    def process(self, iq, frequency_offset=0):
        count = len(iq)
        # Shift the wanted sideband to DC before a symmetric complex lowpass.
        shift = 0
        if self.mode in ("USB", "LSB"):
            shift = (1 if self.mode == "USB" else -1) * (200 + self.width / 2)
        frequency = frequency_offset + shift
        if frequency:
            # Reuse the oscillator within a block and rotate its initial phase.
            # RF-rate complex exponentials otherwise dominate each audio block.
            key = (frequency, count)
            if key != self.mixer_key:
                self.mixer = np.exp(-2j * np.pi * frequency * np.arange(count) / self.rate).astype(self.complex_dtype)
                self.mixer_key = key
            phase = self.complex_dtype(np.exp(-2j * np.pi * ((frequency * self.offset / self.rate) % 1)))
            iq = iq * (self.mixer * phase)
        extended = np.concatenate((self.coarse_state, iq))
        self.coarse_state = extended[-(len(self.coarse) - 1):].copy()
        start = (-self.offset) % self.step
        positions = np.arange(start, len(iq), self.step) + self.offset
        # Polyphase FIR computes only the samples retained by decimation.
        coarse_skip = (len(self.coarse) - 1) // self.step
        iq = signal.upfirdn(self.coarse, extended[start:], down=self.step)[coarse_skip:coarse_skip+len(positions)]
        if not len(iq):
            self.offset += count
            return np.empty(0, dtype="<i2")
        extended = np.concatenate((self.rf_state, iq))
        size = fft.next_fast_len(len(extended))
        if size not in self.rf_fft:
            self.rf_fft[size] = fft.fft(self.rf, size)
        iq = fft.ifft(fft.fft(extended, size) * self.rf_fft[size])[len(self.rf)-1:len(extended)]
        self.rf_state = extended[-(len(self.rf) - 1):].copy()
        if self.mode in ("USB", "LSB"):
            iq *= np.exp(2j * np.pi * shift * positions / self.rate)
        elif self.mode == "CW":
            iq *= np.exp(2j * np.pi * 700 * positions / self.rate)
        self.offset += count
        if not len(iq):
            return np.empty(0, dtype="<i2")
        if self.mode == "AM":
            audio = np.abs(iq)
        elif self.mode == "FM":
            audio = np.angle(iq * np.conj(np.r_[self.previous, iq[:-1]]))
            self.previous = iq[-1]
        else:
            audio = iq.real
        audio, self.audio_state = signal.lfilter(self.resample_filter, [1], audio, zi=self.audio_state)
        # Time-based interpolation retains the output sample phase across blocks.
        source = np.arange(-1, len(audio)) + self.audio_index
        ratio = self.rate / self.step / AUDIO_RATE
        output_at = np.arange(self.next_audio_at, self.audio_index + len(audio) - 1, ratio)
        values = np.r_[self.last_audio, audio]
        self.last_audio = float(audio[-1])
        self.audio_index += len(audio)
        if len(output_at):
            self.next_audio_at = output_at[-1] + ratio
        audio = np.interp(output_at, source, values)
        if not len(audio):
            return np.empty(0, dtype="<i2")
        audio, self.dc_state = signal.sosfilt(self.dc, audio, zi=self.dc_state)
        rms = float(np.sqrt(np.mean(audio ** 2)) + 1e-9)
        release = np.exp(-len(audio) / (AUDIO_RATE * .8))
        self.level = rms if self.level is None else max(rms, self.level * release)
        audio = np.clip(audio * (.16 / max(self.level, 1e-7)), -.95, .95)
        return (audio * 32767).astype("<i2")

def spectrum(iq, rate, center):
    if len(iq) < NFFT:
        return None
    bins = fft.fftshift(fft.fft(iq[-NFFT:] * FFT_WINDOW)) / FFT_WINDOW_SUM
    db = 20 * np.log10(np.maximum(np.abs(bins), 1e-9))
    return {"center": center, "sample_rate": rate,
            "bins": np.maximum(db[::2], db[1::2]).round(1).tolist()}


class FT8Spectrum:
    """Fast 3 kHz display; its coarse FFT is independent of FT8 decoding audio."""
    def __init__(self):
        self.key = None

    def reset(self, rate, dial_frequency):
        self.rate = rate
        self.step = max(1, round(rate / 48000))
        self.output_rate = rate / self.step
        self.dial_frequency = dial_frequency
        self.offset = 0
        self.coarse = signal.firwin(16 * self.step + 1, self.output_rate * .4, fs=rate).astype(np.float32)
        self.coarse_state = np.zeros(len(self.coarse) - 1, dtype=np.complex64)
        self.mixer_key = None
        self.mixer = None
        self.samples = np.empty(0, dtype=np.complex64)
        self.key = (rate, dial_frequency)

    def process(self, iq, rate, center, dial_frequency, render=True):
        if self.key != (rate, dial_frequency):
            self.reset(rate, dial_frequency)
        count = len(iq)
        frequency = dial_frequency + 1500 - center
        if frequency:
            key = (frequency, count)
            if key != self.mixer_key:
                self.mixer = np.exp(-2j * np.pi * frequency * np.arange(count) / self.rate).astype(np.complex64)
                self.mixer_key = key
            phase = np.complex64(np.exp(-2j * np.pi * ((frequency * self.offset / self.rate) % 1)))
            iq = iq * (self.mixer * phase)
        extended = np.concatenate((self.coarse_state, iq))
        self.coarse_state = extended[-(len(self.coarse) - 1):].copy()
        start = (-self.offset) % self.step
        positions = np.arange(start, len(iq), self.step)
        skip = (len(self.coarse) - 1) // self.step
        decimated = signal.upfirdn(self.coarse, extended[start:], down=self.step)[skip:skip + len(positions)]
        self.offset += count
        if len(decimated):
            self.samples = np.concatenate((self.samples, decimated))[-FT8_DISPLAY_NFFT:]
        if not render or len(self.samples) < FT8_DISPLAY_NFFT:
            return None
        bins = fft.fftshift(fft.fft(self.samples * FT8_DISPLAY_WINDOW)) / FT8_DISPLAY_WINDOW_SUM
        db = 20 * np.log10(np.maximum(np.abs(bins), 1e-9))
        return {"center": dial_frequency + 1500, "sample_rate": self.output_rate,
                "bins": db.round(1).tolist()}
