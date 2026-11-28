"""Compact spectrum packets and stateful, mono 24 kHz Opus encoding."""
import ctypes as C
import ctypes.util
import struct
import threading

import numpy as np

SPECTRUM_HEADER = struct.Struct('<4sIIdddI')


def pack_spectrum(frame, frequency, visible_span):
    bins = np.asarray(frame['bins'], dtype=np.float32)
    spacing = frame['sample_rate'] / len(bins)
    base = frame['center'] - frame['sample_rate'] / 2
    # FT8 is a fixed 3 kHz window; omit padding outside the selected range.
    width = min(frame['sample_rate'], max(1000, visible_span) * (1 if frame.get('high_resolution') else 2))
    count = min(len(bins), max(1, int(np.ceil(width / spacing))))
    first = max(0, min(len(bins) - count, int(round((frequency - width / 2 - base) / spacing))))
    levels = np.clip(np.rint((bins[first:first + count] + 127.5) * 2), 0, 255).astype(np.uint8)
    center = base + (first + count / 2) * spacing
    return SPECTRUM_HEADER.pack(b'SP01', frame['epoch'], count, center,
                                count * spacing, frame['time'], int(frame['independent'])) + levels.tobytes()


class OpusEncoder:
    def __init__(self):
        self.lock = threading.Lock()
        self.lib = C.CDLL(ctypes.util.find_library('opus') or 'libopus.so.0')
        self.lib.opus_encoder_create.argtypes = [C.c_int32, C.c_int, C.c_int, C.POINTER(C.c_int)]
        self.lib.opus_encoder_create.restype = C.c_void_p
        self.lib.opus_encoder_destroy.argtypes = [C.c_void_p]
        self.lib.opus_encoder_destroy.restype = None
        self.lib.opus_encoder_ctl.argtypes = [C.c_void_p, C.c_int]
        self.lib.opus_encoder_ctl.restype = C.c_int
        self.lib.opus_encode.argtypes = [C.c_void_p, C.POINTER(C.c_int16), C.c_int,
                                         C.POINTER(C.c_ubyte), C.c_int32]
        self.lib.opus_encode.restype = C.c_int32
        error = C.c_int()
        self.state = self.lib.opus_encoder_create(24000, 1, 2049, C.byref(error))
        if not self.state or error.value:
            raise RuntimeError(f'Opus encoder initialization failed: {error.value}')
        self.pending = b''
        try:
            # Audio mode preserves weak tones as well as speech; 48 kbit/s CBR, complexity 4.
            for request, value in ((4002, 48000), (4006, 0), (4010, 4)):
                if self.lib.opus_encoder_ctl(self.state, request, C.c_int(value)) < 0:
                    raise RuntimeError('Opus encoder configuration failed')
        except Exception:
            self.close()
            raise

    def process(self, pcm):
        with self.lock:
            return self._process(pcm)

    def _process(self, pcm):
        self.pending += pcm
        packets = []
        while len(self.pending) >= 960:
            samples = np.frombuffer(self.pending[:960], dtype='<i2')
            output = (C.c_ubyte * 4000)()
            size = self.lib.opus_encode(self.state, samples.ctypes.data_as(C.POINTER(C.c_int16)),
                                        480, output, len(output))
            if size < 0:
                raise RuntimeError(f'Opus encoding failed: {size}')
            packets.append(bytes(output[:size]))
            self.pending = self.pending[960:]
        return packets

    def reset(self):
        with self.lock:
            self.pending = b''
            if self.lib.opus_encoder_ctl(self.state, 4028) < 0:
                raise RuntimeError('Opus reset failed')

    def close(self):
        with self.lock:
            if self.state:
                self.lib.opus_encoder_destroy(self.state)
                self.state = None
