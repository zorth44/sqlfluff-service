"""The seven integrity checks (§5.9) plus the clock-skew canary (§1.4).

Source checks run against MySQL/SQLite through :class:`SourceRepo`; the two
read-model checks run against the console SQLite database.  Each result carries
the exact card payload consumed by ``GET /integrity``:

``{id,title,severity,source,count,samples,definition,index_note,duration_ms,truncated}``

The clock object is reported separately (``GET /integrity/clock``).
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from ..clock import (
    ClockCanary,
    SourceClock,
    compute_skew_canary,
    source_iso,
    utc_now,
    utc_now_iso,
)
from ..constants import INTEGRITY_SAMPLE_LIMIT
from ..store.models import read_model_tasks
from . import queries
from .budget import SourceError
from .repo import SourceRepo, normalize_value

INTEGRITY_CAP = 200
VIOLATION_MISMATCH_CAP = 100
CLOCK_CANARY_SAMPLES = 50


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return source_iso(value)
    if isinstance(value, Decimal):
        return normalize_value(value)
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def _samples(rows: Sequence[Mapping[str, Any]], limit: int) -> list[dict[str, Any]]:
    return [_jsonable(dict(row)) for row in rows[:limit]]


def _result(
    *,
    check_id: str,
    title: str,
    severity: str,
    source: str,
    definition: str,
    index_note: str,
    rows: Sequence[Mapping[str, Any]],
    duration_ms: int,
    truncated: bool,
    cap: int,
    sample_limit: int = INTEGRITY_SAMPLE_LIMIT,
    error: str | None = None,
) -> dict[str, Any]:
    kept = list(rows[:cap])
    payload: dict[str, Any] = {
        "id": check_id,
        "title": title,
        "severity": severity,
        "source": source,
        "count": len(kept),
        "samples": _samples(kept, sample_limit),
        "definition": definition,
        "index_note": index_note,
        "duration_ms": duration_ms,
        "truncated": truncated,
    }
    if error:
        payload["error"] = error
    return payload


def _source_check(
    repo: SourceRepo | None,
    *,
    check_id: str,
    title: str,
    severity: str,
    definition: str,
    index_note: str,
    statements: Sequence[tuple[str, sa.Select[Any]]],
    cap: int = INTEGRITY_CAP,
) -> dict[str, Any]:
    if repo is None:
        return _result(
            check_id=check_id,
            title=title,
            severity=severity,
            source="source",
            definition=definition,
            index_note=index_note,
            rows=[],
            duration_ms=0,
            truncated=False,
            cap=cap,
            error="source unavailable",
        )
    duration_ms = 0
    rows: list[dict[str, Any]] = []
    truncated = False
    try:
        for label, statement in statements:
            result = repo.fetch(f"integrity_{check_id}", statement, max_rows=cap + 1)
            duration_ms += result.duration_ms
            truncated = truncated or result.truncated
            for row in result.rows:
                enriched = dict(row)
                if len(statements) > 1:
                    enriched["query"] = label
                rows.append(enriched)
    except SourceError as exc:
        return _result(
            check_id=check_id,
            title=title,
            severity=severity,
            source="source",
            definition=definition,
            index_note=index_note,
            rows=rows,
            duration_ms=duration_ms,
            truncated=truncated,
            cap=cap,
            error=str(exc),
        )
    return _result(
        check_id=check_id,
        title=title,
        severity=severity,
        source="source",
        definition=definition,
        index_note=index_note,
        rows=rows,
        duration_ms=duration_ms,
        truncated=truncated,
        cap=cap,
    )


def _read_model_check(
    console_engine: Engine,
    *,
    check_id: str,
    title: str,
    severity: str,
    definition: str,
    index_note: str,
    statement: sa.Select[Any],
    cap: int = INTEGRITY_CAP,
) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        with console_engine.connect() as conn:
            result = conn.execute(statement.limit(cap + 1))
            rows = [dict(row._mapping) for row in result.fetchall()]
    except sa.exc.SQLAlchemyError as exc:
        return _result(
            check_id=check_id,
            title=title,
            severity=severity,
            source="read_model",
            definition=definition,
            index_note=index_note,
            rows=[],
            duration_ms=int((time.perf_counter() - started) * 1000),
            truncated=False,
            cap=cap,
            error=f"{type(exc).__name__}: {exc}",
        )
    duration_ms = int((time.perf_counter() - started) * 1000)
    truncated = len(rows) > cap
    return _result(
        check_id=check_id,
        title=title,
        severity=severity,
        source="read_model",
        definition=definition,
        index_note=index_note,
        rows=rows,
        duration_ms=duration_ms,
        truncated=truncated,
        cap=cap,
    )


# ---------------------------------------------------------------------------
# Individual checks
# ---------------------------------------------------------------------------


def check_stuck_expansion(repo: SourceRepo | None, db_now: datetime) -> dict[str, Any]:
    threshold_15m = db_now - timedelta(minutes=15)
    return _source_check(
        repo,
        check_id="stuck_expansion",
        title="卡住的展开",
        severity="critical",
        definition=(
            "status='ACCEPTED' AND created_at < db_now-15m; "
            "status='EXPANDING' AND (expansion_lease_expires_at IS NULL OR "
            "expansion_lease_expires_at < db_now)"
        ),
        index_note="status prefix of idx_job_status_created",
        statements=(
            ("accepted", queries.stuck_accepted(threshold_15m, INTEGRITY_CAP + 1)),
            ("expanding", queries.stuck_expanding(db_now, INTEGRITY_CAP + 1)),
        ),
    )


def check_unreclaimable_task_lease(repo: SourceRepo | None) -> dict[str, Any]:
    return _source_check(
        repo,
        check_id="unreclaimable_task_lease",
        title="不可回收任务（NULL 租约）",
        severity="critical",
        definition="status='IN_PROGRESS' AND lease_expires_at IS NULL",
        index_note="status prefix of idx_task_status_created",
        statements=(
            (
                "tasks",
                queries.unreclaimable_task_lease(INTEGRITY_CAP + 1),
            ),
        ),
    )


def check_unreclaimable_expansion_lease(repo: SourceRepo | None) -> dict[str, Any]:
    return _source_check(
        repo,
        check_id="unreclaimable_expansion_lease",
        title="不可回收展开租约（NULL 租约）",
        severity="critical",
        definition="status='EXPANDING' AND expansion_lease_expires_at IS NULL",
        index_note="status prefix of idx_job_status_created",
        statements=(
            (
                "jobs",
                queries.unreclaimable_expansion_lease(INTEGRITY_CAP + 1),
            ),
        ),
    )


def check_finalizing_lag(repo: SourceRepo | None, db_now: datetime) -> dict[str, Any]:
    threshold_2x_sweep = db_now - timedelta(seconds=240)
    return _source_check(
        repo,
        check_id="finalizing_lag",
        title="收尾停滞",
        severity="warning",
        definition=(
            "status='PROCESSING' AND no task in (PENDING,IN_PROGRESS) AND "
            "updated_at < db_now-240s"
        ),
        index_note="status prefix of idx_job_status_created; NOT EXISTS on idx_task_job_status",
        statements=(
            (
                "jobs",
                queries.finalizing_lag(threshold_2x_sweep, INTEGRITY_CAP + 1),
            ),
        ),
    )


def check_success_without_result_path(console_engine: Engine) -> dict[str, Any]:
    statement = (
        sa.select(
            read_model_tasks.c.task_id,
            read_model_tasks.c.job_id,
            read_model_tasks.c.status,
            read_model_tasks.c.result_file_path,
            read_model_tasks.c.src_updated_at,
        )
        .where(
            read_model_tasks.c.status == "SUCCESS",
            read_model_tasks.c.result_file_path.is_(None),
        )
        .order_by(read_model_tasks.c.src_updated_at.desc(), read_model_tasks.c.task_id.asc())
    )
    return _read_model_check(
        console_engine,
        check_id="success_without_result_path",
        title="成功但无结果文件",
        severity="warning",
        definition="status='SUCCESS' AND result_file_path IS NULL",
        index_note="full scan of read_model_tasks (console DB is small)",
        statement=statement,
    )


def check_severity_counter_mismatch(console_engine: Engine) -> dict[str, Any]:
    counters = (
        sa.func.coalesce(read_model_tasks.c.sev_info, 0)
        + sa.func.coalesce(read_model_tasks.c.sev_minor, 0)
        + sa.func.coalesce(read_model_tasks.c.sev_major, 0)
        + sa.func.coalesce(read_model_tasks.c.sev_blocker, 0)
        + sa.func.coalesce(read_model_tasks.c.sev_critical, 0)
        + sa.func.coalesce(read_model_tasks.c.sev_unknown, 0)
    )
    statement = (
        sa.select(
            read_model_tasks.c.task_id,
            read_model_tasks.c.job_id,
            read_model_tasks.c.total_violations,
            read_model_tasks.c.sev_info,
            read_model_tasks.c.sev_minor,
            read_model_tasks.c.sev_major,
            read_model_tasks.c.sev_blocker,
            read_model_tasks.c.sev_critical,
            read_model_tasks.c.sev_unknown,
        )
        .where(
            read_model_tasks.c.status == "SUCCESS",
            sa.func.coalesce(read_model_tasks.c.total_violations, 0) != counters,
        )
        .order_by(read_model_tasks.c.task_id.asc())
    )
    return _read_model_check(
        console_engine,
        check_id="severity_counter_mismatch",
        title="严重级别计数不一致",
        severity="warning",
        definition=(
            "status='SUCCESS' AND total_violations != "
            "sev_info+sev_minor+sev_major+sev_blocker+sev_critical+sev_unknown"
        ),
        index_note="full scan of read_model_tasks (console DB is small)",
        statement=statement,
    )


def check_violation_job_mismatch(repo: SourceRepo | None) -> dict[str, Any]:
    recent_job_ids: list[str] = []
    if repo is not None:
        try:
            recent_job_ids = repo.recent_terminal_job_ids(50)
        except SourceError:
            recent_job_ids = []
    return _source_check(
        repo,
        check_id="violation_job_mismatch",
        title="违规与任务 Job 不一致",
        severity="critical",
        definition=(
            "linting_violations.job_id <> linting_tasks.job_id joined on task_id, "
            "restricted to the 50 most recent terminal jobs"
        ),
        index_note="ix_linting_violations_job_id + ix_linting_tasks_task_id",
        statements=(
            (
                "violations",
                queries.violation_job_mismatch(
                    recent_job_ids, VIOLATION_MISMATCH_CAP + 1
                ),
            ),
        ),
        cap=VIOLATION_MISMATCH_CAP,
    )


# ---------------------------------------------------------------------------
# Clock canary / report
# ---------------------------------------------------------------------------


def clock_canary(repo: SourceRepo | None) -> ClockCanary:
    if repo is None:
        return compute_skew_canary((), negative_durations=0)
    try:
        rows = repo.fetch(
            "clock_canary",
            queries.clock_canary_samples(CLOCK_CANARY_SAMPLES),
            max_rows=CLOCK_CANARY_SAMPLES,
        ).rows
    except SourceError:
        return compute_skew_canary((), negative_durations=0)

    offsets: list[float] = []
    negative = 0
    for row in rows:
        updated = row.get("updated_at")
        finished = row.get("finished_at")
        started = row.get("started_at")
        if not isinstance(updated, datetime) or not isinstance(finished, datetime):
            continue
        offsets.append((updated - finished).total_seconds())
        if isinstance(started, datetime) and updated < started:
            negative += 1
    return compute_skew_canary(offsets, negative_durations=negative)


def clock_payload(repo: SourceRepo | None, clock: SourceClock | None = None) -> dict[str, Any]:
    if repo is None:
        return {
            "source_session_tz": None,
            "source_global_tz": None,
            "db_now": None,
            "db_utc_now": None,
            "console_utc_now": utc_now_iso(),
            "drift_ms": None,
            "verdict": "unknown",
            "canary": compute_skew_canary(()).to_dict(),
        }
    if clock is None:
        try:
            clock = repo.clock()
        except SourceError as exc:
            return {
                "source_session_tz": None,
                "source_global_tz": None,
                "db_now": None,
                "db_utc_now": None,
                "console_utc_now": utc_now_iso(),
                "drift_ms": None,
                "verdict": "unknown",
                "canary": clock_canary(repo).to_dict(),
                "error": str(exc),
            }
    canary = clock_canary(repo)
    verdict = clock.verdict()
    if verdict == "ok" and canary.verdict == "skew_detected":
        verdict = "skew_detected"
    return {
        "source_session_tz": clock.session_tz,
        "source_global_tz": clock.global_tz,
        "db_now": source_iso(clock.db_now),
        "db_utc_now": source_iso(clock.db_utc_now) if clock.db_utc_now else None,
        "console_utc_now": utc_now_iso(),
        "drift_ms": clock.drift_ms(),
        "verdict": verdict,
        "canary": canary.to_dict(),
    }


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def run_all_checks(
    repo: SourceRepo | None,
    console_engine: Engine,
    *,
    db_now: datetime | None = None,
) -> dict[str, Any]:
    """Run all seven checks and build the clock object."""
    clock: SourceClock | None = None
    if repo is not None and db_now is None:
        try:
            clock = repo.clock()
            db_now = clock.db_now
        except SourceError:
            db_now = utc_now()
    resolved_db_now = db_now or utc_now()

    checks = [
        check_stuck_expansion(repo, resolved_db_now),
        check_unreclaimable_task_lease(repo),
        check_unreclaimable_expansion_lease(repo),
        check_finalizing_lag(repo, resolved_db_now),
        check_success_without_result_path(console_engine),
        check_severity_counter_mismatch(console_engine),
        check_violation_job_mismatch(repo),
    ]
    return {
        "checks": checks,
        "clock": clock_payload(repo, clock),
        "db_now": source_iso(resolved_db_now),
        "source_available": repo is not None,
        "generated_at": utc_now_iso(),
    }


def clock_report(repo: SourceRepo | None) -> dict[str, Any]:
    """Live clock report for ``GET /integrity/clock`` (no caching)."""
    clock: SourceClock | None = None
    if repo is not None:
        try:
            clock = repo.clock()
        except SourceError:
            clock = None
    return clock_payload(repo, clock)


__all__ = [
    "CLOCK_CANARY_SAMPLES",
    "INTEGRITY_CAP",
    "VIOLATION_MISMATCH_CAP",
    "check_finalizing_lag",
    "check_severity_counter_mismatch",
    "check_stuck_expansion",
    "check_success_without_result_path",
    "check_unreclaimable_expansion_lease",
    "check_unreclaimable_task_lease",
    "check_violation_job_mismatch",
    "clock_canary",
    "clock_payload",
    "clock_report",
    "run_all_checks",
]
