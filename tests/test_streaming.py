import ctypes as C
import unittest

import numpy as np

from backend.streaming import OpusEncoder, SPECTRUM_HEADER, pack_spectrum


class TransportTests(unittest.TestCase):
    def frame(self):
        return dict(center=14200000, sample_rate=768000, epoch=12, time=1234.5,
                    independent=True, bins=np.linspace(-115, -5, 16384).tolist())

    def test_crop_keeps_half_screen_each_side_and_frequency_coordinates(self):
        frame = self.frame()
        packet = pack_spectrum(frame, frame['center'], 192000)
        magic, epoch, count, center, rate, stamp, independent = SPECTRUM_HEADER.unpack_from(packet)
        self.assertEqual((magic, epoch, count, center, rate, stamp, independent),
                         (b'SP01', 12, 8192, 14200000, 384000, 1234.5, 1))
        self.assertEqual(len(packet), 40 + count)
        decoded = np.frombuffer(packet[40:], dtype=np.uint8).astype(float) / 2 - 127.5
        np.testing.assert_allclose(decoded, frame['bins'][4096:12288], atol=.251)

    def test_crop_stays_inside_original_buffer_at_both_edges(self):
        frame = self.frame()
        for frequency in (13850000, 14550000):
            packet = pack_spectrum(frame, frequency, 192000)
            _, _, count, center, rate, _, _ = SPECTRUM_HEADER.unpack_from(packet)
            self.assertGreaterEqual(center-rate/2, frame['center']-384000)
            self.assertLessEqual(center+rate/2, frame['center']+384000)
            self.assertEqual(count, 8192)

    def test_full_span_never_duplicates_or_discards_bins(self):
        self.assertEqual(len(pack_spectrum(self.frame(), 14200000, 652800)), 40+16384)

    def test_opus_variable_pcm_packets_reset_and_native_decode(self):
        encoder = OpusEncoder()
        lib = encoder.lib
        lib.opus_decoder_create.argtypes = [C.c_int32, C.c_int, C.POINTER(C.c_int)]
        lib.opus_decoder_create.restype = C.c_void_p
        lib.opus_decode.argtypes = [C.c_void_p, C.POINTER(C.c_ubyte), C.c_int32,
                                   C.POINTER(C.c_int16), C.c_int, C.c_int]
        lib.opus_decode.restype = C.c_int
        lib.opus_decoder_destroy.argtypes = [C.c_void_p]
        error = C.c_int()
        decoder = lib.opus_decoder_create(24000, 1, C.byref(error))
        self.assertEqual(error.value, 0)
        pcm = (np.sin(np.arange(24000)*2*np.pi*700/24000)*10000).astype('<i2').tobytes()
        packets = []
        try:
            for offset in range(0, len(pcm), 1024):
                packets.extend(encoder.process(pcm[offset:offset+1024]))
            self.assertEqual(len(packets), 50)
            self.assertEqual(sum(map(len, packets)), 6000)
            output = (C.c_int16 * 480)()
            for packet in packets:
                data = (C.c_ubyte * len(packet)).from_buffer_copy(packet)
                self.assertEqual(lib.opus_decode(decoder, data, len(packet), output, 480, 0), 480)
            self.assertGreater(np.std(output), 1000)
            self.assertEqual(encoder.process(pcm[:100]), [])
            encoder.reset()
            self.assertEqual(encoder.process(pcm[:860]), [])
        finally:
            encoder.close()
            lib.opus_decoder_destroy(decoder)


if __name__ == '__main__':
    unittest.main()
