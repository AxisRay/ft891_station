"""Pluggable SDR driver interface, capability metadata, and shared helpers."""
from __future__ import annotations

from abc import ABC, abstractmethod
import queue
from typing import Any


DEFAULT_FREQUENCY_RANGES: tuple[tuple[int, int], ...] = (
    (9_000, 31_000_000),
    (60_000_000, 260_000_000),
)


def frequency_in_ranges(
    frequency: int,
    ranges: tuple[tuple[int, int], ...] | list[list[int]] = DEFAULT_FREQUENCY_RANGES,
) -> bool:
    """Return True when ``frequency`` (Hz) lies inside any inclusive ``[low, high]`` range."""
    if not isinstance(frequency, int) or isinstance(frequency, bool):
        return False
    return any(low <= frequency <= high for low, high in ranges)


def format_hz(value: int) -> str:
    if value >= 1_000_000:
        mhz = value / 1_000_000
        text = f'{mhz:.3f}'.rstrip('0').rstrip('.')
        return f'{text} MHz'
    if value >= 1_000:
        khz = value / 1_000
        text = f'{khz:.3f}'.rstrip('0').rstrip('.')
        return f'{text} kHz'
    return f'{value} Hz'


def format_frequency_ranges(
    ranges: tuple[tuple[int, int], ...] | list[list[int]],
) -> str:
    return ' / '.join(f'{format_hz(low)}–{format_hz(high)}' for low, high in ranges)


def parse_device_args(raw: str) -> dict[str, str]:
    """Parse ``key=value,key2=value2`` SDR device arguments into a dictionary."""
    parsed: dict[str, str] = {}
    text = (raw or '').strip()
    if not text:
        return parsed
    for token in text.split(','):
        part = token.strip()
        if not part:
            continue
        if '=' in part:
            key, value = part.split('=', 1)
            parsed[key.strip()] = value.strip()
        else:
            parsed.setdefault('device', part)
    return parsed


class SdrDevice(ABC):
    """Abstract base class implemented by all SDR receiver backends.

    Importing any driver module must never open hardware. All I/O starts in
    ``open()`` and stops cleanly in ``close()``.
    """

    driver_id: str = 'generic'
    display_name: str = 'SDR'
    short_name: str = 'SDR'
    aliases: tuple[str, ...] = ()
    frequency_ranges: tuple[tuple[int, int], ...] = DEFAULT_FREQUENCY_RANGES
    default_sample_rate: int = 192_000
    min_sample_rate: int = 8_000
    max_sample_rate: int = 20_000_000
    usable_bandwidth_ratio: float = 0.85

    def __init__(self, preferred_rate: int | None = None, device_args: str = ''):
        self.rate: int = int(preferred_rate or self.default_sample_rate)
        self.device_args: str = (device_args or '').strip()
        self.rates: list[int] = [self.rate]
        self.active_frequency_ranges: tuple[tuple[int, int], ...] = self.frequency_ranges
        self.blocks: queue.Queue = queue.Queue(maxsize=32)
        self.applied_settings: dict[str, Any] = self.default_settings(self.rate)
        self.dropped: int = 0
        self.received_samples: int = 0
        self.queue_dropped: int = 0
        self.callback_at: float = 0.0
        self.callback_gap_max: float = 0.0
        self.block_samples: int = 0

    @classmethod
    def settings_schema(cls) -> list[dict[str, Any]]:
        """Describe driver-specific settings rendered by the Settings UI.

        ``sample_rate`` is always rendered first by the UI using
        ``supported_rates``; this schema lists the remaining backend-specific
        controls.
        """
        return []

    @classmethod
    def default_settings(cls, sample_rate: int | None = None) -> dict[str, Any]:
        values: dict[str, Any] = {'sample_rate': int(sample_rate or cls.default_sample_rate)}
        for field in cls.settings_schema():
            values[field['key']] = field['default']
        return values

    @classmethod
    def validate_settings(cls, raw: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raise ValueError('SDR 参数格式无效')
        rate = raw.get('sample_rate', cls.default_sample_rate)
        if type(rate) is not int or not cls.min_sample_rate <= rate <= cls.max_sample_rate:
            raise ValueError(f'采样率必须为 {cls.min_sample_rate}–{cls.max_sample_rate} S/s 之间的整数')
        validated: dict[str, Any] = {'sample_rate': rate}
        schema_by_key = {field['key']: field for field in cls.settings_schema()}
        unknown = set(raw) - {'sample_rate'} - set(schema_by_key)
        if unknown:
            raise ValueError(f'包含当前 SDR 驱动不支持的参数：{", ".join(sorted(unknown))}')
        for key, field in schema_by_key.items():
            value = raw.get(key, field['default'])
            kind = field['type']
            if kind == 'bool':
                if type(value) is not bool:
                    raise ValueError(f'{field["label"]} 必须为布尔值')
                validated[key] = value
            elif kind == 'select':
                allowed = [option['value'] for option in field.get('options', ())]
                if value not in allowed:
                    raise ValueError(f'{field["label"]} 不在允许范围内')
                validated[key] = value
            elif kind == 'number':
                if value is None and field.get('nullable'):
                    validated[key] = None
                    continue
                is_int = field.get('integer', True)
                valid_type = type(value) is int if is_int else type(value) in (int, float)
                if not valid_type:
                    raise ValueError(f'{field["label"]} 必须为数值')
                minimum = field.get('min')
                maximum = field.get('max')
                if (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
                    raise ValueError(f'{field["label"]} 超出允许范围（{minimum}–{maximum}）')
                validated[key] = int(value) if is_int else float(value)
            else:
                validated[key] = value
        return validated

    def enqueue_block(self, timestamp: float, samples) -> None:
        self.received_samples += len(samples)
        self.block_samples = len(samples)
        block = (timestamp, samples)
        try:
            self.blocks.put_nowait(block)
        except queue.Full:
            try:
                self.queue_dropped += len(self.blocks.get_nowait()[1])
            except queue.Empty:
                pass
            try:
                self.blocks.put_nowait(block)
            except queue.Full:
                pass

    def flush_blocks(self) -> None:
        while not self.blocks.empty():
            try:
                self.blocks.get_nowait()
            except queue.Empty:
                break

    def capabilities_dict(self) -> dict[str, Any]:
        return {
            'driver': self.driver_id,
            'name': self.display_name,
            'short_name': self.short_name,
            'frequency_ranges': [list(span) for span in self.active_frequency_ranges],
            'settings_schema': self.settings_schema(),
            'default_sample_rate': self.default_sample_rate,
            'usable_bandwidth_ratio': self.usable_bandwidth_ratio,
        }

    @abstractmethod
    def open(self) -> None:
        """Open hardware and negotiate sample rate."""

    @abstractmethod
    def configure(self, settings: dict[str, Any]) -> None:
        """Apply validated backend-specific settings and update ``applied_settings``."""

    @abstractmethod
    def start(self, frequency: int) -> None:
        """Tune to ``frequency`` (Hz) and begin IQ streaming."""

    @abstractmethod
    def tune(self, frequency: int) -> None:
        """Retune center frequency (Hz) while streaming."""

    @abstractmethod
    def read(self):
        """Return ``(monotonic_timestamp, complex64_array)`` or ``None`` on poll timeout."""

    @abstractmethod
    def close(self) -> None:
        """Stop streaming and release hardware resources."""
