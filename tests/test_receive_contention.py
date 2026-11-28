"""Offline CAT delay tests: no serial device is opened."""
import threading
import unittest
from unittest.mock import Mock
from backend.core import Controller
from backend.hardware import CatWorker


class ReceiveContentionTests(unittest.TestCase):
    def test_serial_wait_releases_state_lock_and_rechecks_ownership(self):
        for kind in ('frontend', 'dnr', 'rf_power'):
            with self.subTest(kind=kind):
                controller = Controller()
                controller.station_mode = 'transceive'
                controller.update_rig(online=True, tx=False, mode='USB')
                controller.acquire('offline')
                worker = CatWorker(controller, '/never-open-device', 38400)
                worker.synchronize_target = Mock()  # Tested with simulated CAT in test_remote_authority.
                worker.confirm_target = Mock()
                args = {'frontend': ('offline', 'ipo', True),
                        'dnr': ('offline', True, 5), 'rf_power': ('offline', 30)}[kind]
                future = getattr(worker, 'request_' + kind)(*args)
                entered, resume = threading.Event(), threading.Event()
                def query(connection, command):
                    entered.set()
                    if not resume.wait(2):
                        raise RuntimeError('test did not resume serial')
                    return 'TX0'
                worker.query = query
                serial = Mock()
                thread = threading.Thread(target=getattr(worker, 'process_' + kind), args=(serial,))
                thread.start()
                try:
                    self.assertTrue(entered.wait(1))
                    acquired = controller.lock.acquire(timeout=.05)
                    self.assertTrue(acquired, 'CAT read must not hold the DSP state lock')
                    if acquired:
                        try:
                            self.assertTrue(controller.dsp_snapshot('offline')['owned'])
                            controller.release('offline')
                        finally:
                            controller.lock.release()
                finally:
                    resume.set()
                    thread.join(timeout=2)
                self.assertFalse(thread.is_alive())
                self.assertIsInstance(future.exception(), ValueError)
                serial.write.assert_not_called()

    def test_ptt_revoked_during_serial_read_never_transmits(self):
        c = Controller()
        c.station_mode = 'transceive'
        c.transmit_enabled = True
        c.update_rig(online=True, tx=False, mode='USB')
        c.acquire('offline')
        w = CatWorker(c, '/never-open-device', 38400)
        w.synchronize_target = Mock()  # Tested with simulated CAT in test_remote_authority.
        w.confirm_target = Mock()
        w.tx_audio_ready = lambda who: True
        future = w.request_ptt('offline', True)
        def query(connection, command):
            if command == 'TX':
                return 'TX0'
            acquired = []
            def revoke():
                with c.lock:
                    c.transmit_enabled = False
                    acquired.append(True)
            thread = threading.Thread(target=revoke)
            thread.start(); thread.join(timeout=.1)
            self.assertEqual(acquired, [True], 'PTT readback must release the DSP lock')
            return command + '1'
        w.query = query
        serial = Mock()
        serial.write.side_effect = len
        self.assertFalse(w.process_ptt(serial))
        serial.write.assert_not_called()
        self.assertIsInstance(future.exception(), ValueError)

    def test_compact_audio_state_matches_full_state(self):
        c = Controller()
        c.update_rig(online=True, tx=False, mode='USB')
        c.acquire('offline')
        for identity in ('offline', 'other', None):
            small, full = c.dsp_snapshot(identity), c.snapshot(identity)
            for key in ('owned', 'muted', 'epoch', 'station_mode', 'ready', 'audio_active'):
                self.assertEqual(small[key], full[key])
            self.assertEqual(small['rig']['online'], full['rig']['online'])

if __name__ == '__main__':
    unittest.main()
