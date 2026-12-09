"""T2 rollups (§5.6), recomputed every 300 s for the last three days.

All durations and day bucketing happen in Python from console-stored
timestamps.  Processing time is ``src_updated_at - started_at`` — never
``finished_at - started_at``.
"""

from __future__ import annotations

import asyncio
import logging
import math
import threading
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any

import sqlalchemy as sa

from ..clock import ms_between, parse_ts, utc_now, utc_now_iso
from ..config import Settings
from ..source.budget import SourceError
from ..source.repo import SourceRepo
from ..store.models import read_model_job_rules, read_model_jobs, read_model_tasks, rows_to_dicts
from ..store.repos import Repos

logger = logging.getLogger(__name__)

OVER_30M_MS = 1_800_000
DEFAULT_RECOMPUTE_DAYS = 3

_TOTAL_FIELDS: tuple[str, ...] = (
    "jobs_created",
    "jobs_completed",
    "jobs_partial",
    "jobs_failed",
    "tasks_total",
    "tasks_success",
    "tasks_failure",
    "tasks_skipped_invalid",
    "sql_lines",
    "violations_total",
    "sev_info",
    "sev_minor",
    "sev_major",
    "sev_blocker",
    "sev_critical",
    "sev_unknown",
    "blocking_total",
    "appealed_total",
    "unmapped_total",
    "clean_files",
)

_DIM_FIELDS: tuple[str, ...] = (
    "jobs_created",
    "jobs_completed",
    "jobs_partial",
    "jobs_failed",
    "tasks_total",
    "tasks_success",
    "tasks_failure",
    "tasks_skipped_invalid",
    "violations_total",
    "blocking_total",
    "appealed_total",
    "unmapped_total",
    "clean_files",
)

_DIM_COLUMNS: tuple[tuple[str, str], ...] = (
    ("product", "product_name"),
    ("user", "user_id"),
    ("dialect", "dialect"),
    ("submission_type", "submission_type"),
)


def _int(value: Any) -> int:
    if value is None:
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _day_bounds(day: str) -> tuple[str, str]:
    start = f"{day}T00:00:00.000000"
    parsed = date.fromisoformat(day) + timedelta(days=1)
    return start, f"{parsed.isoformat()}T00:00:00.000000"


def _percentile(values: Sequence[int], fraction: float) -> int | None:
    """Nearest-rank percentile (no interpolation)."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return int(ordered[min(rank, len(ordered)) - 1])


def _job_contribution(entry: dict[str, int], row: Mapping[str, Any], *, full: bool) -> None:
    entry["jobs_created"] += 1
    status = str(row.get("status") or "")
    if status == "COMPLETED":
        entry["jobs_completed"] += 1
    elif status == "PARTIALLY_COMPLETED":
        entry["jobs_partial"] += 1
    elif status == "FAILED":
        entry["jobs_failed"] += 1
    entry["tasks_total"] += _int(row.get("task_total"))
    entry["tasks_success"] += _int(row.get("task_success"))
    entry["tasks_failure"] += _int(row.get("task_failure"))
    entry["tasks_skipped_invalid"] += _int(row.get("task_skipped_invalid"))
    entry["violations_total"] += _int(row.get("violations_total"))
    entry["blocking_total"] += _int(row.get("blocking_total"))
    entry["appealed_total"] += _int(row.get("appealed_total"))
    entry["unmapped_total"] += _int(row.get("unmapped_total"))
    entry["clean_files"] += _int(row.get("task_clean"))
    if full:
        entry["sql_lines"] += _int(row.get("sql_lines"))
        entry["sev_info"] += _int(row.get("sev_info"))
        entry["sev_minor"] += _int(row.get("sev_minor"))
        entry["sev_major"] += _int(row.get("sev_major"))
        entry["sev_blocker"] += _int(row.get("sev_blocker"))
        entry["sev_critical"] += _int(row.get("sev_critical"))
        entry["sev_unknown"] += _int(row.get("sev_unknown"))


class RollupService:
    def __init__(
        self,
        settings: Settings,
        repos: Repos,
        source: SourceRepo | None = None,
    ) -> None:
        self._settings = settings
        self._repos = repos
        self._source = source
        self._lock = threading.Lock()

    def set_source(self, source: SourceRepo | None) -> None:
        """Hot-swap the source clock used to pick the rollup anchor day."""
        self._source = source

    # --- public API -------------------------------------------------------
    def run_once(
        self,
        *,
        days: int = DEFAULT_RECOMPUTE_DAYS,
        anchor: datetime | None = None,
    ) -> dict[str, Any]:
        if not self._lock.acquire(blocking=False):
            return {"skipped": "rollup already running"}
        try:
            resolved_anchor = (anchor or self._anchor_now()).date()
            results: dict[str, Any] = {}
            for offset in range(max(1, int(days)) - 1, -1, -1):
                day = (resolved_anchor - timedelta(days=offset)).isoformat()
                results[day] = self._compute_day(day)
            return {
                "days": results,
                "total_days": len(results),
                "computed_at": utc_now_iso(),
            }
        finally:
            self._lock.release()

    async def run_once_async(
        self,
        *,
        days: int = DEFAULT_RECOMPUTE_DAYS,
        anchor: datetime | None = None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(self.run_once, days=days, anchor=anchor)

    def rebuild(self, *, days: int = 90, anchor: datetime | None = None) -> dict[str, Any]:
        return self.run_once(days=days, anchor=anchor)

    async def run_forever(self) -> None:
        while True:
            try:
                await self.run_once_async()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("rollup_failed")
            await asyncio.sleep(self._settings.rollup_interval_seconds)

    def _anchor_now(self) -> datetime:
        """Source wall-clock "now" so the UTC+8 day bucket is never skipped.

        With ``db_now`` in CST, console UTC during 00:00-08:00 still points at
        yesterday; anchoring on ``db_now`` computes today's bucket.  Without a
        source clock, ``utc_now() + 14 h`` covers every UTC+8 "today" as a
        conservative fallback (an extra future bucket is harmless).
        """
        if self._source is not None:
            try:
                return self._source.clock().db_now
            except SourceError:
                pass
        return utc_now() + timedelta(hours=14)

    # --- one day ----------------------------------------------------------
    def _compute_day(self, day: str) -> dict[str, Any]:
        start, end = _day_bounds(day)
        with self._repos.rollups.engine.connect() as conn:
            job_rows = rows_to_dicts(
                conn.execute(
                    sa.select(read_model_jobs).where(
                        read_model_jobs.c.src_created_at >= start,
                        read_model_jobs.c.src_created_at < end,
                    )
                )
            )
            totals = self._totals(job_rows)
            dim_rows = self._dim_rows(job_rows)
            rule_rows = self._rule_rows(conn, start, end)
            sla_rows = self._sla_rows(conn, start, end)
        self._repos.rollups.replace_daily_totals(day, totals)
        dim_written = self._repos.rollups.replace_daily_dim(day, dim_rows)
        rules_written = self._repos.rollups.replace_daily_rules(day, rule_rows)
        sla_written = self._repos.rollups.replace_sla_daily(day, sla_rows)
        return {
            "jobs": len(job_rows),
            "dim_rows": dim_written,
            "rule_rows": rules_written,
            "sla_rows": sla_written,
        }

    @staticmethod
    def _totals(job_rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        entry: dict[str, Any] = {field: 0 for field in _TOTAL_FIELDS}
        for row in job_rows:
            _job_contribution(entry, row, full=True)
        entry["computed_at"] = utc_now_iso()
        return entry

    @staticmethod
    def _dim_rows(job_rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for dim_type, column in _DIM_COLUMNS:
            groups: dict[str, dict[str, int]] = {}
            for job in job_rows:
                value = str(job.get(column) or "").strip()
                if not value:
                    continue
                entry = groups.setdefault(value, {field: 0 for field in _DIM_FIELDS})
                _job_contribution(entry, job, full=False)
            for value, entry in sorted(groups.items()):
                rows.append({"dim_type": dim_type, "dim_value": value, **entry})
        return rows

    @staticmethod
    def _rule_rows(
        conn: sa.Connection, start: str, end: str
    ) -> list[dict[str, Any]]:
        join = read_model_job_rules.join(
            read_model_jobs,
            read_model_job_rules.c.job_id == read_model_jobs.c.job_id,
        )
        stmt = (
            sa.select(
                read_model_job_rules.c.rule_code,
                read_model_job_rules.c.severity_level,
                read_model_job_rules.c.hits,
                read_model_job_rules.c.files,
                read_model_job_rules.c.appealed_hits,
            )
            .select_from(join)
            .where(
                read_model_jobs.c.src_created_at >= start,
                read_model_jobs.c.src_created_at < end,
            )
        )
        grouped: dict[tuple[str, str | None], dict[str, Any]] = {}
        for row in conn.execute(stmt):
            key = (str(row.rule_code), row.severity_level)
            entry = grouped.setdefault(
                key,
                {
                    "rule_code": key[0],
                    "severity_level": key[1],
                    "hits": 0,
                    "files": 0,
                    "appealed_hits": 0,
                    "unmapped_hits": 0,
                },
            )
            entry["hits"] += _int(row.hits)
            entry["files"] += _int(row.files)
            entry["appealed_hits"] += _int(row.appealed_hits)
            if key[1] is None:
                entry["unmapped_hits"] += _int(row.hits)
        return [grouped[key] for key in sorted(grouped, key=lambda item: (item[0], str(item[1])))]

    @staticmethod
    def _sla_rows(conn: sa.Connection, start: str, end: str) -> list[dict[str, Any]]:
        join = read_model_tasks.join(
            read_model_jobs, read_model_tasks.c.job_id == read_model_jobs.c.job_id
        )
        stmt = (
            sa.select(
                read_model_tasks.c.src_created_at,
                read_model_tasks.c.started_at,
                read_model_tasks.c.src_updated_at,
                read_model_jobs.c.dialect,
                read_model_jobs.c.product_name,
            )
            .select_from(join)
            .where(
                read_model_tasks.c.status == "SUCCESS",
                read_model_tasks.c.src_created_at >= start,
                read_model_tasks.c.src_created_at < end,
                read_model_tasks.c.started_at.is_not(None),
                read_model_tasks.c.src_updated_at.is_not(None),
            )
        )
        groups: dict[tuple[str, str], dict[str, list[int]]] = {}

        def _entry(group_type: str, group_value: str) -> dict[str, list[int]]:
            return groups.setdefault(
                (group_type, group_value),
                {"queue": [], "proc": [], "over_30m": []},
            )

        for row in conn.execute(stmt):
            created = parse_ts(row.src_created_at)
            started = parse_ts(row.started_at)
            updated = parse_ts(row.src_updated_at)
            if created is None or started is None or updated is None:
                continue
            if updated < started:
                continue
            queue_ms = ms_between(started, created)
            proc_ms = ms_between(updated, started)
            if queue_ms is None or proc_ms is None:
                continue
            for key in (
                ("overall", "all"),
                ("dialect", str(row.dialect or "")),
                ("product", str(row.product_name or "")),
            ):
                if not key[1]:
                    continue
                entry = _entry(*key)
                entry["queue"].append(queue_ms)
                entry["proc"].append(proc_ms)
                if proc_ms > OVER_30M_MS:
                    entry["over_30m"].append(1)

        rows: list[dict[str, Any]] = []
        for (group_type, group_value), entry in sorted(groups.items()):
            queue = entry["queue"]
            proc = entry["proc"]
            rows.append(
                {
                    "group_type": group_type,
                    "group_value": group_value,
                    "n_tasks": len(queue),
                    "queue_p50_ms": _percentile(queue, 0.50),
                    "queue_p95_ms": _percentile(queue, 0.95),
                    "proc_p50_ms": _percentile(proc, 0.50),
                    "proc_p95_ms": _percentile(proc, 0.95),
                    "over_30m": len(entry["over_30m"]),
                }
            )
        if not any(row["group_type"] == "overall" for row in rows):
            rows.append(
                {
                    "group_type": "overall",
                    "group_value": "all",
                    "n_tasks": 0,
                    "queue_p50_ms": None,
                    "queue_p95_ms": None,
                    "proc_p50_ms": None,
                    "proc_p95_ms": None,
                    "over_30m": 0,
                }
            )
        return rows


__all__ = [
    "DEFAULT_RECOMPUTE_DAYS",
    "OVER_30M_MS",
    "RollupService",
]
