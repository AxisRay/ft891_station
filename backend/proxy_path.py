"""Optional, explicit reverse-proxy prefix without changing LAN routes."""
import re

from starlette.datastructures import Headers


def route_path(scope):
    prefix, path = scope.get('root_path', '').rstrip('/'), scope.get('path', '')
    if prefix and (path == prefix or path.startswith(prefix+'/')):
        return path[len(prefix):] or '/'
    return path


class ProxyPathMiddleware:
    def __init__(self, app, allowed_prefix):
        self.app = app
        self.prefix = allowed_prefix.rstrip('/')
        if self.prefix and not re.fullmatch(r'(?:/[A-Za-z0-9_-]+)+', self.prefix):
            raise ValueError('代理路径前缀无效')

    async def __call__(self, scope, receive, send):
        if scope['type'] in ('http', 'websocket'):
            if scope['path'] == '/local' or scope['path'].startswith('/local/'):
                scope = dict(scope, root_path='/local')
            elif self.prefix and (scope['path'] == self.prefix or scope['path'].startswith(self.prefix+'/')):
                # Nginx and the LAN use the same /radio path; no URL stripping.
                scope = dict(scope, root_path=self.prefix)
            elif self.prefix and Headers(scope=scope).get('x-forwarded-prefix') == self.prefix:
                scope = dict(scope, root_path=self.prefix, path=self.prefix+scope['path'])
                if 'raw_path' in scope:
                    scope['raw_path'] = self.prefix.encode()+scope['raw_path']
        await self.app(scope, receive, send)
