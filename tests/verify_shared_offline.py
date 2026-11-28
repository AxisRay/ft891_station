"""Synthetic HTTP/WS acceptance; run in --network none without any devices."""
import asyncio
import json
import os
import sys
import threading
import time
import urllib.request
from unittest.mock import patch

os.environ['DEMO'] = '1'
os.environ.pop('SETTINGS_FILE', None)
sys.path.insert(0, os.getcwd())
import uvicorn
from websockets.asyncio.client import connect
from backend.app import create_app

BASE = 'http://127.0.0.1:8799'
WS = 'ws://127.0.0.1:8799'
CLIENT = 'a' * 32


def post(path, body):
    request = urllib.request.Request(BASE+path, data=json.dumps(body).encode(),
        headers={'Content-Type':'application/json','Origin':BASE,'X-Receiver-Client':CLIENT})
    return json.load(urllib.request.urlopen(request, timeout=5))


async def receive(ws, kind, predicate=lambda m: True):
    end = time.monotonic()+8
    while time.monotonic()<end:
        message = json.loads(await asyncio.wait_for(ws.recv(), 8))
        if message['type']==kind and predicate(message):
            return message
    raise AssertionError('Expected '+kind+' not received')


async def check(app):
    c = app.state.controller
    async with connect(WS+'/ws/spectrum?view=panel', origin=BASE, max_size=4_000_000) as local, \
               connect(WS+'/ws/spectrum?view=remote&client='+CLIENT, origin=BASE, max_size=4_000_000) as remote:
        await receive(local, 'spectrum')
        await receive(remote, 'spectrum')
        await remote.send(json.dumps({'type':'ping','id':'offline-rtt'}))
        pong = await receive(remote, 'pong')
        assert pong['id']=='offline-rtt'
        async with connect(WS+'/ws/rig-audio-spectrum?view=remote', origin=BASE) as af:
            audio_frame=await receive(af,'rig_audio_spectrum')
            bins=audio_frame['bins']
            peak=max(range(len(bins)),key=bins.__getitem__)
            assert abs(peak*audio_frame['bin_hz']-1000)<15
            assert audio_frame['sample_rate']==48000
        original = c.rig.frequency
        acquired = post('/api/receiver/acquire', {})
        assert acquired['receiver']['frequency']==original and not acquired['independent']
        changed = post('/api/receiver/tune', {'frequency':7110000,'mode':'USB','width':2400})
        assert changed['rig']['frequency']==7110000
        for ws in (local, remote):
            message = await receive(ws, 'state', lambda m:m['receiver']['frequency']==7110000)
            assert not message['independent'] and message['receiver']['mode']=='USB'
            await receive(ws, 'spectrum')
        for source, codec in (('sdr', 'pcm'), ('rig', 'pcm'), ('rig', 'opus')):
            async with connect(WS+'/ws/audio?client='+CLIENT+'&nr=false&source='+source+'&codec='+codec, origin=BASE) as audio:
                config = json.loads(await audio.recv())
                assert config['rate']==24000
                assert config['format']==('opus' if codec=='opus' else 'pcm_s16le')
                while True:
                    packet = await asyncio.wait_for(audio.recv(), 5)
                    if isinstance(packet, bytes):
                        assert len(packet)>100
                        break
        c.update_rig(online=False)
        changed = post('/api/receiver/tune', {'frequency':7050000,'mode':'LSB','width':2400})
        assert changed['independent']
        for ws in (local, remote):
            await receive(ws, 'state', lambda m:m['receiver']['frequency']==7050000 and m['independent'])
            await receive(ws, 'spectrum')
        c.update_rig(online=True, frequency=14200000, mode='USB', width=2100, updated=time.time())
        for ws in (local, remote):
            await receive(ws, 'state', lambda m:m['receiver']['frequency']==14200000 and not m['independent'])
            await receive(ws, 'spectrum')
        c.deadline=time.monotonic()-1
        c.expire()
        for ws in (local, remote):
            await receive(ws, 'spectrum')
        assert not c.snapshot(CLIENT)['owned']
    print('PASS: local/remote shared spectra, bidirectional demo tune, linked audio, DATA OUT synthetic FFT, power transitions, lease expiry', flush=True)


def main():
    with patch('backend.hardware.CatWorker.start', side_effect=AssertionError('Real CAT forbidden')), \
         patch('backend.hardware.Airspy.open', side_effect=AssertionError('Real SDR forbidden')), \
         patch('backend.rig_audio.AlsaInput.__init__', side_effect=AssertionError('Real sound card forbidden')):
        app=create_app()
        server=uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=8799, log_level='error'))
        thread=threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:break
                time.sleep(.05)
            assert server.started
            asyncio.run(check(app))
        finally:
            server.should_exit=True
            thread.join(timeout=5)


if __name__=='__main__':main()
