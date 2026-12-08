"""TTL cache plus async single-flight (§1.1, §4.6).

Used by the rule catalog (10 min), integrity (5 min) and any expensive T0/T3
read that must not stampede.  One process, one event loop (I11).
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

T = TypeVar("T")


@dataclass(slots=True)
class _CacheEntry(Generic[T]):
    value: T
    expires_at: float


class TTLCache(Generic[T]):
    """Small thread-safe TTL cache with max-size eviction."""

    def __init__(self, *, max_entries: int = 1024, clock: Callable[[], float] = time.monotonic):
        self._entries: dict[str, _CacheEntry[T]] = {}
        self._lock = threading.Lock()
        self._max_entries = max(1, max_entries)
        self._clock = clock

    def get(self, key: str) -> tuple[bool, T | None]:
        now = self._clock()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return False, None
            if entry.expires_at <= now:
                self._entries.pop(key, None)
                return False, None
            return True, entry.value

    def set(self, key: str, value: T, ttl_seconds: float) -> None:
        expires_at = self._clock() + max(0.0, ttl_seconds)
        with self._lock:
            self._purge_expired_locked()
            if len(self._entries) >= self._max_entries and key not in self._entries:
                oldest = min(self._entries, key=lambda item: self._entries[item].expires_at)
                self._entries.pop(oldest, None)
            self._entries[key] = _CacheEntry(value=value, expires_at=expires_at)

    def get_or_set(self, key: str, ttl_seconds: float, factory: Callable[[], T]) -> T:
        hit, value = self.get(key)
        if hit:
            return value  # type: ignore[return-value]
        computed = factory()
        self.set(key, computed, ttl_seconds)
        return computed

    def invalidate(self, key: str) -> None:
        with self._lock:
            self._entries.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def purge_expired(self) -> int:
        with self._lock:
            return self._purge_expired_locked()

    def _purge_expired_locked(self) -> int:
        now = self._clock()
        expired = [key for key, entry in self._entries.items() if entry.expires_at <= now]
        for key in expired:
            self._entries.pop(key, None)
        return len(expired)

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


class SingleFlight:
    """Coalesce concurrent async calls for the same key."""

    def __init__(self) -> None:
        self._inflight: dict[str, asyncio.Future[Any]] = {}

    async def run(self, key: str, factory: Callable[[], Awaitable[T]]) -> T:
        loop = asyncio.get_running_loop()
        existing = self._inflight.get(key)
        if existing is not None:
            return await asyncio.shield(existing)

        future: asyncio.Future[Any] = loop.create_future()
        self._inflight[key] = future
        try:
            result = await factory()
        except asyncio.CancelledError:
            future.cancel()
            self._inflight.pop(key, None)
            raise
        except BaseException as exc:
            future.set_exception(exc)
            # Mark retrieved so an owner-only failure does not log a warning.
            if not future.cancelled():
                future.exception()
            self._inflight.pop(key, None)
            raise
        future.set_result(result)
        self._inflight.pop(key, None)
        return result

    @property
    def inflight_keys(self) -> frozenset[str]:
        return frozenset(self._inflight)


class SingleFlightTTLCache(Generic[T]):
    """TTL cache with single-flight computation and cache stampede protection."""

    def __init__(
        self,
        *,
        max_entries: int = 1024,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.cache: TTLCache[T] = TTLCache(max_entries=max_entries, clock=clock)
        self.flight = SingleFlight()

    async def get_or_run(
        self,
        key: str,
        ttl_seconds: float,
        factory: Callable[[], Awaitable[T]],
        *,
        force_refresh: bool = False,
    ) -> T:
        if not force_refresh:
            hit, value = self.cache.get(key)
            if hit:
                return value  # type: ignore[return-value]

        async def compute() -> T:
            if not force_refresh:
                hit, value = self.cache.get(key)
                if hit:
                    return value  # type: ignore[return-value]
            computed = await factory()
            self.cache.set(key, computed, ttl_seconds)
            return computed

        return await self.flight.run(key, compute)

    def invalidate(self, key: str) -> None:
        self.cache.invalidate(key)

    def clear(self) -> None:
        self.cache.clear()


__all__ = ["SingleFlight", "SingleFlightTTLCache", "TTLCache"]
