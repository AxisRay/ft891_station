"""Synthetic PCM only. No application lifespan or serial/audio devices."""
import base64
import unittest
import numpy as np
from backend.sstv import Decoder, MODES, encode


class SSTVTests(unittest.TestCase):
    def decode(self, pcm, mode='auto'):
        d = Decoder(mode)
        events = []
        for i in range(0, len(pcm), 1994):
            events.extend(d.feed(pcm[i:i+1994]))
        return events

    def test_complete_modes_and_color_pairs_with_noise(self):
        for name, mode in MODES.items():
            with self.subTest(name=name):
                image = np.empty((mode.height, 320, 4), np.uint8)
                colors = np.array([[210, 60, 70, 255], [50, 190, 80, 255], [60, 80, 210, 255], [100, 100, 100, 255]])
                image[:] = np.repeat(colors, 80, axis=0)
                pcm = np.frombuffer(encode(image.tobytes(), name, 24000), '<i2').astype(float)
                # Reproducible low-level noise, including the VIS header.
                pcm += np.random.default_rng(36).normal(0, 250, len(pcm))
                events = self.decode(np.clip(pcm, -32768, 32767).astype('<i2').tobytes())
                self.assertEqual(next(e for e in events if e['type'] == 'start')['id'], name)
                rows = [e for e in events if e['type'] == 'line']
                self.assertEqual(len(rows), mode.height)
                self.assertEqual([r['row'] for r in rows], list(range(mode.height)))
                self.assertTrue(any(e['type'] == 'complete' for e in events))
                for row in (0, 1, mode.height-2, mode.height-1):
                    rgb = np.frombuffer(base64.b64decode(rows[row]['pixels']), np.uint8).reshape(320, 4)
                    for c in range(4):
                        self.assertTrue(np.all(np.abs(rgb[c*80+40, :3].astype(int)-colors[c, :3]) < 15), (name, row, c, rgb[c*80+40]))

    def test_robot_luminance_rows_are_distinct(self):
        image = np.full((240, 320, 4), 255, np.uint8)
        image[::2, :, :3] = 70; image[1::2, :, :3] = 180
        rows = [e for e in self.decode(encode(image.tobytes(), 'R36', 24000)) if e['type'] == 'line']
        self.assertEqual(len(rows), 240)
        for row in (0, 1, 238, 239):
            pixel = np.frombuffer(base64.b64decode(rows[row]['pixels']), np.uint8)[400:403]
            self.assertTrue(np.all(np.abs(pixel.astype(int)-(180 if row % 2 else 70)) < 8))

    def test_manual_mode_recovers_without_vis(self):
        image = np.full((240, 320, 4), 128, np.uint8)
        pcm = encode(image.tobytes(), 'R36', 24000)
        middle = pcm[int((.91+10*.15)*24000)*2:]
        events = self.decode(middle, 'R36')
        self.assertTrue(any(e['type'] == 'start' and e['manual'] for e in events))
        self.assertGreater(sum(e['type'] == 'line' for e in events), 200)
        self.assertFalse(any(e['type'] == 'start' for e in self.decode(middle)))

    def test_bad_parity_silence_and_invalid_inputs(self):
        image = np.full((240, 320, 4), 128, np.uint8)
        pcm = np.frombuffer(encode(image.tobytes(), 'R36', 24000), '<i2').copy()
        t = np.arange(round(.85*24000), round(.88*24000))
        pcm[t] = np.sin(2*np.pi*1300*t/24000)*12000
        self.assertFalse(any(e['type'] == 'start' for e in self.decode(pcm.tobytes())))
        self.assertEqual(self.decode(bytes(48000)), [])
        with self.assertRaises(ValueError): Decoder('unknown')
        with self.assertRaises(ValueError): encode(bytes(4), 'R36')
        with self.assertRaises(ValueError): Decoder().feed(b'X')

    def test_independent_robot_reference_vis_and_timing(self):
        # Independent constant-tone reference, not produced by encode().
        segments = [(1900,.3),(1200,.01),(1900,.3),(1200,.03)]
        segments += [(1100 if b in (3,7) else 1300,.03) for b in range(8)]
        segments += [(1200,.03)]
        for row in range(8):
            segments += [(1200,.009),(1500,.003),(1900,.088),(1500 if row%2==0 else 2300,.0045),(1900,.0015),(1900,.044)]
        segments += [(1500,.01)]
        pcm = np.concatenate([(np.sin(2*np.pi*f*np.arange(round(s*24000))/24000)*12000).astype('<i2') for f,s in segments])
        events = self.decode(pcm.tobytes())
        rows = [e for e in events if e['type'] == 'line']
        self.assertEqual(len(rows), 8)
        pixel = np.frombuffer(base64.b64decode(rows[0]['pixels']), np.uint8)[400:403]
        self.assertTrue(np.all(np.abs(pixel.astype(int)-127) < 8))


if __name__ == '__main__': unittest.main()
