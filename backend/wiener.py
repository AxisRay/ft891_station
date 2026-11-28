"""Streaming, adjustable Wiener-style spectral suppression for 24 kHz PCM."""
import numpy as np


class Wiener:
    def __init__(self, strength=50):
        self.strength = float(np.clip(strength, 0, 100)) / 100
        self.size = 512
        self.hop = 240
        self.window = np.sqrt(np.hanning(self.size)).astype(np.float32)
        self.input = np.empty(0, dtype=np.float32)
        self.output = np.zeros(self.size - self.hop, dtype=np.float32)
        self.norm = np.zeros(self.size - self.hop, dtype=np.float32)
        self.noise_history = np.empty((0, self.size // 2 + 1), dtype=np.float32)
        self.history_size = 100  # one second of 10 ms spectral estimates

    def process(self, packet):
        pcm = np.frombuffer(packet, dtype='<i2').astype(np.float32)
        if not len(pcm):
            return b''
        data = np.concatenate((self.input, pcm))
        result = []
        position = 0
        while position + self.size <= len(data):
            frame = data[position:position + self.size]
            spectrum = np.fft.rfft(frame * self.window)
            power = (spectrum.real * spectrum.real + spectrum.imag * spectrum.imag).astype(np.float32)
            self.noise_history = np.concatenate((self.noise_history, power[None, :]), axis=0)[-self.history_size:]
            noise = (np.percentile(self.noise_history, 20, axis=0).astype(np.float32)
                     if len(self.noise_history) >= 20 else np.zeros_like(power))
            ratio = power / (power + noise + 1e-12)
            # At 0% the filter is transparent; higher settings lower the Wiener gain floor.
            exponent = 0.5 + 2.5 * self.strength
            floor = 1.0 - 0.96 * self.strength
            gain = np.maximum(floor, ratio ** exponent)
            filtered = np.fft.irfft(spectrum * gain, n=self.size).astype(np.float32) * self.window
            self.output += filtered[:self.size - self.hop]
            self.norm += self.window[:self.size - self.hop] ** 2
            emitted = self.output[:self.hop] / np.maximum(self.norm[:self.hop], 1e-5)
            result.append(emitted.copy())
            self.output[:-self.hop] = self.output[self.hop:]
            self.output[-self.hop:] = 0
            self.norm[:-self.hop] = self.norm[self.hop:]
            self.norm[-self.hop:] = 0
            position += self.hop
        self.input = data[position:].copy()
        if not result:
            return b''
        output = np.concatenate(result)
        return np.clip(output, -32768, 32767).astype('<i2').tobytes()

    def close(self):
        pass
