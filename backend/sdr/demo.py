"""Simulated SDR driver for offline development, CI, and demo deployments."""
from __future__ import annotations

import time
from typing import Any

from .base import SdrDevice


class DemoSdrDevice(SdrDevice):
    driver_id = 'demo'
    display_name = '模拟 SDR'
    short_name = 'DEMO SDR'
    aliases = ('sim', 'mock', 'simulated')
    frequency_ranges = ((9_000, 31_000_000), (50_000_000, 260_000_000))
    default_sample_rate = 192_000
    usable_bandwidth_ratio = 0.85

    def __init__(self, preferred_rate: int = 192_000, device_args: str = ''):
        super().__init__(preferred_rate=preferred_rate, device_args=device_args)
        self.rates = [192_000, 384_000, 768_000]
        self.rate = min(self.rates, key=lambda rate: abs(rate - self.rate))
        self._center = 7_100_000
        self._samples = 0
        self._deadline = 0.0

    def open(self) -> None:
        self._deadline = time.monotonic()

    def configure(self, settings: dict[str, Any]) -> None:
        validated = self.validate_settings(settings)
        self.rate = min(self.rates, key=lambda rate: abs(rate - validated['sample_rate']))
        self.applied_settings = {**validated, 'sample_rate': self.rate}

    def start(self, frequency: int) -> None:
        self._center = int(frequency)
        self._deadline = time.monotonic()

    def tune(self, frequency: int) -> None:
        self._center = int(frequency)

    def read(self):
        import numpy as np

        count = 9600
        t = (np.arange(count) + self._samples) / self.rate
        self._samples += count
        iq = (
            0.15 * np.exp(2j * np.pi * 1000 * t)
            + 0.035 * np.exp(2j * np.pi * 14000 * t)
            + 0.004 * (np.random.randn(count) + 1j * np.random.randn(count))
        ).astype(np.complex64)
        self._deadline += count / self.rate
        remaining = self._deadline - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)
        elif -remaining > 0.5:
            self._deadline = time.monotonic()
        now = time.monotonic()
        self.received_samples += count
        self.block_samples = count
        return (now, iq)

    def close(self) -> None:
        return None
