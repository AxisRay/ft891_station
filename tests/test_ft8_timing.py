"""Slot timing and TX metadata with synthetic PCM and mocked decoder processes."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import time
import shutil
import subprocess
import wave
import unittest
from unittest.mock import patch
from backend.ft8 import FT8Service


class FT8TimingTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        root = Path(self.directory.name)
        self.context = {'rig': {'tx': False}, 'receiver': {'frequency': 14074000}}
        self.service = FT8Service(root / 'log.sqlite', root / 'profile.json', lambda: self.context)
        self.service.update_profile({'callsign': 'TEST1', 'grid': 'IO91'})

    def tearDown(self):
        self.directory.cleanup()

    def test_receiving_requires_recent_pcm_not_just_an_active_request(self):
        service = self.service
        with patch('backend.ft8.time.monotonic', return_value=100) as monotonic, patch('backend.ft8.time.time', return_value=1500):
            service.set_active(True)
            self.assertTrue(service.state()['active'])
            self.assertFalse(service.state()['receiving'])
            self.assertIsNone(service.state()['audio_age_ms'])
            service.submit(b'')
            self.assertFalse(service.state()['receiving'])
            service.submit(bytes(4800))
            self.assertTrue(service.state()['receiving'])
            self.assertEqual(service.state()['audio_age_ms'], 0)
            monotonic.return_value = 101
            self.assertTrue(service.state()['receiving'])
            monotonic.return_value = 102
            state = service.state()
            self.assertTrue(state['active'])
            self.assertFalse(state['receiving'])
            self.assertEqual(state['audio_age_ms'], 2000)
            service.submit(bytes(4800))
            self.assertTrue(service.state()['receiving'])
            service.set_active(False)
            self.assertFalse(service.state()['receiving'])
            service.set_active(True)
            self.assertFalse(service.state()['receiving'])

    def test_early_and_complete_windows_are_each_decoded_once(self):
        service = self.service
        service.set_active(True)
        with patch('backend.ft8.threading.Thread') as thread, patch('backend.ft8.time.time', return_value=1500.05) as clock:
            service.submit(bytes(int(12.8 * 24000) * 2))
            thread.assert_not_called()
            clock.return_value = 1513.6
            service.submit(bytes(4800))
            self.assertEqual(thread.call_count, 1)
            args = thread.call_args.kwargs['args']
            self.assertEqual(args[2], 100)
            self.assertFalse(args[1]['rig']['tx'])
            clock.return_value = 1515.01
            service.submit(bytes(4800))
            self.assertEqual(thread.call_count, 2)
            clock.return_value = 1528.6
            service.submit(bytes(int(12.8 * 24000) * 2))
            self.assertEqual(thread.call_count, 3)
            self.assertEqual(thread.call_args.kwargs['args'][2], 101)

    def test_partial_slot_retains_boundary_decode(self):
        self.service.set_active(True)
        with patch('backend.ft8.threading.Thread') as thread, patch('backend.ft8.time.time', return_value=1513.1) as clock:
            self.service.submit(bytes(4800))
            thread.assert_not_called()
            clock.return_value = 1515.1
            self.service.submit(bytes(4800))
            self.assertEqual(thread.call_args.kwargs['args'][2], 100)

    def test_rx_timestamp_is_slot_start_and_tx_has_actual_audio_frequency(self):
        output = SimpleNamespace(stdout='000000 +12.0 +0.10 2075 ~ TEST1 JA1ABC PM95\n')
        with patch('backend.ft8.subprocess.run', return_value=output):
            self.service._decode(bytes(12000 * 26), self.context, 100)
            self.service._decode(bytes(12000 * 30), self.context, 100)
        self.assertEqual(len(self.service.state()['messages']), 1)
        rx = self.service.state()['messages'][0]
        self.assertEqual(rx['utc'], '00:25:00')
        self.assertEqual(rx['audio_frequency'], 2075)
        self.service.record_transmission('JA1ABC TEST1 +12', self.context, audio_frequency=1735, slot_time=1515)
        tx = self.service.state()['messages'][-1]
        self.assertEqual(tx['utc'], '00:25:15')
        self.assertEqual(tx['slot'], 101)
        self.assertEqual(tx['audio_frequency'], 1735)
        self.assertEqual(tx['dial_frequency'], 14074000)

    @unittest.skipUnless(shutil.which('ft8-encode') and shutil.which('ft8-decode'), 'Native offline FT8 tools are only required in the candidate image')
    def test_real_generated_pcm_decodes_with_early_window(self):
        self.service.update_profile({'callsign': 'BA1AA', 'grid': 'OM89'})
        path = Path(self.directory.name) / 'generated.wav'
        subprocess.run(['ft8-encode', 'BA1AA JA1ABC +03', str(path), '1735'], check=True, capture_output=True, timeout=4)
        with wave.open(str(path), 'rb') as wav:
            pcm = wav.readframes(13 * 12000)
        self.service._decode(pcm, self.context, 100)
        self.assertIn('BA1AA JA1ABC +03', [row['message'] for row in self.service.state()['messages']])


if __name__ == '__main__':
    unittest.main()
