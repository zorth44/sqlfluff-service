"""Retention sweeper (§3 retention defaults).

Prunes console read-model rows, health/worker snapshots, diagnostics logs,
mutation operations and old rollups.  ``audit_log`` is append-only and is
**never** touched by this service (I7); admin export is the only way out.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from datetime import datetime, timedelta
from typing import Any

from ..clock import console_iso, source_iso, utc_now
from ..config import Settings
from ..store.repos import Repos

logger = logging.getLogger(__name__)

RETENTION_INTERVAL_SECONDS = 6 * 3600

TASKS_RETENTION_DAYS = 60
JOBS_RETENTION_DAYS = 365
HEALTH_RETENTION_DAYS = 7
WORKER_SNAPSHOT_RETENTION_DAYS = 14
LOG_RETENTION_DAYS = 7
MUTATION_RETENTION_DAYS = 7
ROLLUP_RETENTION_DAYS = 400
ATTRIBUTION_RETENTION_DAYS = 60
SERVICE_SNAPSHOT_RETENTION_DAYS = 7
QUERY_HISTORY_RETENTION_DAYS = 90


class RetentionService:
    def __init__(self, settings: Settings, repos: Repos) -> None:
        self._settings = settings
        self._repos = repos
        self._lock = threading.Lock()

    def run_once(self, *, anchor: datetime | None = None) -> dict[str, Any]:
        if not self._lock.acquire(blocking=False):
            return {"skipped": "retention already running"}
        try:
            now = (anchor or utc_now()).replace(tzinfo=None)
            # Read-model timestamps are source-copied naive wall times.
            tasks_before = source_iso(now - timedelta(days=TASKS_RETENTION_DAYS))
            jobs_before = source_iso(now - timedelta(days=JOBS_RETENTION_DAYS))
            # Console-generated timestamps use the canonical ``...Z`` format.
            health_before = console_iso(now - timedelta(days=HEALTH_RETENTION_DAYS))
            snapshot_before = console_iso(
                now - timedelta(days=WORKER_SNAPSHOT_RETENTION_DAYS)
            )
            log_before = console_iso(now - timedelta(days=LOG_RETENTION_DAYS))
            attribution_before = console_iso(
                now - timedelta(days=ATTRIBUTION_RETENTION_DAYS)
            )
            mutation_before = console_iso(now - timedelta(days=MUTATION_RETENTION_DAYS))
            service_before = console_iso(
                now - timedelta(days=SERVICE_SNAPSHOT_RETENTION_DAYS)
            )
            history_before = console_iso(
                now - timedelta(days=QUERY_HISTORY_RETENTION_DAYS)
            )
            rollup_cutoff = (
                now.date() - timedelta(days=ROLLUP_RETENTION_DAYS)
            ).isoformat()

            tasks, jobs = self._repos.read_model.prune_read_model(
                tasks_before=tasks_before, jobs_before=jobs_before
            )
            attribution = self._repos.read_model.prune_attribution_before(
                cutoff=attribution_before
            )
            worker_snapshots = self._repos.read_model.prune_worker_snapshots_before(
                cutoff=snapshot_before
            )
            health = self._repos.targets.prune_health_snapshots(before=health_before)
            slow, upstream, integrity = self._repos.diagnostics.prune_logs(
                slow_before=log_before,
                upstream_before=log_before,
                integrity_before=log_before,
            )
            mutations = self._repos.operations.prune_operations(before=mutation_before)
            service_snapshots = self._repos.services.prune_snapshots_before(
                cutoff=service_before
            )
            query_history = self._repos.queries.prune_history_before(
                cutoff=history_before
            )
            self._repos.rollups.delete_rollups_before(cutoff_day=rollup_cutoff)
            # audit_log is intentionally absent from this method (I7).
            result = {
                "read_model_tasks": tasks,
                "read_model_jobs": jobs,
                "worker_attribution": attribution,
                "worker_snapshots": worker_snapshots,
                "health_snapshots": health,
                "slow_query_log": slow,
                "upstream_call_log": upstream,
                "integrity_runs": integrity,
                "mutation_operations": mutations,
                "service_probe_snapshots": service_snapshots,
                "query_history": query_history,
                "rollups_before_day": rollup_cutoff,
            }
            logger.info("retention_run", extra={"result": result})
            return result
        finally:
            self._lock.release()

    async def run_once_async(self, *, anchor: datetime | None = None) -> dict[str, Any]:
        return await asyncio.to_thread(self.run_once, anchor=anchor)

    async def run_forever(self) -> None:
        while True:
            try:
                await self.run_once_async()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("retention_failed")
            await asyncio.sleep(RETENTION_INTERVAL_SECONDS)


__all__ = [
    "ATTRIBUTION_RETENTION_DAYS",
    "HEALTH_RETENTION_DAYS",
    "JOBS_RETENTION_DAYS",
    "LOG_RETENTION_DAYS",
    "MUTATION_RETENTION_DAYS",
    "QUERY_HISTORY_RETENTION_DAYS",
    "RETENTION_INTERVAL_SECONDS",
    "ROLLUP_RETENTION_DAYS",
    "RetentionService",
    "SERVICE_SNAPSHOT_RETENTION_DAYS",
    "TASKS_RETENTION_DAYS",
    "WORKER_SNAPSHOT_RETENTION_DAYS",
]
