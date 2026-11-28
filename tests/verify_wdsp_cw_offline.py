"""Offline CW-model streaming and decoder-preprocessing regression checks.

Run via stdin in the built image with --network none and no device mappings:
    docker run --rm -i --network none --read-only --cap-drop ALL \
      --entrypoint python radio-panel:local - < tests/verify_wdsp_cw_offline.py
"""
import numpy as np
from backend.wdsp import NNRCW
from backend.fldigi_cw import Decoder
from backend.cw import MORSE
rate=24000
def make_text(text):
    chunks=[np.zeros(rate)]
    unit=round(rate*1.2/20)
    for ch in text:
        if ch == ' ':
            chunks.append(np.zeros(4*unit)); continue
        for bit in MORSE[ch]:
            n=unit*(3 if bit=='-' else 1)
            wave=7000*np.sin(2*np.pi*700*np.arange(n)/rate)
            edge=min(120,n//4)
            ramp=np.sin(np.linspace(0,np.pi/2,edge))**2
            wave[:edge]*=ramp;wave[-edge:]*=ramp[::-1]
            chunks.extend([wave,np.zeros(unit)])
        chunks.append(np.zeros(2*unit))
    chunks.append(np.zeros(2*rate))
    return np.clip(np.concatenate(chunks),-32768,32767).astype('<i2')

def process(pcm,sizes):
    effect=NNRCW();out=[];position=0;idx=0
    try:
        while position<len(pcm):
            n=sizes[idx%len(sizes)];idx+=1
            out.append(effect.process(pcm[position:position+n].tobytes()));position+=n
    finally:
        effect.close()
    return np.frombuffer(b''.join(out),dtype='<i2')

def decode(pcm):
    decoder=Decoder(700,20)
    return ''.join(decoder.feed(pcm[i:i+480].tobytes()) for i in range(0,len(pcm),480))

pcm=make_text('VVV SOS TEST')
filtered=process(pcm,[480])
other=process(pcm,[127,513,1001,80])
assert len(filtered)==(len(pcm)//512)*512
assert np.max(np.abs(filtered.astype(float)))>0
assert np.max(np.abs(filtered.astype(float)))<32767
assert np.max(np.abs(filtered.astype(float)-other.astype(float)))<=1
raw=decode(pcm);nr=decode(filtered)
print('Chunk boundaries: OK; output samples:',len(filtered),flush=True)
print('Clean CW raw:',repr(raw),'NNR CW:',repr(nr),flush=True)
assert 'SOS TEST' in raw and 'SOS TEST' in nr
print('CW model + fldigi clean signal: OK',flush=True)

import time
from types import SimpleNamespace
from unittest.mock import patch
from backend.cw_decoder import CWReceive

for fail in (False, True):
    controller=SimpleNamespace(owner='offline-owner',dsp_snapshot=lambda:dict(audio_active=True,receiver={'mode':'CW'},ready=True,muted=False,epoch=1))
    seen=[]
    class FakeDecoder:
        locked=True;tracked_tone=700;dot=.06
        def __init__(self,*args): pass
        def feed(self,packet):
            seen.append(packet);worker.stop_event.set();return 'E'
    class FakeNoise:
        def __init__(self):
            if fail: raise RuntimeError('offline simulated missing model')
        def process(self,packet): return b'filtered-cw'
        def close(self): pass
    with patch('backend.cw_decoder.threading.Thread.start'),patch('backend.cw_decoder.Decoder',FakeDecoder),patch('backend.cw_decoder.NNRCW',FakeNoise):
        worker=CWReceive(controller)
        assert worker.noise_reduction is False
        worker.configure(700,20,True)
        worker.submit(1,b'original-cw')
        worker.run()
        assert seen==[b'original-cw' if fail else b'filtered-cw']
        assert bool(worker.noise_error)==fail
print('Decoder optional preprocessing and failure fallback: OK',flush=True)

noisy=np.clip(pcm.astype(float)+np.random.default_rng(5).normal(0,2500,len(pcm)),-32768,32767).astype('<i2')
print('Noisy CW raw:',repr(decode(noisy)),'NNR CW:',repr(decode(process(noisy,[480]))),flush=True)
