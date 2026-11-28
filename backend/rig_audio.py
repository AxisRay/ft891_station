"""Read the radio DATA OUT sound-card input and publish an audio-frequency FFT."""
import os
import select
import subprocess
import threading
import time

import numpy as np
from scipy.signal import firwin, lfilter

RATE = 48000
NFFT = 4096
LIMIT_HZ = 6000
WINDOW = np.hanning(NFFT).astype(np.float32)
DECIMATION_FILTER = firwin(63, 10000, fs=RATE)


def audio_spectrum(pcm):
    if len(pcm) < NFFT:
        return None
    samples = np.asarray(pcm[-NFFT:], dtype=np.float32) / 32768
    samples = samples - samples.mean()
    magnitude = np.abs(np.fft.rfft(samples * WINDOW)) * (2 / WINDOW.sum())
    bins = 20 * np.log10(np.maximum(magnitude[:int(LIMIT_HZ*NFFT/RATE)+1], 1e-7))
    return {'type':'rig_audio_spectrum', 'bins':np.clip(bins, -140, 0).round(2).tolist(),
            'bin_hz':RATE/NFFT, 'max_frequency':LIMIT_HZ, 'sample_rate':RATE,
            'rms_dbfs':round(float(20*np.log10(max(float(np.sqrt(np.mean(samples*samples))), 1e-7))), 2),
            'peak_dbfs':round(float(20*np.log10(max(float(np.max(np.abs(samples))), 1e-7))), 2),
            'time':time.time()}


class AlsaInput:
    def __init__(self, device):
        self.process = subprocess.Popen([
            'arecord', '-q', '-D', device, '-t', 'raw', '-f', 'S16_LE',
            '-r', str(RATE), '-c', '1', '--buffer-time=100000', '--period-time=20000',
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.error = b''
        for pipe in (self.process.stdout, self.process.stderr):
            os.set_blocking(pipe.fileno(), False)

    def read(self):
        ready, _, _ = select.select([self.process.stdout, self.process.stderr], [], [], .1)
        if self.process.stderr in ready:
            self.error = (self.error + os.read(self.process.stderr.fileno(), 4096))[-4096:]
        data = os.read(self.process.stdout.fileno(), 65536) if self.process.stdout in ready else b''
        if not data and self.process.poll() is not None:
            raise RuntimeError(self.error.decode(errors='replace').strip() or '声卡采集已停止')
        return data

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=1)
        self.process.stdout.close()
        self.process.stderr.close()


class RigAudioCapture:
    def __init__(self, controller, hub, device, reader_factory=AlsaInput):
        self.controller, self.hub, self.device = controller, hub, device
        self.reader_factory = reader_factory
        self.status = {'online':False, 'error':'等待远程查看'}
        self.stop = threading.Event()
        self._lock = threading.Lock()
        self._reopen = False
        self._paused = False
        self._reader_closed = threading.Event()
        self._reader_closed.set()
        self.thread = threading.Thread(target=self.run, daemon=True, name='rig-audio-fft')

    def start(self):
        self.thread.start()

    def set_device(self, device):
        with self._lock:
            self.device = str(device or '').strip()
            self._reopen = True

    def pause_for_test(self, timeout=2.0):
        with self._lock:
            self._paused = True
        self._reader_closed.wait(timeout)

    def resume_after_test(self):
        with self._lock:
            self._paused = False

    def active(self):
        with self._lock:
            device = self.device
            paused = self._paused
        if paused:
            return False
        if not self.controller.demo and not device:
            return False
        s = self.controller.dsp_snapshot()
        return bool(self.hub.listeners['rig_audio'] or self.hub.listeners.get('rig_pcm')) and s['rig']['online'] and not s['muted']

    def run(self):
        reader = None
        tail = np.empty(0, dtype=np.int16)
        pending = b''
        last_frame = 0.0
        next_retry = 0.0
        demo_index = 0
        filter_state = np.zeros(len(DECIMATION_FILTER)-1)
        phase = 0
        pcm_epoch = None
        try:
            while not self.stop.is_set():
                with self._lock:
                    reopen = self._reopen
                    self._reopen = False
                    current_device = self.device
                if reopen and reader:
                    reader.close()
                    reader = None
                    self._reader_closed.set()
                    tail = np.empty(0, dtype=np.int16)
                    pending = b''
                    filter_state = np.zeros(len(DECIMATION_FILTER)-1)
                    phase = 0
                    next_retry = 0.0
                if not self.active():
                    if reader:
                        reader.close()
                        reader = None
                    self._reader_closed.set()
                    tail = np.empty(0, dtype=np.int16)
                    pending = b''
                    filter_state = np.zeros(len(DECIMATION_FILTER)-1)
                    phase = 0
                    self.status = {'online':False, 'error':'等待电台接收与远程查看'}
                    self.stop.wait(.1)
                    continue
                if time.monotonic() < next_retry:
                    self.stop.wait(.1)
                    continue
                try:
                    capture_snapshot = self.controller.dsp_snapshot()
                    if self.controller.demo:
                        t = (np.arange(4800) + demo_index) / RATE
                        demo_index += 4800
                        data = (np.sin(2*np.pi*1000*t)*12000).astype('<i2').tobytes()
                        self.stop.wait(.1)
                    else:
                        if reader is None:
                            self._reader_closed.clear()
                            reader = self.reader_factory(current_device)
                        data = reader.read()
                    if not data:
                        self.stop.wait(.01)
                        continue
                    pending += data
                    count = len(pending) // 2 * 2
                    samples = np.frombuffer(pending[:count], dtype='<i2')
                    pending = pending[count:]
                    if not len(samples):
                        continue
                    snapshot = self.controller.dsp_snapshot()
                    if (self.hub.listeners.get('rig_pcm') and snapshot['audio_active'] and snapshot['rig']['online']
                            and not snapshot['muted'] and capture_snapshot['epoch'] == snapshot['epoch']):
                        if pcm_epoch != snapshot['epoch']:
                            filter_state = np.zeros(len(DECIMATION_FILTER)-1)
                            phase = 0
                            pcm_epoch = snapshot['epoch']
                        filtered, filter_state = lfilter(DECIMATION_FILTER, [1.0], samples, zi=filter_state)
                        pcm = np.clip(np.rint(filtered[phase::2]), -32768, 32767).astype('<i2').tobytes()
                        phase = (phase + len(samples)) % 2
                        self.hub.publish('rig_pcm', (snapshot['epoch'], pcm))
                    else:
                        filter_state = np.zeros(len(DECIMATION_FILTER)-1)
                        phase = 0
                    tail = np.concatenate((tail, samples))[-NFFT:]
                    if time.monotonic()-last_frame >= .1 and len(tail) >= NFFT:
                        self.status = {'online':True, 'error':''}
                        if self.active():
                            self.hub.publish('rig_audio', audio_spectrum(tail))
                        last_frame = time.monotonic()
                except (OSError, RuntimeError) as error:
                    self.status = {'online':False, 'error':str(error)[:500]}
                    if reader:
                        reader.close()
                        reader = None
                    self._reader_closed.set()
                    tail = np.empty(0, dtype=np.int16)
                    pending = b''
                    filter_state = np.zeros(len(DECIMATION_FILTER)-1)
                    phase = 0
                    next_retry = time.monotonic()+3
        finally:
            if reader:
                reader.close()
            self._reader_closed.set()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=3)
