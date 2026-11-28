"""Immutable receive views, atomically published by the state writer (CPython)."""
import threading
from dataclasses import dataclass
from types import MappingProxyType


class PublishingRLock:
    """Publish once at the outermost write boundary, before releasing the lock."""
    def __init__(self, publish):
        self._lock = threading.RLock()
        self._local = threading.local()
        self._publish = publish

    def acquire(self, *args, **kwargs):
        acquired = self._lock.acquire(*args, **kwargs)
        if acquired:
            self._local.depth = getattr(self._local, 'depth', 0) + 1
        return acquired

    def release(self):
        depth = getattr(self._local, 'depth', 0)
        if not depth:
            raise RuntimeError('cannot release un-acquired lock')
        try:
            if depth == 1:
                self._publish()
        finally:
            self._local.depth = depth - 1
            self._lock.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()


def frozen_view(**values):
    return MappingProxyType(values)


@dataclass(frozen=True)
class ReceivePublication:
    owner: str | None
    deadline: float
    resume_at: float
    tx: bool
    active: object
    expired: object
