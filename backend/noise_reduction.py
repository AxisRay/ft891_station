"""Stateful 24 kHz PCM bridge to RNNoise's 48 kHz, 480-sample frames."""
import ctypes as C
import ctypes.util
import threading

import numpy as np
from scipy import signal


class RNNoise:
    def __init__(self):
        self.lock = threading.Lock()
        self.lib = C.CDLL(ctypes.util.find_library('rnnoise') or 'librnnoise.so.0')
        self.lib.rnnoise_create.argtypes = [C.c_void_p]
        self.lib.rnnoise_create.restype = C.c_void_p
        self.lib.rnnoise_destroy.argtypes = [C.c_void_p]
        self.lib.rnnoise_destroy.restype = None
        pointer = C.POINTER(C.c_float)
        self.lib.rnnoise_process_frame.argtypes = [C.c_void_p, pointer, pointer]
        self.lib.rnnoise_process_frame.restype = C.c_float
        self.state = self.lib.rnnoise_create(None)
        if not self.state:
            raise RuntimeError('RNNoise 初始化失败')
        self.filter = signal.firwin(63, 10800, fs=48000)
        self.up_state = np.zeros(62)
        self.down_state = np.zeros(62)
        self.pending = np.empty(0, dtype=np.float32)

    def process(self, packet):
        with self.lock:
            if not self.state:
                return packet
            pcm = np.frombuffer(packet, dtype='<i2')
            up = np.zeros(len(pcm)*2)
            up[::2] = pcm
            up, self.up_state = signal.lfilter(self.filter*2, [1], up, zi=self.up_state)
            self.pending = np.concatenate((self.pending, up.astype(np.float32)))
            count = len(self.pending)//480
            if not count:
                return b''
            output = np.empty(count*480, dtype=np.float32)
            pointer = C.POINTER(C.c_float)
            for index in range(count):
                frame = self.pending[index*480:(index+1)*480]
                target = output[index*480:(index+1)*480]
                # RNNoise uses float samples in the signed 16-bit PCM scale.
                self.lib.rnnoise_process_frame(self.state, target.ctypes.data_as(pointer), frame.ctypes.data_as(pointer))
            self.pending = self.pending[count*480:].copy()
            output, self.down_state = signal.lfilter(self.filter, [1], output, zi=self.down_state)
            return np.clip(output[::2], -32768, 32767).astype('<i2').tobytes()

    def close(self):
        with self.lock:
            if self.state:
                self.lib.rnnoise_destroy(self.state)
                self.state = None
