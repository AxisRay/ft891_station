"""Authorized live check: PCM production must sustain the declared 24 kHz."""
import asyncio
import time
from verify_live import request, socket


async def main():
    request('/api/receiver/acquire', {})
    try:
        for mode, width in [('LSB',2400),('USB',2400),('CW',500),('AM',6000),('FM',12000)]:
            request('/api/receiver/heartbeat', {})
            request('/api/receiver/tune', dict(frequency=7100000,mode=mode,width=width))
            async with socket('/ws/audio') as ws:
                start, last, count, gaps = None, None, 0, []
                while True:
                    packet = await asyncio.wait_for(ws.recv(), 5)
                    if not isinstance(packet, bytes):
                        continue
                    now = time.monotonic()
                    if start is None:
                        start = last = now
                        continue
                    gaps.append(now-last)
                    last = now
                    count += len(packet)//2
                    if now-start >= 4:
                        break
                speed = count/(now-start)
                print(mode, 'PCM samples/s', round(speed), 'max gap', round(max(gaps),3), flush=True)
                print(request('/api/state')['sdr'], flush=True)
                assert 22800 < speed < 25200, (mode, speed)
    finally:
        request('/api/receiver/release', {})


asyncio.run(main())
