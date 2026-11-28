import threading
import time
import unittest
from unittest.mock import Mock

import numpy as np

from backend.core import Controller
from backend.rig_audio import audio_spectrum, RigAudioCapture, RATE, NFFT


class RigAudioTests(unittest.TestCase):
    def test_frequency_axis_and_full_scale_reference(self):
        pcm = (np.sin(2*np.pi*1500*np.arange(NFFT)/RATE)*16384).astype('<i2')
        frame = audio_spectrum(pcm)
        peak = int(np.argmax(frame['bins']))
        self.assertAlmostEqual(peak*frame['bin_hz'], 1500, delta=frame['bin_hz'])
        self.assertAlmostEqual(frame['bins'][peak], -6.02, delta=.1)
        self.assertAlmostEqual(frame['rms_dbfs'], -9.03, delta=.1)
        self.assertEqual((len(frame['bins'])-1)*frame['bin_hz'], 6000)

    def test_silence_dc_and_short_buffers(self):
        self.assertIsNone(audio_spectrum(np.zeros(100, dtype=np.int16)))
        for value in (0, 12000):
            frame = audio_spectrum(np.full(NFFT, value, dtype=np.int16))
            self.assertTrue(np.isfinite(frame['bins']).all())
            self.assertLess(max(frame['bins']), -120)

    def test_capture_only_for_remote_viewer_and_online_radio(self):
        c = Controller()
        hub = Mock()
        hub.listeners = {'rig_audio':set()}
        published = threading.Event()
        hub.publish.side_effect = lambda *_: published.set()
        closed = threading.Event()
        tone = (np.sin(2*np.pi*1000*np.arange(4800)/RATE)*12000).astype('<i2').tobytes()
        class Reader:
            def __init__(self, device):
                self.pending=tone
            def read(self):
                time.sleep(.01)
                # Include odd-length chunks to exercise PCM sample alignment.
                if len(self.pending)<499:self.pending+=tone
                data,self.pending=self.pending[:499],self.pending[499:]
                return data
            def close(self):closed.set()
        factory = Mock(side_effect=Reader)
        capture = RigAudioCapture(c, hub, '/fake', reader_factory=factory)
        capture.start()
        try:
            c.update_rig(online=True)
            time.sleep(.15)
            factory.assert_not_called()
            c.update_rig(online=False)
            hub.listeners['rig_audio'].add('viewer')
            time.sleep(.15)
            factory.assert_not_called()
            c.update_rig(online=True, tx=False)
            self.assertTrue(published.wait(2))
            self.assertTrue(capture.status['online'])
            c.update_rig(tx=True)
            self.assertTrue(closed.wait(1))
            self.assertFalse(capture.active())
        finally:capture.close()

    def test_radio_pcm_listener_gets_filtered_24khz_without_hardware(self):
        c = Controller(demo=True)
        c.update_rig(online=True, tx=False)
        c.acquire('test')
        event = threading.Event()
        hub = Mock()
        hub.listeners = {'rig_audio': set(), 'rig_pcm': {'audio'}}
        packets = []
        def publish(kind, value):
            if kind == 'rig_pcm':
                packets.append(value)
                if len(packets) >= 2:
                    event.set()
        hub.publish.side_effect = publish
        factory = Mock(side_effect=AssertionError('No real input allowed'))
        capture = RigAudioCapture(c, hub, '/forbidden', reader_factory=factory)
        capture.start()
        try:
            self.assertTrue(event.wait(2))
            epoch, data = packets[-1]
            self.assertEqual(epoch, c.epoch)
            samples = np.frombuffer(data, dtype='<i2')
            self.assertEqual(len(samples), 2400)
            peak = np.argmax(np.abs(np.fft.rfft(samples * np.hanning(len(samples)))))
            self.assertAlmostEqual(peak*24000/len(samples), 1000, delta=12)
            factory.assert_not_called()
        finally:
            capture.close()

    def test_demo_never_opens_a_sound_device(self):
        c = Controller(demo=True)
        c.update_rig(online=True, tx=False)
        event=threading.Event()
        hub=Mock()
        hub.listeners={'rig_audio':{'remote'}}
        hub.publish.side_effect=lambda *_:event.set()
        factory=Mock(side_effect=AssertionError('No real input allowed'))
        capture=RigAudioCapture(c,hub,'/forbidden',reader_factory=factory)
        capture.start()
        try:
            self.assertTrue(event.wait(2))
            factory.assert_not_called()
        finally:capture.close()


if __name__=='__main__':unittest.main()
