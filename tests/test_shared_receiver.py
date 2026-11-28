import unittest
from unittest.mock import Mock, call

from backend.core import Controller
from backend.hardware import CatWorker
from backend.cat_protocol import encode_width, decode_width


def information(frequency=7100000, mode='1', memory=False):
    return 'IF001'+f'{frequency:09d}'+'+0000'+'00'+mode+str(int(memory))+'0'+'00'+'0'


class SharedReceiverTests(unittest.TestCase):
    def test_remote_has_priority_without_cat_overwriting_target(self):
        c = Controller()
        c.sdr['online'] = True
        c.acquire('remote')
        c.tune('remote', 7100000, 'LSB', 2400)
        before = c.epoch
        c.update_rig(online=True, frequency=14200000, mode='USB', width=2100)
        for identity in (None, 'remote', 'observer'):
            s = c.snapshot(identity)
            self.assertEqual(s['receiver']['frequency'], 7100000)
            self.assertEqual(s['receiver']['mode'], 'LSB')
            self.assertTrue(s['independent'])
            self.assertTrue(s['ready'])
        self.assertTrue(c.snapshot('remote')['owned'])
        self.assertTrue(c.snapshot()['audio_active'])
        self.assertEqual(c.epoch, before)
        c.tune('remote', 7000000, 'LSB', 2400)
        self.assertEqual(c.snapshot()['receiver']['frequency'], 7000000)

    def test_radio_shutdown_keeps_shared_receiver_at_last_frequency(self):
        c = Controller()
        c.acquire('remote')
        c.update_rig(online=True, frequency=14200000, mode='USB', width=2400)
        c.update_rig(online=False)
        self.assertTrue(c.snapshot()['independent'])
        self.assertEqual(c.snapshot()['receiver']['frequency'], 7100000)
        c.tune('remote', 7100000, 'LSB', 2400)
        self.assertEqual(c.snapshot()['receiver'], c.snapshot('remote')['receiver'])

    def test_expiring_session_does_not_change_radio_target(self):
        now = [0]
        c = Controller(clock=lambda: now[0])
        c.acquire('remote')
        c.update_rig(online=True, frequency=14200000, mode='USB', width=2400)
        now[0] = 31
        s = c.snapshot('remote')
        self.assertFalse(s['owned'])
        self.assertFalse(s['audio_active'])
        self.assertEqual(s['receiver']['frequency'], 14200000)

    def worker(self):
        c = Controller()
        c.acquire('remote')
        c.update_rig(online=True, frequency=7100000, mode='LSB', width=2400, tx=False)
        worker = CatWorker(c, '/no-hardware', 38400)
        worker.stop_event = Mock()
        worker.stop_event.is_set.return_value = False
        return worker

    def test_remote_tune_switches_memory_to_vfo_and_confirms_radio(self):
        worker = self.worker()
        sh = encode_width('USB', 2400)
        worker.query = Mock(side_effect=['EX07120', information(memory=True), 'TX0', information(), 'EX11072', 'IS00+0000',
                                         information(14200000, '2'), 'EX11072', f'SH01{sh[1]:02d}', f'NA0{int(sh[0])}'])
        connection = Mock()
        connection.write.side_effect = lambda payload: len(payload)
        future = worker.request_tune('remote', 14200000, 'USB', 2400)
        worker.process_tune(connection)
        self.assertIsNone(future.exception())
        writes = connection.write.call_args_list
        self.assertIn(call(b'VM;'), writes)
        self.assertIn(call(b'MD02;'), writes)
        self.assertIn(call(b'FA014200000;'), writes)
        for item in writes:
            command = item.args[0]
            self.assertTrue(command.startswith((b'VM;', b'MD0', b'FA', b'NA0', b'SH0')))
        self.assertEqual(worker.controller.snapshot()['receiver']['frequency'], 14200000)
        self.assertEqual(worker.controller.snapshot()['receiver']['mode'], 'USB')

    def test_tx_or_unconfirmed_state_blocks_writes(self):
        for tx in ('TX1', None):
            worker = self.worker()
            worker.query = Mock(side_effect=['EX07120', information(), tx])
            connection = Mock()
            connection.write.side_effect = lambda payload: len(payload)
            future = worker.request_tune('remote', 14200000, 'USB', 2400)
            worker.process_tune(connection)
            self.assertIsInstance(future.exception(), ValueError)
            connection.write.assert_not_called()

    def test_expired_queued_control_cannot_write(self):
        worker = self.worker()
        future = worker.request_tune('remote', 14200000, 'USB', 2400)
        worker.controller.release('remote')
        connection = Mock()
        connection.write.side_effect = lambda payload: len(payload)
        worker.process_tune(connection)
        connection.write.assert_not_called()
        self.assertIsInstance(future.exception(), ValueError)

    def test_cat_mismatch_does_not_publish_requested_frequency_as_real(self):
        worker = self.worker()
        sh = encode_width('USB', 2400)
        worker.query = Mock(side_effect=['EX07120', information(), 'TX0', 'EX11072', 'IS00+0000', information(14199000, '2'), 'EX11072',
                                         f'SH01{sh[1]:02d}', f'NA0{int(sh[0])}'])
        future = worker.request_tune('remote', 14200000, 'USB', 2400)
        connection = Mock()
        connection.write.side_effect = lambda payload: len(payload)
        worker.process_tune(connection)
        self.assertIsInstance(future.exception(), ValueError)
        self.assertEqual(worker.controller.rig.frequency, 14199000)

    def test_radio_range_and_bandwidth_table(self):
        worker = self.worker()
        with self.assertRaises(ValueError):
            worker.request_tune('remote', 145500000, 'FM', 12000)
        for mode, width in [('USB', 2430), ('LSB', 1500), ('CW', 500)]:
            narrow, index, actual = encode_width(mode, width)
            self.assertEqual(decode_width(mode, narrow, index), actual)
        for mode, width in [('CW', 50), ('CW', 3000), ('LSB', 200)]:
            worker.controller.validate_tune('remote', 7100000, mode, width)
            self.assertEqual(encode_width(mode, width)[2], width)


if __name__ == '__main__':
    unittest.main()
