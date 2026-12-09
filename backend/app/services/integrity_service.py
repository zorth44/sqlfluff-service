"""Integrity run orchestration with a 5-minute cache (§4.5, §5.9).

``GET /integrity`` returns the cached run (or runs one when older than 300 s);
``POST /integrity/run`` forces a fresh run and persists it in
``integrity_runs``.  ``GET /integrity/clock`` is always live.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from datetime import datetime
from typing import Any

from ..clock import utc_now, utc_now_iso
from ..config import Settings
from ..source.integrity import clock_report, run_all_checks
from ..source.repo import SourceRepo
from ..store.repos import Repos

logger = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 300


class IntegrityService:
    def __init__(
        self,
        settings: Settings,
        repos: Repos,
        source: SourceRepo | None,
    ) -> None:
        self._settings = settings
        self._repos = repos
        self._source = source
        self._cache: dict[str, Any] | None = None
        self._cache_at: datetime | None = None
        self._sync_lock = threading.Lock()
        self._async_lock = asyncio.Lock()

    # --- reads ------------------------------------------------------------
    async def get_latest(self, *, force: bool = False) -> dict[str, Any]:
        if not force:
            cached = self._cached()
            if cached is not None:
                return cached
        async with self._async_lock:
            if not force:
                cached = self._cached()
                if cached is not None:
                    return cached
            return await asyncio.to_thread(self.run_sync)

    async def run(
        self, *, triggered_by: int | None = None, force: bool = True
    ) -> dict[str, Any]:
        if not force:
            return await self.get_latest()
        return await asyncio.to_thread(self.run_sync, triggered_by)

    async def clock(self) -> dict[str, Any]:
        return await asyncio.to_thread(self.clock_sync)

    def clock_sync(self) -> dict[str, Any]:
        return clock_report(self._source)

    def _cached(self) -> dict[str, Any] | None:
        if self._cache is None or self._cache_at is None:
            return None
        age = (utc_now() - self._cache_at).total_seconds()
        if age > CACHE_TTL_SECONDS:
            return None
        payload = dict(self._cache)
        payload["cached"] = True
        payload["cache_age_s"] = int(age)
        return payload

    # --- run --------------------------------------------------------------
    def run_sync(self, triggered_by: int | None = None) -> dict[str, Any]:
        if not self._sync_lock.acquire(blocking=False):
            cached = self._cached()
            if cached is not None:
                return cached
            raise RuntimeError("integrity run already in progress")
        started = time.perf_counter()
        run_id = self._repos.diagnostics.start_integrity_run(
            triggered_by=triggered_by
        )
        try:
            payload = run_all_checks(self._source, self._repos.read_model.engine)
            payload["run_id"] = run_id
            payload["duration_ms"] = int((time.perf_counter() - started) * 1000)
            self._repos.diagnostics.finish_integrity_run(
                run_id, status="done", results=payload
            )
            self._cache = payload
            self._cache_at = utc_now()
            return payload
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            logger.exception("integrity_run_failed")
            failed_payload: dict[str, Any] = {
                "checks": [],
                "clock": self.clock_sync(),
                "error": message,
                "run_id": run_id,
                "generated_at": utc_now_iso(),
                "duration_ms": int((time.perf_counter() - started) * 1000),
            }
            try:
                self._repos.diagnostics.finish_integrity_run(
                    run_id, status="failed", results=failed_payload
                )
            except Exception:
                logger.exception("integrity_run_status_write_failed")
            return failed_payload
        finally:
            self._sync_lock.release()

    def invalidate(self) -> None:
        self._cache = None
        self._cache_at = None

    def set_source(self, source: SourceRepo | None) -> None:
        """Swap the source used by integrity/clock checks after a hot reload."""
        self._source = source
        self.invalidate()


__all__ = ["CACHE_TTL_SECONDS", "IntegrityService"]
