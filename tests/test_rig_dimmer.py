import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, call

from backend.core import Controller
from backend.hardware import CatWorker


class RigDimmerTests(unittest.TestCase):
    def worker(self, quiet):
        controller = Controller()
        controller.set_local_display_suppressed(quiet)
        worker = CatWorker(controller, '/no-device', 38400)
        worker.stop_event = Mock()
        worker.dim_pending_until = float('inf')
        return worker

    def test_quiet_only_writes_brightness_even_if_contrast_changes(self):
        worker = self.worker(True)
        worker.query = Mock(side_effect=['DA07080508', 'DA11010101'])
        connection = Mock()
        connection.write.side_effect = len
        worker.update_rig_dimmer(connection)
        self.assertEqual(connection.write.call_args_list,
                         [call(b'EX020201;'), call(b'EX020301;'), call(b'EX020401;')])
        self.assertEqual(worker.controller.saved_rig_dimmer, [8, 5, 8])
        self.assertEqual(worker.controller.rig.dimmer, [11, 1, 1, 1])
        self.assertEqual(worker.dim_pending_until, 0)

    def test_restore_does_not_restore_saved_contrast(self):
        worker = self.worker(False)
        worker.controller.save_rig_dimmer([8, 5, 8])
        worker.query = Mock(side_effect=['DA12010101', 'DA09080508'])
        connection = Mock()
        connection.write.side_effect = len
        worker.update_rig_dimmer(connection)
        self.assertEqual(connection.write.call_args_list,
                         [call(b'EX020208;'), call(b'EX020305;'), call(b'EX020408;')])
        self.assertEqual(worker.controller.rig.dimmer, [9, 8, 5, 8])
        self.assertIsNone(worker.controller.saved_rig_dimmer)

    def test_old_configuration_discards_contrast(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'rig_dimmer.json').write_text(json.dumps([7, 8, 5, 8]))
            controller = Controller(display_path=root / 'display.json')
            self.assertEqual(controller.saved_rig_dimmer, [8, 5, 8])
            controller.save_rig_dimmer([8, 5, 8])
            self.assertEqual(json.loads((root / 'rig_dimmer.json').read_text()), [8, 5, 8])

    def test_already_dim_does_not_write_any_setting(self):
        worker = self.worker(True)
        worker.query = Mock(return_value='DA15010101')
        connection = Mock()
        worker.update_rig_dimmer(connection)
        connection.write.assert_not_called()


if __name__ == '__main__':
    unittest.main()
