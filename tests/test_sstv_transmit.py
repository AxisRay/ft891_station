"""Generated FT8 playback with fake CAT, player and control socket only."""
import asyncio
from concurrent.futures import Future
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from backend.sstv_transmit import serve_sstv, encode_request


class SSTVTransmitTests(unittest.IsolatedAsyncioTestCase):
    def setup_service(self):
        state = {'receiver': {'frequency': 14074000, 'mode': 'USB'}, 'rig': {'tx': False}}
        controller = SimpleNamespace(snapshot=lambda who: state)
        cat = SimpleNamespace(ptt_identity=None, ptt_active_until=0)

        def ptt(who, active, **kwargs):
            cat.ptt_identity = who if active else None
            cat.ptt_active_until = time.monotonic()+60 if active else 0
            future = Future()
            future.set_result({})
            return future

        cat.request_ptt = Mock(side_effect=ptt)
        player = SimpleNamespace(returncode=None,
                                 stdin=SimpleNamespace(write=Mock(), drain=AsyncMock(), close=Mock()),
                                 kill=Mock())

        async def wait():
            player.returncode = 0
            return 0

        player.wait = AsyncMock(side_effect=wait)
        audio = SimpleNamespace(controller=controller, cat=cat, sessions={},
                                permitted=lambda who: True, player_factory=AsyncMock(return_value=player))
        controls = asyncio.Queue()
        controls.put_nowait({'message': 'CQ N0CALL AA00', 'audio_frequency': 1500,
                             'slot_time': (time.time()-.05)*1000})
        ws = SimpleNamespace(receive_json=controls.get, send_json=AsyncMock(), accept=AsyncMock(), close=AsyncMock())
        return state, cat, player, audio, ws, controls

    async def test_pcm_completes_and_releases_ptt(self):
        _, cat, player, audio, ws, _ = self.setup_service()
        await serve_sstv(ws, 'offline', audio, encoder=AsyncMock(return_value=bytes(9600)))
        self.assertEqual(cat.request_ptt.call_args_list[0].args, ('offline', True))
        self.assertEqual(cat.request_ptt.call_args.args, ('offline', False))
        self.assertEqual(sum(len(call.args[0]) for call in player.stdin.write.call_args_list), 9600)
        self.assertEqual(ws.send_json.call_args.args[0]['type'], 'done')
        self.assertFalse(audio.sessions)

    async def test_stop_releases_ptt(self):
        _, cat, player, audio, ws, controls = self.setup_service()
        async def drain():
            controls.put_nowait({'type': 'stop'})
            await asyncio.sleep(.01)
        player.stdin.drain.side_effect = drain
        await serve_sstv(ws, 'offline', audio, encoder=AsyncMock(return_value=bytes(9600)))
        self.assertEqual(cat.request_ptt.call_args.args, ('offline', False))
        self.assertEqual(ws.send_json.call_args.args[0]['type'], 'error')
        self.assertFalse(audio.sessions)

    async def test_mode_change_never_keys(self):
        state, cat, player, audio, ws, _ = self.setup_service()
        async def encoder(request):
            state['receiver']['mode'] = 'LSB'
            return bytes(9600)
        await serve_sstv(ws, 'offline', audio, encoder=encoder)
        cat.request_ptt.assert_not_called()
        audio.player_factory.assert_not_awaited()
        self.assertFalse(audio.sessions)

    async def test_playback_failure_releases_ptt(self):
        _, cat, player, audio, ws, _ = self.setup_service()
        player.stdin.drain.side_effect = asyncio.TimeoutError
        await serve_sstv(ws, 'offline', audio, encoder=AsyncMock(return_value=bytes(9600)))
        self.assertEqual(cat.request_ptt.call_args.args, ('offline', False))
        self.assertIn('播放声卡音频超时', ws.send_json.call_args.args[0]['message'])

    async def test_malformed_image_is_rejected_before_keying(self):
        _, cat, _, audio, ws, controls = self.setup_service()
        await serve_sstv(ws, 'offline', audio)
        cat.request_ptt.assert_not_called()
        self.assertFalse(audio.sessions)

    async def test_no_permission_or_busy_rejects_before_accept(self):
        for busy in (False, True):
            _, cat, _, audio, ws, _ = self.setup_service()
            if busy: audio.sessions['other'] = {}
            else: audio.permitted = lambda who: False
            await serve_sstv(ws, 'offline', audio)
            ws.accept.assert_not_awaited()
            cat.request_ptt.assert_not_called()




class SSTVMonitorTests(unittest.IsolatedAsyncioTestCase):
    setup_service = SSTVTransmitTests.setup_service
    async def test_monitor_receives_exact_pcm_written_to_player(self):
        _, _, player, audio, ws, controls = self.setup_service()
        controls.get_nowait();controls.put_nowait({'mode':'R36','monitor':True})
        ws.send_bytes=AsyncMock()
        pcm=bytes(range(256))*40
        await serve_sstv(ws,'offline',audio,encoder=AsyncMock(return_value=pcm))
        self.assertEqual(b''.join(c.args[0] for c in ws.send_bytes.call_args_list),pcm)
        self.assertEqual(b''.join(c.args[0] for c in player.stdin.write.call_args_list),pcm)

    async def test_monitor_off_sends_no_audio(self):
        _, _, _, audio, ws, _ = self.setup_service()
        ws.send_bytes=AsyncMock()
        await serve_sstv(ws,'offline',audio,encoder=AsyncMock(return_value=bytes(9600)))
        ws.send_bytes.assert_not_awaited()

if __name__ == '__main__': unittest.main()
