"""Airspy HF+ / Discovery driver via libairspyhf ctypes bindings."""
from __future__ import annotations

import ctypes as C
import ctypes.util
import queue
import time
from typing import Any

from .base import SdrDevice, parse_device_args


class Transfer(C.Structure):
    _fields_ = [
        ('device', C.c_void_p),
        ('ctx', C.c_void_p),
        ('samples', C.POINTER(C.c_float)),
        ('sample_count', C.c_int),
        ('dropped_samples', C.c_uint64),
    ]


CALLBACK = C.CFUNCTYPE(C.c_int, C.POINTER(Transfer))


class AirspyHFDevice(SdrDevice):
    driver_id = 'airspyhf'
    display_name = 'Airspy HF+'
    short_name = 'AIRSPY HF+'
    aliases = ('airspy', 'airspyhf+', 'airspy-hf')
    frequency_ranges = ((9_000, 31_000_000), (60_000_000, 260_000_000))
    default_sample_rate = 768_000
    min_sample_rate = 8_000
    max_sample_rate = 1_000_000
    usable_bandwidth_ratio = 0.85

    def __init__(self, preferred_rate: int = 768_000, device_args: str = ''):
        super().__init__(preferred_rate=preferred_rate, device_args=device_args)
        self.device = C.c_void_p()
        self.callback = CALLBACK(self._receive)
        self.lib = None

    @classmethod
    def settings_schema(cls) -> list[dict[str, Any]]:
        return [
            {
                'key': 'hf_agc',
                'label': 'HF 自动增益',
                'hint': '通常保持开启',
                'type': 'bool',
                'default': True,
            },
            {
                'key': 'agc_threshold',
                'label': 'AGC 阈值',
                'hint': '仅自动增益开启时生效',
                'type': 'select',
                'options': [
                    {'value': 0, 'label': '低'},
                    {'value': 1, 'label': '高'},
                ],
                'default': 0,
                'disabled_when': {'field': 'hf_agc', 'equals': False},
            },
            {
                'key': 'hf_att',
                'label': '手动衰减',
                'hint': '仅自动增益关闭时生效，0–48 dB',
                'type': 'select',
                'options': [{'value': value, 'label': f'{value * 6} dB'} for value in range(9)],
                'default': 0,
                'disabled_when': {'field': 'hf_agc', 'equals': True},
            },
            {
                'key': 'hf_lna',
                'label': 'HF LNA 前置放大',
                'hint': '强信号过载时建议关闭',
                'type': 'bool',
                'default': False,
            },
            {
                'key': 'calibration_ppb',
                'label': '频率校准 · ppb',
                'hint': '1 ppm = 1000 ppb；初始读取设备校准值',
                'type': 'number',
                'integer': True,
                'nullable': True,
                'min': -100_000,
                'max': 100_000,
                'step': 1,
                'default': None,
            },
        ]

    def _receive(self, transfer):
        import numpy as np

        t = transfer.contents
        if t.sample_count <= 0:
            return 0
        now = time.monotonic()
        if self.callback_at:
            self.callback_gap_max = max(self.callback_gap_max, now - self.callback_at)
        self.callback_at = now
        raw = np.ctypeslib.as_array(t.samples, shape=(t.sample_count * 2,))
        self.enqueue_block(now, raw.copy().view(np.complex64))
        self.dropped = t.dropped_samples
        return 0

    def open(self) -> None:
        name = ctypes.util.find_library('airspyhf')
        if not name:
            raise RuntimeError('缺少 libairspyhf；请安装 libairspyhf 驱动或使用包含驱动的镜像')
        self.lib = C.CDLL(name)
        signatures = {
            'open': ([C.POINTER(C.c_void_p)], C.c_int),
            'close': ([C.c_void_p], C.c_int),
            'stop': ([C.c_void_p], C.c_int),
            'is_streaming': ([C.c_void_p], C.c_int),
            'start': ([C.c_void_p, CALLBACK, C.c_void_p], C.c_int),
            'set_freq': ([C.c_void_p, C.c_uint32], C.c_int),
            'set_samplerate': ([C.c_void_p, C.c_uint32], C.c_int),
            'get_samplerates': ([C.c_void_p, C.POINTER(C.c_uint32), C.c_uint32], C.c_int),
            'set_hf_agc': ([C.c_void_p, C.c_uint8], C.c_int),
            'set_hf_agc_threshold': ([C.c_void_p, C.c_uint8], C.c_int),
            'set_hf_att': ([C.c_void_p, C.c_uint8], C.c_int),
            'set_hf_lna': ([C.c_void_p, C.c_uint8], C.c_int),
            'get_calibration': ([C.c_void_p, C.POINTER(C.c_int32)], C.c_int),
            'set_calibration': ([C.c_void_p, C.c_int32], C.c_int),
        }
        for key, (args, result) in signatures.items():
            function = getattr(self.lib, 'airspyhf_' + key)
            function.argtypes, function.restype = args, result

        args = parse_device_args(self.device_args)
        serial_text = args.get('serial') or args.get('sn')
        if serial_text and hasattr(self.lib, 'airspyhf_open_sn'):
            open_sn = self.lib.airspyhf_open_sn
            open_sn.argtypes = [C.POINTER(C.c_void_p), C.c_uint64]
            open_sn.restype = C.c_int
            serial_number = int(serial_text, 16)
            self.check(open_sn(C.byref(self.device), serial_number), '按序列号打开设备')
        else:
            self.check(self.lib.airspyhf_open(C.byref(self.device)), '打开设备')
        try:
            count = C.c_uint32()
            self.check(self.lib.airspyhf_get_samplerates(self.device, C.byref(count), 0), '读取采样率')
            if not 0 < count.value < 128:
                raise RuntimeError('驱动返回无效采样率列表')
            values = (C.c_uint32 * count.value)()
            self.check(self.lib.airspyhf_get_samplerates(self.device, values, count.value), '读取采样率')
            rates = list(values)
            self.rates = rates
            self.rate = min(rates, key=lambda rate: abs(rate - self.rate))
            self.check(self.lib.airspyhf_set_samplerate(self.device, self.rate), '设置采样率')
        except Exception:
            self.close()
            raise

    @staticmethod
    def check(code: int, action: str) -> None:
        if code != 0:
            raise RuntimeError(f'Airspy HF+ {action}失败（{code}）')

    def configure(self, settings: dict[str, Any]) -> None:
        self.check(self.lib.airspyhf_set_hf_agc(self.device, int(settings['hf_agc'])), '设置 HF AGC')
        self.check(self.lib.airspyhf_set_hf_agc_threshold(self.device, settings['agc_threshold']), '设置 AGC 阈值')
        if not settings['hf_agc']:
            self.check(self.lib.airspyhf_set_hf_att(self.device, settings['hf_att']), '设置衰减')
        self.check(self.lib.airspyhf_set_hf_lna(self.device, int(settings['hf_lna'])), '设置 LNA')
        if settings['calibration_ppb'] is not None:
            self.check(self.lib.airspyhf_set_calibration(self.device, settings['calibration_ppb']), '设置频率校准')
        calibration = C.c_int32()
        self.check(self.lib.airspyhf_get_calibration(self.device, C.byref(calibration)), '读取频率校准')
        self.applied_settings = {**settings, 'sample_rate': self.rate, 'calibration_ppb': calibration.value}

    def start(self, frequency: int) -> None:
        self.check(self.lib.airspyhf_set_freq(self.device, frequency), '调谐')
        self.check(self.lib.airspyhf_start(self.device, self.callback, None), '开始采集')

    def tune(self, frequency: int) -> None:
        self.check(self.lib.airspyhf_set_freq(self.device, frequency), '调谐')
        self.flush_blocks()

    def read(self):
        try:
            return self.blocks.get(timeout=0.5)
        except queue.Empty:
            if not self.lib.airspyhf_is_streaming(self.device):
                raise RuntimeError('Airspy HF+ 采集已停止，请检查 USB 连接')
            return None

    def close(self) -> None:
        if self.device.value and self.lib:
            self.lib.airspyhf_stop(self.device)
            self.lib.airspyhf_close(self.device)
            self.device = C.c_void_p()
