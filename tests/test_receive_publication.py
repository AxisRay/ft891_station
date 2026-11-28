"""Offline immutable publication checks; no hardware is started."""
import threading
import unittest
from backend.core import Controller


class ReceivePublicationTests(unittest.TestCase):
    def test_reader_does_not_wait_for_writer_and_keeps_previous_transaction(self):
        c = Controller()
        c.update_rig(online=True, frequency=7100000, mode='LSB', width=2400, tx=False)
        previous = c.dsp_snapshot()
        entered, finish = threading.Event(), threading.Event()
        def writer():
            with c.lock:
                c.rig.frequency = 14200000
                entered.set()
                finish.wait(2)
                c.rig.mode = 'USB'
        thread = threading.Thread(target=writer)
        thread.start()
        try:
            self.assertTrue(entered.wait(1))
            result = []
            reader = threading.Thread(target=lambda: result.append(c.dsp_snapshot()))
            reader.start(); reader.join(.1)
            self.assertFalse(reader.is_alive(), 'reader must not wait on the control lock')
            self.assertEqual(result[0]['receiver'], previous['receiver'])
        finally:
            finish.set(); thread.join(2)
        current = c.dsp_snapshot()
        self.assertEqual(current['receiver']['frequency'], 14200000)
        self.assertEqual(current['receiver']['mode'], 'USB')
        self.assertEqual(previous['receiver']['frequency'], 7100000)
        with self.assertRaises(TypeError):
            current['receiver']['frequency'] = 1

    def test_deadlines_are_live_without_writer_or_mutating_publication(self):
        now = [0]
        c = Controller(clock=lambda: now[0])
        c.update_rig(online=True, tx=True, frequency=7100000, mode='USB')
        c.acquire('owner')
        c.update_rig(tx=False)
        original = c._receive_publication
        self.assertTrue(c.dsp_snapshot('owner')['muted'])
        now[0] = 1
        self.assertFalse(c.dsp_snapshot('owner')['muted'])
        now[0] = 31
        expired = c.dsp_snapshot('owner')
        self.assertFalse(expired['owned'])
        self.assertFalse(expired['audio_active'])
        self.assertEqual(expired['epoch'], original.active['epoch'] + 1)
        self.assertIs(original, c._receive_publication)
        c.expire()
        self.assertEqual(c.dsp_snapshot('owner'), expired)

    def test_nested_lock_publishes_only_complete_transaction(self):
        c = Controller()
        with c.lock:
            c.update_rig(online=True, frequency=7100000)
            self.assertFalse(c.dsp_snapshot()['rig']['online'])
        self.assertTrue(c.dsp_snapshot()['rig']['online'])

if __name__ == '__main__':
    unittest.main()
