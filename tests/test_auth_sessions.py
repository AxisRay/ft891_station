"""Session checks with fixture accounts; no app lifespan or hardware is started."""
from http.cookies import SimpleCookie
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from starlette.requests import Request

from backend.auth import (
    AuthMiddleware, AuthStore, COOKIE, HTTP_COOKIE, password_hash, session_cookie_name,
)


class SessionCookieTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = AuthStore('/unused/offline-auth.json')

    async def request(self, cookies, websocket=False, revoke=False):
        messages = []

        async def inner(scope, receive, send):
            if websocket:
                await send({'type': 'websocket.accept'})
                if revoke:
                    self.store.sessions.clear()
                await send({'type': 'websocket.send', 'text': 'fixture'})
            else:
                await send({'type': 'http.response.start', 'status': 200, 'headers': []})
                await send({'type': 'http.response.body', 'body': b'fixture'})

        async def receive():
            return {'type': 'websocket.connect'} if websocket else {'type': 'http.request', 'body': b''}

        async def send(message):
            messages.append(message)

        scope = {
            'type': 'websocket' if websocket else 'http', 'scheme': 'ws' if websocket else 'http',
            'path': '/radio/ws/audio' if websocket else '/radio/api/auth/settings',
            'root_path': '/radio', 'method': 'GET', 'query_string': b'',
            'headers': [(b'host', b'login.test'), (b'cookie', cookies.encode())],
            'client': ('192.0.2.1', 1234), 'server': ('127.0.0.1', 8787),
        }
        await AuthMiddleware(inner, self.store)(scope, receive, send)
        return messages

    def test_transports_use_distinct_cookie_names(self):
        self.assertEqual(session_cookie_name(True), COOKIE)
        self.assertEqual(session_cookie_name(False), HTTP_COOKIE)
        self.assertNotEqual(COOKIE, HTTP_COOKIE)

    async def test_stale_secure_cookie_does_not_hide_valid_http_session(self):
        token = self.store.issue()
        messages = await self.request(f'{COOKIE}=expired-fixture; {HTTP_COOKIE}={token}')
        self.assertEqual(messages[0]['status'], 200)

    async def test_legacy_and_https_sessions_remain_valid(self):
        token = self.store.issue()
        messages = await self.request(f'{COOKIE}={token}')
        self.assertEqual(messages[0]['status'], 200)

    async def test_invalid_sessions_still_require_authentication(self):
        messages = await self.request(f'{COOKIE}=expired; {HTTP_COOKIE}=expired-too')
        self.assertEqual(messages[0]['status'], 401)

    async def test_revoked_http_session_closes_existing_websocket(self):
        token = self.store.issue()
        messages = await self.request(
            f'{COOKIE}=expired-fixture; {HTTP_COOKIE}={token}', websocket=True, revoke=True)
        self.assertEqual(messages[0]['type'], 'websocket.accept')
        self.assertEqual(messages[-1]['type'], 'websocket.close')
        self.assertEqual(messages[-1]['code'], 1008)
        self.assertFalse(any(message['type'] == 'websocket.send' for message in messages))


class SessionResponseTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        with patch.dict(os.environ, {'DEMO': '1', 'DATA_DIR': self.folder.name, 'SETTINGS_FILE': '',
                                     'AUTH_CONFIG_FILE': str(Path(self.folder.name) / 'auth.json')}):
            from backend.app import create_app, LoginCredentials
            self.app = create_app()
        self.credentials = LoginCredentials(username='fixture', password='fixture-only-password')
        self.app.state.auth.config = {
            'username': 'fixture', 'password_hash': password_hash('fixture-only-password'),
        }
        self.app.state.engine = SimpleNamespace(cat=SimpleNamespace(
            ptt_identity=None, ptt_active_until=0))

    def endpoint(self, path):
        return next(route.endpoint for route in self.app.routes if route.path == path)

    def request(self, scheme='http', origin='http://login.test', cookies=''):
        return Request({
            'type': 'http', 'scheme': scheme, 'method': 'POST', 'path': '/radio/api/auth/login',
            'root_path': '/radio', 'query_string': b'', 'server': ('login.test', 80),
            'headers': [(b'host', b'login.test'), (b'origin', origin.encode()),
                        (b'cookie', cookies.encode())],
        })

    def test_http_login_issues_distinct_nonsecure_cookie(self):
        response = self.endpoint('/api/auth/login')(self.credentials, self.request())
        cookie = SimpleCookie(response.headers['set-cookie'])
        self.assertIn(HTTP_COOKIE, cookie)
        self.assertFalse(cookie[HTTP_COOKIE]['secure'])
        self.assertTrue(cookie[HTTP_COOKIE]['httponly'])
        self.assertEqual(cookie[HTTP_COOKIE]['path'], '/radio/')
        self.assertTrue(self.app.state.auth.valid(cookie[HTTP_COOKIE].value))

    def test_https_through_tls_proxy_keeps_secure_cookie(self):
        response = self.endpoint('/api/auth/login')(
            self.credentials, self.request(origin='https://login.test'))
        cookie = SimpleCookie(response.headers['set-cookie'])
        self.assertIn(COOKIE, cookie)
        self.assertTrue(cookie[COOKIE]['secure'])
        self.assertTrue(cookie[COOKIE]['httponly'])

    def test_logout_revokes_both_transport_sessions(self):
        first, second = self.app.state.auth.issue(), self.app.state.auth.issue()
        response = self.endpoint('/api/auth/logout')(
            self.request(cookies=f'{COOKIE}={first}; {HTTP_COOKIE}={second}'))
        self.assertFalse(self.app.state.auth.valid(first))
        self.assertFalse(self.app.state.auth.valid(second))
        deleted = SimpleCookie()
        for value in response.headers.getlist('set-cookie'):
            deleted.load(value)
        self.assertEqual(set(deleted), {COOKIE, HTTP_COOKIE})
        self.assertTrue(all(cookie['max-age'] == '0' for cookie in deleted.values()))


if __name__ == '__main__':
    unittest.main()
