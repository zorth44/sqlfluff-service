"""Deep health poller (§5.7).

Every enabled target is probed every 60 s through the configured
``ServiceClient`` (HTTP or demo).  Both service response shapes are understood
(200 body, 503 ``{"detail": ...}``) and ``overall_status`` always comes from the
body's ``status`` field, never the HTTP code.

Snapshots are stored in ``health_snapshots``; ``POST /instances/{id}/check``
reuses :meth:`HealthPoller.check_target` for on-demand runs.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Mapping, Sequence
from typing import Any

from ..clock import utc_now_iso
from ..config import Settings
from ..errors import ErrorCode, OpsError
from ..store.repos import Repos
from ..upstream.base import HealthResult, ServiceClient, TargetRef

logger = logging.getLogger(__name__)


class HealthPoller:
    def __init__(
        self,
        settings: Settings,
        client: ServiceClient,
        repos: Repos,
        *,
        max_concurrency: int = 4,
    ) -> None:
        self._settings = settings
        self._client = client
        self._repos = repos
        self._max_concurrency = max(1, int(max_concurrency))
        self._loop_lock = asyncio.Lock()

    # --- public API -------------------------------------------------------
    async def poll_once(self) -> dict[str, Any]:
        targets = self._repos.targets.list_targets(enabled_only=True)
        semaphore = asyncio.Semaphore(self._max_concurrency)
        started = time.perf_counter()
        results = await asyncio.gather(
            *(self._check(target, semaphore) for target in targets),
            return_exceptions=False,
        )
        counts: dict[str, int] = {}
        for result in results:
            status = str(result.get("overall_status") or "unreachable")
            counts[status] = counts.get(status, 0) + 1
        return {
            "checked": len(results),
            "by_status": counts,
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }

    async def check_target(self, target_id: int) -> dict[str, Any]:
        target = self._repos.targets.get(int(target_id))
        if target is None:
            raise OpsError(ErrorCode.NOT_FOUND, "实例不存在")
        return await self._check(target, None)

    async def run_forever(self) -> None:
        while True:
            try:
                if self._loop_lock.locked():
                    logger.warning("health_poll_skipped_overlap")
                else:
                    async with self._loop_lock:
                        await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("health_poll_failed")
            await asyncio.sleep(self._settings.health_poll_interval_seconds)

    # --- one target -------------------------------------------------------
    async def _check(
        self,
        target_row: Mapping[str, Any],
        semaphore: asyncio.Semaphore | None,
    ) -> dict[str, Any]:
        target = TargetRef.from_row(target_row)
        if semaphore is None:
            return await self._run_check(target, target_row)
        async with semaphore:
            return await self._run_check(target, target_row)

    async def _run_check(
        self,
        target: TargetRef,
        target_row: Mapping[str, Any],
    ) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            result = await self._client.health(target)
        except Exception as exc:
            logger.warning(
                "health_client_error",
                extra={"target": target.name, "error": type(exc).__name__},
            )
            result = HealthResult(
                target=target,
                error=f"health client error: {type(exc).__name__}",
                error_code=ErrorCode.UPSTREAM_ERROR.value,
            )
        response_ms = result.response_ms
        if response_ms is None:
            response_ms = int((time.perf_counter() - started) * 1000)
        checked_at = utc_now_iso()
        parsed = result.parsed
        error: str | None
        if parsed is None:
            overall_status = "unreachable"
            checks: dict[str, Any] = {}
            service_version = None
            error = result.error or "unreachable"
        else:
            overall_status = parsed.overall_status.value
            checks = dict(parsed.checks)
            service_version = parsed.service_version
            error = parsed.error or result.error
            if parsed.service_version is not None or parsed.environment is not None:
                self._repos.targets.set_service_meta(
                    int(target_row["id"]),
                    service_version=parsed.service_version,
                    environment=parsed.environment,
                )
        self._repos.targets.record_health(
            int(target_row["id"]),
            checked_at=checked_at,
            http_status=result.http_status,
            response_ms=response_ms,
            overall_status=overall_status,
            checks=checks,
            service_version=service_version,
            error=error,
        )
        return {
            "target_id": int(target_row["id"]),
            "name": target.name,
            "overall_status": overall_status,
            "http_status": result.http_status,
            "response_ms": response_ms,
            "checked_at": checked_at,
            "error": error,
        }

    # --- helpers for routes ----------------------------------------------
    async def check_all(self, target_ids: Sequence[int] | None = None) -> list[dict[str, Any]]:
        if target_ids is None:
            targets = self._repos.targets.list_targets(enabled_only=True)
        else:
            targets = [
                row
                for target_id in target_ids
                if (row := self._repos.targets.get(int(target_id))) is not None
            ]
        semaphore = asyncio.Semaphore(self._max_concurrency)
        return await asyncio.gather(
            *(self._check(target, semaphore) for target in targets)
        )


__all__ = ["HealthPoller"]
