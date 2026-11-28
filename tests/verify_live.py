"""Explicit live acceptance check. Run only against an authorized deployment."""
import asyncio
import json
import os
import urllib.error
import urllib.request

import numpy as np
from websockets.asyncio.client import connect

BASE = os.getenv("VERIFY_BASE", "http://127.0.0.1:8787")
CLIENT = "a" * 32
client = urllib.request.build_opener()


def request(path, data=None):
    headers = {"Origin": BASE, "Content-Type": "application/json", "X-Receiver-Client": CLIENT}
    body = json.dumps(data).encode() if data is not None else None
    with client.open(urllib.request.Request(BASE + path, body, headers), timeout=10) as response:
        return json.load(response)


def socket(path):
    path += ("&" if "?" in path else "?") + "client=" + CLIENT
    return connect(BASE.replace("http", "ws", 1) + path, origin=BASE)


async def receive_frame(connection):
    for _ in range(100):
        packet = json.loads(await asyncio.wait_for(connection.recv(), 8))
        if packet.get("type") == "spectrum":
            assert len(packet["bins"]) == 4096
            assert np.isfinite(packet["bins"]).all()
            return packet
    raise AssertionError("No spectrum frame")


async def main():
    original = request("/api/state")
    assert original["demo"] is False
    assert original["sdr"]["online"]
    print("PASS real Airspy online; CAT online =", original["rig"]["online"])
    async with socket("/ws/spectrum?view=panel") as panel:
        if original["rig"]["online"]:
            frame = await receive_frame(panel)
            print("PASS live linked spectrum", frame["center"], frame["sample_rate"],
                  round(min(frame["bins"]), 1), round(max(frame["bins"]), 1))
        request("/api/receiver/acquire", {})
        try:
            for mode, width in (("LSB",2400),("USB",2400),("CW",500),("AM",6000),("FM",12000)):
                result = request("/api/receiver/tune", {"frequency": 7100000, "mode": mode, "width": width})
                assert result["owned"]
                async with socket("/ws/audio") as audio:
                    chunks = []
                    for _ in range(200):
                        packet = await asyncio.wait_for(audio.recv(), 8)
                        if isinstance(packet, bytes):
                            samples = np.frombuffer(packet, dtype="<i2")
                            assert len(samples) > 0 and np.isfinite(samples).all()
                            chunks.append(samples)
                            if sum(len(chunk) for chunk in chunks) >= 12000:
                                rms = float(np.sqrt(np.mean(np.concatenate(chunks).astype(float) ** 2)))
                                assert rms > 0, (mode, "silent PCM")
                                print("PASS real IQ to PCM", mode, "RMS", round(rms, 1))
                                break
                    else:
                        raise AssertionError("No audio")
            # A new panel subscription must receive state only while independent owns SDR.
            async with socket("/ws/spectrum?view=panel") as paused:
                for _ in range(5):
                    packet = json.loads(await asyncio.wait_for(paused.recv(), 5))
                    assert packet["type"] == "state" and packet["independent"]
            print("PASS panel paused during independent reception")
        finally:
            request("/api/receiver/release", {})
        if request("/api/state")["rig"]["online"]:
            frame = await receive_frame(panel)
            assert frame["independent"] is False
            assert frame["center"] == request("/api/state")["receiver"]["frequency"]
            print("PASS linked spectrum resumes after release")
        else:
            assert request("/api/state")["independent"] is False
            print("PASS released; waiting for powered-on CAT")


if __name__ == "__main__":
    asyncio.run(main())
