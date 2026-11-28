"""Offline tests for local/remote FT-891 operating profiles (backlight + voice mic input)."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, call

from backend.core import Controller
from backend.hardware import CatWorker
from backend.rig_profiles import FIELDS, RigProfiles


class RigProfilesTests(unittest.TestCase):
    def make_worker(self, suppressed=False, path=None):
        controller = Controller(display_path=path)
        controller.set_local_display_suppressed(suppressed)
        worker = CatWorker(controller, '/no-device', 38400)
        worker.stop_event = Mock()
        return controller, worker

    @staticmethod
    def mock_connection():
        connection = Mock()
        connection.write.side_effect = len
        return connection

    def test_defaults_and_legacy_file_migration_exclude_contrast(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'rig_profiles.json').write_text(json.dumps({
                'local': {
                    'key_backlight': 9,
                    'lcd_backlight': 8,
                    'tx_backlight': 7,
                    'lcd_contrast': 10,
                },
                'remote': {
                    'key_backlight': 2,
                    'lcd_backlight': 2,
                    'tx_backlight': 2,
                    'lcd_contrast': 1,
                },
            }))
            profiles = RigProfiles(root / 'rig_profiles.json')
            snap = profiles.snapshot()['profiles']
            self.assertEqual(tuple(snap['local'].keys()), FIELDS)
            self.assertEqual(snap['local'], {
                'key_backlight': 9,
                'lcd_backlight': 8,
                'tx_backlight': 7,
                'ssb_mic_select': None,
                'am_mic_select': None,
                'fm_mic_select': None,
            })
            self.assertEqual(snap['remote'], {
                'key_backlight': 2,
                'lcd_backlight': 2,
                'tx_backlight': 2,
                'ssb_mic_select': 'rear',
                'am_mic_select': 'rear',
                'fm_mic_select': 'rear',
            })

    def test_first_remote_apply_captures_local_and_switches_voice_inputs_to_rear(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            controller, worker = self.make_worker(suppressed=True, path=root / 'display.json')
            worker.query = Mock(side_effect=[
                'TX0',
                'DA07080506', 'EX11050', 'EX06050', 'EX09010',
                'DA11010101', 'EX11051', 'EX06051', 'EX09011',
            ])
            connection = self.mock_connection()
            worker.apply_rig_profile(connection)
            self.assertEqual(connection.write.call_args_list, [
                call(b'EX020201;'),
                call(b'EX020301;'),
                call(b'EX020401;'),
                call(b'EX11051;'),
                call(b'EX06051;'),
                call(b'EX09011;'),
            ])
            for written in connection.write.call_args_list:
                payload = written.args[0]
                self.assertFalse(payload.startswith(b'DA'))
                self.assertFalse(payload.startswith(b'EX0201'))
            local = controller.rig_profiles.snapshot()['profiles']['local']
            self.assertEqual(local, {
                'key_backlight': 8,
                'lcd_backlight': 5,
                'tx_backlight': 6,
                'ssb_mic_select': 'mic',
                'am_mic_select': 'mic',
                'fm_mic_select': 'mic',
            })
            self.assertEqual(controller.rig.dimmer, [11, 1, 1, 1])
            self.assertEqual(controller.rig.mic_select, {
                'ssb_mic_select': 'rear',
                'am_mic_select': 'rear',
                'fm_mic_select': 'rear',
            })
            self.assertEqual(controller.rig_profiles.applied, ('remote', controller.rig_profiles.revision))
            self.assertEqual(controller.rig_profiles.error, '')

    def test_switch_back_to_local_restores_backlights_and_mic_without_touching_contrast(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            controller, worker = self.make_worker(suppressed=False, path=root / 'display.json')
            controller.rig_profiles.save({
                'local': {
                    'key_backlight': 8,
                    'lcd_backlight': 7,
                    'tx_backlight': 6,
                    'ssb_mic_select': 'mic',
                    'am_mic_select': 'mic',
                    'fm_mic_select': 'rear',
                },
                'remote': {
                    'key_backlight': 1,
                    'lcd_backlight': 1,
                    'tx_backlight': 1,
                    'ssb_mic_select': 'rear',
                    'am_mic_select': 'rear',
                    'fm_mic_select': 'rear',
                },
            })
            worker.query = Mock(side_effect=[
                'TX0',
                'DA12010101', 'EX11051', 'EX06051', 'EX09011',
                'DA12080706', 'EX11050', 'EX06050', 'EX09011',
            ])
            connection = self.mock_connection()
            worker.apply_rig_profile(connection)
            # FM is already REAR, so EX0901 is not rewritten unnecessarily.
            self.assertEqual(connection.write.call_args_list, [
                call(b'EX020208;'),
                call(b'EX020307;'),
                call(b'EX020406;'),
                call(b'EX11050;'),
                call(b'EX06050;'),
            ])
            self.assertEqual(controller.rig.mic_select, {
                'ssb_mic_select': 'mic',
                'am_mic_select': 'mic',
                'fm_mic_select': 'rear',
            })
            self.assertEqual(controller.rig_profiles.applied, ('local', controller.rig_profiles.revision))

    def test_mic_select_readback_mismatch_reports_error_and_does_not_confirm(self):
        controller, worker = self.make_worker(suppressed=True)
        worker.query = Mock(side_effect=[
            'TX0',
            'DA07010101', 'EX11050', 'EX06051', 'EX09011',
            'DA07010101', 'EX11050', 'EX06051', 'EX09011',
        ])
        connection = self.mock_connection()
        worker.apply_rig_profile(connection)
        self.assertEqual(connection.write.call_args_list, [call(b'EX11051;')])
        self.assertIsNone(controller.rig_profiles.applied)
        self.assertIn('不一致', controller.rig_profiles.error)

    def test_api_validates_remote_mic_fields_and_exposes_actual_mic_select(self):
        import os
        from unittest.mock import patch
        from fastapi import HTTPException
        from backend.app import RigPreference, RigPreferenceApply, RigPreferenceSet, create_app

        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'DATA_DIR': folder}):
            app = create_app()
        app.state.engine = Mock()
        app.state.controller.update_rig(
            online=True,
            tx=False,
            dimmer=[10, 8, 7, 6],
            mic_select={
                'ssb_mic_select': 'mic',
                'am_mic_select': 'mic',
                'fm_mic_select': 'rear',
            },
        )
        get_ep = next(r.endpoint for r in app.routes if getattr(r, 'path', '') == '/api/rig/profiles' and 'GET' in r.methods)
        save_ep = next(r.endpoint for r in app.routes if getattr(r, 'path', '') == '/api/rig/profiles' and 'POST' in r.methods)
        apply_ep = next(r.endpoint for r in app.routes if getattr(r, 'path', '') == '/api/rig/profiles/apply')

        payload = get_ep()
        self.assertEqual(payload['actual']['mic_select']['fm_mic_select'], 'rear')

        with self.assertRaises(HTTPException) as exc:
            save_ep(RigPreferenceSet(
                local=RigPreference(),
                remote=RigPreference(key_backlight=1, lcd_backlight=1, tx_backlight=1),
            ))
        self.assertEqual(exc.exception.status_code, 422)

        with self.assertRaises(HTTPException) as exc:
            apply_ep(RigPreferenceApply(profile='local'))
        self.assertEqual(exc.exception.status_code, 409)

        saved = save_ep(RigPreferenceSet(
            local=RigPreference(
                key_backlight=8, lcd_backlight=7, tx_backlight=6,
                ssb_mic_select='mic', am_mic_select='mic', fm_mic_select='mic',
            ),
            remote=RigPreference(
                key_backlight=1, lcd_backlight=1, tx_backlight=1,
                ssb_mic_select='rear', am_mic_select='rear', fm_mic_select='rear',
            ),
        ))
        self.assertEqual(saved['profiles']['local']['ssb_mic_select'], 'mic')
        self.assertEqual(saved['profiles']['remote']['fm_mic_select'], 'rear')


if __name__ == '__main__':
    unittest.main()
