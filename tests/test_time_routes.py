"""Direct route tests: no application lifespan, engine or hardware is started."""
import unittest
from unittest.mock import patch
from fastapi import HTTPException
import backend.app as module


class TimeRoutes(unittest.IsolatedAsyncioTestCase):
    def endpoint(self, path):
        return next(route.endpoint for route in module.app.routes if getattr(route, 'path', '') == path)

    async def test_clock_and_ntp_measurement(self):
        manager = module.app.state.time_manager
        with patch.object(manager, 'probe_fn', return_value={'offset_ms': 12.5, 'delay_ms': 4.0, 'checked_at': 1700000000.0}):
            clock = await self.endpoint('/api/time')()
            self.assertGreater(clock['server_time'], 1000)
            self.assertGreaterEqual(clock['processing_ms'], 0)
            result = await self.endpoint('/api/time/check')()
            self.assertAlmostEqual(result['system_offset_ms'], 12.5, delta=.01)

    async def test_sync_is_blocked_during_transmission(self):
        manager = module.app.state.time_manager
        with patch.object(module.app.state.controller, 'snapshot', return_value={'rig': {'tx': True}}), patch.object(manager, 'sync') as sync:
            with self.assertRaises(HTTPException) as error:
                await self.endpoint('/api/time/sync')()
            self.assertEqual(error.exception.status_code, 409)
            sync.assert_not_called()

    async def test_sync_and_settings_validate_and_apply_in_process(self):
        manager = module.app.state.time_manager
        with patch.object(module.app.state.controller, 'snapshot', return_value={'rig': {'tx': False}}), patch.object(manager, 'probe_fn', return_value={'offset_ms': 450.0, 'delay_ms': 6.0, 'checked_at': 1700000000.0}):
            synced = await self.endpoint('/api/time/sync')()
            self.assertEqual(synced['source'], 'ntp_manual')
            self.assertAlmostEqual(synced['applied_offset_ms'], 450.0, delta=.01)
            data = module.TimeSettings(ntp_server='ntp.example.org', timezone='UTC')
            configured = await self.endpoint('/api/time/settings')(data)
            self.assertEqual(configured['ntp_server'], 'ntp.example.org')
            with self.assertRaises(HTTPException) as error:
                await self.endpoint('/api/time/settings')(module.TimeSettings(ntp_server='a\nBad', timezone='UTC'))
            self.assertEqual(error.exception.status_code, 400)

    async def test_measurement_failure_is_not_reported_as_zero_offset(self):
        manager = module.app.state.time_manager
        with patch.object(manager, 'probe_fn', side_effect=ValueError('unreachable')):
            with self.assertRaises(HTTPException) as error:
                await self.endpoint('/api/time/check')()
            self.assertEqual(error.exception.status_code, 502)


class TimeAuth(unittest.IsolatedAsyncioTestCase):
    async def test_only_local_clock_read_is_public(self):
        from backend.auth import AuthMiddleware, AuthStore
        for prefix, path, method, peer, expected in [
            ('/local', '/api/time', 'GET', '127.0.0.1', 200),
            ('/local', '/api/time/sync', 'POST', '127.0.0.1', 401),
            ('/radio', '/api/time', 'GET', '127.0.0.1', 401),
            ('/local', '/api/time', 'GET', '192.0.2.1', 401),
        ]:
            messages = []

            async def inner(scope, receive, send):
                await send({'type': 'http.response.start', 'status': 200, 'headers': []})
                await send({'type': 'http.response.body', 'body': b'{}'})

            async def receive():
                return {'type': 'http.request', 'body': b''}

            async def send(message):
                messages.append(message)

            scope = {'type': 'http', 'scheme': 'http', 'method': method, 'path': prefix + path,
                     'root_path': prefix, 'query_string': b'', 'headers': [(b'host', b'127.0.0.1')],
                     'client': (peer, 1234), 'server': ('127.0.0.1', 8787)}
            await AuthMiddleware(inner, AuthStore('/unused/offline-auth.json'))(scope, receive, send)
            self.assertEqual(messages[0]['status'], expected)


if __name__ == '__main__':
    unittest.main()
