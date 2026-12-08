"""In-process sliding-window rate limiting (single process, §1.1/I11)."""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from dataclasses import dataclass

from ..errors import ErrorCode, OpsError


@dataclass(frozen=True, slots=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after_s: int
    reset_at: float


class SlidingWindowRateLimiter:
    """Thread-safe sliding-window counter keyed by an arbitrary string.

    This is deliberately in-process: the console runs as a single Uvicorn
    worker and is not horizontally scalable (I11).  Durable login limits are
    additionally backed by ``login_attempts`` in the console DB.
    """

    def __init__(self, *, max_keys: int = 10_000) -> None:
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._max_keys = max_keys

    def check(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: float,
        cost: int = 1,
        now: float | None = None,
    ) -> RateLimitResult:
        if limit <= 0:
            return RateLimitResult(False, limit, 0, int(window_seconds), now or time.monotonic())
        current = now if now is not None else time.monotonic()
        window = max(0.001, float(window_seconds))
        cost = max(1, int(cost))
        with self._lock:
            events = self._events.get(key)
            if events is None:
                self._evict_if_needed()
                events = deque()
                self._events[key] = events
            cutoff = current - window
            while events and events[0] <= cutoff:
                events.popleft()

            if len(events) + cost > limit:
                oldest = events[0] if events else current
                retry_after = max(1, int(math.ceil(oldest + window - current)))
                return RateLimitResult(False, limit, 0, retry_after, oldest + window)

            for _ in range(cost):
                events.append(current)
            remaining = max(0, limit - len(events))
            reset_at = events[0] + window
            return RateLimitResult(True, limit, remaining, 0, reset_at)

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._events.clear()

    def _evict_if_needed(self) -> None:
        if len(self._events) < self._max_keys:
            return
        # Drop empty/oldest-keyed buckets; correctness never depends on this.
        empty = [key for key, events in self._events.items() if not events]
        for key in empty[: self._max_keys // 4 + 1]:
            self._events.pop(key, None)
        while len(self._events) >= self._max_keys:
            self._events.pop(next(iter(self._events)), None)

    def check_or_raise(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: float,
        message: str | None = None,
    ) -> RateLimitResult:
        result = self.check(key, limit=limit, window_seconds=window_seconds)
        if not result.allowed:
            raise OpsError(
                ErrorCode.RATE_LIMITED,
                message,
                details={"retry_after_s": result.retry_after_s},
                headers={"Retry-After": str(result.retry_after_s)},
            )
        return result


__all__ = ["RateLimitResult", "SlidingWindowRateLimiter"]
