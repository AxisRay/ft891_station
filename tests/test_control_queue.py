"""FIFO control dispatch with fake serial only."""
import unittest
from concurrent.futures import Future
from unittest.mock import Mock
from backend.core import Controller
from backend.hardware import CatWorker


class ControlQueueTests(unittest.TestCase):
    def worker(self):
        c = Controller()
        c.station_mode = 'transceive'
        c.update_rig(online=True, tx=False, mode='USB')
        c.acquire('owner')
        return CatWorker(c, '/never-open-device', 38400)

    @staticmethod
    def mock_serial():
        serial = Mock()
        serial.write.side_effect = len
        return serial

    def test_cross_feature_and_local_control_keep_arrival_order(self):
        w = self.worker()
        power = w.request_rf_power('owner', 30)
        local = Future()
        w.enqueue('control', (lambda: serial.write(b'LOCAL'), local))
        frontend = w.request_frontend('owner', 'ipo', True)
        serial = self.mock_serial()
        w.query = lambda connection, command: {'TX':'TX0', 'PC':'PC030', 'PA0':'PA00'}[command]
        w.process_commands(serial)
        self.assertEqual([call.args[0] for call in serial.write.call_args_list],
                         [b'PC030;', b'LOCAL', b'PA00;'])
        self.assertTrue(power.done() and local.done() and frontend.done())
        self.assertIsNone(local.exception())

    def test_cancelled_and_failed_tokens_do_not_consume_later_requests(self):
        w = self.worker()
        cancelled = w.request_rf_power('owner', 30)
        cancelled.cancel()
        serial = self.mock_serial()
        w.process_commands(serial)
        serial.write.assert_not_called()
        failed = w.request_rf_power('owner', 40)
        w.fail_rf_power_requests('offline')
        next_request = w.request_rf_power('owner', 50)
        w.query = lambda connection, command: 'TX0' if command == 'TX' else 'PC050'
        w.process_commands(serial)
        self.assertIsInstance(failed.exception(), ValueError)
        self.assertEqual(next_request.result(), {'watts':50})
        serial.write.assert_called_once_with(b'PC050;')

    def test_ptt_stop_has_priority_over_ordinary_commands(self):
        w = self.worker()
        w.ptt_identity = 'owner'
        w.ptt_active_until = 10**12
        w.controller.transmit_enabled = True
        power = w.request_rf_power('owner', 30)
        stopped = w.request_ptt('owner', False)
        serial = self.mock_serial()
        w.query = lambda connection, command: 'TX0' if command == 'TX' else 'PC030'
        w.process_commands(serial)
        self.assertEqual([call.args[0] for call in serial.write.call_args_list], [b'TX0;', b'PC030;'])
        self.assertFalse(stopped.result()['transmitting'])
        self.assertEqual(power.result(), {'watts':30})

    def test_ptt_stop_during_input_query_prevents_late_tx(self):
        w = self.worker()
        w.synchronize_target = Mock()
        w.confirm_target = Mock()
        w.controller.transmit_enabled = True
        active = w.request_ptt('owner', True)
        serial = self.mock_serial()
        stop = []
        def reply(connection, command):
            if command == 'TX':
                return 'TX0'
            stop.append(w.request_ptt('owner', False))
            return command + '1'
        w.query = reply
        w.process_commands(serial)
        self.assertIsInstance(active.exception(), ValueError)
        self.assertEqual([call.args[0] for call in serial.write.call_args_list], [b'TX0;'])
        self.assertFalse(stop[0].result()['transmitting'])

    def test_offline_local_control_remains_available(self):
        w = self.worker()
        failed = w.request_rf_power('owner', 30)
        done = Future()
        w.enqueue('control', (lambda: w.controller.release('owner'), done))
        w.process_commands(None)
        self.assertFalse(failed.done(), 'hardware commands wait for reconnect')
        self.assertTrue(done.done())
        serial = Mock()
        w.query = lambda connection, command: 'TX0'
        w.process_commands(serial)
        self.assertIsInstance(failed.exception(), ValueError)
        serial.write.assert_not_called()
        self.assertFalse(w.controller.dsp_snapshot('owner')['owned'])

if __name__ == '__main__':
    unittest.main()
