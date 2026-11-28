"""Browser acceptance via a loopback-only Chromium DevTools endpoint."""
import asyncio
import base64
import json
import os
from pathlib import Path
import urllib.request

from websockets.asyncio.client import connect


class Page:
    def __init__(self, socket):
        self.socket, self.sequence, self.errors = socket, 0, []

    async def command(self, method, params=None):
        self.sequence += 1
        sequence = self.sequence
        await self.socket.send(json.dumps(dict(id=sequence, method=method, params=params or {})))
        while True:
            message = json.loads(await asyncio.wait_for(self.socket.recv(), 15))
            if message.get("method") == "Runtime.exceptionThrown":
                self.errors.append(message["params"])
            if message.get("id") == sequence:
                if "error" in message:
                    raise RuntimeError(message["error"])
                return message.get("result", {})

    async def evaluate(self, source):
        result = await self.command("Runtime.evaluate", dict(expression=source, returnByValue=True, awaitPromise=True, userGesture=True))
        if "exceptionDetails" in result:
            raise RuntimeError(result["exceptionDetails"])
        return result["result"].get("value")

    async def wait(self, expression):
        for _ in range(60):
            if await self.evaluate(expression):
                return
            await asyncio.sleep(.2)
        raise AssertionError("Browser condition timed out: " + expression)


async def main():
    tab = None
    page_url = os.getenv("VERIFY_PAGE_URL", "http://127.0.0.1:8787/remote")
    for _ in range(40):
        try:
            new = urllib.request.Request("http://127.0.0.1:9222/json/new?" + page_url, method="PUT")
            tab = json.load(urllib.request.urlopen(new, timeout=2))
            break
        except OSError:
            await asyncio.sleep(.5)
    assert tab, "DevTools unavailable"
    try:
        async with connect(tab["webSocketDebuggerUrl"], max_size=8_000_000) as socket:
            page = Page(socket)
            await page.command("Runtime.enable")
            await page.command("Emulation.setDeviceMetricsOverride",
                               dict(width=1280, height=900, deviceScaleFactor=1, mobile=False))
            await page.wait("typeof state !== 'undefined' && state?.sdr.online")
            if os.getenv("EXPECT_INSECURE") == "1":
                assert await page.evaluate("window.isSecureContext === false"), "Test must use real insecure HTTP"
                print("PASS actual non-secure HTTP page", page_url, flush=True)
            assert await page.evaluate("document.querySelector('#loginDialog') === null")
            await page.evaluate("document.getElementById('start').click(); true")
            await page.wait("state?.owned && leaseHeld")
            print("PASS independent reception without login or password", flush=True)
            await page.evaluate("window.savedFetch=window.fetch;window.heartbeatAttempts=0;window.fetch=(url,...args)=>{if(String(url).endsWith('/receiver/heartbeat')&&++window.heartbeatAttempts===1)return Promise.reject(new TypeError('simulated transient network error'));return window.savedFetch(url,...args)};sendHeartbeat();true")
            await page.wait("window.heartbeatAttempts >= 2 && !heartbeatPending")
            assert await page.evaluate("leaseHeld && state.owned"), 'Transient heartbeat error revoked ownership'
            await page.evaluate("window.fetch=window.savedFetch;true")
            print("PASS transient heartbeat failure retries without losing receiver", flush=True)
            assert await page.evaluate("document.getElementById('tuneStep').tagName === 'SELECT' && document.getElementById('release') === null && !Array.from(document.querySelectorAll('#tuneForm button')).some(b=>b.textContent==='调谐')")
            await page.evaluate("document.getElementById('tuneStep').value='1000';document.getElementById('tuneStep').dispatchEvent(new Event('change'));document.getElementById('frequency').click();document.getElementById('frequencyEdit').value='7.123457';document.getElementById('frequencyEdit').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));true")
            await page.wait("state.receiver.frequency === 7123457 && previewFrequency === null")
            print("PASS top readout accepts exact 7.123457 MHz with 1000 Hz step", flush=True)
            await page.evaluate("document.getElementById('frequency').dispatchEvent(new WheelEvent('wheel',{deltaY:-100,cancelable:true}));true")
            await page.wait("state.receiver.frequency === 7124457 && previewFrequency === null")
            await page.evaluate("document.getElementById('tuneStep').value='250';document.getElementById('tuneStep').dispatchEvent(new Event('change'));document.getElementById('frequency').dispatchEvent(new WheelEvent('wheel',{deltaY:100,cancelable:true}));true")
            await page.wait("state.receiver.frequency === 7124250 && previewFrequency === null")
            print("PASS step selection aligns frequency; wheel follows 1000/250 Hz steps", flush=True)
            await page.evaluate("document.getElementById('span').value='12000';document.getElementById('span').dispatchEvent(new Event('change'));true")
            await page.wait("latest !== null && document.getElementById('plotOverlay').hidden")
            for canvas, count in (("spectrum",3),("waterfall",-4)):
                metrics = await page.evaluate("(()=>{const r=document.getElementById("+json.dumps(canvas)+").getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2,width:r.width,span:visibleSpan(),frequency:state.receiver.frequency}})()")
                distance = (abs(count)+.25)*250/metrics["span"]*metrics["width"]*(1 if count>0 else -1)
                await page.command("Input.dispatchMouseEvent", dict(type="mousePressed",x=metrics["x"],y=metrics["y"],button="left",buttons=1,clickCount=1))
                await page.command("Input.dispatchMouseEvent", dict(type="mouseMoved",x=metrics["x"]+distance,y=metrics["y"],button="left",buttons=1))
                await page.command("Input.dispatchMouseEvent", dict(type="mouseReleased",x=metrics["x"]+distance,y=metrics["y"],button="left",buttons=0,clickCount=1))
                expected = metrics["frequency"] - count*250
                try:
                    await page.wait(f"state.receiver.frequency === {expected} && previewFrequency === null")
                except AssertionError:
                    print("DRAG DIAGNOSTIC", await page.evaluate("({frequency:state.receiver.frequency,drag,owned:state.owned,overlay:document.getElementById('plotOverlay').hidden,previewFrequency})"), metrics, flush=True)
                    raise
                print("PASS mouse drag", canvas, count, "steps", flush=True)
            await page.evaluate("document.getElementById('frequency').click();document.getElementById('frequencyEdit').value='7.123457';document.getElementById('frequencyEdit').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));true")
            await page.wait("state.receiver.frequency === 7123457 && previewFrequency === null")
            maximum = await page.evaluate("Math.max(...Array.from(document.getElementById('span').options,o=>Number(o.value)))")
            assert maximum > 96000, maximum
            await page.evaluate("document.getElementById('span').value="+str(maximum)+";document.getElementById('span').dispatchEvent(new Event('change'));true")
            await page.wait("latest !== null && latest.sample_rate === state.sdr.sample_rate")
            print("PASS expanded span", maximum, "Hz at", await page.evaluate("state.sdr.sample_rate"), "samples/s", flush=True)
            await page.evaluate("document.getElementById('tuneStep').value='0';document.getElementById('tuneStep').dispatchEvent(new Event('change'));document.getElementById('tuneMode').value='CW';document.getElementById('tuneMode').dispatchEvent(new Event('change'));true")
            await page.wait("state.receiver.mode === 'CW' && state.receiver.width === 500 && step === 10 && previewFrequency === null")
            await page.evaluate("document.getElementById('tuneWidth').value='700';document.getElementById('tuneWidth').dispatchEvent(new Event('input'));true")
            await page.wait("state.receiver.width === 700 && previewFrequency === null")
            await page.evaluate("document.getElementById('tuneMode').value='auto';document.getElementById('tuneMode').dispatchEvent(new Event('change'));true")
            await page.wait("state.receiver.mode === 'LSB' && step === 100 && previewFrequency === null")
            for frequency, mode, expected_step in ((14250000,'USB',100),(6100000,'AM',5000),(145500000,'FM',12500),(7123457,'LSB',100)):
                await page.evaluate("document.getElementById('frequency').click();document.getElementById('frequencyEdit').value="+json.dumps(f'{frequency/1e6:.6f}')+";document.getElementById('frequencyEdit').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));true")
                await page.wait(f"state.receiver.frequency === {frequency} && state.receiver.mode === '{mode}' && step === {expected_step} && previewFrequency === null")
            print("PASS dropdown defaults, automatic mode/step by frequency, immediate CW/width changes; no tune/exit buttons", flush=True)
            await page.evaluate("startAudio();true")
            await page.wait("audio !== null && audio.context.state === 'running' && audio.socket.readyState === WebSocket.OPEN")
            kind = await page.evaluate("audio.player.kind")
            if os.getenv("EXPECT_INSECURE") == "1":
                assert kind == "scheduled", kind
            await page.evaluate("window.audioBytes=0;window.previousAudio=audio.socket.onmessage;audio.socket.onmessage=e=>{if(typeof e.data!=='string')window.audioBytes+=e.data.byteLength;window.previousAudio(e)};window.analyser=audio.context.createAnalyser();audio.node.connect(window.analyser);true")
            await page.wait("window.audioBytes > 16000")
            await page.wait("(()=>{const b=new Float32Array(2048);window.analyser.getFloatTimeDomainData(b);return b.some(v=>Math.abs(v)>0.00001)})()")
            print("PASS real PCM and nonzero browser audio output; player =", kind, flush=True)
            await page.evaluate("(async()=>{leaseHeld=false;stopAudio();updateState(await api('receiver/release'))})()")
            await page.wait("state && !state.owned && audio === null")
            assert not page.errors, page.errors
            print("PASS clean release; no JavaScript exceptions", flush=True)
    finally:
        urllib.request.urlopen("http://127.0.0.1:9222/json/close/"+tab["id"]).read()


if __name__ == "__main__":
    asyncio.run(main())
