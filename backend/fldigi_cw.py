# SPDX-License-Identifier: GPL-3.0-or-later
"""Receive-only Python port of fldigi CW; see third_party/fldigi/README.md.

Derived from cw.cxx (W1HKJ, AG1LE, OH2BNS, VE7IT) and fftfilt/filters.
The host supplies continuous 24 kHz PCM; no radio or playback dependencies.
"""
import re
from pathlib import Path
import numpy as np
from scipy.signal import firwin, lfilter
from .cw import MORSE


class MovingAverage:
    """Cmovavg's first-value-filled circular average."""
    def __init__(self, size):
        self.size = max(1, size)
        self.values = None
        self.index = 0

    def run(self, value):
        if self.values is None:
            self.values = [value]*self.size
            self.total = value*self.size
            return value
        self.total += value-self.values[self.index]
        self.values[self.index] = value
        self.index = (self.index+1) % self.size
        return self.total/self.size


# Preserve upstream codebook order, including prosigns and extended characters.
_TABLE = Path(__file__).resolve().parent.parent/'third_party/fldigi/cw.cxx'
_CODES = re.findall(r'\{"([.\-]+)"\s*,', _TABLE.read_text().split('int cw::normalize')[0])
_WEIGHTS = np.array([[.33 if c == '.' else 1.0 for c in code]+[0.]*(7-len(code))
                     for code in _CODES], dtype=np.float64)
_LETTERS = {code: text for text, code in MORSE.items()}
_LETTERS.update({'...-.-':'<SK>', '..-.-':'<INT>', '....--':'<HM>', '...-.':'<VE>',
                 '-.-.-.':';', '.-.-':'Ä', '.--.-':'Å', '-.-..':'Ç', '.-..-':'È',
                 '..-..':'É', '---.':'Ö', '--.--':'Ñ', '..--':'Ü'})


class Decoder:
    def __init__(self, tone=700, wpm=20):
        self.tone = self.tracked_tone = tone
        self.dot = 1.2/wpm
        self.two_dots = 2*9600/wpm
        self.tracking = MovingAverage(16)
        self.tracking.run(self.two_dots)
        self.bitfilter = MovingAverage(round(8000*1.2/wpm)//32)
        self.lower = 2*9600/min(200, wpm+20)
        self.upper = 2*9600/max(5, wpm-20)
        # Streaming anti-alias adapter, retaining phase across arbitrary packets.
        self.resample_filter = firwin(97, 3500, fs=24000)
        self.resample_state = np.zeros(96)
        self.input_count = 0
        self.phase = 0.
        self.pending = np.empty(1024, dtype=np.complex128)
        self.pending_count = 0
        self.fft_input = np.zeros(2048, dtype=np.complex128)
        self.overlap = np.zeros(1024, dtype=np.complex128)
        # fldigi matched-filter bandwidth and periodic Blackman sinc response.
        i = np.arange(1024)
        fc = (5*wpm/1.2)/8000
        impulse = 2*fc*np.sinc(2*fc*(i-512))
        impulse *= .42-.5*np.cos(2*np.pi*i/1024)+.08*np.cos(4*np.pi*i/1024)
        response = np.fft.fft(impulse, 2048)
        self.response = response/np.max(np.abs(response[:1024]))
        self.clock = self.start = self.end = 0
        self.state = 'idle'
        self.elements = []
        self.morse_text = ''
        self.last_element = 0
        self.space_sent = True
        self.sig_avg = 0.
        self.noise_floor = self.agc_peak = 1.
        self.metric = 0.
        self.locked = False
        self.warmup = []
        self.quiet_samples = 0

    def _keyup(self):
        self.end = self.clock
        duration = max(0, self.end-self.start)
        if duration < self.dot*8000/2:
            self.state = 'idle'
            return
        last = self.last_element
        if last and (2*last < duration < 4*last or 2*duration < last < 4*duration):
            if min(last, duration) >= 9600/200 and max(last, duration) <= 3*9600/5:
                self.two_dots = self.tracking.run((last+duration)/2)
                # fldigi's configured receive tracking range.
                self.two_dots = min(self.upper, max(self.lower, self.two_dots))
                self.dot = self.two_dots/16000
        self.last_element = duration
        self.elements.append(duration)
        if len(self.elements) > 6:
            self.state = 'idle'
            self.elements.clear()
        else:
            self.state = 'after'

    def _winner(self):
        vector = np.zeros(7)
        vector[:len(self.elements)] = self.elements
        maximum = float(vector.max())
        if not maximum:
            return ' '
        vector *= (1. if maximum > self.two_dots else .33)/maximum
        index = int(np.argmin(np.sum((_WEIGHTS-vector)**2, axis=1)))
        return _LETTERS.get(_CODES[index], '�')

    def _decode(self, value):
        # Establish levels in host-normalized PCM units before admitting edges.
        # 256 ms also lets the matched filter settle after a stream reset.
        if self.warmup is not None:
            self.warmup.append(value)
            if len(self.warmup) >= 128:
                self.sig_avg = float(np.mean(self.warmup))
                self.noise_floor = max(1e-12, float(np.percentile(self.warmup, 10)))
                self.agc_peak = max(1e-12, float(np.percentile(self.warmup, 90)))
                self.warmup = None
            return ''
        # decode_stream: normal attack=200, decay=1000, adaptive hysteresis.
        self.sig_avg += (value-self.sig_avg)/1000
        if value < self.sig_avg:
            rate = 200 if value < self.noise_floor else 1000
            self.noise_floor += (value-self.noise_floor)/rate
        if value > self.sig_avg:
            rate = 200 if value > self.agc_peak else 1000
            self.agc_peak += (value-self.agc_peak)/rate
        peak = max(self.agc_peak, 1e-15)
        noise, signal = self.noise_floor/peak, self.sig_avg/peak
        normalized = value/peak
        diff = signal-noise
        self.metric *= .8
        # Use a numerical floor appropriate for normalized floating PCM.
        if 1e-12 < self.noise_floor < self.sig_avg:
            self.metric += .2*min(100, max(0, 50*np.log10(self.sig_avg/self.noise_floor)))
        # fldigi's receive squelch guards key events. The host previously
        # omitted that guard, so background fluctuations became Morse text.
        admitted = self.metric >= 20 and diff > 0 and self.sig_avg > 1e-10
        self.locked = admitted
        if not admitted:
            self.quiet_samples += 16
            if self.quiet_samples >= self.dot*8000:
                self.state = 'idle'
                self.elements.clear()
                self.last_element = 0
                self.space_sent = True
            return ''
        self.quiet_samples = 0
        if normalized > signal-.2*diff and self.state != 'tone':
            if self.state == 'idle':
                self.elements.clear()
            self.start = self.clock
            self.state = 'tone'
        if normalized < noise+.7*diff and self.state == 'tone':
            self._keyup()
        if self.state == 'tone':
            return ''
        gap = max(0, self.clock-self.end)
        dot = self.dot*8000
        if 2*dot <= gap <= 4*dot and self.state == 'after':
            pattern = ''.join('-' if duration > self.two_dots else '.' for duration in self.elements)
            result = self._winner()
            if pattern:
                separator = '' if not self.morse_text or self.morse_text.endswith('/ ') else ' '
                self.morse_text = (self.morse_text.rstrip()+separator+pattern)[-12000:]
            self.elements.clear()
            self.state = 'idle'
            self.space_sent = False
            return result
        if gap > 4*dot and not self.space_sent:
            self.space_sent = True
            if self.morse_text and not self.morse_text.endswith('/ '):
                self.morse_text = self.morse_text.rstrip()+' / '
            return ' '
        return ''

    def feed(self, packet):
        pcm = np.frombuffer(packet, dtype='<i2').astype(np.float64)/32768
        filtered, self.resample_state = lfilter(self.resample_filter, [1.], pcm,
                                               zi=self.resample_state)
        samples = filtered[(-self.input_count) % 3::3]
        self.input_count += len(pcm)
        phases = self.phase+2*np.pi*self.tone/8000*np.arange(len(samples))
        mixed = samples*np.exp(1j*phases)
        self.phase = (self.phase+2*np.pi*self.tone/8000*len(samples)) % (2*np.pi)
        output = []
        offset = 0
        while offset < len(mixed):
            count = min(1024-self.pending_count, len(mixed)-offset)
            self.pending[self.pending_count:self.pending_count+count] = mixed[offset:offset+count]
            self.pending_count += count
            offset += count
            if self.pending_count != 1024:
                continue
            self.pending_count = 0
            self.fft_input[:1024] = self.pending
            block = np.fft.ifft(np.fft.fft(self.fft_input)*self.response)
            block[:1024] += self.overlap
            self.overlap[:] = block[1024:]
            for magnitude in np.abs(block[:1024])[15::16]:
                self.clock += 16
                text = self._decode(self.bitfilter.run(float(magnitude)))
                if text:
                    output.append(text)
        return ''.join(output)
