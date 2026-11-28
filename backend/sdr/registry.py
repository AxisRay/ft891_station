"""SDR driver plugin registry."""
from __future__ import annotations

from typing import Any

from .base import SdrDevice
from .airspyhf import AirspyHFDevice
from .rtlsdr import RtlSdrDevice
from .soapysdr import SoapySdrDevice
from .demo import DemoSdrDevice


_DRIVERS: dict[str, type[SdrDevice]] = {}
_ALIASES: dict[str, str] = {}


def register_driver(driver_cls: type[SdrDevice]) -> type[SdrDevice]:
    key = driver_cls.driver_id.strip().lower()
    _DRIVERS[key] = driver_cls
    _ALIASES[key] = key
    for alias in driver_cls.aliases:
        _ALIASES[alias.strip().lower()] = key
    return driver_cls


for _builtin in (AirspyHFDevice, RtlSdrDevice, SoapySdrDevice, DemoSdrDevice):
    register_driver(_builtin)


def normalize_driver_name(name: str | None) -> str:
    raw = (name or 'airspyhf').strip().lower()
    if not raw:
        raw = 'airspyhf'
    if raw in _ALIASES:
        return _ALIASES[raw]
    available = ', '.join(sorted(_DRIVERS))
    raise ValueError(f'未知的 SDR 驱动：{name!r}；可用驱动：{available}')


def get_driver_class(name: str | None) -> type[SdrDevice]:
    return _DRIVERS[normalize_driver_name(name)]


def create_sdr_device(
    name: str | None = None,
    preferred_rate: int | None = None,
    device_args: str = '',
) -> SdrDevice:
    cls = get_driver_class(name)
    return cls(preferred_rate=preferred_rate, device_args=device_args)


def list_drivers() -> list[dict[str, Any]]:
    return [
        {
            'driver': cls.driver_id,
            'name': cls.display_name,
            'short_name': cls.short_name,
            'aliases': list(cls.aliases),
            'frequency_ranges': [list(span) for span in cls.frequency_ranges],
            'default_sample_rate': cls.default_sample_rate,
            'settings_schema': cls.settings_schema(),
        }
        for cls in _DRIVERS.values()
    ]
