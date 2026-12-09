"""All source SQL statements (I2, §5.4, §5.8).

Every statement is a Core ``select()`` built from :mod:`app.source.schema`.
The portable subset is deliberate: ``CASE``, ``SUM``, ``COUNT``, ``COALESCE``,
``INSTR``, ``MIN``/``MAX`` and comparison operators only.  No temporal
arithmetic, no JSON functions, no string interpolation.

Integrity-check statements also live here so that every source query remains
auditable in one file; :mod:`app.source.integrity` orchestrates them.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

import sqlalchemy as sa

from ..constants import IN_PROGRESS_SCAN_LIMIT
from .schema import (
    linting_jobs,
    linting_tasks,
    linting_violations,
    rule_definitions,
    worker_registry,
)

ACTIVE_STATUSES: tuple[str, ...] = ("ACCEPTED", "EXPANDING", "PROCESSING")
TERMINAL_STATUSES: tuple[str, ...] = ("COMPLETED", "PARTIALLY_COMPLETED", "FAILED")
TASK_ACTIVE_STATUSES: tuple[str, ...] = ("PENDING", "IN_PROGRESS")

_MAX_IN_LIST = 200


def _never() -> sa.ColumnElement[bool]:
    return sa.literal(1) == 0


def _in_chunks(column: sa.ColumnElement[Any], values: Sequence[str]) -> sa.ColumnElement[bool]:
    """``column IN (...)`` for ≤200 values; callers chunk larger lists."""
    return column.in_(list(values))


# ---------------------------------------------------------------------------
# Poller statements
# ---------------------------------------------------------------------------


def jobs_after_row_id(after_row_id: int, limit: int = 500) -> sa.Select[Any]:
    """Poller tail on the ``linting_jobs`` primary key."""
    return (
        sa.select(linting_jobs)
        .where(linting_jobs.c.id > int(after_row_id))
        .order_by(linting_jobs.c.id.asc())
        .limit(int(limit))
    )


def latest_jobs(limit: int = 500) -> sa.Select[Any]:
    """Cold-start hydration: newest jobs first (cursor advances to the head)."""
    return (
        sa.select(linting_jobs)
        .order_by(linting_jobs.c.id.desc())
        .limit(int(limit))
    )


def jobs_nonterminal(limit: int = 2000) -> sa.Select[Any]:
    """Active refresh: every job the workers can still change.

    Newest first so freshly submitted active jobs are never starved by a long
    tail of stuck historical rows.
    """
    return (
        sa.select(linting_jobs)
        .where(linting_jobs.c.status.in_(ACTIVE_STATUSES))
        .order_by(linting_jobs.c.created_at.desc(), linting_jobs.c.id.desc())
        .limit(int(limit))
    )


def jobs_by_ids(job_ids: Sequence[str]) -> sa.Select[Any]:
    if not job_ids:
        return sa.select(linting_jobs).where(_never())
    return (
        sa.select(linting_jobs)
        .where(_in_chunks(linting_jobs.c.job_id, job_ids))
        .order_by(linting_jobs.c.id.asc())
    )


def _sum_case(condition: sa.ColumnElement[bool]) -> sa.ColumnElement[Any]:
    return sa.func.coalesce(sa.func.sum(sa.case((condition, 1), else_=0)), 0)


def task_aggregates(job_ids: Sequence[str], skip_marker: str) -> sa.Select[Any]:
    """Per-job task counters (the most complex statement, §5.4 exact shape)."""
    if not job_ids:
        return (
            sa.select(
                linting_tasks.c.job_id.label("job_id"),
                sa.literal(0).label("task_total"),
            )
            .where(_never())
            .group_by(linting_tasks.c.job_id)
        )
    skipped = sa.func.instr(
        sa.func.coalesce(linting_tasks.c.error_message, ""), skip_marker
    )
    status = linting_tasks.c.status
    clean = sa.func.coalesce(linting_tasks.c.total_violations, 0)
    return (
        sa.select(
            linting_tasks.c.job_id.label("job_id"),
            sa.func.count().label("task_total"),
            _sum_case(status == "PENDING").label("task_pending"),
            _sum_case(status == "IN_PROGRESS").label("task_in_progress"),
            _sum_case(status == "SUCCESS").label("task_success"),
            _sum_case(sa.and_(status == "FAILURE", skipped == 0)).label("task_failure"),
            _sum_case(sa.and_(status == "FAILURE", skipped > 0)).label(
                "task_skipped_invalid"
            ),
            _sum_case(sa.and_(status == "SUCCESS", clean == 0)).label("task_clean"),
            _sum_case(sa.and_(status == "SUCCESS", clean > 0)).label(
                "files_with_violations"
            ),
            sa.func.coalesce(sa.func.sum(linting_tasks.c.sql_lines), 0).label("sql_lines"),
            sa.func.coalesce(sa.func.sum(linting_tasks.c.total_violations), 0).label(
                "violations_total"
            ),
            sa.func.coalesce(sa.func.sum(linting_tasks.c.severity_info), 0).label(
                "sev_info"
            ),
            sa.func.coalesce(sa.func.sum(linting_tasks.c.severity_minor), 0).label(
                "sev_minor"
            ),
            sa.func.coalesce(sa.func.sum(linting_tasks.c.severity_major), 0).label(
                "sev_major"
            ),
            sa.func.coalesce(sa.func.sum(linting_tasks.c.severity_blocker), 0).label(
                "sev_blocker"
            ),
            sa.func.coalesce(sa.func.sum(linting_tasks.c.severity_critical), 0).label(
                "sev_critical"
            ),
            sa.func.coalesce(sa.func.sum(linting_tasks.c.severity_unknown), 0).label(
                "sev_unknown"
            ),
            sa.func.max(linting_tasks.c.updated_at).label("last_task_updated_at"),
        )
        .where(_in_chunks(linting_tasks.c.job_id, job_ids))
        .group_by(linting_tasks.c.job_id)
    )


def tasks_non_success(job_ids: Sequence[str], limit: int = 2000) -> sa.Select[Any]:
    """Triage freshness: every non-SUCCESS task across the changed jobs."""
    if not job_ids:
        return sa.select(linting_tasks).where(_never())
    return (
        sa.select(linting_tasks)
        .where(
            _in_chunks(linting_tasks.c.job_id, job_ids),
            linting_tasks.c.status != "SUCCESS",
        )
        .order_by(linting_tasks.c.updated_at.desc(), linting_tasks.c.id.desc())
        .limit(int(limit))
    )


def _task_keyset_conditions(
    job_id_col: sa.ColumnElement[Any],
    created_col: sa.ColumnElement[Any],
    id_col: sa.ColumnElement[Any],
    after_created_at: datetime | None,
    after_id: int | None,
) -> sa.ColumnElement[bool]:
    del job_id_col  # documented for callers; the job filter is added separately
    if after_created_at is None:
        return sa.literal(True)
    if after_id is None:
        return created_col > after_created_at
    return sa.or_(
        created_col > after_created_at,
        sa.and_(created_col == after_created_at, id_col > int(after_id)),
    )


def all_tasks_for_job(
    job_id: str,
    *,
    after_created_at: datetime | None = None,
    after_id: int | None = None,
    limit: int = 1000,
) -> sa.Select[Any]:
    """Completion sync keyset on ``(job_id, created_at, id)``."""
    return (
        sa.select(linting_tasks)
        .where(
            linting_tasks.c.job_id == job_id,
            _task_keyset_conditions(
                linting_tasks.c.job_id,
                linting_tasks.c.created_at,
                linting_tasks.c.id,
                after_created_at,
                after_id,
            ),
        )
        .order_by(linting_tasks.c.created_at.asc(), linting_tasks.c.id.asc())
        .limit(int(limit))
    )


def job_rule_summary(job_id: str) -> sa.Select[Any]:
    """Per-job rule table (§5.4 exact shape)."""
    appealed = sa.func.coalesce(linting_violations.c.is_appealed, 0)
    return (
        sa.select(
            linting_violations.c.rule_code.label("rule_code"),
            sa.func.max(linting_violations.c.rule_name).label("rule_name"),
            linting_violations.c.severity_level.label("severity_level"),
            sa.func.count().label("hits"),
            sa.func.count(sa.distinct(linting_violations.c.task_id)).label("files"),
            _sum_case(appealed == 1).label("appealed_hits"),
            _sum_case(linting_violations.c.is_appealed.is_(None)).label(
                "null_appealed_hits"
            ),
        )
        .where(linting_violations.c.job_id == job_id)
        .group_by(linting_violations.c.rule_code, linting_violations.c.severity_level)
    )


def in_progress_tasks(limit: int = IN_PROGRESS_SCAN_LIMIT) -> sa.Select[Any]:
    """Worker attribution + current load."""
    return (
        sa.select(linting_tasks)
        .where(linting_tasks.c.status == "IN_PROGRESS")
        .order_by(linting_tasks.c.updated_at.asc(), linting_tasks.c.id.asc())
        .limit(int(limit))
    )


def workers(limit: int = 1000) -> sa.Select[Any]:
    """Live worker registry: RUNNING first, freshest heartbeat next.

    ``worker_registry`` accumulates historical ``DEAD``/``STOPPED`` rows, so a
    plain ``worker_id`` ordering could truncate newly registered RUNNING
    workers out of the 1000-row cap.
    """
    return (
        sa.select(worker_registry)
        .order_by(
            sa.case((worker_registry.c.status == "RUNNING", 0), else_=1),
            worker_registry.c.heartbeat_at.desc(),
            worker_registry.c.worker_id.asc(),
        )
        .limit(int(limit))
    )


# ---------------------------------------------------------------------------
# Queue lanes (db_now is always a bound Python value, never SQL time)
# ---------------------------------------------------------------------------


def _claimable_condition(db_now: datetime) -> sa.ColumnElement[bool]:
    return sa.and_(
        linting_tasks.c.status == "PENDING",
        sa.or_(
            linting_tasks.c.next_attempt_at.is_(None),
            linting_tasks.c.next_attempt_at <= db_now,
        ),
    )


def _backoff_condition(db_now: datetime) -> sa.ColumnElement[bool]:
    return sa.and_(
        linting_tasks.c.status == "PENDING",
        linting_tasks.c.next_attempt_at.is_not(None),
        linting_tasks.c.next_attempt_at > db_now,
    )


def _running_condition() -> sa.ColumnElement[bool]:
    return linting_tasks.c.status == "IN_PROGRESS"


def _expired_condition(db_now: datetime) -> sa.ColumnElement[bool]:
    return sa.and_(
        linting_tasks.c.status == "IN_PROGRESS",
        linting_tasks.c.lease_expires_at.is_not(None),
        linting_tasks.c.lease_expires_at < db_now,
    )


def _null_lease_condition() -> sa.ColumnElement[bool]:
    return sa.and_(
        linting_tasks.c.status == "IN_PROGRESS",
        linting_tasks.c.lease_expires_at.is_(None),
    )


def queue_pending_total() -> sa.Select[Any]:
    return sa.select(sa.func.count().label("value")).select_from(linting_tasks).where(
        linting_tasks.c.status == "PENDING"
    )


def queue_claimable(db_now: datetime) -> sa.Select[Any]:
    return (
        sa.select(sa.func.count().label("value"))
        .select_from(linting_tasks)
        .where(_claimable_condition(db_now))
    )


def queue_backoff(db_now: datetime) -> sa.Select[Any]:
    return (
        sa.select(sa.func.count().label("value"))
        .select_from(linting_tasks)
        .where(_backoff_condition(db_now))
    )


def queue_running() -> sa.Select[Any]:
    return (
        sa.select(sa.func.count().label("value"))
        .select_from(linting_tasks)
        .where(_running_condition())
    )


def queue_expired(db_now: datetime) -> sa.Select[Any]:
    return (
        sa.select(sa.func.count().label("value"))
        .select_from(linting_tasks)
        .where(_expired_condition(db_now))
    )


def queue_null_lease() -> sa.Select[Any]:
    return (
        sa.select(sa.func.count().label("value"))
        .select_from(linting_tasks)
        .where(_null_lease_condition())
    )


def oldest_pending() -> sa.Select[Any]:
    return sa.select(
        sa.func.min(linting_tasks.c.created_at).label("oldest_pending_created_at")
    ).where(linting_tasks.c.status == "PENDING")


def claim_rate_60s(cutoff: datetime) -> sa.Select[Any]:
    return (
        sa.select(sa.func.count().label("value"))
        .select_from(linting_tasks)
        .where(
            linting_tasks.c.status == "IN_PROGRESS",
            linting_tasks.c.claimed_at.is_not(None),
            linting_tasks.c.claimed_at >= cutoff,
        )
    )


def lane_claimable(db_now: datetime, limit: int = 50) -> sa.Select[Any]:
    return (
        sa.select(linting_tasks)
        .where(_claimable_condition(db_now))
        .order_by(
            linting_tasks.c.priority.desc(),
            linting_tasks.c.created_at.asc(),
            linting_tasks.c.id.asc(),
        )
        .limit(int(limit))
    )


def lane_backoff(db_now: datetime, limit: int = 50) -> sa.Select[Any]:
    return (
        sa.select(linting_tasks)
        .where(_backoff_condition(db_now))
        .order_by(linting_tasks.c.next_attempt_at.asc(), linting_tasks.c.id.asc())
        .limit(int(limit))
    )


def lane_running(limit: int = 50) -> sa.Select[Any]:
    return (
        sa.select(linting_tasks)
        .where(_running_condition())
        .order_by(linting_tasks.c.created_at.asc(), linting_tasks.c.id.asc())
        .limit(int(limit))
    )


def lane_expired(db_now: datetime, limit: int = 50) -> sa.Select[Any]:
    return (
        sa.select(linting_tasks)
        .where(_expired_condition(db_now))
        .order_by(linting_tasks.c.lease_expires_at.asc(), linting_tasks.c.id.asc())
        .limit(int(limit))
    )


def lane_null_lease(limit: int = 50) -> sa.Select[Any]:
    return (
        sa.select(linting_tasks)
        .where(_null_lease_condition())
        .order_by(linting_tasks.c.created_at.asc(), linting_tasks.c.id.asc())
        .limit(int(limit))
    )


# ---------------------------------------------------------------------------
# T0 detail statements
# ---------------------------------------------------------------------------


def job_header(job_id: str) -> sa.Select[Any]:
    return sa.select(linting_jobs).where(linting_jobs.c.job_id == job_id)


def job_tasks_page(
    job_id: str,
    *,
    after_created_at: datetime | None = None,
    after_id: int | None = None,
    statuses: Sequence[str] | None = None,
    limit: int = 100,
) -> sa.Select[Any]:
    conditions: list[sa.ColumnElement[bool]] = [linting_tasks.c.job_id == job_id]
    if statuses:
        conditions.append(linting_tasks.c.status.in_(list(statuses)))
    conditions.append(
        _task_keyset_conditions(
            linting_tasks.c.job_id,
            linting_tasks.c.created_at,
            linting_tasks.c.id,
            after_created_at,
            after_id,
        )
    )
    return (
        sa.select(linting_tasks)
        .where(*conditions)
        .order_by(linting_tasks.c.created_at.asc(), linting_tasks.c.id.asc())
        .limit(int(limit))
    )


def task_detail(task_id: str) -> sa.Select[Any]:
    return sa.select(linting_tasks).where(linting_tasks.c.task_id == task_id)


def task_statuses(task_ids: Sequence[str]) -> sa.Select[Any]:
    """Minimal status projection used when closing worker attributions."""
    if not task_ids:
        return (
            sa.select(linting_tasks.c.task_id, linting_tasks.c.status).where(_never())
        )
    return sa.select(linting_tasks.c.task_id, linting_tasks.c.status).where(
        _in_chunks(linting_tasks.c.task_id, task_ids)
    )


def tasks_by_ids(task_ids: Sequence[str]) -> sa.Select[Any]:
    """Full task rows for read-model reconciliation (chunked by the repo)."""
    if not task_ids:
        return sa.select(linting_tasks).where(_never())
    return sa.select(linting_tasks).where(
        _in_chunks(linting_tasks.c.task_id, task_ids)
    )


def task_violations(task_id: str, *, after_id: int = 0, limit: int = 500) -> sa.Select[Any]:
    return (
        sa.select(linting_violations)
        .where(
            linting_violations.c.task_id == task_id,
            linting_violations.c.id > int(after_id),
        )
        .order_by(linting_violations.c.id.asc())
        .limit(int(limit))
    )


def job_violations_page(
    job_id: str, *, after_id: int = 0, limit: int = 100
) -> sa.Select[Any]:
    return (
        sa.select(linting_violations)
        .where(
            linting_violations.c.job_id == job_id,
            linting_violations.c.id > int(after_id),
        )
        .order_by(linting_violations.c.id.asc())
        .limit(int(limit))
    )


def rule_definitions_all(limit: int = 5000) -> sa.Select[Any]:
    return (
        sa.select(rule_definitions)
        .order_by(rule_definitions.c.rule_code.asc())
        .limit(int(limit))
    )


# ---------------------------------------------------------------------------
# Backfill statements
# ---------------------------------------------------------------------------


def backfill_jobs_batch(after_row_id: int, limit: int = 200) -> sa.Select[Any]:
    return (
        sa.select(linting_jobs)
        .where(linting_jobs.c.id > int(after_row_id))
        .order_by(linting_jobs.c.id.asc())
        .limit(int(limit))
    )


def backfill_tasks_batch(
    job_id: str,
    *,
    after_created_at: datetime | None = None,
    after_id: int | None = None,
    limit: int = 1000,
) -> sa.Select[Any]:
    return all_tasks_for_job(
        job_id,
        after_created_at=after_created_at,
        after_id=after_id,
        limit=limit,
    )


# ---------------------------------------------------------------------------
# Integrity-check statements (§5.9)
# ---------------------------------------------------------------------------


def stuck_accepted(threshold_15m: datetime, limit: int = 201) -> sa.Select[Any]:
    return (
        sa.select(linting_jobs)
        .where(
            linting_jobs.c.status == "ACCEPTED",
            linting_jobs.c.created_at < threshold_15m,
        )
        .order_by(linting_jobs.c.created_at.asc(), linting_jobs.c.id.asc())
        .limit(int(limit))
    )


def stuck_expanding(db_now: datetime, limit: int = 201) -> sa.Select[Any]:
    return (
        sa.select(linting_jobs)
        .where(
            linting_jobs.c.status == "EXPANDING",
            sa.or_(
                linting_jobs.c.expansion_lease_expires_at.is_(None),
                linting_jobs.c.expansion_lease_expires_at < db_now,
            ),
        )
        .order_by(linting_jobs.c.created_at.asc(), linting_jobs.c.id.asc())
        .limit(int(limit))
    )


def unreclaimable_task_lease(limit: int = 201) -> sa.Select[Any]:
    return (
        sa.select(linting_tasks)
        .where(
            linting_tasks.c.status == "IN_PROGRESS",
            linting_tasks.c.lease_expires_at.is_(None),
        )
        .order_by(linting_tasks.c.id.asc())
        .limit(int(limit))
    )


def unreclaimable_expansion_lease(limit: int = 201) -> sa.Select[Any]:
    return (
        sa.select(linting_jobs)
        .where(
            linting_jobs.c.status == "EXPANDING",
            linting_jobs.c.expansion_lease_expires_at.is_(None),
        )
        .order_by(linting_jobs.c.id.asc())
        .limit(int(limit))
    )


def finalizing_lag(threshold_2x_sweep: datetime, limit: int = 201) -> sa.Select[Any]:
    pending = sa.exists().where(
        linting_tasks.c.job_id == linting_jobs.c.job_id,
        linting_tasks.c.status.in_(TASK_ACTIVE_STATUSES),
    )
    return (
        sa.select(linting_jobs)
        .where(
            linting_jobs.c.status == "PROCESSING",
            linting_jobs.c.updated_at < threshold_2x_sweep,
            ~pending,
        )
        .order_by(linting_jobs.c.updated_at.asc(), linting_jobs.c.id.asc())
        .limit(int(limit))
    )


def violation_job_mismatch(
    recent_job_ids: Sequence[str], limit: int = 101
) -> sa.Select[Any]:
    """Violations whose denormalized ``job_id`` disagrees with their task."""
    if not recent_job_ids:
        return (
            sa.select(
                linting_violations.c.id.label("id"),
                linting_violations.c.task_id.label("task_id"),
                linting_violations.c.job_id.label("violation_job_id"),
                linting_tasks.c.job_id.label("task_job_id"),
                linting_violations.c.rule_code.label("rule_code"),
            ).where(_never())
        )
    join = linting_violations.join(
        linting_tasks, linting_violations.c.task_id == linting_tasks.c.task_id
    )
    return (
        sa.select(
            linting_violations.c.id.label("id"),
            linting_violations.c.task_id.label("task_id"),
            linting_violations.c.job_id.label("violation_job_id"),
            linting_tasks.c.job_id.label("task_job_id"),
            linting_violations.c.rule_code.label("rule_code"),
        )
        .select_from(join)
        .where(
            linting_violations.c.job_id != linting_tasks.c.job_id,
            _in_chunks(linting_violations.c.job_id, recent_job_ids),
        )
        .order_by(linting_violations.c.id.asc())
        .limit(int(limit))
    )


def recent_terminal_job_ids(limit: int = 50) -> sa.Select[Any]:
    return (
        sa.select(linting_jobs.c.job_id.label("job_id"))
        .where(linting_jobs.c.status.in_(TERMINAL_STATUSES))
        .order_by(linting_jobs.c.updated_at.desc(), linting_jobs.c.id.desc())
        .limit(int(limit))
    )


def clock_canary_samples(limit: int = 50) -> sa.Select[Any]:
    """Recent SUCCESS tasks for the clock-skew canary (§1.4)."""
    return (
        sa.select(
            linting_tasks.c.task_id.label("task_id"),
            linting_tasks.c.updated_at.label("updated_at"),
            linting_tasks.c.finished_at.label("finished_at"),
            linting_tasks.c.started_at.label("started_at"),
        )
        .where(
            linting_tasks.c.status == "SUCCESS",
            linting_tasks.c.updated_at.is_not(None),
            linting_tasks.c.finished_at.is_not(None),
        )
        .order_by(linting_tasks.c.updated_at.desc(), linting_tasks.c.id.desc())
        .limit(int(limit))
    )


__all__ = [
    "ACTIVE_STATUSES",
    "TERMINAL_STATUSES",
    "all_tasks_for_job",
    "backfill_jobs_batch",
    "backfill_tasks_batch",
    "claim_rate_60s",
    "clock_canary_samples",
    "finalizing_lag",
    "in_progress_tasks",
    "job_header",
    "job_rule_summary",
    "job_tasks_page",
    "job_violations_page",
    "jobs_after_row_id",
    "jobs_by_ids",
    "jobs_nonterminal",
    "lane_backoff",
    "lane_claimable",
    "lane_expired",
    "lane_null_lease",
    "lane_running",
    "latest_jobs",
    "oldest_pending",
    "queue_backoff",
    "queue_claimable",
    "queue_expired",
    "queue_null_lease",
    "queue_pending_total",
    "queue_running",
    "recent_terminal_job_ids",
    "rule_definitions_all",
    "stuck_accepted",
    "stuck_expanding",
    "task_aggregates",
    "task_detail",
    "task_statuses",
    "task_violations",
    "tasks_by_ids",
    "tasks_non_success",
    "unreclaimable_expansion_lease",
    "unreclaimable_task_lease",
    "violation_job_mismatch",
    "workers",
]
