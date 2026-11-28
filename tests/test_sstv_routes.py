"""Exercise endpoint wiring directly without starting the application lifespan."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import backend.app as module


class SSTVRoutes(unittest.IsolatedAsyncioTestCase):
    def endpoint(self, path):
        return next(r.endpoint for r in module.app.routes if getattr(r, 'path', '') == path)

    async def test_valid_receiver_reaches_server_services(self):
        module.app.state.hub = object()
        module.app.state.tx_audio = object()
        ws = SimpleNamespace(headers={'host':'localhost','origin':'http://localhost'},close=AsyncMock())
        with patch('backend.sstv_receive.serve_receive', new_callable=AsyncMock) as rx:
            await self.endpoint('/ws/sstv-rx')(ws, client='a'*32, source='rig', mode='R36')
            rx.assert_awaited_once_with(ws,'a'*32,module.app.state.controller,module.app.state.hub,'rig','R36')
        with patch('backend.sstv_transmit.serve_sstv', new_callable=AsyncMock) as tx:
            await self.endpoint('/ws/sstv-tx')(ws,client='a'*32)
            tx.assert_awaited_once_with(ws,'a'*32,module.app.state.tx_audio)

    async def test_invalid_identity_or_origin_does_not_open_services(self):
        for path in ('/ws/sstv-rx','/ws/sstv-tx'):
            for client, origin in [('invalid','http://localhost'),('a'*32,'https://untrusted.example')]:
                ws = SimpleNamespace(headers={'host':'localhost','origin':origin},close=AsyncMock())
                with patch('backend.sstv_receive.serve_receive',new_callable=AsyncMock) as rx, patch('backend.sstv_transmit.serve_sstv',new_callable=AsyncMock) as tx:
                    await self.endpoint(path)(ws,client=client)
                    ws.close.assert_awaited_once()
                    rx.assert_not_awaited(); tx.assert_not_awaited()

if __name__=='__main__':unittest.main()
