import unittest
from unittest.mock import Mock, call, patch

from backend.core import Controller
from backend.hardware import CatWorker


class CatPowerTests(unittest.TestCase):
    def worker(self):
        worker = CatWorker(Controller(), '/fake-cat', 38400)
        worker.stop_event = Mock()
        worker.stop_event.is_set.return_value = False
        worker.stop_event.wait.return_value = False
        return worker

    @staticmethod
    def mock_connection():
        connection = Mock()
        connection.write.side_effect = len
        return connection

    def test_power_commands_use_dummy_and_required_delay(self):
        for action, command in [('on', b'PS1;'), ('off', b'PS0;')]:
            with self.subTest(action=action):
                worker = self.worker()
                future = worker.request_power(action)
                connection = self.mock_connection()
                with patch('backend.hardware.time.monotonic', side_effect=[100, 101.2]):
                    worker.process_power(connection)
                self.assertEqual(connection.write.call_args_list, [call(b'PS1;' if action == 'on' else b';'), call(command)])
                self.assertEqual(worker.stop_event.wait.call_args_list[0], call(1.2))
                self.assertEqual(future.result(), {'action': action, 'status': 'sent'})

    def test_duplicate_and_arbitrary_commands_rejected(self):
        worker = self.worker()
        with self.assertRaises(ValueError):
            worker.request_power('TX1;')
        worker.request_power('on')
        with self.assertRaises(ValueError):
            worker.request_power('off')

    def test_stop_during_wake_does_not_send_second_command(self):
        worker = self.worker()
        worker.stop_event.wait.return_value = True
        future = worker.request_power('on')
        connection = self.mock_connection()
        with self.assertRaises(ValueError):
            worker.process_power(connection)
        self.assertIsInstance(future.exception(), ValueError)
        connection.write.assert_called_once_with(b'PS1;')

    def test_cancelled_request_is_not_sent(self):
        worker = self.worker()
        future = worker.request_power('off')
        future.cancel()
        connection = self.mock_connection()
        worker.process_power(connection)
        connection.write.assert_not_called()

    def test_late_wakeup_does_not_send_second_command(self):
        worker = self.worker()
        future = worker.request_power('on')
        connection = self.mock_connection()
        with patch('backend.hardware.time.monotonic', side_effect=[100, 102.1]):
            with self.assertRaises(ValueError):
                worker.process_power(connection)
        connection.write.assert_called_once_with(b'PS1;')
        self.assertIsInstance(future.exception(), ValueError)

    def test_serial_error_reaches_requester(self):
        worker = self.worker()
        future = worker.request_power('on')
        connection = Mock()
        connection.write.side_effect = OSError('disconnected')
        with self.assertRaises(OSError):
            worker.process_power(connection)
        self.assertIn('disconnected', str(future.exception()))

    def test_unavailable_port_rejects_pending_request(self):
        worker = self.worker()
        future = worker.request_power('on')
        worker.fail_power_requests('CAT unavailable')
        self.assertIn('CAT unavailable', str(future.exception()))


if __name__ == '__main__':
    unittest.main()
