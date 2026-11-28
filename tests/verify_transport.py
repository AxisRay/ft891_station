"""Run against an isolated DEMO container and temporary headless Chromium only."""
import asyncio
import json
import urllib.request

from websockets.asyncio.client import connect
from verify_browser import Page


async def main():
    new = urllib.request.Request('http://127.0.0.1:9223/json/new?about:blank', method='PUT')
    tab = json.load(urllib.request.urlopen(new))
    try:
        async with connect(tab['webSocketDebuggerUrl'], max_size=8_000_000) as socket:
            page = Page(socket)
            await page.command('Runtime.enable')
            await page.command('Page.enable')
            await page.command('Page.bringToFront')
            await page.command('Emulation.setDeviceMetricsOverride', dict(width=1280,height=900,deviceScaleFactor=1,mobile=False))
            await page.command('Page.addScriptToEvaluateOnNewDocument', {'source': '''
              window.transportStats={fft:0,audio:0,states:0};
              const OriginalWebSocket=window.WebSocket;
              window.WebSocket=class extends OriginalWebSocket{
                constructor(url,...args){super(url,...args);this.addEventListener('message',event=>{
                  if(typeof event.data==='string'){transportStats.states+=event.data.length;return;}
                  transportStats[url.includes('/ws/audio')?'audio':'fft']+=event.data.byteLength||event.data.size;
                });}
              };
            '''})
            await page.command('Page.navigate', {'url': 'http://radio-panel-check.local:8799/remote'})
            await page.wait("typeof state !== 'undefined' && state?.demo && state?.sdr.online")
            assert await page.evaluate('window.isSecureContext === false')
            await page.evaluate("document.getElementById('start').click();true")
            await page.wait('state?.owned && latest && !tuneInFlight && previewFrequency === null')
            await page.evaluate("document.getElementById('span').value='48000';document.getElementById('span').dispatchEvent(new Event('change'));true")
            await page.wait('latest.sample_rate === 96000 && latest.bins.length === 8192')
            assert await page.evaluate('latest.sample_rate/latest.bins.length === state.sdr.sample_rate/16384')
            print('PASS binary FFT, 0.5 dB quantization and half-screen padding each side', flush=True)
            assert await page.evaluate('Array.from(latest.bins).every(value=>Number.isInteger(value*2))')
            await page.evaluate("window.TestAudioContext=window.AudioContext;window.AudioContext=class extends TestAudioContext{constructor(...args){super(...args);window.testContext=this;}};true")
            await page.evaluate("document.getElementById('listen').click();true")
            try:
                await page.wait('audio?.player.decodedSamples > 24000')
            except Exception:
                print('Audio diagnostics:', await page.evaluate("({notice:document.getElementById('notice')?.textContent,audioStarting,player:audio?.player.kind,samples:audio?.player.decodedSamples,context:window.testContext?.state,transportStats})"), flush=True)
                print('Page errors:', page.errors, flush=True)
                raise
            assert await page.evaluate("audio.player.kind === 'opus-scheduled'")
            print('PASS Opus audio playback on an insecure HTTP origin', flush=True)
            before = await page.evaluate('({...transportStats,time:performance.now()})')
            await asyncio.sleep(3)
            after = await page.evaluate('({...transportStats,time:performance.now()})')
            seconds = (after['time']-before['time'])/1000
            print('Measured per-client payload bytes/s:', {key: round((after[key]-before[key])/seconds)
                                                          for key in ('fft','audio','states')}, flush=True)
            await page.evaluate("document.getElementById('span').value='12000';document.getElementById('span').dispatchEvent(new Event('change'));true")
            await page.wait('latest.sample_rate === 24000 && latest.bins.length === 2048')
            print('PASS viewport change updates crop without changing FFT resolution', flush=True)
            await page.evaluate("document.getElementById('tuneStep').value='100';document.getElementById('tuneStep').dispatchEvent(new Event('change'));true")
            await page.wait('!tuneInFlight && !desiredTune && previewFrequency === null')
            rect = await page.evaluate("(()=>{const r=document.getElementById('waterfall').getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};})()")
            base = await page.evaluate('state.receiver.frequency')
            await page.command('Input.dispatchMouseEvent', dict(type='mouseMoved', **rect))
            await page.command('Input.dispatchMouseEvent', dict(type='mousePressed', button='left', clickCount=1, **rect))
            frequencies = []
            for index in range(1, 7):
                await page.command('Input.dispatchMouseEvent', dict(type='mouseMoved', buttons=1,
                                                                   x=rect['x']+index*18, y=rect['y']))
                await asyncio.sleep(.24)
                assert await page.evaluate('drag !== null && previewFrequency !== null'), await page.evaluate('({drag:Boolean(drag),previewFrequency,step,base:state.receiver.frequency})')
                frequencies.append(await page.evaluate('target().frequency'))
            await page.command('Input.dispatchMouseEvent', dict(type='mouseReleased', button='left', clickCount=1,
                                                               x=rect['x']+108, y=rect['y']))
            await page.wait('!tuneInFlight && !desiredTune && previewFrequency === null')
            assert all(value < base for value in frequencies), frequencies
            assert all(b <= a for a, b in zip(frequencies, frequencies[1:])), frequencies
            assert await page.evaluate('(()=>{const old=state;updateState({...old,epoch:old.epoch-1,receiver:{...old.receiver,frequency:7100000}});return state===old;})()')
            samples = await page.evaluate('audio.player.decodedSamples')
            await page.wait(f'audio.player.decodedSamples > {samples+12000}')
            assert not page.errors, page.errors
            print('PASS continuous drag retains preview, ignores stale state and continues Opus after retune', flush=True)
            await page.evaluate('stopAudio();true')
    finally:
        urllib.request.urlopen('http://127.0.0.1:9223/json/close/'+tab['id']).close()


asyncio.run(main())
