"""Offline unit tests for application-level clock & NTP offset calibration."""
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from backend import time_service as service


class TimeTests(unittest.TestCase):
    def test_validation_rejects_injection_and_unknown_timezone(self):
        self.assertEqual(service.validate_settings('ntp.example.org', 'Asia/Shanghai')['timezone'], 'Asia/Shanghai')
        for server, zone in [
            ('a\nNTP=evil', 'UTC'),
            ('-option', 'UTC'),
            ('https://ntp.org', 'UTC'),
            ('ok.org', '../../etc/passwd'),
            ('ok.org', 'Invalid/Missing'),
        ]:
            with self.assertRaises(ValueError):
                service.validate_settings(server, zone)

    def fake_socket(self, invalid=False):
        sock = MagicMock()
        sock.__enter__.return_value = sock

        def response(_):
            request = sock.send.call_args.args[0]
            t1s, t1f = struct.unpack_from('!II', request, 40)
            t1 = t1s + t1f / 2**32
            reply = bytearray(48)
            reply[0], reply[1] = 0x24, 2
            reply[24:32] = b'badnonce' if invalid else request[40:48]
            for index, timestamp in [(32, t1 + .04), (40, t1 + .05)]:
                struct.pack_into('!II', reply, index, int(timestamp), int((timestamp % 1) * 2**32))
            return bytes(reply)

        sock.recv.side_effect = response
        return sock

    def test_ntp_four_timestamp_offset_and_delay(self):
        with (
            patch.object(service.socket, 'getaddrinfo', return_value=[(2, 2, 17, '', ('127.0.0.1', 123))]),
            patch.object(service.socket, 'socket', return_value=self.fake_socket()),
            patch.object(service.time, 'time', side_effect=[1700000000, 1700000000.03, 1700000000.03]),
            patch.object(service.time, 'monotonic', side_effect=[0, .03]),
        ):
            result = service.ntp_probe('offline.example')
        self.assertAlmostEqual(result['offset_ms'], 30, delta=.01)
        self.assertAlmostEqual(result['delay_ms'], 20, delta=.01)

    def test_ntp_rejects_wrong_origin_timestamp(self):
        with (
            patch.object(service.socket, 'getaddrinfo', return_value=[(2, 2, 17, '', ('127.0.0.1', 123))]),
            patch.object(service.socket, 'socket', return_value=self.fake_socket(True)),
        ):
            with self.assertRaisesRegex(ValueError, '响应无效'):
                service.ntp_probe('offline.example')

    def test_auto_calibration_uses_system_time_when_drift_is_small(self):
        mgr = service.TimeManager(
            auto_threshold_ms=250,
            probe=lambda server: {'offset_ms': 35.0, 'delay_ms': 8.0, 'checked_at': 1700000000.0},
            system_clock=lambda: 1700000000.0,
        )
        result = mgr.sync(auto=True)
        self.assertEqual(result['source'], 'system')
        self.assertEqual(result['applied_offset_ms'], 0.0)
        self.assertTrue(result['synchronized'])
        self.assertEqual(mgr.now(), 1700000000.0)

    def test_auto_calibration_applies_offset_when_drift_is_large(self):
        mgr = service.TimeManager(
            auto_threshold_ms=250,
            probe=lambda server: {'offset_ms': 620.0, 'delay_ms': 12.0, 'checked_at': 1700000000.0},
            system_clock=lambda: 1700000000.0,
        )
        result = mgr.sync(auto=True)
        self.assertEqual(result['source'], 'ntp_auto')
        self.assertAlmostEqual(result['applied_offset_ms'], 620.0, delta=.01)
        self.assertAlmostEqual(mgr.now(), 1700000000.62, delta=.001)
        # Subsequent check measures residual error relative to calibrated clock.
        checked = mgr.check()
        self.assertAlmostEqual(checked['offset_ms'], 0.0, delta=.01)
        self.assertAlmostEqual(checked['system_offset_ms'], 620.0, delta=.01)

    def test_manual_calibration_and_settings_persistence(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'time.json'
            mgr = service.TimeManager(
                path,
                auto_threshold_ms=250,
                probe=lambda server: {'offset_ms': -80.0, 'delay_ms': 5.0, 'checked_at': 1700000000.0},
                system_clock=lambda: 1700000000.0,
            )
            saved = mgr.configure('ntp.example.org', 'Asia/Shanghai')
            self.assertEqual(saved['timezone'], 'Asia/Shanghai')
            self.assertEqual(json.loads(path.read_text()), {'ntp_server': 'ntp.example.org', 'timezone': 'Asia/Shanghai'})

            # Manual sync applies even small offsets on demand.
            synced = mgr.sync(auto=False)
            self.assertEqual(synced['source'], 'ntp_manual')
            self.assertAlmostEqual(synced['applied_offset_ms'], -80.0, delta=.01)
            self.assertAlmostEqual(mgr.now(), 1699999999.92, delta=.001)

            # Reloaded manager restores persisted ntp_server and timezone.
            reloaded = service.TimeManager(path)
            self.assertEqual(reloaded.ntp_server, 'ntp.example.org')
            self.assertEqual(reloaded.timezone, 'Asia/Shanghai')
            self.assertEqual(reloaded.source, 'system')


if __name__ == '__main__':
    unittest.main()
