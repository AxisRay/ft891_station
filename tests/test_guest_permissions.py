"""Offline guest authorization tests: no lifespan, devices, or serial ports."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException
from starlette.requests import Request
from backend.auth import AuthStore, AuthMiddleware, HTTP_COOKIE, password_hash
with TemporaryDirectory() as import_folder, patch.dict(os.environ, {'SETTINGS_FILE': str(Path(import_folder) / 'receiver.json')}):
    from backend.app import create_app, Power, RFPower
from backend.core import Controller


class GuestTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        environment = patch.dict(os.environ, {
            'SETTINGS_FILE': str(Path(self.folder.name) / 'receiver.json'),
            'AUTH_CONFIG_FILE': str(Path(self.folder.name) / 'app-auth.json'),
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.store = AuthStore(Path(self.folder.name) / 'auth.json')
        self.store._write({'username': 'admin', 'password_hash': password_hash('admin-secret')})
        self.store.initialize()
        self.settings = dict(enabled=True, username='guest', password='guest-secret', can_transmit=False, max_power=20)
        self.store.set_guest(dict(self.settings))
        self.token = self.store.login('guest', 'guest-secret')

    async def call(self, path, websocket=False, token=None, client='a'*32):
        messages = []
        seen = []
        async def inner(scope, receive, send):
            seen.append(scope)
            if websocket:
                await send({'type': 'websocket.accept'})
            else:
                await send({'type': 'http.response.start', 'status': 200, 'headers': []})
                await send({'type': 'http.response.body', 'body': b''})
        async def receive():
            return {'type': 'http.request', 'body': b''}
        async def send(message):
            messages.append(message)
        scope = dict(type='websocket' if websocket else 'http', path=path, root_path='',
                     scheme='http', method='GET', query_string=('client='+client).encode(),
                     headers=[(b'host', b'offline.test'), (b'cookie', f'{HTTP_COOKIE}={token or self.token}'.encode()),
                              (b'x-receiver-client', client.encode())], client=('192.0.2.1', 1))
        await AuthMiddleware(inner, self.store)(scope, receive, send)
        return messages, seen

    async def test_guest_cannot_access_settings_or_transmit_streams(self):
        for path in ('/settings', '/static/settings.html', '/api/auth/settings', '/api/auth/guest',
                     '/api/transmit/settings', '/api/station/settings', '/api/time/sync', '/api/rig/profiles/apply'):
            messages, seen = await self.call(path)
            self.assertEqual(messages[0]['status'], 403, path)
            self.assertFalse(seen)
        for path in ('/ws/tx-audio', '/ws/ft8-tx', '/ws/sstv-tx'):
            messages, seen = await self.call(path, websocket=True)
            self.assertEqual(messages[0]['code'], 1008)
            self.assertFalse(seen)

    async def test_control_allowed_and_receiver_identity_bound_to_session(self):
        for path in ('/remote', '/api/state', '/api/receiver/tune', '/api/auth/me'):
            messages, seen = await self.call(path)
            self.assertEqual(messages[0]['status'], 200)
            identity = dict(seen[0]['headers'])[b'x-receiver-client'].decode()
            self.assertNotEqual(identity, 'a'*32)
            self.assertFalse(self.store.receiver_policy(identity)['can_transmit'])
        admin = self.store.login('admin', 'admin-secret')
        _, seen = await self.call('/api/state', token=admin)
        self.assertNotEqual(identity, dict(seen[0]['headers'])[b'x-receiver-client'].decode())
        _, sockets = await self.call('/ws/spectrum', websocket=True)
        self.assertIn(identity.encode(), sockets[0]['query_string'])

    async def test_guest_session_survives_restart_and_is_revoked_on_update(self):
        admin = self.store.login('admin', 'admin-secret')
        restored = AuthStore(self.store.path)
        restored.initialize()
        self.assertTrue(restored.valid(self.token))
        self.assertEqual(restored.permissions(self.token)['role'], 'guest')
        self.store.set_guest({**self.settings, 'password': '', 'can_transmit': True})
        self.assertFalse(self.store.valid(self.token))
        self.assertTrue(self.store.valid(admin))
        self.assertTrue(self.store.login('guest', 'guest-secret'))

    async def test_enabled_transmitter_can_open_all_transmit_streams(self):
        self.store.set_guest({**self.settings, 'can_transmit': True})
        self.token = self.store.login('guest', 'guest-secret')
        for path in ('/ws/tx-audio', '/ws/ft8-tx', '/ws/sstv-tx'):
            messages, seen = await self.call(path, websocket=True)
            self.assertEqual(messages[0]['type'], 'websocket.accept')
            self.assertEqual(seen[0]['station_permissions']['max_power'], 20)

    def test_admin_changes_keep_guest_and_reject_duplicate_usernames(self):
        with self.assertRaises(ValueError):
            self.store.set_guest({**self.settings, 'username': 'admin'})
        self.store.change('admin-secret', 'new-admin', 'new-admin-secret')
        self.assertTrue(self.store.login('guest', 'guest-secret'))
        with self.assertRaises(ValueError):
            self.store.change('new-admin-secret', 'guest', 'another-secret')

    async def test_power_on_and_excess_power_rejected_before_cat(self):
        app = create_app()
        app.state.engine = Mock()
        request = Request({'type': 'http', 'headers': [(b'x-receiver-client', b'a'*32)],
                           'station_permissions': {'role': 'guest', 'can_transmit': False, 'max_power': 20}})
        endpoint = lambda path: next(r.endpoint for r in app.routes if getattr(r, 'path', '') == path)
        with self.assertRaises(HTTPException) as error:
            await endpoint('/api/rig/power')(Power(action='on'), request)
        self.assertEqual(error.exception.status_code, 403)
        request.scope['station_permissions']['can_transmit'] = True
        with self.assertRaises(HTTPException) as error:
            await endpoint('/api/rig/rf-power')(RFPower(watts=21), request)
        self.assertEqual(error.exception.status_code, 403)
        app.state.engine.cat.request_power.assert_not_called()
        app.state.engine.cat.request_rf_power.assert_not_called()

    def test_ft8_encode_uses_http_permissions(self):
        app = create_app()
        controller = app.state.controller
        controller.demo = False
        controller.station_mode = 'transceive'
        controller.transmit_enabled = True
        controller.update_rig(online=True, tx=False, mode='USB', frequency=14074000)
        controller.acquire('a' * 32)
        request = Request({'type': 'http', 'headers': [(b'x-receiver-client', b'a'*32)],
                           'station_permissions': {'role': 'guest', 'can_transmit': False, 'max_power': 20}})
        endpoint = next(r.endpoint for r in app.routes if getattr(r, 'path', '') == '/api/ft8/encode')
        with patch('backend.app.subprocess.run') as encoder:
            with self.assertRaises(HTTPException) as error:
                endpoint({'message': 'CQ TEST', 'audio_frequency': 1500}, request)
            self.assertEqual(error.exception.status_code, 409)
            encoder.assert_not_called()
            request.scope['station_permissions']['can_transmit'] = True
            encoder.return_value = Mock(returncode=1, stderr='offline encoder fixture')
            with self.assertRaises(HTTPException) as error:
                endpoint({'message': 'CQ TEST', 'audio_frequency': 1500}, request)
            self.assertEqual(error.exception.status_code, 400)
            encoder.assert_called_once()

    def test_target_clamps_existing_power_and_blocks_unconfirmed_tx(self):
        controller = Controller()
        controller.update_rig(online=True, tx=False, mode='USB', power_setting=100)
        controller.acquire('guest')
        policy = {'can_transmit': True, 'max_power': 20}
        controller.receiver_policy = lambda identity: policy
        self.assertEqual(controller.remote_target('guest')['power'], 20)
        with self.assertRaises(ValueError):
            controller.assert_transmit_policy('guest')
        controller.update_rig(power_setting=20)
        controller.assert_transmit_policy('guest')
        policy['can_transmit'] = False
        with self.assertRaises(ValueError):
            controller.assert_transmit_policy('guest')
        from backend.hardware import CatWorker
        cat = CatWorker(controller, '/offline-never-open', 38400)
        with self.assertRaises(ValueError):
            cat.request_ptt('guest', True)
        with self.assertRaises(ValueError):
            cat.request_cw('guest', 'TEST', 20)
        self.assertTrue(cat.ptt_requests.empty())
        self.assertTrue(cat.cw_requests.empty())


if __name__ == '__main__':
    unittest.main()
