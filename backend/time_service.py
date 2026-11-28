"""Application-level server clock with automatic and manual NTP offset calibration.

Defaults to the host/container system clock. When NTP measurements show a large
drift (>= threshold, default 250 ms) or when the user triggers manual
calibration, an in-process offset is tracked and applied to the web clock and
FT8 UTC slot scheduling without ever modifying the host OS clock or requiring
root/systemd privileges.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import re
import socket
import struct
import threading
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

NTP_EPOCH = 2208988800
DEFAULT_NTP_SERVER = 'pool.ntp.org'
DEFAULT_TIMEZONE = 'UTC'
DEFAULT_AUTO_THRESHOLD_MS = 250.0
DEFAULT_AUTO_INTERVAL_SECONDS = 1800.0

log = logging.getLogger(__name__)


def validate_settings(server, timezone):
    if not isinstance(server, str) or len(server) > 253 or not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9.:-]*[A-Za-z0-9])?', server):
        raise ValueError('NTP 服务器必须是主机名或 IP 地址，不含端口或路径')
    if not isinstance(timezone, str) or len(timezone) > 100:
        raise ValueError('时区无效')
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError('请使用有效的 IANA 时区，例如 Asia/Shanghai') from None
    return {'ntp_server': server, 'timezone': timezone}


def ntp_probe(server):
    """Measure ``NTP_time - system_time``. Positive offset means system clock is behind NTP."""
    packet = bytearray(48)
    packet[0] = 0x23  # NTP v4 client
    # getaddrinfo is subject to the system resolver's timeout, not UDP timeout.
    addresses = socket.getaddrinfo(server, 123, type=socket.SOCK_DGRAM)
    last_error = None
    for family, kind, proto, _, address in addresses[:3]:
        try:
            with socket.socket(family, kind, proto) as sock:
                sock.settimeout(2)
                sock.connect(address)
                started = time.monotonic()
                t1 = time.time()
                ntp = t1 + NTP_EPOCH
                struct.pack_into('!II', packet, 40, int(ntp) & 0xffffffff, int((ntp % 1) * 2**32))
                sock.send(packet)
                reply = sock.recv(512)
                t4 = time.time()
            if len(reply) < 48 or reply[0] & 7 != 4 or reply[0] >> 6 == 3 or not 1 <= reply[1] <= 15 or reply[24:32] != packet[40:48]:
                raise ValueError('NTP 响应无效或服务器尚未同步')

            def stamp(at):
                seconds, fraction = struct.unpack_from('!II', reply, at)
                # Resolve the NTP era nearest the local clock (2036 rollover).
                value = seconds - NTP_EPOCH + fraction / 2**32
                return value + round((t4 - value) / 2**32) * 2**32

            t2, t3 = stamp(32), stamp(40)
            delay = (t4 - t1) - (t3 - t2)
            if not reply[40:48].strip(b'\0') or delay < -.01 or abs((t4 - t1) - (time.monotonic() - started)) > 2:
                raise ValueError('测量期间服务器时间发生变化，请重试')
            return {'offset_ms': round(((t2 - t1) + (t3 - t4)) * 500, 3),
                    'delay_ms': round(max(0, delay) * 1000, 3), 'checked_at': time.time()}
        except (OSError, ValueError) as exc:
            last_error = exc
    raise ValueError(f'NTP 测量失败：{last_error or "无法解析服务器"}')


def _default_timezone():
    env_tz = os.getenv('STATION_TIMEZONE', '').strip() or os.getenv('TZ', '').strip()
    if env_tz:
        try:
            ZoneInfo(env_tz)
            return env_tz
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return DEFAULT_TIMEZONE


class TimeManager:
    """In-process wall-clock tracker with system default and NTP offset calibration."""

    def __init__(
        self,
        settings_path: Path | str | None = None,
        *,
        ntp_server: str | None = None,
        timezone: str | None = None,
        auto_threshold_ms: float | None = None,
        probe=ntp_probe,
        system_clock=time.time,
    ):
        self.settings_path = Path(settings_path) if settings_path else None
        self.probe_fn = probe
        self.system_clock = system_clock
        self.lock = threading.RLock()
        self.ntp_server = (ntp_server or os.getenv('NTP_SERVER', '').strip() or DEFAULT_NTP_SERVER)
        self.timezone = timezone or _default_timezone()
        self.auto_threshold_ms = (
            float(auto_threshold_ms)
            if auto_threshold_ms is not None
            else float(os.getenv('NTP_AUTO_THRESHOLD_MS', str(DEFAULT_AUTO_THRESHOLD_MS)))
        )
        self.offset_seconds = 0.0
        self.source = 'system'  # 'system' | 'ntp_auto' | 'ntp_manual'
        self.synchronized: bool | None = None
        self.last_checked_at: float | None = None
        self.last_delay_ms: float | None = None
        self.last_system_offset_ms: float | None = None
        self.last_error = ''
        self._load()

    def _load(self):
        if not self.settings_path or not self.settings_path.exists():
            return
        try:
            saved = json.loads(self.settings_path.read_text())
            validated = validate_settings(saved.get('ntp_server'), saved.get('timezone'))
            self.ntp_server = validated['ntp_server']
            self.timezone = validated['timezone']
        except (OSError, ValueError, TypeError, AttributeError):
            log.warning('忽略无效的时间配置文件：%s', self.settings_path)

    def now(self) -> float:
        with self.lock:
            return self.system_clock() + self.offset_seconds

    def status(self) -> dict:
        with self.lock:
            applied_ms = round(self.offset_seconds * 1000, 3)
            return {
                'ntp_server': self.ntp_server,
                'timezone': self.timezone,
                'synchronized': self.synchronized,
                'configurable': True,
                'source': self.source,
                'applied_offset_ms': applied_ms,
                'auto_threshold_ms': self.auto_threshold_ms,
                'checked_at': self.last_checked_at,
                'delay_ms': self.last_delay_ms,
                'server_time': self.system_clock() + self.offset_seconds,
                **({'error': self.last_error} if self.last_error else {}),
            }

    def configure(self, ntp_server: str, timezone: str) -> dict:
        values = validate_settings(ntp_server, timezone)
        with self.lock:
            if self.settings_path:
                self.settings_path.parent.mkdir(parents=True, exist_ok=True)
                temp = self.settings_path.with_suffix('.tmp')
                temp.write_text(json.dumps(values))
                temp.replace(self.settings_path)
            changed_server = values['ntp_server'] != self.ntp_server
            self.ntp_server = values['ntp_server']
            self.timezone = values['timezone']
            self.last_error = ''
            if changed_server:
                self.synchronized = None
        return {**self.status(), 'message': '已保存显示时区与 NTP 服务器'}

    def check(self) -> dict:
        with self.lock:
            server = self.ntp_server
            applied_seconds = self.offset_seconds
        measurement = self.probe_fn(server)
        system_offset_ms = float(measurement['offset_ms'])
        residual_offset_ms = round(system_offset_ms - applied_seconds * 1000, 3)
        with self.lock:
            self.last_checked_at = measurement.get('checked_at', self.system_clock())
            self.last_delay_ms = measurement.get('delay_ms')
            self.last_system_offset_ms = system_offset_ms
            self.last_error = ''
            self.synchronized = abs(residual_offset_ms) < self.auto_threshold_ms
            snapshot = self.status()
        return {
            **snapshot,
            'offset_ms': residual_offset_ms,
            'system_offset_ms': system_offset_ms,
            'delay_ms': measurement['delay_ms'],
            'checked_at': measurement.get('checked_at', snapshot['server_time']),
        }

    def sync(self, *, auto: bool = False) -> dict:
        with self.lock:
            server = self.ntp_server
        measurement = self.probe_fn(server)
        system_offset_ms = float(measurement['offset_ms'])
        with self.lock:
            self.last_checked_at = measurement.get('checked_at', self.system_clock())
            self.last_delay_ms = measurement.get('delay_ms')
            self.last_system_offset_ms = system_offset_ms
            self.last_error = ''
            if auto and abs(system_offset_ms) < self.auto_threshold_ms:
                # System clock is already accurate within threshold: stay on raw system time.
                self.offset_seconds = 0.0
                self.source = 'system'
                self.synchronized = True
                message = f'系统时间准确（偏差 {system_offset_ms:+.1f} ms），继续使用系统时间'
            else:
                self.offset_seconds = system_offset_ms / 1000.0
                self.source = 'ntp_auto' if auto else 'ntp_manual'
                self.synchronized = True
                sign = '+' if system_offset_ms >= 0 else ''
                message = f'已完成应用时钟校准（补偿 {sign}{system_offset_ms:.1f} ms，不修改宿主机时间）'
            snapshot = self.status()
        return {
            **snapshot,
            'offset_ms': 0.0 if self.source != 'system' else system_offset_ms,
            'system_offset_ms': system_offset_ms,
            'delay_ms': measurement['delay_ms'],
            'message': message,
        }


_DEFAULT_MANAGER = TimeManager()


def station_now() -> float:
    return _DEFAULT_MANAGER.now()


def clock_status() -> dict:
    return _DEFAULT_MANAGER.status()
