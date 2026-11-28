"""RTL-SDR driver via librtlsdr ctypes bindings (supports v3 direct sampling & v4 HF)."""
from __future__ import annotations

import ctypes as C
import ctypes.util
import queue
import threading
import time
from typing import Any

from .base import SdrDevice, parse_device_args


RTLSDR_RATES = [240_000, 256_000, 1_024_000, 1_536_000, 2_048_000, 2_400_000]
RTLSDR_BLOCK_BYTES = 65_536  # 32,768 complex uint8 I/Q pairs


class RtlSdrDevice(SdrDevice):
    driver_id = 'rtlsdr'
    display_name = 'RTL-SDR'
    short_name = 'RTL-SDR'
    aliases = ('rtl-sdr', 'rtl_sdr', 'rtl')
    # Covers HF (via direct sampling on v3 or built-in upconverter on v4) through L-band.
    frequency_ranges = ((500_000, 1_766_000_000),)
    default_sample_rate = 1_024_000
    usable_bandwidth_ratio = 0.80

    def __init__(self, preferred_rate: int = 1_024_000, device_args: str = ''):
        super().__init__(preferred_rate=preferred_rate, device_args=device_args)
        self.rates = list(RTLSDR_RATES)
        self.device = C.c_void_p()
        self.lib = None
        self._stop_reader = threading.Event()
        self._reader_thread: threading.Thread | None = None
        self._reader_error: Exception | None = None
        self._io_lock = threading.Lock()
        self._lut = None

    @classmethod
    def settings_schema(cls) -> list[dict[str, Any]]:
        return [
            {
                'key': 'agc',
                'label': '自动增益 (AGC)',
                'hint': '开启 RTL 自动增益；关闭后可手动设置 RF 增益',
                'type': 'bool',
                'default': True,
            },
            {
                'key': 'gain_db',
                'label': '手动增益 · dB',
                'hint': '仅 AGC 关闭时生效（0–49.6 dB）',
                'type': 'number',
                'integer': False,
                'min': 0.0,
                'max': 50.0,
                'step': 0.5,
                'default': 28.0,
                'disabled_when': {'field': 'agc', 'equals': True},
            },
            {
                'key': 'direct_sampling',
                'label': '直接采样模式',
                'hint': 'RTL-SDR v3 接收短波请选择 Q-ADC；v4 请保持关闭',
                'type': 'select',
                'options': [
                    {'value': 0, 'label': '关闭（默认 / v4）'},
                    {'value': 1, 'label': 'I-ADC 直接采样'},
                    {'value': 2, 'label': 'Q-ADC 直接采样（v3 HF）'},
                ],
                'default': 0,
            },
            {
                'key': 'offset_tuning',
                'label': '偏移调谐',
                'hint': '减少零频直流尖峰（直接采样模式下无效）',
                'type': 'bool',
                'default': False,
            },
            {
                'key': 'bias_tee',
                'label': 'Bias-T 馈电',
                'hint': '向外部 LNA / 有源天线供电，请确认天线端无直流短路',
                'type': 'bool',
                'default': False,
            },
            {
                'key': 'ppm',
                'label': '频率校准 · ppm',
                'hint': '晶振频偏校正（整数 ppm）',
                'type': 'number',
                'integer': True,
                'min': -200,
                'max': 200,
                'step': 1,
                'default': 0,
            },
        ]

    @staticmethod
    def check(code: int, action: str) -> None:
        if code != 0:
            raise RuntimeError(f'RTL-SDR {action}失败（{code}）')

    def _resolve_device_index(self) -> int:
        args = parse_device_args(self.device_args)
        serial_text = args.get('serial') or args.get('sn')
        if serial_text:
            index = self.lib.rtlsdr_get_index_by_serial(serial_text.encode('utf-8'))
            if index < 0:
                raise RuntimeError(f'未找到序列号为 {serial_text} 的 RTL-SDR 设备')
            return int(index)
        raw_index = args.get('index') or args.get('device') or '0'
        try:
            return int(raw_index)
        except ValueError as exc:
            raise RuntimeError(f'无效的 RTL-SDR 设备索引：{raw_index}') from exc

    def open(self) -> None:
        name = ctypes.util.find_library('rtlsdr')
        if not name:
            raise RuntimeError('缺少 librtlsdr；请安装 librtlsdr0 / librtlsdr2 或启用 RTL-SDR 驱动镜像')
        self.lib = C.CDLL(name)
        signatures = {
            'get_index_by_serial': ([C.c_char_p], C.c_int),
            'open': ([C.POINTER(C.c_void_p), C.c_uint32], C.c_int),
            'close': ([C.c_void_p], C.c_int),
            'set_center_freq': ([C.c_void_p, C.c_uint32], C.c_int),
            'set_sample_rate': ([C.c_void_p, C.c_uint32], C.c_int),
            'set_tuner_gain_mode': ([C.c_void_p, C.c_int], C.c_int),
            'set_tuner_gain': ([C.c_void_p, C.c_int], C.c_int),
            'set_agc_mode': ([C.c_void_p, C.c_int], C.c_int),
            'set_direct_sampling': ([C.c_void_p, C.c_int], C.c_int),
            'set_offset_tuning': ([C.c_void_p, C.c_int], C.c_int),
            'set_freq_correction': ([C.c_void_p, C.c_int], C.c_int),
            'reset_buffer': ([C.c_void_p], C.c_int),
            'read_sync': ([C.c_void_p, C.c_void_p, C.c_int, C.POINTER(C.c_int)], C.c_int),
        }
        for key, (argtypes, restype) in signatures.items():
            fn = getattr(self.lib, 'rtlsdr_' + key)
            fn.argtypes, fn.restype = argtypes, restype
        if hasattr(self.lib, 'rtlsdr_set_bias_tee'):
            self.lib.rtlsdr_set_bias_tee.argtypes = [C.c_void_p, C.c_int]
            self.lib.rtlsdr_set_bias_tee.restype = C.c_int

        index = self._resolve_device_index()
        self.check(self.lib.rtlsdr_open(C.byref(self.device), index), '打开设备')
        try:
            self.rates = list(RTLSDR_RATES)
            self.rate = min(self.rates, key=lambda rate: abs(rate - self.rate))
            self.check(self.lib.rtlsdr_set_sample_rate(self.device, self.rate), '设置采样率')
        except Exception:
            self.close()
            raise

    def configure(self, settings: dict[str, Any]) -> None:
        validated = self.validate_settings(settings)
        with self._io_lock:
            self.check(self.lib.rtlsdr_set_direct_sampling(self.device, int(validated['direct_sampling'])), '设置直接采样')
            agc = bool(validated['agc'])
            self.check(self.lib.rtlsdr_set_tuner_gain_mode(self.device, 0 if agc else 1), '设置增益模式')
            self.check(self.lib.rtlsdr_set_agc_mode(self.device, 1 if agc else 0), '设置 AGC')
            if not agc:
                tenths_db = int(round(float(validated['gain_db']) * 10))
                self.check(self.lib.rtlsdr_set_tuner_gain(self.device, tenths_db), '设置手动增益')
            # Offset tuning can return an error on tuners that don't support it (e.g. R820T/direct sampling).
            if not validated['direct_sampling']:
                self.lib.rtlsdr_set_offset_tuning(self.device, 1 if validated['offset_tuning'] else 0)
            ppm = int(validated['ppm'])
            if ppm != 0:
                code = self.lib.rtlsdr_set_freq_correction(self.device, ppm)
                # librtlsdr returns -2 when the requested ppm matches the existing value.
                if code not in (0, -2):
                    self.check(code, '设置频率校准')
            if hasattr(self.lib, 'rtlsdr_set_bias_tee'):
                self.lib.rtlsdr_set_bias_tee(self.device, 1 if validated['bias_tee'] else 0)
        self.applied_settings = {**validated, 'sample_rate': self.rate}

    def _read_loop(self) -> None:
        import numpy as np

        if self._lut is None:
            self._lut = ((np.arange(256, dtype=np.float32) - 127.5) / 127.5).astype(np.float32)
        buffer = (C.c_ubyte * RTLSDR_BLOCK_BYTES)()
        n_read = C.c_int()
        while not self._stop_reader.is_set() and self.device.value:
            with self._io_lock:
                if not self.device.value:
                    return
                code = self.lib.rtlsdr_read_sync(self.device, buffer, RTLSDR_BLOCK_BYTES, C.byref(n_read))
            if code != 0:
                if not self._stop_reader.is_set():
                    self._reader_error = RuntimeError(f'RTL-SDR 读取失败（{code}）')
                return
            count = n_read.value & ~1
            if count <= 0:
                continue
            now = time.monotonic()
            if self.callback_at:
                self.callback_gap_max = max(self.callback_gap_max, now - self.callback_at)
            self.callback_at = now
            raw = np.frombuffer(buffer, dtype=np.uint8, count=count)
            iq = self._lut[raw].view(np.complex64).copy()
            self.enqueue_block(now, iq)

    def start(self, frequency: int) -> None:
        with self._io_lock:
            self.check(self.lib.rtlsdr_set_center_freq(self.device, int(frequency)), '调谐')
            self.check(self.lib.rtlsdr_reset_buffer(self.device), '重置缓冲区')
        self._stop_reader.clear()
        self._reader_error = None
        self._reader_thread = threading.Thread(target=self._read_loop, daemon=True, name='rtlsdr-reader')
        self._reader_thread.start()

    def tune(self, frequency: int) -> None:
        with self._io_lock:
            self.check(self.lib.rtlsdr_set_center_freq(self.device, int(frequency)), '调谐')
        self.flush_blocks()

    def read(self):
        try:
            return self.blocks.get(timeout=0.5)
        except queue.Empty:
            if self._reader_error is not None:
                raise self._reader_error
            if self._reader_thread is not None and not self._reader_thread.is_alive():
                raise RuntimeError('RTL-SDR 采集线程已停止，请检查 USB 连接')
            return None

    def close(self) -> None:
        self._stop_reader.set()
        if self._reader_thread is not None and self._reader_thread.is_alive():
            self._reader_thread.join(timeout=2)
        self._reader_thread = None
        with self._io_lock:
            if self.device.value and self.lib:
                self.lib.rtlsdr_close(self.device)
                self.device = C.c_void_p()
