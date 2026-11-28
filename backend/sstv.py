"""Offline SSTV modem. Raw 24 kHz PCM enters before NR, Opus and browser playback.

Timings: OK2MNM SSTV Handbook. Robot 36: BT.601 Y/Cr/Cb, 4:2:0.
All work is bounded to one frame; no serial/audio devices are opened here.
"""
import base64
from dataclasses import dataclass

import numpy as np
from scipy.signal import firwin, lfilter

RATE = 24000

@dataclass(frozen=True)
class Mode:
    id: str
    name: str
    vis: int
    height: int
    sync: float
    line: float
    width: int = 320

    def info(self):
        return {'id': self.id, 'name': self.name, 'width': self.width, 'height': self.height}

MODES = {
    'M2': Mode('M2', 'Martin M2', 40, 256, .004862, .004862+4*.000572+3*.073216),
    'R36': Mode('R36', 'Robot 36', 8, 240, .009, .15),
}


def encode(image, mode='M2', rate=48000):
    if mode not in MODES or rate not in (24000, 48000):
        raise ValueError('SSTV 模式或采样率无效')
    m = MODES[mode]
    if len(image) != m.width*m.height*4:
        raise ValueError('SSTV 图片尺寸无效')
    rgb = np.frombuffer(image, dtype=np.uint8).reshape(m.height, m.width, 4)[:, :, :3].astype(np.float64)
    frequencies, durations = [], []

    def tone(hz, duration):
        frequencies.append(float(hz))
        durations.append(duration)

    tone(1900, .3); tone(1200, .01); tone(1900, .3); tone(1200, .03)
    bits = [(m.vis >> b) & 1 for b in range(7)]
    for bit in bits + [sum(bits) % 2]:
        tone(1100 if bit else 1300, .03)
    tone(1200, .03)
    if mode == 'R36':
        ycc = rgb @ np.array([[.299, .5, -.168736], [.587, -.418688, -.331264], [.114, -.081312, .5]])
        ycc[:, :, 1:] += 128
        ycc = np.clip(ycc, 0, 255)
    for row in range(m.height):
        tone(1200, m.sync)
        if mode == 'M2':
            tone(1500, .000572)
            for c in (1, 2, 0):
                for value in rgb[row, :, c]:
                    tone(1500+value*800/255, .073216/m.width)
                tone(1500, .000572)
        else:
            tone(1500, .003)
            for value in ycc[row, :, 0]:
                tone(1500+value*800/255, .088/m.width)
            tone(2300 if row % 2 else 1500, .0045); tone(1900, .0015)
            first = row-row % 2
            chroma = ycc[first:first+2, :, 2 if row % 2 else 1].reshape(2, 160, 2).mean(axis=(0, 2))
            for value in chroma:
                tone(1500+value*800/255, .044/160)
    tone(1500, .01)
    ends = np.rint(np.cumsum(durations)*rate).astype(np.int64)
    hz = np.repeat(np.asarray(frequencies), np.diff(np.r_[0, ends]))
    phase = np.cumsum(hz*(2*np.pi/rate))
    return np.rint(np.sin(phase)*12000).astype('<i2').tobytes()


class Decoder:
    """Streaming complex FM discriminator with FIR filtering and VIS parity checks.

    A manual mode can start at the next valid line sync when the VIS was missed.
    """
    def __init__(self, mode='auto'):
        if mode != 'auto' and mode not in MODES:
            raise ValueError('不支持的 SSTV 接收模式')
        self.selected = mode
        self.filter = firwin(65, 1100, fs=RATE)
        self.reset()

    def reset(self):
        self.zi = np.zeros(len(self.filter)-1, dtype=np.complex128)
        self.last = 0j
        self.clock = 0
        self.history = np.empty(0)
        self.history_start = 0
        self.low_start = None
        self.line_start = None
        self.mode = None
        self.row = -1
        self.pair = None
        self.events = []
        self.rms = -140.0
        self.last_sync = None
        self.manual_sync = None
        self.smooth = np.zeros(7)

    def read(self, indices):
        idx = np.rint(indices).astype(np.int64)-self.history_start
        return self.history[np.clip(idx, 0, len(self.history)-1)]

    def start(self, mode):
        self.mode, self.row, self.pair = mode, 0, None
        self.events.append({'type': 'start', **mode.info(), 'manual': self.selected != 'auto'})

    def sync_end(self, end, start):
        duration = (end-start)/RATE
        if .022 < duration < .046:
            # Average the central 12 ms of each bit, rather than sampling a single period.
            centers = start-(.225-np.arange(8)*.03)*RATE
            windows = centers[:, None]+np.arange(-144, 145, 12)[None, :]
            if windows.min() < self.history_start:
                return
            values = np.median(self.read(windows), axis=1)
            bits = values < 1200
            code = sum(int(bits[b]) << b for b in range(7))
            mode = next((m for m in MODES.values() if m.vis == code), None)
            if (mode and (self.selected == 'auto' or self.selected == mode.id)
                    and not int(bits.sum()) % 2 and np.all(np.abs(values-np.where(bits, 1100, 1300)) < 65)):
                self.start(mode)
                self.last_sync = end
                self.line_start = end-round(mode.sync*RATE) if duration > .03+mode.sync*.5 else None
                return
        mode = self.mode or MODES.get(self.selected)
        if mode and abs(duration-mode.sync) < .002:
            if self.row < 0:
                if self.selected == 'auto':
                    return
                # Two regularly spaced syncs reject isolated tone bursts in manual mode.
                previous, self.manual_sync = self.manual_sync, start
                if previous is None or abs((start-previous)/RATE-mode.line) > .004:
                    return
                self.start(mode)
            self.line_start = start
            self.last_sync = end

    def finish_line(self):
        mode = self.mode
        xs = np.arange(320)+.5
        def scan(start, duration):
            return np.clip((self.read(self.line_start+(start+xs*duration/320)*RATE)-1500)*255/800, 0, 255)
        if mode.id == 'M2':
            rgb = np.empty((320, 3))
            for c, channel in enumerate((1, 2, 0)):
                rgb[:, channel] = scan(.004862+.000572+c*(.073216+.000572), .073216)
            self.emit(self.row, rgb)
        else:
            y = scan(.012, .088)
            chroma = scan(.106, .044)
            cr = self.read(np.array([self.line_start+.102*RATE]))[0] < 1900
            if cr:
                self.pair = (self.row, y, chroma)
            elif self.pair and self.pair[0] == self.row-1:
                r, b = self.pair[2]-128, chroma-128
                for row, luma in ((self.pair[0], self.pair[1]), (self.row, y)):
                    self.emit(row, np.column_stack((luma+1.402*r, luma-.714136*r-.344136*b, luma+1.772*b)))
                self.pair = None
            else:
                self.pair = None
        self.row += 1
        if self.row >= mode.height:
            self.row = -1
            self.events.append({'type': 'complete', **mode.info()})
        self.line_start = None

    def emit(self, row, rgb):
        rgba = np.full((320, 4), 255, dtype=np.uint8)
        rgba[:, :3] = np.rint(np.clip(rgb, 0, 255)).astype(np.uint8)
        self.events.append({'type': 'line', 'row': row, 'pixels': base64.b64encode(rgba.tobytes()).decode()})

    def feed(self, pcm):
        if len(pcm) % 2:
            raise ValueError('无效的 SSTV PCM')
        # Process bounded blocks, keeping complete line history across packet boundaries.
        result = []
        for offset in range(0, len(pcm), 4800):
            self.events = []
            samples = np.frombuffer(pcm[offset:offset+4800], dtype='<i2').astype(np.float64)/32768
            if not samples.size:
                continue
            self.rms = float(20*np.log10(max(np.sqrt(np.mean(samples*samples)), 1e-7)))
            t = self.clock+np.arange(len(samples))
            mixed = samples*np.exp(-2j*np.pi*1900*t/RATE)
            analytic, self.zi = lfilter(self.filter, [1], mixed, zi=self.zi)
            previous = np.r_[self.last, analytic[:-1]]
            hz = 1900+np.angle(analytic*np.conj(previous))*RATE/(2*np.pi)
            self.last = analytic[-1]
            hz, self.smooth = lfilter(np.ones(8)/8, [1], hz, zi=self.smooth)
            hz[np.abs(analytic) < .0001] = 0
            self.history = np.r_[self.history, hz]
            mask = (hz > 1150) & (hz < 1250)
            # Run boundaries are the only sync events; avoid a Python loop per PCM sample.
            boundaries = np.r_[0, np.flatnonzero(mask[1:] != mask[:-1])+1, len(mask)]
            for a, b in zip(boundaries[:-1], boundaries[1:]):
                if mask[a]:
                    if self.low_start is None:
                        self.low_start = self.clock+int(a)
                elif self.low_start is not None:
                    end, start = self.clock+int(a), self.low_start
                    self.low_start = None
                    if self.line_start is not None and end >= self.line_start+(self.mode.line+.001)*RATE:
                        self.finish_line()
                    self.sync_end(end, start)
            self.clock += len(samples)
            if self.line_start is not None and self.clock >= self.line_start+(self.mode.line+.001)*RATE:
                self.finish_line()
            if self.last_sync is not None and self.clock-self.last_sync > RATE:
                self.mode = None; self.row = -1; self.line_start = None; self.pair = None; self.last_sync = None
                self.events.append({'type': 'notice', 'message': '同步信号中断，等待重新同步'})
            keep = int(RATE*.6)
            if len(self.history) > keep:
                self.history = self.history[-keep:]
            self.history_start = self.clock-len(self.history)
            result.extend(self.events)
        return result
