"""Streaming 24 kHz PCM adapter for WDSP's 48 kHz EMNR and NNR blocks."""
import ctypes as C
import ctypes.util
import threading

import numpy as np
from scipy import signal

_planner_lock = threading.Lock()

class WDSP:
    _block = 1024

    def __init__(self, algorithm):
        self.lock = threading.Lock()
        self.lib = C.CDLL(ctypes.util.find_library('wdsp_nr') or 'libwdsp_nr.so')
        self.lib.wdsp_create.argtypes = [C.c_int]
        self.lib.wdsp_create.restype = C.c_void_p
        self.lib.wdsp_process.argtypes = [C.c_void_p, C.POINTER(C.c_double), C.POINTER(C.c_double)]
        self.lib.wdsp_process.restype = C.c_int
        self.lib.wdsp_destroy.argtypes = [C.c_void_p]
        self.lib.wdsp_destroy.restype = None
        # FFTW planning and plan destruction must not run concurrently.
        with _planner_lock:
            self.state = self.lib.wdsp_create({'emnr': 1, 'nnr': 2, 'nnr_cw': 3}[algorithm])
        if not self.state:
            raise RuntimeError(f'WDSP {algorithm.upper()} 初始化失败')
        self.algorithm = algorithm
        self.filter = signal.firwin(63, 10800, fs=48000)
        self.up_state = np.zeros(62)
        self.down_state = np.zeros(62)
        self.pending = np.empty(0, dtype=np.float64)

    def process(self, packet):
        with self.lock:
            if not self.state:
                return packet
            pcm = np.frombuffer(packet, dtype='<i2')
            if not len(pcm):
                return b''
            # Continuous interpolation, retained across arbitrary websocket packet boundaries.
            up = np.zeros(len(pcm) * 2, dtype=np.float64)
            up[::2] = pcm.astype(np.float64) / 32768.0
            up, self.up_state = signal.lfilter(self.filter * 2, [1], up, zi=self.up_state)
            self.pending = np.concatenate((self.pending, up))
            count = len(self.pending) // self._block
            if not count:
                return b''
            processed = np.empty(count * self._block, dtype=np.float64)
            source = self.pending
            target = np.empty(self._block, dtype=np.float64)
            for index in range(count):
                frame = np.ascontiguousarray(source[index * self._block:(index + 1) * self._block])
                if self.lib.wdsp_process(self.state, frame.ctypes.data_as(C.POINTER(C.c_double)),
                                         target.ctypes.data_as(C.POINTER(C.c_double))) != self._block:
                    raise RuntimeError('WDSP 音频块处理失败')
                processed[index * self._block:(index + 1) * self._block] = target
            self.pending = source[count * self._block:].copy()
            down, self.down_state = signal.lfilter(self.filter, [1], processed, zi=self.down_state)
            return np.clip(down[::2] * 32768.0, -32768, 32767).astype('<i2').tobytes()

    def close(self):
        with self.lock:
            if self.state:
                with _planner_lock:
                    self.lib.wdsp_destroy(self.state)
                self.state = None


class EMNR(WDSP):
    def __init__(self):
        super().__init__('emnr')


class NNR(WDSP):
    def __init__(self):
        super().__init__('nnr')


class NNRCW(WDSP):
    def __init__(self):
        super().__init__('nnr_cw')
