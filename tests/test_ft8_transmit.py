"""Generated FT8 playback with fake CAT, player and control socket only."""
import asyncio
from concurrent.futures import Future
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from backend.ft8_transmit import serve_ft8


class FT8TransmitTests(unittest.IsolatedAsyncioTestCase):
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

    async def test_local_pcm_completes_and_releases_ptt(self):
        _, cat, player, audio, ws, _ = self.setup_service()
        record = Mock()
        await serve_ft8(ws, 'offline', audio, record, encoder=AsyncMock(return_value=bytes(9600)))
        self.assertEqual(cat.request_ptt.call_args_list[0].args, ('offline', True))
        self.assertEqual(cat.request_ptt.call_args_list[-1].args, ('offline', False))
        self.assertEqual(sum(len(call.args[0]) for call in player.stdin.write.call_args_list), 9600)
        record.assert_called_once()
        self.assertEqual(record.call_args.kwargs['audio_frequency'], 1500)
        self.assertGreater(record.call_args.kwargs['slot_time'], 0)
        self.assertEqual(ws.send_json.call_args.args[0]['type'], 'done')
        self.assertFalse(audio.sessions)

    async def test_control_stop_interrupts_playback_without_logging(self):
        _, cat, _, audio, ws, controls = self.setup_service()
        record = Mock()

        async def drain():
            controls.put_nowait({'type': 'stop'})
            await asyncio.sleep(.01)

        audio.player_factory.return_value.stdin.drain.side_effect = drain
        await serve_ft8(ws, 'offline', audio, record, encoder=AsyncMock(return_value=bytes(9600)))
        record.assert_not_called()
        self.assertEqual(cat.request_ptt.call_args.args, ('offline', False))
        self.assertEqual(ws.send_json.call_args.args[0]['type'], 'error')
        self.assertFalse(audio.sessions)

    async def test_player_timeout_is_identified_and_releases_ptt(self):
        _, cat, player, audio, ws, _ = self.setup_service()
        player.stdin.drain.side_effect = asyncio.TimeoutError
        record = Mock()
        await serve_ft8(ws, 'offline', audio, record, encoder=AsyncMock(return_value=bytes(9600)))
        record.assert_not_called()
        self.assertIn('播放声卡音频超时', ws.send_json.call_args.args[0]['message'])
        self.assertEqual(cat.request_ptt.call_args.args, ('offline', False))

    async def test_mode_change_before_playback_never_keys_radio(self):
        state, cat, player, audio, ws, _ = self.setup_service()

        async def encode(message, frequency):
            state['receiver']['mode'] = 'LSB'
            return bytes(9600)

        await serve_ft8(ws, 'offline', audio, Mock(), encoder=encode)
        cat.request_ptt.assert_not_called()
        player.stdin.write.assert_not_called()
        audio.player_factory.assert_not_awaited()
        self.assertEqual(ws.send_json.call_args.args[0]['type'], 'error')
