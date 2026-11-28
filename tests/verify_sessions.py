"""Explicit deployment check for takeover and actual 30-second expiry."""
import json
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8787"
client = urllib.request.build_opener()


def call(path, page, data=None):
    request = urllib.request.Request(BASE + "/api/" + path,
        json.dumps(data).encode() if data is not None else None,
        {"Origin": BASE, "Content-Type": "application/json", "X-Receiver-Client": page * 32})
    with client.open(request, timeout=5) as response:
        return json.load(response)


def denied(path, page, data):
    try:
        call(path, page, data)
    except urllib.error.HTTPError as error:
        assert error.code == 409, error.code
    else:
        raise AssertionError("Former/non-owner control was accepted")


try:
    assert call("receiver/acquire", "a", {})["owned"]
    denied("receiver/acquire", "b", {})
    assert not call("state", "b")["owned"]
    assert call("receiver/acquire", "b", {"force": True})["owned"]
    assert not call("state", "a")["owned"]
    denied("receiver/heartbeat", "a", {})
    denied("receiver/tune", "a", {"frequency": 7100000, "mode": "USB", "width": 2400})
    call("receiver/release", "a", {})
    assert call("state", "b")["owned"]
    print("PASS no-password pages isolated; takeover revokes old heartbeat/tune/release", flush=True)
    call("receiver/heartbeat", "b", {})
    start = time.monotonic()
    while time.monotonic() - start < 34:
        state = call("state", "b")
        if not state["independent"]:
            break
        time.sleep(1)
    assert not state["independent"] and state["lease_remaining"] == 0
    print("PASS no heartbeat auto-released in", round(time.monotonic() - start, 1), "seconds", flush=True)
    assert call("receiver/acquire", "a", {})["owned"]
    print("PASS new page can acquire after timeout", flush=True)
finally:
    call("receiver/release", "a", {})
    call("receiver/release", "b", {})
