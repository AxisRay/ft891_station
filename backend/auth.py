"""Administrator and guest authentication with separate receiver leases."""
import hashlib
import hmac
import ipaddress
import json
import logging
import math
import os
from pathlib import Path
import secrets
import threading
import time
from urllib.parse import urlencode, parse_qs
from urllib.parse import urlsplit

from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.websockets import WebSocketDisconnect
from .proxy_path import route_path

COOKIE = 'station_session'
HTTP_COOKIE = 'station_session_http'
SESSION_COOKIES = (COOKIE, HTTP_COOKIE)
SESSION_SECONDS = 24 * 60 * 60


def session_cookie_name(secure):
    # An HTTP response cannot replace a Secure cookie previously set over HTTPS.
    return COOKIE if secure else HTTP_COOKIE


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    return f'scrypt${salt}${digest}'


def password_matches(password, encoded):
    try:
        method, salt, _ = encoded.split('$')
        return method == 'scrypt' and hmac.compare_digest(password_hash(password, salt), encoded)
    except (ValueError, TypeError):
        return False


class AuthStore:
    def __init__(self, path):
        self.path = Path(path)
        self.config = None
        self.sessions = {}
        self.guest_sessions = set()
        self.receiver_sessions = {}
        self.sessions_path = self.path.with_name(self.path.stem + '-sessions.json')
        self.last_session_write = 0.0
        self.sessions_dirty = False
        self.failures = []
        self.lock = threading.RLock()

    def initialize(self):
        with self.lock:
            if self.path.exists():
                config = json.loads(self.path.read_text())
                if not isinstance(config.get('username'), str) or not config['username'].strip() or not isinstance(config.get('password_hash'), str):
                    raise ValueError('远程认证配置无效')
                # Validate the hash format without accepting an empty password.
                method, salt, digest = config['password_hash'].split('$')
                if method != 'scrypt' or len(bytes.fromhex(salt)) != 16 or len(bytes.fromhex(digest)) != 64:
                    raise ValueError('远程认证密码哈希无效')
                self.config = config

            else:
                password = secrets.token_urlsafe(18)
                config = {'username': 'admin', 'password_hash': password_hash(password)}
                self._write(config)
                bootstrap = self.path.with_name('auth-initial.txt')
                fd = os.open(bootstrap, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, 'w') as output:
                    output.write(f'username=admin\npassword={password}\n')
                self.config = config

            self._load_sessions()

    def _session_key(self, token):
        return hashlib.sha256(token.encode()).hexdigest() if token else None

    def _credential_version(self):
        value = self.config['username'] + '\0' + self.config['password_hash']
        if 'guest' in self.config:
            value += json.dumps(self.config['guest'], sort_keys=True)
        return hashlib.sha256(value.encode()).hexdigest()

    def _load_sessions(self):
        try:
            data = json.loads(self.sessions_path.read_text())
            if data.get('credentials') != self._credential_version():
                return
            now = time.time()
            records = data['sessions']
            self.guest_sessions = set(data.get('guest_sessions', []))
            self.sessions = dict(sorted((
                (key, expiry) for key, expiry in records.items()
                if isinstance(key, str) and len(key) == 64
                and all(char in '0123456789abcdef' for char in key)
                and type(expiry) in (int, float) and math.isfinite(expiry) and expiry > now
            ), key=lambda item: item[1])[-32:])
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            logging.getLogger(__name__).warning('无法恢复登录会话，需要重新登录')

    def flush(self):
        with self.lock:
            if not self.sessions_dirty or not self.config:
                return
            now = time.time()
            records = {key: expiry for key, expiry in self.sessions.items() if expiry > now}
            self.sessions_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.sessions_path.with_suffix('.tmp')
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w') as output:
                json.dump({'credentials': self._credential_version(), 'sessions': records, 'guest_sessions': sorted(self.guest_sessions & records.keys())}, output)
            os.chmod(temporary, 0o600)
            temporary.replace(self.sessions_path)
            self.last_session_write = time.monotonic()
            self.sessions_dirty = False

    def revoke(self, tokens):
        with self.lock:
            for token in tokens:
                self.sessions.pop(self._session_key(token), None)
            self.sessions_dirty = True
            self.flush()

    def _write(self, config):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as output:
            json.dump(config, output)
        os.chmod(temporary, 0o600)
        temporary.replace(self.path)

    def valid(self, token):
        with self.lock:
            now = time.time()
            self.sessions = {key: expiry for key, expiry in self.sessions.items() if expiry > now}
            return bool(token and self._session_key(token) in self.sessions)

    def touch(self, token):
        """Slide an existing session forward; never revive an expired/revoked one."""
        with self.lock:
            now = time.time()
            key = self._session_key(token)
            if not token or self.sessions.get(key, 0) <= now:
                return False
            self.sessions[key] = now + SESSION_SECONDS
            self.sessions_dirty = True
            # Bound disk writes while retaining exact activity timestamps on a
            # normal restart. A crash can lose at most one minute of renewal.
            if time.monotonic() - self.last_session_write >= 60:
                try:
                    self.flush()
                except OSError:
                    self.last_session_write = time.monotonic()
                    logging.getLogger(__name__).exception('登录会话续期保存失败')
            return True

    def session_token(self, cookies):
        # Keep existing sessions working, and skip stale cookies from the other
        # transport after a restart or password change.
        for name in SESSION_COOKIES:
            token = cookies.get(name)
            if self.valid(token):
                return token
        return None

    def issue(self, guest=False):
        with self.lock:
            if len(self.sessions) >= 32:
                del self.sessions[next(iter(self.sessions))]
            token = secrets.token_urlsafe(32)
            self.sessions[self._session_key(token)] = time.time() + SESSION_SECONDS
            if guest:
                self.guest_sessions.add(self._session_key(token))
            self.sessions_dirty = True
            self.flush()
            return token

    def login(self, username, password):
        with self.lock:
            now = time.monotonic()
            self.failures = [stamp for stamp in self.failures if now-stamp < 60]
            if len(self.failures) >= 10:
                raise ValueError('尝试次数过多，请一分钟后重试')
            guest = self.config.get('guest', {})
            if guest.get('enabled') and username == guest.get('username') and password_matches(password, guest.get('password_hash')):
                self.failures.clear()
                return self.issue(guest=True)
            matched = password_matches(password, self.config['password_hash'])
            if not hmac.compare_digest(username.encode(), self.config['username'].encode()) or not matched:
                self.failures.append(now)
                return None
            self.failures.clear()
            return self.issue()

    def change(self, current_password, username, password):
        with self.lock:
            if not password_matches(current_password, self.config['password_hash']):
                raise ValueError('当前密码不正确')
            if username == self.config.get('guest', {}).get('username'):
                raise ValueError('管理员和访客账号不能相同')
            config = {**self.config, 'username': username, 'password_hash': password_hash(password)}
            self._write(config)
            self.config = config
            self.sessions.clear()
            self.path.with_name('auth-initial.txt').unlink(missing_ok=True)
            return self.issue()


    def permissions(self, token):
        guest = self._session_key(token) in self.guest_sessions
        config = (self.config or {}).get('guest', {})
        return {'role': 'guest' if guest else 'admin',
                'can_transmit': bool(config.get('can_transmit', False)) if guest else True,
                'max_power': config.get('max_power', 5) if guest else 100}

    def set_guest(self, settings):
        with self.lock:
            old = self.config.get('guest', {})
            if settings['username'] == self.config['username']:
                raise ValueError('管理员和访客账号不能相同')
            password = settings.pop('password')
            if not password and not old.get('password_hash'):
                raise ValueError('首次设置访客账号需要密码')
            config = {**self.config, 'guest': {**settings, 'password_hash': password_hash(password) if password else old['password_hash']}}
            self._write(config)
            self.config = config
            for key in self.guest_sessions:
                self.sessions.pop(key, None)
            self.guest_sessions.clear()
            self.sessions_dirty = True
            self.flush()

    def receiver_policy(self, identity):
        token = self.receiver_sessions.get(identity)
        if token is None:
            return {'can_transmit': True, 'max_power': 100}
        if not self.valid(token):
            return {'can_transmit': False, 'max_power': 5}
        return self.permissions(token)


class AuthMiddleware:
    def __init__(self, app, store):
        self.app, self.store = app, store
        self.host_gateway = None
        # Docker rewrites host-loopback connections to its bridge gateway.
        # Only the read-only panel and backlight endpoints use this exception.
        if Path('/.dockerenv').exists():
            try:
                for line in Path('/proc/net/route').read_text().splitlines()[1:]:
                    fields = line.split()
                    if fields[1] == '00000000':
                        self.host_gateway = str(ipaddress.IPv4Address(bytes.fromhex(fields[2])[::-1]))
                        break
            except (OSError, ValueError, IndexError):
                pass

    def local(self, scope):
        try:
            peer = ipaddress.ip_address(scope.get('client', ('',))[0])
            if peer.is_loopback:
                return True
            host = HTTPConnection(scope).headers.get('host', '')
            hostname = urlsplit('//'+host).hostname
            return str(peer) == self.host_gateway and (hostname == 'localhost' or ipaddress.ip_address(hostname).is_loopback)
        except (ValueError, TypeError, IndexError):
            return False

    async def __call__(self, scope, receive, send):
        kind, path = scope['type'], route_path(scope)
        if kind not in ('http', 'websocket'):
            return await self.app(scope, receive, send)
        local = self.local(scope)
        query = parse_qs(scope.get('query_string', b'').decode(errors='replace'))
        panel_socket = kind == 'websocket' and path == '/ws/spectrum' and query.get('view', ['panel']) == ['panel']
        public = (path in ('/health', '/login', '/api/auth/login') or
                  path.startswith('/static/') and not path.endswith('.html') or
                  local and not self.store.session_token(HTTPConnection(scope).cookies) and scope.get('root_path', '') in ('', '/local') and (path in ('/', '/local', '/panel', '/api/state', '/api/display/wake') or panel_socket or
                      path == '/api/time' and scope.get('method') == 'GET'))
        if public:
            return await self.app(scope, receive, send)
        connection = HTTPConnection(scope)
        cookies = connection.cookies
        token = self.store.session_token(cookies)
        if not token:
            if kind == 'websocket':
                await send({'type': 'websocket.close', 'code': 1008, 'reason': '请先登录'})
            else:
                response = JSONResponse({'detail': '请先登录'}, status_code=401) if path.startswith('/api/') else RedirectResponse(scope.get('root_path', '')+'/login', status_code=303)
                response.headers['Cache-Control'] = 'no-store'
                await response(scope, receive, send)
            return
        permissions = self.store.permissions(token)
        scope['station_permissions'] = permissions
        # Bind receiver IDs to the authenticated session, including WebSockets.
        client = connection.headers.get('x-receiver-client') or query.get('client', [''])[0]
        if client:
            identity = hashlib.sha256((token + ':' + client).encode()).hexdigest()[:32]
            self.store.receiver_sessions[identity] = token
            scope['headers'] = [(k, v) for k, v in scope['headers'] if k.lower() != b'x-receiver-client'] + [(b'x-receiver-client', identity.encode())]
            if 'client' in query:
                query['client'] = [identity]
                scope['query_string'] = urlencode(query, doseq=True).encode()
        if permissions['role'] == 'guest':
            allowed = {'/remote', '/', '/api/auth/me', '/api/auth/logout', '/api/state', '/api/time',
                       '/api/rig/power', '/api/rig/rf-power', '/api/rig/frontend', '/api/rig/dnr',
                       '/api/rig/ptt', '/api/rig/cw', '/api/rig/cw/stop', '/api/display/wake',
                       '/api/ft8/active', '/api/ft8/state', '/api/ft8/log', '/api/ft8/encode', '/api/ft8/transmitted',
                       '/api/receiver/acquire', '/api/receiver/heartbeat', '/api/receiver/release',
                       '/api/receiver/tune', '/api/receiver/cw/config', '/api/receiver/cw/clear',
                       '/ws/spectrum', '/ws/audio', '/ws/rig-audio-spectrum', '/ws/sstv-rx',
                       '/ws/tx-audio', '/ws/sstv-tx', '/ws/ft8-tx'}
            denied = path not in allowed
            if not permissions['can_transmit'] and path in {'/ws/tx-audio', '/ws/sstv-tx', '/ws/ft8-tx', '/api/rig/cw'}:
                denied = True
            if denied:
                if kind == 'websocket':
                    await send({'type': 'websocket.close', 'code': 1008, 'reason': '访客权限不足'})
                else:
                    await JSONResponse({'detail': '访客不能访问设置或执行此操作'}, status_code=403)(scope, receive, send)
                return
        if kind == 'http':
            self.store.touch(token)
            async def renewed_send(message):
                if message['type'] == 'http.response.start' and self.store.touch(token):
                    # Match the cookie transport, including HTTPS behind the thin
                    # TLS proxy, whose upstream ASGI scheme remains HTTP.
                    name = next(name for name in SESSION_COOKIES if cookies.get(name) == token)
                    response = Response()
                    response.set_cookie(name, token, max_age=SESSION_SECONDS,
                                        httponly=True, secure=name == COOKIE,
                                        samesite='strict', path=scope.get('root_path', '')+'/')
                    message = dict(message, headers=list(message.get('headers', [])))
                    message['headers'].extend((key, value) for key, value in response.raw_headers
                                              if key == b'set-cookie')
                await send(message)
            return await self.app(scope, receive, renewed_send)

        # Revocation closes existing streams too, including an active PTT uplink.
        closed = False
        self.store.touch(token)
        last_touch = time.monotonic()
        async def check():
            nonlocal closed, last_touch
            now = time.monotonic()
            valid = self.store.touch(token) if now-last_touch >= 60 else self.store.valid(token)
            if now-last_touch >= 60:
                last_touch = now
            if not valid:
                if not closed:
                    closed = True
                    await send({'type': 'websocket.close', 'code': 1008, 'reason': '登录已失效'})
                raise WebSocketDisconnect(1008)
        async def guarded_send(message):
            if message['type'] != 'websocket.close':
                await check()
            await send(message)
        async def guarded_receive():
            message = await receive()
            await check()
            return message
        try:
            await self.app(scope, guarded_receive, guarded_send)
        except WebSocketDisconnect:
            pass
