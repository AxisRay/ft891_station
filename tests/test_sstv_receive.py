import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from backend.sstv_receive import serve_receive
from backend.engine import Hub


class ReceiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_raw_hub_pcm_is_decoded_without_browser_audio(self):
        for source in ('sdr','rig'):
            state = {'owned': True, 'station_mode':'transceive', 'epoch':1, 'muted':False, 'rig':{'online':True}}
            hub = Hub(asyncio.get_running_loop())
            controls = asyncio.Queue()
            packets = []
            class Decoder:
                row = -1
                rms = -30
                def __init__(self, mode): self.mode = mode
                def reset(self): pass
                def feed(self, pcm):
                    packets.append(pcm)
                    return [{'type':'complete','name':'Robot 36'}]
            async def send(packet):
                if packet['type']=='complete':
                    controls.put_nowait(None)
            async def receive():
                await controls.get()
                raise RuntimeError('disconnected')
            ws=SimpleNamespace(accept=AsyncMock(),close=AsyncMock(),send_json=AsyncMock(side_effect=send),receive_json=receive)
            task=asyncio.create_task(serve_receive(ws,'offline',SimpleNamespace(dsp_snapshot=lambda who:state),hub,source,'auto',Decoder))
            await asyncio.sleep(.01)
            hub.publish('rig_pcm' if source=='rig' else 'audio',(1,b'\x01\x00'*480))
            await asyncio.wait_for(task,2)
            self.assertEqual(packets,[b'\x01\x00'*480])
            self.assertTrue(all(not v for v in hub.listeners.values()))

    async def test_owner_is_required(self):
        ws=SimpleNamespace(close=AsyncMock(),accept=AsyncMock())
        controller=SimpleNamespace(dsp_snapshot=lambda who:{'owned':False})
        await serve_receive(ws,'offline',controller,None)
        ws.accept.assert_not_awaited()
        ws.close.assert_awaited_once()

if __name__=='__main__':unittest.main()
