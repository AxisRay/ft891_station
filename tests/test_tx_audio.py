"""Microphone uplink with fake playback and CAT; no hardware is opened."""
import asyncio
import time
from concurrent.futures import Future
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch, call

from backend.core import Controller
from backend.hardware import CatWorker
from backend.tx_audio import TxAudio
from backend.tx_audio import pcm_level

CLIENT = 'a' * 32


class TxAudioTests(unittest.IsolatedAsyncioTestCase):
    def setup_service(self, enabled=True, device='fake-output'):
        controller = Controller()
        controller.acquire(CLIENT)
        controller.update_rig(online=True, tx=False, mode='USB')
        controller.transmit_enabled = enabled
        controller.station_mode = 'transceive'
        cat = SimpleNamespace(ptt_identity=None, ptt_active_until=0)
        def release(who, active):
            self.assertFalse(active)
            controller.update_rig(tx=False)
            future = Future(); future.set_result({})
            return future
        cat.request_ptt = Mock(side_effect=release)
        player = SimpleNamespace(returncode=None, stdin=SimpleNamespace(write=Mock(), drain=AsyncMock()),
                                 kill=Mock(), wait=AsyncMock())
        service = TxAudio(controller, cat, device, AsyncMock(return_value=player))
        return controller, cat, player, service

    async def test_default_off_or_unconfigured_never_opens_output(self):
        for enabled, device in [(False, 'fake'), (True, '')]:
            _, cat, _, service = self.setup_service(enabled, device)
            ws = SimpleNamespace(close=AsyncMock())
            await service.serve(ws, CLIENT)
            service.player_factory.assert_not_awaited()
            cat.request_ptt.assert_not_called()
            self.assertFalse(service.ready(CLIENT))

    async def test_audio_stream_and_disconnect_releases_ptt(self):
        controller, cat, player, service = self.setup_service()
        frames = [b'\x01\x00' * 960, None]
        async def receive():
            frame = frames.pop(0)
            if frame is None:return {'type': 'websocket.disconnect'}
            self.assertTrue(service.ready(CLIENT))
            controller.update_rig(tx=True);cat.ptt_identity = CLIENT
            cat.ptt_active_until = time.monotonic()+60
            return {'type': 'websocket.receive', 'bytes': frame}
        ws = SimpleNamespace(accept=AsyncMock(), close=AsyncMock(), send_json=AsyncMock(), receive=receive)
        await service.serve(ws, CLIENT)
        player.stdin.write.assert_called_once_with(b'\x01\x00' * 960)
        reports = [c.args[0] for c in ws.send_json.call_args_list if c.args[0]['type']=='tx_audio_level']
        self.assertEqual(len(reports),1)
        self.assertEqual(reports[0]['rms_dbfs'],pcm_level(b'\x01\x00'*960)['rms_dbfs'])
        cat.request_ptt.assert_called_once_with(CLIENT, False)
        player.kill.assert_called_once()
        self.assertFalse(service.sessions)

    async def test_revoke_permission_discards_audio_and_returns_to_rx(self):
        controller, cat, player, service = self.setup_service()
        async def receive():
            controller.transmit_enabled = False
            controller.update_rig(tx=True);cat.ptt_identity = CLIENT
            return {'type': 'websocket.receive', 'bytes': b'\x01\x00' * 960}
        ws = SimpleNamespace(accept=AsyncMock(), close=AsyncMock(), send_json=AsyncMock(), receive=receive)
        await service.serve(ws, CLIENT)
        player.stdin.write.assert_not_called()
        cat.request_ptt.assert_called_once_with(CLIENT, False)

    async def test_cat_rechecks_audio_after_request_was_queued(self):
        controller, _, _, _ = self.setup_service()
        worker = CatWorker(controller, '/never-open', 38400)
        worker.synchronize_target = Mock()  # Tested with simulated CAT in test_remote_authority.
        worker.confirm_target = Mock()
        worker.tx_audio_ready = lambda who: False
        future = worker.request_ptt(CLIENT, True)
        serial = Mock()
        serial.write.side_effect = lambda payload: len(payload)
        self.assertFalse(worker.process_ptt(serial))
        serial.write.assert_not_called()
        self.assertIsInstance(future.exception(), ValueError)

    async def test_audio_timeout_and_oversize_release_ptt(self):
        for kind in ('timeout', 'oversize'):
            controller, cat, player, service = self.setup_service()
            async def receive():
                controller.update_rig(tx=True);cat.ptt_identity = CLIENT
                if kind == 'timeout':raise asyncio.TimeoutError()
                return {'type': 'websocket.receive', 'bytes': b'\x00' * 9602}
            ws = SimpleNamespace(accept=AsyncMock(), close=AsyncMock(), send_json=AsyncMock(), receive=receive)
            await service.serve(ws, CLIENT)
            player.stdin.write.assert_not_called()
            cat.request_ptt.assert_called_once_with(CLIENT, False)

    async def test_ptt_api_timeout_cancels_even_a_running_request(self):
        import os
        import tempfile
        from backend.app import create_app, PTT
        from fastapi import HTTPException
        from starlette.requests import Request
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'DATA_DIR': folder}):
            app = create_app()
        c = app.state.controller
        c.transmit_enabled = True
        c.station_mode = 'transceive'
        c.demo = False
        pending = Future()
        pending.set_running_or_notify_cancel()
        cat = Mock()
        cat.request_ptt.side_effect = [pending, ValueError('queue full')]
        app.state.engine = SimpleNamespace(cat=cat)
        app.state.tx_audio = SimpleNamespace(ready=lambda who: True)
        endpoint = next(r.endpoint for r in app.routes if getattr(r, 'path', '') == '/api/rig/ptt')
        request = Request({'type':'http', 'headers':[(b'x-receiver-client', CLIENT.encode())]})
        with patch('backend.app.asyncio.wait_for', new=AsyncMock(side_effect=asyncio.TimeoutError)):
            with self.assertRaises(HTTPException):
                await endpoint(PTT(active=True), request)
        self.assertEqual(cat.request_ptt.call_args_list, [call(CLIENT, True), call(CLIENT, False)])
        cat.ptt_cancel.set.assert_called_once()
        pending.set_result({'transmitting':False})
        await asyncio.sleep(0)

    async def test_ptt_api_rejects_missing_audio_link(self):
        import os
        import tempfile
        from backend.app import create_app, PTT
        from fastapi import HTTPException
        from starlette.requests import Request
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'DATA_DIR': folder}):
            app = create_app()
        app.state.controller.transmit_enabled = True
        app.state.controller.station_mode = 'transceive'
        app.state.controller.demo = False
        app.state.engine = SimpleNamespace(cat=Mock())
        endpoint = next(r.endpoint for r in app.routes if getattr(r, 'path', '') == '/api/rig/ptt')
        request = Request({'type': 'http', 'headers': [(b'x-receiver-client', CLIENT.encode())]})
        with self.assertRaises(HTTPException):await endpoint(PTT(active=True), request)
        app.state.engine.cat.request_ptt.assert_not_called()

    async def test_stale_rx_poll_does_not_disconnect_active_cat_audio(self):
        controller, cat, player, service = self.setup_service()
        frames = iter([True, False, True, None])
        cat.ptt_identity = CLIENT;cat.ptt_active_until = time.monotonic()+60
        async def receive():
            tx = next(frames)
            if tx is None:return {'type': 'websocket.disconnect'}
            controller.update_rig(tx=tx)
            return {'type': 'websocket.receive', 'bytes': b'\x01\x00' * 960}
        ws = SimpleNamespace(accept=AsyncMock(), close=AsyncMock(), send_json=AsyncMock(), receive=receive)
        await service.serve(ws, CLIENT)
        self.assertEqual(player.stdin.write.call_count, 3)

    async def test_rear_input_is_confirmed_before_ptt_in_each_voice_mode(self):
        for mode, menu in [('LSB','1105'),('USB','1105'),('AM','0605'),('FM','0901')]:
            controller, _, _, _ = self.setup_service()
            controller.update_rig(mode=mode)
            worker = CatWorker(controller, '/never-open', 38400)
            worker.synchronize_target = Mock()  # Tested with simulated CAT in test_remote_authority.
            worker.confirm_target = Mock()
            worker.tx_audio_ready = lambda who: True
            future = worker.request_ptt(CLIENT, True)
            serial = Mock()
            serial.write.side_effect = lambda payload: len(payload)
            with patch.object(worker, 'query', side_effect=['TX0', f'EX{menu}0', f'EX{menu}1']):
                self.assertTrue(worker.process_ptt(serial))
            self.assertEqual(serial.write.call_args_list,[call(f'EX{menu}1;'.encode()),call(b'TX1;')])
            self.assertTrue(future.result()['transmitting'])

    async def test_unconfirmed_rear_never_keys_transmitter(self):
        controller, _, _, _ = self.setup_service()
        worker = CatWorker(controller, '/never-open', 38400)
        worker.synchronize_target = Mock()  # Tested with simulated CAT in test_remote_authority.
        worker.confirm_target = Mock()
        worker.tx_audio_ready = lambda who: True
        future = worker.request_ptt(CLIENT, True)
        serial = Mock()
        serial.write.side_effect = lambda payload: len(payload)
        with patch.object(worker, 'query', side_effect=['TX0','EX11050','EX11050']):
            self.assertFalse(worker.process_ptt(serial))
        self.assertNotIn(call(b'TX1;'),serial.write.call_args_list)
        self.assertIsInstance(future.exception(),ValueError)

    def test_pcm_level_is_measured_without_changing_audio(self):
        import numpy as np
        samples=(np.sin(2*np.pi*np.arange(960)/48)*16384).astype('<i2').tobytes()
        original=bytes(samples)
        reading=pcm_level(samples)
        self.assertAlmostEqual(reading['peak_dbfs'],-6.0,places=1)
        self.assertAlmostEqual(reading['rms_dbfs'],-9.0,places=1)
        self.assertFalse(reading['clipping'])
        self.assertEqual(samples,original)
        self.assertEqual(pcm_level(b'\x00\x00'*960)['rms_dbfs'],-140)
        self.assertTrue(pcm_level(b'\xff\x7f'*960)['clipping'])


if __name__ == '__main__':
    unittest.main()
