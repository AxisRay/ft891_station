"""Universal SoapySDR driver supporting SDRplay, HackRF, Airspy R2, LimeSDR, PlutoSDR, etc."""
from __future__ import annotations

import queue
import threading
import time
from typing import Any

from .base import SdrDevice, parse_device_args


SOAPY_BLOCK_SAMPLES = 16_384


class SoapySdrDevice(SdrDevice):
    driver_id = 'soapysdr'
    display_name = 'SoapySDR'
    short_name = 'SOAPYSDR'
    aliases = ('soapy',)
    frequency_ranges = ((1_000, 6_000_000_000),)
    default_sample_rate = 1_000_000
    usable_bandwidth_ratio = 0.80

    def __init__(self, preferred_rate: int = 1_000_000, device_args: str = ''):
        super().__init__(preferred_rate=preferred_rate, device_args=device_args)
        self._soapy = None
        self._device = None
        self._stream = None
        self._channel = 0
        self._stop_reader = threading.Event()
        self._reader_thread: threading.Thread | None = None
        self._reader_error: Exception | None = None
        self._io_lock = threading.Lock()

    @classmethod
    def settings_schema(cls) -> list[dict[str, Any]]:
        return [
            {
                'key': 'agc',
                'label': '自动增益 (AGC)',
                'hint': '设备支持时启用自动增益',
                'type': 'bool',
                'default': True,
            },
            {
                'key': 'gain_db',
                'label': '总增益 · dB',
                'hint': '仅 AGC 关闭时生效',
                'type': 'number',
                'integer': False,
                'min': 0.0,
                'max': 80.0,
                'step': 1.0,
                'default': 30.0,
                'disabled_when': {'field': 'agc', 'equals': True},
            },
            {
                'key': 'ppm',
                'label': '频率校准 · ppm',
                'hint': '可选频偏校正',
                'type': 'number',
                'integer': False,
                'min': -200.0,
                'max': 200.0,
                'step': 0.1,
                'default': 0.0,
            },
        ]

    def open(self) -> None:
        try:
            import SoapySDR  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError('缺少 Python SoapySDR 模块；请在镜像中启用 ENABLE_SOAPYSDR=1 或安装 python3-soapysdr') from exc
        self._soapy = SoapySDR
        args = parse_device_args(self.device_args)
        self._channel = int(args.pop('channel', '0'))
        self._device = SoapySDR.Device(args) if args else SoapySDR.Device()
        try:
            hw_key = self._device.getHardwareKey() if hasattr(self._device, 'getHardwareKey') else ''
            if hw_key:
                self.display_name = f'SoapySDR ({hw_key})'
                self.short_name = str(hw_key).upper()[:14]

            raw_ranges = self._device.getFrequencyRange(SoapySDR.SOAPY_SDR_RX, self._channel)
            discovered_ranges = tuple(
                (max(1, int(item.minimum())), int(item.maximum()))
                for item in raw_ranges
                if int(item.maximum()) > int(item.minimum())
            )
            if discovered_ranges:
                self.active_frequency_ranges = discovered_ranges

            raw_rates = [int(round(r)) for r in self._device.listSampleRates(SoapySDR.SOAPY_SDR_RX, self._channel) if r >= 8000]
            if raw_rates:
                self.rates = sorted(set(raw_rates))
                self.rate = min(self.rates, key=lambda rate: abs(rate - self.rate))
            else:
                self.rates = [self.rate]
            self._device.setSampleRate(SoapySDR.SOAPY_SDR_RX, self._channel, float(self.rate))
        except Exception:
            self.close()
            raise

    def configure(self, settings: dict[str, Any]) -> None:
        validated = self.validate_settings(settings)
        rx = self._soapy.SOAPY_SDR_RX
        with self._io_lock:
            if hasattr(self._device, 'hasGainMode') and self._device.hasGainMode(rx, self._channel):
                self._device.setGainMode(rx, self._channel, bool(validated['agc']))
            if not validated['agc']:
                self._device.setGain(rx, self._channel, float(validated['gain_db']))
            if hasattr(self._device, 'hasFrequencyCorrection') and self._device.hasFrequencyCorrection(rx, self._channel):
                self._device.setFrequencyCorrection(rx, self._channel, float(validated['ppm']))
        self.applied_settings = {**validated, 'sample_rate': self.rate}

    def _read_loop(self) -> None:
        import numpy as np

        buffer = np.empty(SOAPY_BLOCK_SAMPLES, dtype=np.complex64)
        while not self._stop_reader.is_set() and self._stream is not None:
            result = self._device.readStream(self._stream, [buffer], SOAPY_BLOCK_SAMPLES, timeoutUs=500_000)
            if result.ret > 0:
                now = time.monotonic()
                if self.callback_at:
                    self.callback_gap_max = max(self.callback_gap_max, now - self.callback_at)
                self.callback_at = now
                self.enqueue_block(now, buffer[:result.ret].copy())
            elif result.ret == self._soapy.SOAPY_SDR_TIMEOUT:
                continue
            elif result.ret == self._soapy.SOAPY_SDR_OVERFLOW:
                self.dropped += SOAPY_BLOCK_SAMPLES
            else:
                if not self._stop_reader.is_set():
                    self._reader_error = RuntimeError(f'SoapySDR 流读取错误（{result.ret}）')
                return

    def start(self, frequency: int) -> None:
        rx = self._soapy.SOAPY_SDR_RX
        with self._io_lock:
            self._device.setFrequency(rx, self._channel, float(frequency))
            self._stream = self._device.setupStream(rx, self._soapy.SOAPY_SDR_CF32, [self._channel])
            self._device.activateStream(self._stream)
        self._stop_reader.clear()
        self._reader_error = None
        self._reader_thread = threading.Thread(target=self._read_loop, daemon=True, name='soapysdr-reader')
        self._reader_thread.start()

    def tune(self, frequency: int) -> None:
        rx = self._soapy.SOAPY_SDR_RX
        with self._io_lock:
            self._device.setFrequency(rx, self._channel, float(frequency))
        self.flush_blocks()

    def read(self):
        try:
            return self.blocks.get(timeout=0.5)
        except queue.Empty:
            if self._reader_error is not None:
                raise self._reader_error
            if self._reader_thread is not None and not self._reader_thread.is_alive():
                raise RuntimeError('SoapySDR 采集线程已停止')
            return None

    def close(self) -> None:
        self._stop_reader.set()
        if self._reader_thread is not None and self._reader_thread.is_alive():
            self._reader_thread.join(timeout=2)
        self._reader_thread = None
        with self._io_lock:
            if self._device is not None and self._stream is not None:
                try:
                    self._device.deactivateStream(self._stream)
                except Exception:
                    pass
                try:
                    self._device.closeStream(self._stream)
                except Exception:
                    pass
                self._stream = None
            self._device = None
