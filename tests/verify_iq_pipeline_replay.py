"""Replay captured IQ through the real Engine; no hardware or network access."""
import argparse, asyncio, ctypes as C, json, queue, threading, time
from pathlib import Path
from unittest.mock import Mock
import numpy as np
from backend.core import Controller
from backend.engine import Engine, Hub
from backend.hardware import Airspy, Transfer
from backend.noise_reduction import RNNoise
from backend.wiener import Wiener
from backend.streaming import OpusEncoder

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('fixture',type=Path,help='directory containing captured current.npy and current.json')
parser.add_argument('--output',type=Path,required=True,help='directory for metrics and PCM arrival traces')
args=parser.parse_args()
args.output.mkdir(parents=True,exist_ok=True)
META=json.loads((args.fixture/'current.json').read_text())
IQ=np.load(args.fixture/'current.npy',allow_pickle=False)
RATE=META['rate']; DURATION=4.0
assert IQ.dtype==np.complex64 and len(IQ)==RATE*2

class ReplayAirspy(Airspy):
    def __init__(self, capacity):
        super().__init__(RATE)
        self.blocks=queue.Queue(maxsize=capacity);self.block_samples=2048
        self.rates=[RATE];self.applied_settings={'sample_rate':RATE}
        self.stop=threading.Event();self.worker=None;self.done=False
    def open(self):raise AssertionError('hardware open forbidden')
    def tune(self, frequency):pass
    def start(self, frequency):
        if self.worker:return
        self.worker=threading.Thread(target=self.produce);self.worker.start()
    def produce(self):
        begin=time.monotonic();count=0
        while not self.stop.is_set() and count/RATE<DURATION:
            self.stop.wait(max(0,begin+count/RATE-time.monotonic()))
            offset=count%len(IQ);block=IQ[offset:offset+2048]
            transfer=Transfer(None,None,block.ctypes.data_as(C.POINTER(C.c_float)),len(block),0)
            self._receive(C.pointer(transfer));count+=len(block)
        self.done=True
    def read(self):
        try:return self.blocks.get(timeout=.1)
        except queue.Empty:return None
    def close(self):
        self.stop.set()
        if self.worker:self.worker.join(timeout=2)

async def scenario(algorithm,capacity=32,stall=0,cat_delay=False,legacy=True):
    ctrl=Controller();ctrl.update_rig(frequency=META['center'],mode=META['receiver']['mode'],width=META['receiver']['width'],shift=META['receiver']['shift'],online=True,tx=False)
    ctrl.acquire('offline');hub=Hub(asyncio.get_running_loop());channel=hub.subscribe('audio')
    device=ReplayAirspy(capacity);engine=Engine(ctrl,hub,'',38400,RATE)
    engine.open_device=lambda values:device
    engine.cat.close=lambda:None
    if stall and not cat_delay and legacy:
        # Reference path: reproduce the old locked read on identical IQ.
        current_read = engine.receive_state
        def legacy_read():
            with ctrl.lock:
                return current_read()
        engine.receive_state = legacy_read
    engine.spectrum_worker.thread.start();engine.thread.start()
    nr=RNNoise() if algorithm=='rnnoise' else Wiener(50) if algorithm=='wiener' else None
    encoder=OpusEncoder();trace=[];samples=0;gaps=[];last=None;nr_times=[];enc_times=[];slow_state=[]
    def obstruct():
        time.sleep(1.5)
        if cat_delay:
            future = engine.cat.request_rf_power('offline', 30)
            def reply(connection, command):
                time.sleep(stall)
                return 'TX0' if command == 'TX' else 'PC030'
            engine.cat.query = reply
            engine.cat.process_rf_power(Mock())
            future.result()
        else:
            with ctrl.lock:time.sleep(stall)
    blocker=threading.Thread(target=obstruct) if stall else None
    if blocker:blocker.start()
    start=time.monotonic()
    try:
        while time.monotonic()-start<DURATION+1:
            try:epoch,packet=await asyncio.wait_for(channel.get(),.2)
            except asyncio.TimeoutError:
                if device.done and device.blocks.empty():break
                continue
            samples+=len(packet)//2
            if nr:
                t=time.monotonic();packet=await asyncio.to_thread(nr.process,packet);nr_times.append((time.monotonic()-t)*1000)
            t=time.monotonic();packets=await asyncio.to_thread(encoder.process,packet);enc_times.append((time.monotonic()-t)*1000)
            if packets:
                now=time.monotonic()
                trace.append([now-start,len(packets)*480])
                if last is not None:gaps.append((now-last)*1000)
                last=now
        report=dict(algorithm=algorithm,capacity=capacity,stall_ms=stall*1000,cat_delay=cat_delay,legacy_lock=legacy,iq_drop=device.queue_dropped,
                    pcm_samples=samples,audio_queue_drop=hub.drops['audio'],gap_ms_max=round(max(gaps,default=0),2),
                    nr_ms_max=round(max(nr_times,default=0),2),encode_ms_max=round(max(enc_times,default=0),2),
                    timing=ctrl.sdr.get('timing',{}))
        (args.output/('trace-'+algorithm+'-'+str(capacity)+'-'+str(int(stall*1000))+('-cat' if cat_delay else '' if legacy else '-unlocked')+'.json')).write_text(json.dumps(trace))
        print(json.dumps(report),flush=True);return report
    finally:
        engine.close()
        if blocker:blocker.join()
        if nr:nr.close()
        encoder.close()

async def main():
    print('source',json.dumps(META),flush=True)
    probe=Airspy(RATE)
    assert probe.blocks.maxsize == 32
    assert probe.device.value is None, 'offline construction must not open a device'
    results=[]
    for case in [('raw',32,0),('rnnoise',32,0),('wiener',32,0),('rnnoise',32,.15),('rnnoise',32,.15,True),('rnnoise',32,.15,False,False)]:
        results.append(await scenario(*case))
    (args.output/'replay-results.json').write_text(json.dumps(results,indent=2))
    assert all(row['iq_drop']==0 for row in results[:3]), 'unstalled pipeline must keep up'
    assert results[3]['iq_drop']>0, 'short queue should expose the injected stall'
    assert all(row['iq_drop']==0 for row in results[4:]), 'CAT waits and state writer stalls must not block receive reads'
asyncio.run(main())
