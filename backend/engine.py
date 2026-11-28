"""Single hardware owner; bounded live fanout to browser clients."""
import asyncio
import logging
import os
import threading
import time
import queue
import json
from concurrent.futures import Future

import numpy as np

from .dsp import Demodulator, FT8Spectrum, spectrum, NFFT
from .hardware import CatWorker
from .sdr import create_sdr_device, get_driver_class, normalize_driver_name
from .iq_capture import IQCapture
from .cw_decoder import CWReceive
from .scheduling import configure_thread

log = logging.getLogger(__name__)


class Hub:
    def __init__(self, loop):
        self.loop = loop
        self.listeners = {"spectrum": set(), "spectrum_ft8": set(), "audio": set(), 'rig_audio': set(), 'rig_pcm': set()}
        self.drops = dict.fromkeys(self.listeners, 0)
        self.audio_timings = {}

    def subscribe(self, kind):
        channel = asyncio.Queue(maxsize=2 if kind in ('spectrum', 'spectrum_ft8', 'rig_audio') else 8)
        channel.drop_count = 0
        self.listeners[kind].add(channel)
        return channel

    def unsubscribe(self, kind, channel):
        self.listeners[kind].discard(channel)

    def publish(self, kind, packet):
        def deliver():
            for channel in tuple(self.listeners[kind]):
                if channel.full():
                    self.drops[kind] += 1
                    channel.drop_count += 1
                    try:
                        channel.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                channel.put_nowait(packet)
        try:
            self.loop.call_soon_threadsafe(deliver)
        except RuntimeError:
            pass  # application shutdown


class SpectrumWorker:
    """Latest frame wins; FFT and frame serialization never run on the audio thread."""
    def __init__(self, controller, hub):
        self.controller, self.hub = controller, hub
        self.condition = threading.Condition()
        self.free = [np.empty(NFFT, dtype=np.complex64) for _ in range(3)]
        self.pending = None
        self.pending_ft8 = None
        self.stopped = False
        self.thread = threading.Thread(target=self.run, daemon=True, name='sdr-spectrum')

    def submit(self, iq, rate, center, epoch, independent):
        if len(iq) < NFFT:
            return
        with self.condition:
            if self.stopped:
                return
            if self.pending is not None:
                self.free.append(self.pending[0])
            buffer = self.free.pop()
            np.copyto(buffer, iq[-NFFT:])
            self.pending = (buffer, rate, center, epoch, independent, time.time())
            self.condition.notify()

    def submit_ft8(self, frame, epoch, independent):
        if frame is None:
            return
        with self.condition:
            if self.stopped:
                return
            self.pending_ft8 = (frame, epoch, independent, time.time())
            self.condition.notify()

    def run(self):
        configure_thread('spectrum', background=True)
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.stopped or self.pending is not None or self.pending_ft8 is not None)
                if self.stopped:
                    return
                if self.pending_ft8 is not None:
                    high_job, self.pending_ft8 = self.pending_ft8, None
                    job = None
                else:
                    job, self.pending = self.pending, None
                    high_job = None
            if high_job is not None:
                frame, epoch, independent, timestamp = high_job
                try:
                    state = self.controller.dsp_snapshot()
                    if state['epoch'] == epoch and state['ready']:
                        frame.update(epoch=epoch, time=timestamp, independent=independent, high_resolution=True)
                        self.hub.publish('spectrum_ft8', frame)
                except Exception:
                    log.exception('FT8 spectrum frame failed; audio continues')
                continue
            buffer, rate, center, epoch, independent, timestamp = job
            try:
                frame = spectrum(buffer, rate, center)
                state = self.controller.dsp_snapshot()
                valid = state['epoch'] == epoch and state['ready']
                if frame is not None and valid:
                    frame.update(epoch=epoch, time=timestamp, independent=independent)
                    self.hub.publish('spectrum', frame)
            except Exception:
                log.exception('Spectrum frame failed; audio continues')
            finally:
                with self.condition:
                    self.free.append(buffer)

    def close(self):
        with self.condition:
            self.stopped = True
            if self.pending is not None:
                self.free.append(self.pending[0])
                self.pending = None
            self.condition.notify_all()
        if self.thread.ident is not None:
            self.thread.join(timeout=4)


class Engine:
    def __init__(self, controller, hub, port, baud, rate, settings=None, settings_path=None,
                 sdr_driver=None, sdr_args=None):
        self.controller, self.hub = controller, hub
        self.cat = CatWorker(controller, port, baud)
        self.cw_receive = CWReceive(controller, controller.display_path.with_name('cw_decode.json') if controller.display_path else None)
        self.sdr_driver = normalize_driver_name(sdr_driver if sdr_driver is not None else os.getenv('SDR_DRIVER', 'airspyhf'))
        self.sdr_args = (sdr_args if sdr_args is not None else os.getenv('SDR_DEVICE_ARGS', '')).strip()
        self.driver_cls = get_driver_class(self.sdr_driver)
        self.rate = rate or self.driver_cls.default_sample_rate
        self.settings = (
            self.driver_cls.validate_settings(settings)
            if settings is not None
            else self.driver_cls.default_settings(sample_rate=self.rate)
        )
        self.settings_path = settings_path
        self.settings_requests = queue.Queue(maxsize=1)
        self.stop_event = threading.Event()
        self.spectrum_worker = SpectrumWorker(controller, hub)
        self.timings = {}
        self.iq_capture = IQCapture()
        self.controller.set_sdr_ranges(self.driver_cls.frequency_ranges)
        with self.controller.lock:
            self.controller.sdr.update(
                driver=self.driver_cls.driver_id,
                name=self.driver_cls.display_name,
                short_name=self.driver_cls.short_name,
                settings_schema=self.driver_cls.settings_schema(),
                error=f'等待 {self.driver_cls.display_name}',
            )
        self.thread = threading.Thread(target=self.run, daemon=True, name="sdr-dsp")

    def start(self):
        if self.controller.demo:
            self.controller.update_rig(frequency=7100000, mode="LSB", width=2400,
                                       tx=False, online=True, error="", updated=time.time())
        else:
            self.cat.start()
        self.spectrum_worker.thread.start()
        self.thread.start()

    def request_settings(self, values):
        validated = self.driver_cls.validate_settings(values)
        future = Future()
        if self.stop_event.is_set():
            raise ValueError('接收服务正在停止')
        if not self.controller.snapshot()['sdr']['online']:
            raise ValueError(f'{self.driver_cls.display_name} 离线，暂时无法应用参数')
        try:
            self.settings_requests.put_nowait((validated, future))
        except queue.Full:
            raise ValueError('正在应用参数，请稍后重试')
        return future

    def record_time(self, key, started):
        elapsed = (time.monotonic() - started) * 1000
        self.timings[key] = max(self.timings.get(key, 0), elapsed)

    def receive_state(self):
        started = time.monotonic()
        state = self.controller.dsp_snapshot()
        self.record_time('control_ms_max', started)
        return state

    def open_device(self, values):
        device = create_sdr_device(self.sdr_driver, preferred_rate=values['sample_rate'], device_args=self.sdr_args)
        try:
            device.open()
            device.configure(values)
            return device
        except Exception:
            device.close()
            raise

    def publish_device(self, device, rate):
        ranges = device.active_frequency_ranges if device else self.driver_cls.frequency_ranges
        self.controller.set_sdr_ranges(ranges)
        applied = device.applied_settings.copy() if device else self.settings.copy()
        ratio = device.usable_bandwidth_ratio if device else self.driver_cls.usable_bandwidth_ratio
        with self.controller.lock:
            self.controller.sdr.update(
                online=True,
                error='',
                driver=device.driver_id if device else self.driver_cls.driver_id,
                name=device.display_name if device else self.driver_cls.display_name,
                short_name=device.short_name if device else self.driver_cls.short_name,
                frequency_ranges=[list(span) for span in ranges],
                settings_schema=self.driver_cls.settings_schema(),
                sample_rate=rate,
                supported_rates=device.rates if device else [192000],
                usable_span=int(rate * ratio),
                config=applied,
                airspy_config=applied,
                iq_received_per_second=0,
                iq_processed_per_second=0,
                iq_queue_dropped=0,
                iq_usb_dropped=0,
            )

    def run(self):
        while not self.stop_event.is_set():
            device = None
            try:
                rate = 192000 if self.controller.demo else self.settings['sample_rate']
                if not self.controller.demo:
                    device = self.open_device(self.settings)
                    rate = device.rate
                self.publish_device(device, rate)
                epoch, started, settled, samples, center = -1, False, 0, 0, None
                last_frame = 0
                ft8_spectrum = FT8Spectrum()
                last_ft8_frame = 0.0
                demod_key = None
                pending_count = 0
                last_sample = time.monotonic()
                demo_deadline = time.monotonic()
                stats_at, stats_received, stats_processed, processed = time.monotonic(), 0, 0, 0
                stats_dropped = 0
                self.timings.clear()
                while not self.stop_event.is_set():
                    try:
                        values, future = self.settings_requests.get_nowait()
                    except queue.Empty:
                        values = None
                    if values is not None and future.set_running_or_notify_cancel():
                        previous = self.settings.copy()
                        # Preserve the effective calibration across reopen/rollback.
                        rollback = device.applied_settings.copy() if device else previous
                        with self.controller.lock:
                            self.controller.sdr.update(online=False, error=f'正在应用 {self.driver_cls.display_name} 参数')
                        try:
                            if device:
                                device.close()
                                device = None
                            if not self.controller.demo:
                                device = self.open_device(values)
                                rate = device.rate
                            if self.settings_path:
                                self.settings_path.parent.mkdir(parents=True, exist_ok=True)
                                temporary = self.settings_path.with_suffix('.tmp')
                                temporary.write_text(json.dumps({'driver': self.sdr_driver, 'settings': values}))
                                temporary.replace(self.settings_path)
                            self.settings = values.copy()
                            self.publish_device(device, rate)
                        except Exception as error:
                            future.set_exception(ValueError(f'应用失败，正在恢复原参数：{error}'))
                            if device:
                                device.close()
                            device = None if self.controller.demo else self.open_device(rollback)
                            rate = 192000 if self.controller.demo else device.rate
                            self.publish_device(device, rate)
                        else:
                            future.set_result(self.controller.snapshot()['sdr'])
                        # Rebuild the demodulator and notify audio clients after a reopen.
                        epoch, started, pending_count = -1, False, 0
                        stats_at, stats_received, stats_processed, processed = time.monotonic(), 0, 0, 0
                        with self.controller.lock:
                            self.controller.epoch += 1
                    # USB callbacks can be much smaller than a DSP batch. Reuse
                    # control state while accumulating; recheck before publishing.
                    if pending_count == 0:
                        state = self.receive_state()
                    target = state["receiver"]
                    if not state["ready"]:
                        self.stop_event.wait(.1)
                        continue
                    if not self.controller.supports_frequency(target["frequency"]):
                        with self.controller.lock:
                            self.controller.sdr["error"] = f"当前电台频率超出 {self.driver_cls.display_name} 接收范围"
                        self.stop_event.wait(.2)
                        continue
                    if state["epoch"] != epoch:
                        epoch = state["epoch"]
                        ft8_spectrum = FT8Spectrum()
                        center = target["frequency"]
                        demod_key = None
                        if device:
                            if started:
                                device.tune(center)
                            else:
                                device.start(center)
                                started = True
                        settled = time.monotonic() + (.15 if device else 0)
                        last_sample = time.monotonic()
                        fft_tail = np.empty(NFFT, dtype=np.complex64)
                        fft_count = 0
                        pending_iq, pending_count = np.empty(65536, dtype=np.complex64), 0
                        with self.controller.lock:
                            self.controller.sdr["error"] = ""
                    elif (device and not state["independent"]
                          and abs(target["frequency"] - center) > rate * .05):
                        # Keep the SDR's LO fixed while the rig moves inside the
                        # visible passband. Recenter only when the dial nears its
                        # edge; this avoids restarting the FFT for every CAT update.
                        center = target["frequency"]
                        device.tune(center)
                        settled = time.monotonic() + .15
                        last_sample = time.monotonic()
                        fft_count = 0
                        pending_count = 0
                        ft8_spectrum = FT8Spectrum()
                    if device:
                        block = device.read()
                        if block is None:
                            if time.monotonic() - last_sample > 3:
                                raise RuntimeError(f"{self.driver_cls.display_name} IQ 数据超时")
                            continue
                        timestamp, iq = block
                        self.timings['iq_age_ms_max'] = max(self.timings.get('iq_age_ms_max', 0), (time.monotonic()-timestamp)*1000)
                        self.timings['iq_queue_peak'] = max(self.timings.get('iq_queue_peak', 0), device.blocks.qsize())
                        processed += len(iq)
                        if time.monotonic() - stats_at >= 2:
                            elapsed = time.monotonic() - stats_at
                            timing = {key: round(value, 2) for key, value in self.timings.items()}
                            timing.update(callback_gap_ms_max=round(device.callback_gap_max*1000, 2),
                                          block_samples=device.block_samples,
                                          queue_capacity_ms=round(device.blocks.maxsize*device.block_samples/rate*1000, 2),
                                          queue_dropped_delta=device.queue_dropped-stats_dropped,
                                          audio_queue_dropped=self.hub.drops['audio'],
                                          **self.hub.audio_timings)
                            with self.controller.lock:
                                self.controller.sdr.update(iq_received_per_second=round((device.received_samples-stats_received)/elapsed),
                                    iq_processed_per_second=round((processed-stats_processed)/elapsed),
                                    iq_queue_dropped=device.queue_dropped, iq_usb_dropped=device.dropped,
                                    timing=timing)
                            if state['audio_active'] and (timing['queue_dropped_delta'] > 0 or timing.get('control_ms_max', 0) > 40):
                                log.warning('SDR timing epoch=%s %s', epoch, timing)
                            stats_dropped = device.queue_dropped
                            device.callback_gap_max = 0.0
                            self.timings.clear()
                            self.hub.audio_timings.clear()
                            stats_at, stats_received, stats_processed = time.monotonic(), device.received_samples, processed
                        last_sample = time.monotonic()
                        if timestamp < settled:
                            continue
                        required = pending_count + len(iq)
                        if required > len(pending_iq):
                            larger = np.empty(max(required, len(pending_iq) * 2), dtype=np.complex64)
                            larger[:pending_count] = pending_iq[:pending_count]
                            pending_iq = larger
                        pending_iq[pending_count:required] = iq
                        pending_count += len(iq)
                        # Amortize Python/filter overhead over ~43 ms of IQ.
                        if pending_count < 32768:
                            continue
                        iq = pending_iq[:pending_count]
                        pending_count = 0
                    else:
                        count = 9600
                        t = (np.arange(count) + samples) / rate
                        samples += count
                        side = -1 if target["mode"] == "LSB" else 1
                        tone = np.exp(2j * np.pi * side * 1000 * t)
                        if target["mode"] == "AM":
                            tone = (1 + .4 * np.sin(2 * np.pi * 600 * t)).astype(complex)
                        elif target["mode"] == "FM":
                            tone = np.exp(1j * 2 * np.sin(2 * np.pi * 600 * t))
                        elif target["mode"] == "CW":
                            tone = np.ones(count, dtype=complex) * ((t % 1) < .5)
                        iq = (.15 * tone + .035 * np.exp(2j * np.pi * 14000 * t)
                              + .004 * (np.random.randn(count) + 1j * np.random.randn(count))).astype(np.complex64)
                        iq *= np.exp(2j * np.pi * (target['frequency']-center) * t).astype(np.complex64)
                        demo_deadline += count / rate
                        self.stop_event.wait(max(0, demo_deadline - time.monotonic()))
                        if time.monotonic() - demo_deadline > .5:
                            demo_deadline = time.monotonic()
                    current = self.receive_state()
                    if current["epoch"] != epoch:
                        continue
                    self.iq_capture.feed(iq, rate=rate, center=center, epoch=epoch,
                                         receiver=target)
                    if len(iq) >= NFFT:
                        # Retain history in reusable storage, including across size changes.
                        np.copyto(fft_tail, iq[-NFFT:])
                        fft_input = fft_tail
                        fft_count = NFFT
                    else:
                        keep = min(fft_count, NFFT - len(iq))
                        if keep:
                            fft_tail[:keep] = fft_tail[fft_count - keep:fft_count]
                        fft_tail[keep:keep + len(iq)] = iq
                        fft_count = keep + len(iq)
                        fft_input = fft_tail[:fft_count]
                    now = time.monotonic()
                    if now - last_frame >= .075:
                        measured = time.monotonic()
                        self.spectrum_worker.submit(fft_input, rate, center, epoch, state['independent'])
                        self.record_time('spectrum_submit_ms_max', measured)
                        last_frame = now
                    if target['mode'] == 'USB' and target['width'] == 3000:
                        render_ft8 = now - last_ft8_frame >= .04
                        # Feed every IQ block. Skipping blocks breaks sample continuity
                        # and stretches the initial FFT window over several seconds.
                        frame = ft8_spectrum.process(iq, rate, center, target['frequency'], render=render_ft8)
                        if render_ft8:
                            self.spectrum_worker.submit_ft8(frame, epoch, state['independent'])
                            last_ft8_frame = now
                    if current['muted']:
                        # Keep the RF display live; only receive audio is muted.
                        demod_key = None
                        continue
                    if state['audio_active'] and target['mode'] in ('LSB','USB','CW','AM','FM'):
                        key = (rate, target['frequency'], target['mode'], target['width'], target['shift'])
                        if key != demod_key:
                            measured = time.monotonic()
                            demod = Demodulator(rate, target['mode'], target['width'])
                            self.record_time('demod_init_ms_max', measured)
                            demod_key = key
                        measured = time.monotonic()
                        pcm = demod.process(iq, frequency_offset=target['frequency']-center+target['shift'])
                        self.record_time('demod_ms_max', measured)
                        if len(pcm):
                            packet = pcm.tobytes()
                            self.hub.publish("audio", (epoch, packet))
                            ft8 = getattr(self, 'ft8', None)
                            if ft8 is not None and target['mode'] == 'USB':
                                ft8.submit(packet)
                            if target['mode'] == 'CW':
                                self.cw_receive.submit(epoch, packet)
            except Exception as error:
                log.exception("SDR/DSP 错误")
                with self.controller.lock:
                    self.controller.sdr.update(online=False, error=str(error))
                self.stop_event.wait(3)
            finally:
                if device:
                    device.close()

    def close(self):
        self.stop_event.set()
        while not self.settings_requests.empty():
            try:
                _, future = self.settings_requests.get_nowait()
                if not future.done():
                    future.set_exception(ValueError('接收服务正在停止'))
            except queue.Empty:
                break
        self.cat.close()
        self.cw_receive.close()
        self.thread.join(timeout=4)
        self.spectrum_worker.close()
        self.iq_capture.close()
