"""Read-only source repository (§5.4).

Every method funnels through :class:`~app.source.budget.QueryBudget` so the
deadline, slow-query log, row caps and circuit breaker apply uniformly.

MySQL's ``SUM``/``COUNT`` may surface :class:`decimal.Decimal`; rows are
normalized to plain ``int`` before leaving this layer (parity harness rule).
Durations and ages are computed here in Python from bound timestamps; the
source database never does temporal arithmetic (I3).
"""

from __future__ import annotations

import posixpath
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from ..clock import (
    SourceClock,
    finalizing_age_s,
    lease_remaining_s,
    next_attempt_in_s,
    parse_ts,
    processing_ms,
    queue_wait_ms,
    total_latency_ms,
    utc_now,
)
from ..config import Settings
from ..constants import (
    AGG_ROW_CAP,
    IN_PROGRESS_SCAN_LIMIT,
    LANE_SAMPLE_LIMIT,
    MAX_IN_LIST,
    PAGE_SIZE_MAX,
    SKIP_INVALID_SQL_MARKER,
)
from ..store.repos.diagnostics import DiagnosticsRepo
from . import queries
from .budget import QueryBudget, QueryResult, SourceError
from .dialect import SourceClockError, clock_from_row, clock_statement, dialect_name

_INTEGRAL_TOLERANCE = 1e-9


def normalize_value(value: Any) -> Any:
    """Convert Decimal (and integral floats) to ``int``/``float``."""
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    return value


def normalize_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return {key: normalize_value(value) for key, value in row.items()}


def _as_int(value: Any, default: int = 0) -> int:
    value = normalize_value(value)
    if value is None:
        return default
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if abs(value - round(value)) <= _INTEGRAL_TOLERANCE:
            return int(round(value))
        return default
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return default


def _as_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    return parse_ts(value)


def worker_id_from_claim(claim_id: Any) -> str | None:
    """``claim_id`` is ``"{worker_id}:{lease_token[:8]}"``."""
    if not claim_id:
        return None
    text = str(claim_id)
    worker = text.split(":", 1)[0].strip()
    return worker or None


def file_name_from_path(path: Any) -> str | None:
    if not path:
        return None
    return posixpath.basename(str(path)) or None


def enrich_task_row(row: Mapping[str, Any], db_now: datetime | None) -> dict[str, Any]:
    """Add Python-computed durations used by T0 DTOs (I4)."""
    enriched = normalize_row(row)
    started = _as_datetime(enriched.get("started_at"))
    created = _as_datetime(enriched.get("created_at"))
    updated = _as_datetime(enriched.get("updated_at"))
    enriched["queue_wait_ms"] = queue_wait_ms(started, created)
    enriched["processing_ms"] = processing_ms(updated, started)
    enriched["total_latency_ms"] = total_latency_ms(updated, created)
    enriched["lease_remaining_s"] = lease_remaining_s(
        _as_datetime(enriched.get("lease_expires_at")), db_now
    )
    enriched["next_attempt_in_s"] = next_attempt_in_s(
        _as_datetime(enriched.get("next_attempt_at")), db_now
    )
    enriched["worker_id"] = worker_id_from_claim(enriched.get("claim_id"))
    enriched["file_name"] = file_name_from_path(enriched.get("source_file_path"))
    return enriched


def _chunks(values: Sequence[str], size: int = MAX_IN_LIST) -> list[Sequence[str]]:
    return [values[index : index + size] for index in range(0, len(values), size)]


class SourceRepo:
    """Typed, budgeted access to the five source tables."""

    def __init__(
        self,
        engine: Engine,
        *,
        settings: Settings | None = None,
        budget: QueryBudget | None = None,
        diagnostics: DiagnosticsRepo | None = None,
        tier: str = "SOURCE",
    ) -> None:
        self.engine = engine
        self.settings = settings
        self.dialect_name = dialect_name(engine)
        self.budget = budget or QueryBudget(
            engine, settings=settings, diagnostics=diagnostics, tier=tier
        )
        self._last_error: str | None = None

    @property
    def last_error(self) -> str | None:
        return self._last_error

    # --- low-level --------------------------------------------------------
    def fetch(
        self,
        name: str,
        statement: sa.Select[Any],
        *,
        params: Mapping[str, Any] | None = None,
        max_rows: int | None = None,
    ) -> QueryResult:
        try:
            result = self.budget.run(name, statement, params, max_rows=max_rows)
        except SourceError as exc:
            self._last_error = str(exc)
            raise
        self._last_error = None
        return result

    def fetch_rows(
        self,
        name: str,
        statement: sa.Select[Any],
        *,
        params: Mapping[str, Any] | None = None,
        max_rows: int | None = None,
    ) -> list[dict[str, Any]]:
        return [normalize_row(row) for row in self.fetch(
            name, statement, params=params, max_rows=max_rows
        ).rows]

    def scalar(self, name: str, statement: sa.Select[Any]) -> Any:
        row = self.fetch(name, statement, max_rows=1).first()
        if row is None:
            return None
        if len(row) == 1:
            return normalize_value(next(iter(row.values())))
        return normalize_row(row)

    # --- clock ------------------------------------------------------------
    def clock(self) -> SourceClock:
        try:
            result = self.budget.run(
                "clock", clock_statement(self.dialect_name), max_rows=1
            )
        except SourceError as exc:
            self._last_error = str(exc)
            raise
        row = result.first()
        if row is None:
            raise SourceClockError("source clock returned no row")
        return clock_from_row(row, fetched_at=utc_now())

    def probe(self) -> bool:
        try:
            self.clock()
        except SourceError:
            return False
        return True

    # --- jobs -------------------------------------------------------------
    def jobs_after_row_id(
        self, after_row_id: int, limit: int = 500
    ) -> list[dict[str, Any]]:
        return self.fetch_rows(
            "jobs_after_row_id",
            queries.jobs_after_row_id(after_row_id, limit),
            max_rows=limit,
        )

    def jobs_nonterminal(self, limit: int = 2000) -> list[dict[str, Any]]:
        return self.fetch_rows(
            "jobs_nonterminal", queries.jobs_nonterminal(limit), max_rows=limit
        )

    def latest_jobs(self, limit: int = 500) -> list[dict[str, Any]]:
        """Newest jobs by row id (cold-start hydration)."""
        return self.fetch_rows(
            "latest_jobs", queries.latest_jobs(limit), max_rows=limit
        )

    def jobs_by_ids(self, job_ids: Sequence[str]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for chunk in _chunks(job_ids):
            rows.extend(
                self.fetch_rows(
                    "jobs_by_ids", queries.jobs_by_ids(chunk), max_rows=len(chunk)
                )
            )
        return rows

    def task_aggregates(self, job_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
        aggregates: dict[str, dict[str, Any]] = {}
        for chunk in _chunks(job_ids):
            result = self.fetch(
                "task_aggregates",
                queries.task_aggregates(chunk, SKIP_INVALID_SQL_MARKER),
                max_rows=len(chunk),
            )
            for row in result.rows:
                normalized = normalize_row(row)
                job_id = normalized.get("job_id")
                if job_id is not None:
                    aggregates[str(job_id)] = normalized
        return aggregates

    def tasks_non_success(
        self, job_ids: Sequence[str], limit: int = 2000
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for chunk in _chunks(job_ids):
            rows.extend(
                self.fetch_rows(
                    "tasks_non_success",
                    queries.tasks_non_success(chunk, limit),
                    max_rows=limit,
                )
            )
        return rows

    def all_tasks_for_job(
        self, job_id: str, *, max_rows: int = 10_000
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        after_created_at: datetime | None = None
        after_id: int | None = None
        while len(rows) < max_rows:
            page_size = min(1000, max_rows - len(rows))
            result = self.fetch(
                "all_tasks_for_job",
                queries.all_tasks_for_job(
                    job_id,
                    after_created_at=after_created_at,
                    after_id=after_id,
                    limit=page_size,
                ),
                max_rows=page_size,
            )
            batch = [normalize_row(row) for row in result.rows]
            rows.extend(batch)
            if len(batch) < page_size:
                break
            last_created = _as_datetime(batch[-1].get("created_at"))
            last_id = _as_int(batch[-1].get("id"), -1)
            if last_created is None or last_id < 0:
                break
            after_created_at = last_created
            after_id = last_id
        return rows

    def job_rule_summary(self, job_id: str) -> list[dict[str, Any]]:
        return self.fetch_rows(
            "job_rule_summary",
            queries.job_rule_summary(job_id),
            max_rows=AGG_ROW_CAP,
        )

    def in_progress_tasks(self, limit: int = IN_PROGRESS_SCAN_LIMIT) -> list[dict[str, Any]]:
        return self.fetch_rows(
            "in_progress_tasks", queries.in_progress_tasks(limit), max_rows=limit
        )

    def workers(self) -> list[dict[str, Any]]:
        return self.fetch_rows("workers", queries.workers(), max_rows=1000)

    # --- queue ------------------------------------------------------------
    def queue_counts(self, db_now: datetime) -> dict[str, Any]:
        pending_total = _as_int(
            self.scalar("queue_pending_total", queries.queue_pending_total())
        )
        claimable = _as_int(self.scalar("queue_claimable", queries.queue_claimable(db_now)))
        backoff = _as_int(self.scalar("queue_backoff", queries.queue_backoff(db_now)))
        running = _as_int(self.scalar("queue_running", queries.queue_running()))
        expired = _as_int(self.scalar("queue_expired", queries.queue_expired(db_now)))
        null_lease = _as_int(
            self.scalar("queue_null_lease", queries.queue_null_lease())
        )
        oldest = _as_datetime(
            self.scalar("oldest_pending", queries.oldest_pending())
        )
        claim_cutoff = db_now - timedelta(seconds=60)
        claim_rate = _as_int(
            self.scalar("claim_rate_60s", queries.claim_rate_60s(claim_cutoff))
        )
        return {
            "pending_total": pending_total,
            "claimable": claimable,
            "backoff": backoff,
            "running": running,
            "expired_lease": expired,
            "null_lease": null_lease,
            "oldest_pending_created_at": oldest,
            "oldest_pending_age_s": (
                int((db_now - oldest).total_seconds()) if oldest is not None else None
            ),
            "claim_rate_60s": float(claim_rate) / 60.0,
        }

    def lane_samples(
        self, db_now: datetime, limit: int = LANE_SAMPLE_LIMIT
    ) -> dict[str, list[dict[str, Any]]]:
        lanes = {
            "claimable": queries.lane_claimable(db_now, limit),
            "backoff": queries.lane_backoff(db_now, limit),
            "running": queries.lane_running(limit),
            "expired_lease": queries.lane_expired(db_now, limit),
            "null_lease": queries.lane_null_lease(limit),
        }
        return {
            name: [
                enrich_task_row(row, db_now)
                for row in self.fetch(name, statement, max_rows=limit).rows
            ]
            for name, statement in lanes.items()
        }

    # --- T0 detail --------------------------------------------------------
    def job_header(self, job_id: str) -> dict[str, Any] | None:
        rows = self.fetch_rows(
            "job_header", queries.job_header(job_id), max_rows=1
        )
        return rows[0] if rows else None

    def job_tasks_page(
        self,
        job_id: str,
        *,
        after_created_at: datetime | None = None,
        after_id: int | None = None,
        statuses: Sequence[str] | None = None,
        limit: int = PAGE_SIZE_MAX,
        db_now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        rows = self.fetch_rows(
            "job_tasks_page",
            queries.job_tasks_page(
                job_id,
                after_created_at=after_created_at,
                after_id=after_id,
                statuses=statuses,
                limit=limit,
            ),
            max_rows=limit,
        )
        return [enrich_task_row(row, db_now) for row in rows]

    def task_detail(self, task_id: str, *, db_now: datetime | None = None) -> dict[str, Any] | None:
        rows = self.fetch_rows("task_detail", queries.task_detail(task_id), max_rows=1)
        if not rows:
            return None
        return enrich_task_row(rows[0], db_now)

    def task_statuses(self, task_ids: Sequence[str]) -> dict[str, str]:
        statuses: dict[str, str] = {}
        for chunk in _chunks(task_ids):
            rows = self.fetch_rows(
                "task_statuses",
                queries.task_statuses(chunk),
                max_rows=len(chunk),
            )
            for row in rows:
                if row.get("task_id") is not None:
                    statuses[str(row["task_id"])] = str(row.get("status") or "")
        return statuses

    def tasks_by_ids(self, task_ids: Sequence[str]) -> list[dict[str, Any]]:
        """Full task rows by id, used to retire stale read-model rows."""
        rows: list[dict[str, Any]] = []
        for chunk in _chunks(task_ids):
            rows.extend(
                self.fetch_rows(
                    "tasks_by_ids", queries.tasks_by_ids(chunk), max_rows=len(chunk)
                )
            )
        return rows

    def task_violations(
        self, task_id: str, *, after_id: int = 0, limit: int = 500
    ) -> list[dict[str, Any]]:
        return self.fetch_rows(
            "task_violations",
            queries.task_violations(task_id, after_id=after_id, limit=limit),
            max_rows=limit,
        )

    def job_violations_page(
        self, job_id: str, *, after_id: int = 0, limit: int = 100
    ) -> list[dict[str, Any]]:
        return self.fetch_rows(
            "job_violations_page",
            queries.job_violations_page(job_id, after_id=after_id, limit=limit),
            max_rows=limit,
        )

    def rule_definitions(self) -> list[dict[str, Any]]:
        return self.fetch_rows(
            "rule_definitions_all", queries.rule_definitions_all(), max_rows=5000
        )

    # --- backfill ---------------------------------------------------------
    def backfill_jobs_batch(
        self, after_row_id: int, limit: int = 200
    ) -> list[dict[str, Any]]:
        return self.fetch_rows(
            "backfill_jobs_batch",
            queries.backfill_jobs_batch(after_row_id, limit),
            max_rows=limit,
        )

    def backfill_tasks_batch(
        self,
        job_id: str,
        *,
        after_created_at: datetime | None = None,
        after_id: int | None = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        return self.fetch_rows(
            "backfill_tasks_batch",
            queries.backfill_tasks_batch(
                job_id,
                after_created_at=after_created_at,
                after_id=after_id,
                limit=limit,
            ),
            max_rows=limit,
        )

    # --- integrity --------------------------------------------------------
    def recent_terminal_job_ids(self, limit: int = 50) -> list[str]:
        result = self.fetch(
            "recent_terminal_job_ids",
            queries.recent_terminal_job_ids(limit),
            max_rows=limit,
        )
        return [str(row["job_id"]) for row in result.rows if row.get("job_id")]

    def finalizing_age(
        self, db_now: datetime, last_task_updated_at: datetime | None
    ) -> int | None:
        return finalizing_age_s(db_now, last_task_updated_at)


__all__ = [
    "SourceRepo",
    "enrich_task_row",
    "file_name_from_path",
    "normalize_row",
    "normalize_value",
    "worker_id_from_claim",
]
