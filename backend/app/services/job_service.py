"""Job/T0 assembly, timeline, diff and guarded cancellation (§4.5, §4.6).

All durations and ages are computed here in Python from source wall times and
the source ``db_now`` (I3/I4).  Handlers receive plain JSON-ready dicts.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from ..api.responses import decode_cursor, encode_cursor, freshness_payload, mask_violations
from ..clock import (
    console_iso,
    lease_remaining_s,
    ms_between,
    next_attempt_in_s,
    parse_ts,
    processing_ms,
    queue_wait_ms,
    source_iso,
    utc_now,
    utc_now_iso,
)
from ..constants import CANCEL_RATE_LIMIT, CANCEL_RATE_WINDOW_SECONDS, TERMINAL_JOB_STATUSES
from ..domain.enums import AuditResult, JobStatus, TaskStatus
from ..domain.failure_classifier import classify_failure, job_cancelled
from ..domain.rules_resolver import parse_requested_rules
from ..domain.severity import severity_counts, severity_counts_from_row
from ..errors import ErrorCode, OpsError
from ..source.budget import SourceError
from ..upstream.base import CancelResult
from .audit_service import AuditActor

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..api.deps import AppContainer
    from ..services.auth_service import AuthIdentity

logger = logging.getLogger(__name__)

_FINALIZING_STUCK_S = 240
_ACCEPTED_STUCK_S = 15 * 60
_TERMINAL_VALUES = frozenset(value.value for value in TERMINAL_JOB_STATUSES)


# ---------------------------------------------------------------------------
# Small coercion helpers
# ---------------------------------------------------------------------------
def _int(value: Any, default: int = 0) -> int:
    if value is None or isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    return parse_ts(str(value))


def _src_iso(value: Any) -> str | None:
    parsed = _dt(value)
    return source_iso(parsed) if parsed is not None else None


def _console_state(value: bool) -> int:
    return 1 if value else 0


# ---------------------------------------------------------------------------
# Summary row assembly (read model or fresh source)
# ---------------------------------------------------------------------------
def _job_row_from_source(
    header: Mapping[str, Any],
    aggregate: Mapping[str, Any],
    *,
    now_iso: str,
) -> dict[str, Any]:
    status = str(header.get("status") or JobStatus.ACCEPTED.value)
    task_pending = _int(aggregate.get("task_pending"))
    task_in_progress = _int(aggregate.get("task_in_progress"))
    sev_blocker = _int(aggregate.get("sev_blocker"))
    sev_critical = _int(aggregate.get("sev_critical"))
    rules = header.get("rules")
    return {
        "job_id": str(header.get("job_id")),
        "status": status,
        "submission_type": str(header.get("submission_type") or "SINGLE_FILE"),
        "dialect": str(header.get("dialect") or "ansi"),
        "user_id": str(header.get("user_id") or ""),
        "product_name": str(header.get("product_name") or ""),
        "boc_batch_number": header.get("boc_batch_number"),
        "boc_task_number": header.get("boc_task_number"),
        "source_path": str(header.get("source_path") or ""),
        "rules_json": json.dumps(rules, ensure_ascii=False) if rules is not None else None,
        "error_message": header.get("error_message"),
        "cancelled": _console_state(job_cancelled(header.get("error_message"))),
        "failure_class": None,
        "src_created_at": _src_iso(header.get("created_at")) or now_iso,
        "src_updated_at": _src_iso(header.get("updated_at")) or now_iso,
        "expansion_lease_expires_at": _src_iso(header.get("expansion_lease_expires_at")),
        "expansion_started_at": _src_iso(header.get("expansion_started_at")),
        "task_total": _int(aggregate.get("task_total")),
        "task_pending": task_pending,
        "task_in_progress": task_in_progress,
        "task_success": _int(aggregate.get("task_success")),
        "task_failure": _int(aggregate.get("task_failure")),
        "task_skipped_invalid": _int(aggregate.get("task_skipped_invalid")),
        "task_clean": _int(aggregate.get("task_clean")),
        "files_with_violations": _int(aggregate.get("files_with_violations")),
        "sql_lines": _int(aggregate.get("sql_lines")),
        "violations_total": _int(aggregate.get("violations_total")),
        "sev_info": _int(aggregate.get("sev_info")),
        "sev_minor": _int(aggregate.get("sev_minor")),
        "sev_major": _int(aggregate.get("sev_major")),
        "sev_blocker": sev_blocker,
        "sev_critical": sev_critical,
        "sev_unknown": _int(aggregate.get("sev_unknown")),
        "blocking_total": sev_blocker + sev_critical,
        "appealed_total": 0,
        "appealed_null": 0,
        "unmapped_total": 0,
        "last_task_updated_at": _src_iso(aggregate.get("last_task_updated_at")),
        "is_terminal": _console_state(status in {value.value for value in TERMINAL_JOB_STATUSES}),
        "finalizing": _console_state(
            status == JobStatus.PROCESSING.value and task_pending + task_in_progress == 0
        ),
        "tasks_synced": 0,
        "rules_synced": 0,
    }


def _stuck_info(row: Mapping[str, Any], *, db_now: datetime, finalizing_for_s: int | None) -> dict[str, Any] | None:
    status = str(row.get("status") or "")
    lease = _dt(row.get("expansion_lease_expires_at"))
    created = _dt(row.get("src_created_at"))
    if status == JobStatus.ACCEPTED.value and created is not None:
        age = int((db_now - created).total_seconds())
        if age > _ACCEPTED_STUCK_S:
            return {
                "kind": "accepted_too_long",
                "since": _src_iso(created),
                "detail": f"任务已受理 {age} 秒仍未开始展开",
            }
    if status == JobStatus.EXPANDING.value:
        if lease is None:
            return {
                "kind": "expansion_lease_null",
                "since": _src_iso(row.get("expansion_started_at")) or _src_iso(created),
                "detail": "展开阶段缺少租约，无法被回收",
            }
        if lease < db_now:
            return {
                "kind": "expansion_lease_expired",
                "since": _src_iso(lease),
                "detail": "展开租约已过期",
            }
    if finalizing_for_s is not None and finalizing_for_s > _FINALIZING_STUCK_S:
        return {
            "kind": "finalizing",
            "since": _src_iso(row.get("last_task_updated_at")),
            "detail": f"所有任务已完成但收尾已持续 {finalizing_for_s} 秒",
        }
    return None


def estimate_eta_s(row: Mapping[str, Any], *, db_now: datetime) -> int | None:
    """Rough remaining-time estimate for an active job (Python clock math only).

    ``remaining_tasks / observed_completion_rate`` where the rate is derived
    from the source-clock elapsed time.  Terminal jobs return ``0``; jobs with
    no completed tasks or no tasks at all return ``None``.
    """
    status = str(row.get("status") or "")
    if status in _TERMINAL_VALUES:
        return 0
    if status not in {
        JobStatus.ACCEPTED.value,
        JobStatus.EXPANDING.value,
        JobStatus.PROCESSING.value,
    }:
        return None
    total = _int(row.get("task_total"))
    done = (
        _int(row.get("task_success"))
        + _int(row.get("task_failure"))
        + _int(row.get("task_skipped_invalid"))
    )
    remaining = max(0, total - done)
    if total <= 0:
        return None
    if remaining == 0:
        return 0 if status == JobStatus.PROCESSING.value else None
    created = _dt(row.get("src_created_at"))
    if created is None or done <= 0:
        return None
    elapsed_s = (db_now - created).total_seconds()
    if elapsed_s <= 0:
        return None
    rate = done / elapsed_s
    if rate <= 0:
        return None
    return max(0, int(remaining / rate))


def build_job_summary(row: Mapping[str, Any], *, db_now: datetime) -> dict[str, Any]:
    """Build the canonical ``JobSummary`` payload (§4.4)."""
    status = str(row.get("status") or JobStatus.ACCEPTED.value)
    created = _dt(row.get("src_created_at"))
    updated = _dt(row.get("src_updated_at"))
    task_pending = _int(row.get("task_pending"))
    task_in_progress = _int(row.get("task_in_progress"))
    task_total = _int(row.get("task_total"))
    finalizing = (
        status == JobStatus.PROCESSING.value and task_pending + task_in_progress == 0
    )
    last_task_updated = _dt(row.get("last_task_updated_at"))
    finalizing_for_s = (
        int((db_now - last_task_updated).total_seconds())
        if finalizing and last_task_updated is not None
        else None
    )
    created_age_s = (
        max(0, int((db_now - created).total_seconds())) if created is not None else 0
    )
    is_terminal = bool(_int(row.get("is_terminal"))) or status in {
        value.value for value in TERMINAL_JOB_STATUSES
    }
    failure_class = row.get("failure_class")
    if failure_class is None and is_terminal:
        failure_class = classify_failure(
            row.get("error_message"), status=status
        ).value
    cancelled = bool(_int(row.get("cancelled"))) or job_cancelled(row.get("error_message"))
    lease_expires = _dt(row.get("expansion_lease_expires_at"))
    return {
        "job_id": str(row.get("job_id") or ""),
        "status": status,
        "submission_type": str(row.get("submission_type") or "SINGLE_FILE"),
        "dialect": str(row.get("dialect") or "ansi"),
        "user_id": str(row.get("user_id") or ""),
        "product_name": str(row.get("product_name") or ""),
        "boc_batch_number": row.get("boc_batch_number"),
        "boc_task_number": row.get("boc_task_number"),
        "src_created_at": _src_iso(created) or "",
        "src_updated_at": _src_iso(updated) or "",
        "created_age_s": created_age_s,
        "tasks": {
            "total": task_total,
            "pending": task_pending,
            "in_progress": task_in_progress,
            "success": _int(row.get("task_success")),
            "failure": _int(row.get("task_failure")),
            "skipped_invalid": _int(row.get("task_skipped_invalid")),
            "clean": _int(row.get("task_clean")),
        },
        "severity": severity_counts_from_row(row),
        "sql_lines": _int(row.get("sql_lines")),
        "files_with_violations": _int(row.get("files_with_violations")),
        "failure_class": str(failure_class) if failure_class is not None else None,
        "cancelled": cancelled,
        "is_terminal": is_terminal,
        "finalizing": finalizing,
        "finalizing_for_s": finalizing_for_s,
        "eta_s": estimate_eta_s(row, db_now=db_now),
        "stuck": _stuck_info(row, db_now=db_now, finalizing_for_s=finalizing_for_s),
        "expansion": {
            "lease_expires_at": _src_iso(row.get("expansion_lease_expires_at")),
            "started_at": _src_iso(row.get("expansion_started_at")),
            "lease_remaining_s": lease_remaining_s(lease_expires, db_now),
            "expired": lease_expires is not None and lease_expires < db_now,
            "null_lease": status == JobStatus.EXPANDING.value
            and row.get("expansion_lease_expires_at") is None,
        },
    }


# ---------------------------------------------------------------------------
# Timeline
# ---------------------------------------------------------------------------
def _phase(
    phase: str,
    started: datetime | None,
    ended: datetime | None,
    *,
    inferred: bool,
) -> dict[str, Any]:
    return {
        "phase": phase,
        "started_at": _src_iso(started),
        "ended_at": _src_iso(ended),
        "duration_ms": ms_between(ended, started),
        "inferred": inferred,
    }


def build_timeline(job: Mapping[str, Any], tasks: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Build the five-phase timeline, inferring missing markers explicitly (§4.4)."""
    created = _dt(job.get("src_created_at"))
    updated = _dt(job.get("src_updated_at"))
    status = str(job.get("status") or "")
    terminal = status in {value.value for value in TERMINAL_JOB_STATUSES}
    submission = str(job.get("submission_type") or "SINGLE_FILE")

    task_created = [value for value in (_dt(task.get("src_created_at")) for task in tasks) if value]
    task_started = [value for value in (_dt(task.get("started_at")) for task in tasks) if value]
    task_finished = [value for value in (_dt(task.get("finished_at")) for task in tasks) if value]
    task_updated = [
        value
        for value in (
            _dt(task.get("src_updated_at")) or _dt(task.get("finished_at")) for task in tasks
        )
        if value
    ]
    first_task_created = min(task_created) if task_created else None
    first_task_started = min(task_started) if task_started else None
    last_task_finished = max(task_finished) if task_finished else None
    last_task_updated = max(task_updated) if task_updated else None

    expansion_started = _dt(job.get("expansion_started_at"))
    has_expansion = submission == "ZIP_ARCHIVE" or expansion_started is not None

    accepted_end = expansion_started or first_task_created
    if accepted_end is None and terminal:
        accepted_end = updated
    accepted_inferred = expansion_started is None and first_task_created is None

    if has_expansion:
        expanding_start = expansion_started or created
        expanding_end = first_task_created
        if (
            expanding_end is None
            and (terminal or status == JobStatus.PROCESSING.value)
            and updated is not None
            and expanding_start is not None
            and updated >= expanding_start
        ):
            expanding_end = updated
        expanding_inferred = expansion_started is None
    else:
        expanding_start = None
        expanding_end = None
        expanding_inferred = True

    processing_start = first_task_started or first_task_created
    if processing_start is None and status != JobStatus.ACCEPTED.value:
        processing_start = expanding_end or accepted_end
    processing_end: datetime | None
    if terminal:
        processing_end = last_task_updated or last_task_finished or updated
    elif status == JobStatus.PROCESSING.value and last_task_updated is not None:
        processing_end = last_task_updated
    else:
        processing_end = None

    finalizing_start: datetime | None = None
    if last_task_finished is not None and updated is not None and updated > last_task_finished:
        finalizing_start = last_task_finished
    elif status == JobStatus.PROCESSING.value and last_task_updated is not None:
        finalizing_start = last_task_updated
    finalizing_end = updated if terminal else None
    finalizing_ghost = finalizing_start is None and finalizing_end is None

    terminal_start = updated if terminal else None

    return [
        _phase("ACCEPTED", created, accepted_end, inferred=accepted_inferred or created is None),
        _phase(
            "EXPANDING",
            expanding_start,
            expanding_end,
            inferred=expanding_inferred,
        ),
        _phase(
            "PROCESSING",
            processing_start,
            processing_end,
            inferred=processing_start is None,
        ),
        _phase(
            "FINALIZING",
            finalizing_start,
            finalizing_end,
            inferred=finalizing_ghost,
        ),
        _phase("TERMINAL", terminal_start, None, inferred=terminal_start is None),
    ]


# ---------------------------------------------------------------------------
# Detail assembly
# ---------------------------------------------------------------------------
def ensure_job_exists(container: AppContainer, job_id: str) -> None:
    source = container.source_repo
    if source is not None:
        try:
            header = source.job_header(job_id)
        except SourceError:
            header = None
        else:
            if header is None:
                raise OpsError(ErrorCode.NOT_FOUND, "任务不存在")
            return
    if container.repos.read_model.get_job(job_id) is None:
        raise OpsError(ErrorCode.NOT_FOUND, "任务不存在")


def _timeline_tasks(container: AppContainer, job_id: str, row: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows, _ = container.repos.read_model.list_tasks_for_job(job_id, page_size=1000)
    if rows:
        return rows
    source = container.source_repo
    if source is None or _int(row.get("task_total")) == 0:
        return []
    try:
        raw = source.all_tasks_for_job(job_id, max_rows=2000)
    except SourceError:
        return []
    return [
        {
            "task_id": task.get("task_id"),
            "src_created_at": _src_iso(task.get("created_at")),
            "started_at": _src_iso(task.get("started_at")),
            "finished_at": _src_iso(task.get("finished_at")),
            "src_updated_at": _src_iso(task.get("updated_at")),
        }
        for task in raw
    ]


def _rules_value(raw: Any) -> list[str] | None:
    if raw is None:
        return None
    parsed = raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            parsed = raw
    if parsed is None:
        return None
    values = parse_requested_rules(parsed)
    return values or None


def get_job_detail(container: AppContainer, job_id: str, *, db_now: datetime) -> dict[str, Any]:
    """Assemble ``JobDetail`` (T0 header + T1 aggregates), falling back to T1."""
    row: dict[str, Any] | None = None
    source = container.source_repo
    if source is not None:
        try:
            header = source.job_header(job_id)
        except SourceError as exc:
            row = container.repos.read_model.get_job(job_id)
            if row is None:
                raise OpsError(
                    ErrorCode.DEGRADED_READ_MODEL_ONLY, "数据源不可用，无法读取任务"
                ) from exc
        else:
            if header is None:
                raise OpsError(ErrorCode.NOT_FOUND, "任务不存在")
            try:
                aggregate = source.task_aggregates([job_id]).get(job_id, {})
            except SourceError:
                aggregate = {}
            row = _job_row_from_source(header, aggregate, now_iso=utc_now_iso())
            existing = container.repos.read_model.get_job(job_id)
            if existing is not None:
                for key in (
                    "appealed_total",
                    "appealed_null",
                    "unmapped_total",
                    "failure_class",
                    "cancelled",
                    "tasks_synced",
                    "rules_synced",
                ):
                    if existing.get(key) is not None:
                        row[key] = existing.get(key)
    else:
        row = container.repos.read_model.get_job(job_id)
        if row is None:
            raise OpsError(ErrorCode.NOT_FOUND, "任务不存在")

    summary = build_job_summary(row, db_now=db_now)
    expansion = summary.pop("expansion")
    tasks = _timeline_tasks(container, job_id, row)
    return {
        "job": summary,
        "source_path": str(row.get("source_path") or ""),
        "rules": _rules_value(row.get("rules_json")),
        "error_message": row.get("error_message"),
        "expansion": expansion,
        "timeline": build_timeline(row, tasks),
        "freshness": freshness_payload("T0", 0, console_iso(utc_now())),
    }


# ---------------------------------------------------------------------------
# Task DTOs
# ---------------------------------------------------------------------------
def _severity_for_task(status: str, total: int | None, counters: Mapping[str, Any]) -> dict[str, int] | None:
    if status != TaskStatus.SUCCESS.value or total is None:
        return None
    return severity_counts(
        info=_int(counters.get("info")),
        minor=_int(counters.get("minor")),
        major=_int(counters.get("major")),
        blocker=_int(counters.get("blocker")),
        critical=_int(counters.get("critical")),
        unknown=_int(counters.get("unknown")),
    )


def task_summary_from_source(row: Mapping[str, Any], *, db_now: datetime) -> dict[str, Any]:
    status = str(row.get("status") or TaskStatus.PENDING.value)
    total = row.get("total_violations")
    severity = _severity_for_task(
        status,
        _int(total) if total is not None else None,
        {
            "info": row.get("severity_info"),
            "minor": row.get("severity_minor"),
            "major": row.get("severity_major"),
            "blocker": row.get("severity_blocker"),
            "critical": row.get("severity_critical"),
            "unknown": row.get("severity_unknown"),
        },
    )
    failure_class = None
    if status == TaskStatus.FAILURE.value:
        failure_class = classify_failure(
            row.get("error_message"),
            row.get("last_error"),
            status=status,
            attempt_count=_int(row.get("attempt_count")),
        ).value
    return {
        "task_id": str(row.get("task_id") or ""),
        "job_id": str(row.get("job_id") or ""),
        "status": status,
        "file_name": row.get("file_name"),
        "sql_lines": row.get("sql_lines"),
        "total_violations": _int(total) if total is not None else None,
        "severity": severity,
        "attempt_count": _int(row.get("attempt_count")),
        "retry_count": _int(row.get("retry_count")),
        "failure_class": failure_class,
        "error_message": row.get("error_message"),
        "last_error": row.get("last_error"),
        "src_created_at": _src_iso(row.get("created_at")) or "",
        "started_at": _src_iso(row.get("started_at")),
        "finished_at": _src_iso(row.get("finished_at")),
        "src_updated_at": _src_iso(row.get("updated_at")),
        "queue_wait_ms": row.get("queue_wait_ms"),
        "processing_ms": row.get("processing_ms"),
        "worker_id": row.get("worker_id"),
        "lease_remaining_s": row.get("lease_remaining_s"),
        "next_attempt_in_s": row.get("next_attempt_in_s"),
    }


def task_summary_from_read_model(
    row: Mapping[str, Any], *, db_now: datetime | None = None
) -> dict[str, Any]:
    status = str(row.get("status") or TaskStatus.PENDING.value)
    total = row.get("total_violations")
    severity = _severity_for_task(
        status,
        _int(total) if total is not None else None,
        {
            "info": row.get("sev_info"),
            "minor": row.get("sev_minor"),
            "major": row.get("sev_major"),
            "blocker": row.get("sev_blocker"),
            "critical": row.get("sev_critical"),
            "unknown": row.get("sev_unknown"),
        },
    )
    created = _dt(row.get("src_created_at")) or _dt(row.get("first_seen_at"))
    started = _dt(row.get("started_at"))
    updated = _dt(row.get("src_updated_at"))
    failure_class = row.get("failure_class")
    if failure_class is None and status == TaskStatus.FAILURE.value:
        failure_class = classify_failure(
            row.get("error_message"),
            row.get("last_error"),
            status=status,
            attempt_count=_int(row.get("attempt_count")),
        ).value
    return {
        "task_id": str(row.get("task_id") or ""),
        "job_id": str(row.get("job_id") or ""),
        "status": status,
        "file_name": row.get("file_name"),
        "sql_lines": row.get("sql_lines"),
        "total_violations": _int(total) if total is not None else None,
        "severity": severity,
        "attempt_count": _int(row.get("attempt_count")),
        "retry_count": _int(row.get("retry_count")),
        "failure_class": str(failure_class) if failure_class is not None else None,
        "error_message": row.get("error_message"),
        "last_error": row.get("last_error"),
        "src_created_at": _src_iso(created) or "",
        "started_at": _src_iso(started),
        "finished_at": _src_iso(row.get("finished_at")),
        "src_updated_at": _src_iso(updated),
        "queue_wait_ms": queue_wait_ms(started, created),
        "processing_ms": processing_ms(updated, started),
        "worker_id": row.get("worker_id"),
        "lease_remaining_s": lease_remaining_s(_dt(row.get("lease_expires_at")), db_now),
        "next_attempt_in_s": next_attempt_in_s(_dt(row.get("next_attempt_at")), db_now),
    }


# ---------------------------------------------------------------------------
# Task list / detail
# ---------------------------------------------------------------------------
def _task_cursor(raw_row: Mapping[str, Any], *, read_model: bool) -> str | None:
    created = _dt(raw_row.get("src_created_at")) or _dt(raw_row.get("created_at"))
    if created is None:
        return None
    identifier = (
        str(raw_row.get("task_id") or "")
        if read_model
        else str(raw_row.get("id") or "")
    )
    if not identifier:
        return None
    return encode_cursor(source_iso(created), identifier)


def get_job_tasks(
    container: AppContainer,
    job_id: str,
    *,
    statuses: Sequence[str] | None,
    failure_class: str | None,
    has_violations: bool | None,
    cursor: str | None,
    page_size: int,
    db_now: datetime,
) -> tuple[list[dict[str, Any]], str | None, bool]:
    """Cursor-paged task list.  Returns ``(items, next_cursor, degraded)``."""
    ensure_job_exists(container, job_id)
    source = container.source_repo
    if source is not None:
        try:
            return _job_tasks_from_source(
                source,
                job_id,
                statuses=statuses,
                failure_class=failure_class,
                has_violations=has_violations,
                cursor=cursor,
                page_size=page_size,
                db_now=db_now,
            )
        except SourceError:
            pass
    return _job_tasks_from_read_model(
        container,
        job_id,
        statuses=statuses,
        failure_class=failure_class,
        has_violations=has_violations,
        cursor=cursor,
        page_size=page_size,
        db_now=db_now,
    )


def _job_tasks_from_source(
    source: Any,
    job_id: str,
    *,
    statuses: Sequence[str] | None,
    failure_class: str | None,
    has_violations: bool | None,
    cursor: str | None,
    page_size: int,
    db_now: datetime,
) -> tuple[list[dict[str, Any]], str | None, bool]:
    after_created: datetime | None = None
    after_id: int | None = None
    if cursor:
        created_text, identifier = decode_cursor(cursor)
        after_created = parse_ts(created_text) if created_text else None
        try:
            after_id = int(identifier)
        except (TypeError, ValueError) as exc:
            raise OpsError(ErrorCode.VALIDATION_ERROR, "cursor 无效") from exc
    collected: list[dict[str, Any]] = []
    next_cursor: str | None = None
    for _ in range(40):
        rows = source.job_tasks_page(
            job_id,
            after_created_at=after_created,
            after_id=after_id,
            statuses=statuses,
            limit=page_size + 1,
            db_now=db_now,
        )
        for row in rows:
            if failure_class and str(row.get("failure_class") or "") != failure_class:
                if str(row.get("status") or "") == TaskStatus.FAILURE.value:
                    classified = classify_failure(
                        row.get("error_message"),
                        row.get("last_error"),
                        status=TaskStatus.FAILURE,
                        attempt_count=_int(row.get("attempt_count")),
                    ).value
                    if classified != failure_class:
                        continue
                else:
                    continue
            if has_violations is True and _int(row.get("total_violations")) <= 0:
                continue
            if has_violations is False and _int(row.get("total_violations")) > 0:
                continue
            collected.append(row)
        if len(collected) > page_size:
            truncated = collected[:page_size]
            last = truncated[-1]
            next_cursor = _task_cursor(last, read_model=False)
            return [task_summary_from_source(row, db_now=db_now) for row in truncated], next_cursor, False
        if len(rows) < page_size + 1:
            return [task_summary_from_source(row, db_now=db_now) for row in collected], None, False
        last_row = rows[-1]
        after_created = _dt(last_row.get("created_at"))
        after_id = _int(last_row.get("id"))
        if after_created is None:
            break
    if collected:
        last = collected[-1]
        next_cursor = _task_cursor(last, read_model=False)
    return [task_summary_from_source(row, db_now=db_now) for row in collected[:page_size]], next_cursor, False


def _job_tasks_from_read_model(
    container: AppContainer,
    job_id: str,
    *,
    statuses: Sequence[str] | None,
    failure_class: str | None,
    has_violations: bool | None,
    cursor: str | None,
    page_size: int,
    db_now: datetime,
) -> tuple[list[dict[str, Any]], str | None, bool]:
    rows, _ = container.repos.read_model.list_tasks_for_job(
        job_id,
        statuses=statuses,
        failure_class=failure_class,
        has_violations=has_violations,
        page_size=5000,
    )
    ordered = sorted(
        rows,
        key=lambda row: (str(row.get("src_created_at") or ""), str(row.get("task_id") or "")),
    )
    if cursor:
        created_text, identifier = decode_cursor(cursor)
        ordered = [
            row
            for row in ordered
            if (str(row.get("src_created_at") or ""), str(row.get("task_id") or ""))
            > (created_text, identifier)
        ]
    page = ordered[:page_size]
    next_cursor = None
    if len(ordered) > page_size and page:
        next_cursor = encode_cursor(
            str(page[-1].get("src_created_at") or ""), str(page[-1].get("task_id") or "")
        )
    return [task_summary_from_read_model(row, db_now=db_now) for row in page], next_cursor, True


def get_task_detail(container: AppContainer, task_id: str, *, db_now: datetime) -> dict[str, Any]:
    source = container.source_repo
    if source is not None:
        try:
            row = source.task_detail(task_id, db_now=db_now)
        except SourceError:
            row = None
        else:
            if row is not None:
                return task_summary_from_source(row, db_now=db_now)
    row = container.repos.read_model.get_task(task_id)
    if row is None:
        raise OpsError(ErrorCode.NOT_FOUND, "任务不存在")
    return task_summary_from_read_model(row, db_now=db_now)


# ---------------------------------------------------------------------------
# Statistics / violations
# ---------------------------------------------------------------------------
def get_job_statistics(container: AppContainer, job_id: str) -> dict[str, Any]:
    ensure_job_exists(container, job_id)
    row = container.repos.read_model.get_job(job_id)
    severity = severity_counts_from_row(row or {})
    rules = container.repos.read_model.list_job_rules(job_id)
    if not rules:
        source = container.source_repo
        if source is not None:
            try:
                rules = source.job_rule_summary(job_id)
            except SourceError:
                rules = []
    top_rules = [
        {
            "rule_code": str(rule.get("rule_code") or ""),
            "rule_name": rule.get("rule_name"),
            "severity_level": rule.get("severity_level"),
            "hits": _int(rule.get("hits")),
            "files": _int(rule.get("files")),
            "appealed_hits": _int(rule.get("appealed_hits")),
        }
        for rule in sorted(rules, key=lambda item: _int(item.get("hits")), reverse=True)[:10]
    ]
    return {
        "job_id": job_id,
        "severity": severity,
        "top_rules": top_rules,
        "as_of": utc_now_iso(),
        "freshness": freshness_payload("T1", 0, utc_now_iso()),
    }


def _violation_payload(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "violation_id": _int(row.get("id")),
        "task_id": str(row.get("task_id") or ""),
        "rule_code": str(row.get("rule_code") or ""),
        "rule_name": row.get("rule_name"),
        "severity": row.get("severity"),
        "severity_level": row.get("severity_level"),
        "line_no": row.get("line_no"),
        "line_pos": row.get("line_pos"),
        "description": row.get("description"),
        "sql_line": row.get("sql_line"),
        "fixable": bool(row.get("fixable")),
        "is_appealed": bool(row.get("is_appealed")),
        "support": row.get("support"),
    }


def _wants_violation(
    row: Mapping[str, Any],
    *,
    severity_levels: Sequence[str] | None,
    rule_code: str | None,
    include_appealed: bool,
) -> bool:
    if not include_appealed and bool(row.get("is_appealed")):
        return False
    if rule_code and str(row.get("rule_code") or "") != rule_code:
        return False
    if severity_levels:
        wanted = {value.upper() for value in severity_levels}
        if str(row.get("severity_level") or "").upper() not in wanted:
            return False
    return True


def _violation_query(
    fetch: Any,
    *,
    severity_levels: Sequence[str] | None,
    rule_code: str | None,
    include_appealed: bool,
    cursor: str | None,
    page_size: int,
) -> tuple[list[dict[str, Any]], str | None]:
    after_id = 0
    if cursor:
        _created, identifier = decode_cursor(cursor)
        try:
            after_id = int(identifier)
        except (TypeError, ValueError) as exc:
            raise OpsError(ErrorCode.VALIDATION_ERROR, "cursor 无效") from exc
    collected: list[dict[str, Any]] = []
    last_seen = after_id
    for _ in range(100):
        rows = fetch(after_id=last_seen, limit=page_size + 1)
        for row in rows:
            last_seen = max(last_seen, _int(row.get("id")))
            if _wants_violation(
                row,
                severity_levels=severity_levels,
                rule_code=rule_code,
                include_appealed=include_appealed,
            ):
                collected.append(row)
        if len(collected) > page_size:
            page = collected[:page_size]
            return page, encode_cursor("", str(_int(page[-1].get("id"))))
        if len(rows) < page_size + 1:
            return collected, None
    return collected, None


def get_job_violations(
    container: AppContainer,
    job_id: str,
    *,
    severity_levels: Sequence[str] | None,
    rule_code: str | None,
    include_appealed: bool,
    cursor: str | None,
    page_size: int,
    can_read_sql_text: bool,
) -> tuple[list[dict[str, Any]], str | None, bool]:
    ensure_job_exists(container, job_id)
    source = container.source_repo
    if source is None:
        return [], None, True
    try:
        rows, next_cursor = _violation_query(
            lambda *, after_id, limit: source.job_violations_page(
                job_id, after_id=after_id, limit=limit
            ),
            severity_levels=severity_levels,
            rule_code=rule_code,
            include_appealed=include_appealed,
            cursor=cursor,
            page_size=page_size,
        )
    except SourceError:
        return [], None, True
    items = [_violation_payload(row) for row in rows]
    return mask_violations(items, can_read_sql_text=can_read_sql_text), next_cursor, False


def get_task_violations(
    container: AppContainer,
    task_id: str,
    *,
    severity_levels: Sequence[str] | None,
    rule_code: str | None,
    include_appealed: bool,
    cursor: str | None,
    page_size: int,
    can_read_sql_text: bool,
) -> tuple[list[dict[str, Any]], str | None, bool]:
    source = container.source_repo
    if source is None:
        return [], None, True
    try:
        rows, next_cursor = _violation_query(
            lambda *, after_id, limit: source.task_violations(
                task_id, after_id=after_id, limit=limit
            ),
            severity_levels=severity_levels,
            rule_code=rule_code,
            include_appealed=include_appealed,
            cursor=cursor,
            page_size=page_size,
        )
    except SourceError:
        return [], None, True
    items = [_violation_payload(row) for row in rows]
    return mask_violations(items, can_read_sql_text=can_read_sql_text), next_cursor, False


# ---------------------------------------------------------------------------
# Diff
# ---------------------------------------------------------------------------
def _diff_severity(row: Mapping[str, Any] | None) -> dict[str, int]:
    source = row or {}
    return {
        "blocker": _int(source.get("sev_blocker")),
        "critical": _int(source.get("sev_critical")),
        "major": _int(source.get("sev_major")),
        "minor": _int(source.get("sev_minor")),
        "info": _int(source.get("sev_info")),
        "unknown": _int(source.get("sev_unknown")),
    }


def get_job_diff(container: AppContainer, base_job_id: str, target_job_id: str) -> dict[str, Any]:
    if base_job_id == target_job_id:
        raise OpsError(ErrorCode.VALIDATION_ERROR, "对比任务不能相同")
    base_job = container.repos.read_model.get_job(base_job_id)
    target_job = container.repos.read_model.get_job(target_job_id)
    if base_job is None or target_job is None:
        raise OpsError(ErrorCode.NOT_FOUND, "对比任务不存在")
    base_rules = container.repos.read_model.list_job_rules(base_job_id)
    target_rules = container.repos.read_model.list_job_rules(target_job_id)

    def _aggregate(rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            code = str(row.get("rule_code") or "")
            if not code:
                continue
            entry = result.setdefault(
                code,
                {"hits": 0, "files": 0, "severity_level": None},
            )
            entry["hits"] = _int(entry["hits"]) + _int(row.get("hits"))
            entry["files"] = _int(entry["files"]) + _int(row.get("files"))
            if entry["severity_level"] is None:
                entry["severity_level"] = row.get("severity_level")
        return result

    base_map = _aggregate(base_rules)
    target_map = _aggregate(target_rules)
    regressions: list[dict[str, Any]] = []
    resolved: list[dict[str, Any]] = []
    unchanged = 0
    for code in sorted(set(base_map) | set(target_map)):
        base_hits = _int(base_map.get(code, {}).get("hits"))
        target_hits = _int(target_map.get(code, {}).get("hits"))
        if target_hits > base_hits:
            regressions.append(
                {
                    "rule_code": code,
                    "base": base_hits,
                    "target": target_hits,
                    "severity_level": target_map.get(code, {}).get("severity_level"),
                    "files": _int(target_map.get(code, {}).get("files")),
                }
            )
        elif target_hits < base_hits:
            resolved.append(
                {
                    "rule_code": code,
                    "base": base_hits,
                    "target": target_hits,
                    "severity_level": base_map.get(code, {}).get("severity_level"),
                    "files": _int(base_map.get(code, {}).get("files")),
                }
            )
        else:
            unchanged += 1
    base_severity = _diff_severity(base_job)
    target_severity = _diff_severity(target_job)
    delta = {
        key: target_severity[key] - base_severity[key]
        for key in ("blocker", "critical", "major", "minor", "info", "unknown")
    }
    blocking_delta = delta["blocker"] + delta["critical"]
    if blocking_delta > 0:
        verdict = "regression"
    elif blocking_delta < 0:
        verdict = "improvement"
    else:
        violations_delta = sum(delta.values())
        verdict = (
            "regression"
            if violations_delta > 0
            else "improvement"
            if violations_delta < 0
            else "neutral"
        )
    return {
        "base": {"job_id": base_job_id, "severity": base_severity},
        "target": {"job_id": target_job_id, "severity": target_severity},
        "delta": delta,
        "regressions": regressions[:200],
        "resolved": resolved[:200],
        "unchanged_count": unchanged,
        "verdict": verdict,
        "as_of": utc_now_iso(),
        "freshness": freshness_payload("T3", 0, utc_now_iso()),
    }


# ---------------------------------------------------------------------------
# Cancel (compare-and-act, idempotency, audit)
# ---------------------------------------------------------------------------
def _validate_operation_id(operation_id: str) -> str:
    try:
        parsed = uuid.UUID(operation_id)
    except (TypeError, ValueError) as exc:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "operation_id 必须是 UUIDv4",
            details={"field": "operation_id"},
        ) from exc
    if parsed.version != 4:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "operation_id 必须是 UUIDv4",
            details={"field": "operation_id"},
        )
    return str(parsed)


def _replay_or_conflict(container: AppContainer, operation_id: str) -> None:
    existing = container.repos.operations.get_operation(operation_id)
    if existing is None:
        return
    stored: Any = None
    if existing.get("response_json"):
        try:
            stored = json.loads(str(existing["response_json"]))
        except (TypeError, ValueError):
            stored = None
    raise OpsError(
        ErrorCode.IDEMPOTENCY_REPLAY,
        details={
            "operation_id": operation_id,
            "status": existing.get("status"),
            "stored_response": stored,
        },
    )


def _audit_result_for_error(exc: OpsError) -> AuditResult:
    if exc.code in {
        ErrorCode.FORBIDDEN,
        ErrorCode.MUTATIONS_DISABLED,
        ErrorCode.RATE_LIMITED,
        ErrorCode.CONFLICT_STATE_CHANGED,
        ErrorCode.IDEMPOTENCY_REPLAY,
        ErrorCode.VALIDATION_ERROR,
    }:
        return AuditResult.BLOCKED
    return AuditResult.FAILURE


def _upstream_error_code(result: CancelResult) -> OpsError:
    code = result.error_code or ErrorCode.UPSTREAM_ERROR.value
    try:
        error_code = ErrorCode(code)
    except ValueError:
        error_code = ErrorCode.UPSTREAM_ERROR
    if error_code is ErrorCode.NOT_FOUND:
        return OpsError(ErrorCode.NOT_FOUND, "任务不存在")
    if error_code is ErrorCode.CONFLICT_STATE_CHANGED:
        return OpsError(
            ErrorCode.CONFLICT_STATE_CHANGED,
            result.error or "任务状态已变化，请刷新后重试",
            details={"service": result.error},
        )
    return OpsError(error_code, result.error, details={"service": result.error})


async def cancel_job(
    container: AppContainer,
    identity: AuthIdentity,
    *,
    job_id: str,
    confirm_job_id: str,
    expected_status: str,
    operation_id: str,
    request_id: str,
    ip: str | None,
) -> dict[str, Any]:
    """Cancel a job with T0 compare-and-act, idempotency and an audit entry.

    Validation, rate limiting, replay, preflight mismatches and upstream errors
    are all audited: blocked attempts must leave evidence too (§4.6).
    """
    started = time.perf_counter()
    result = AuditResult.FAILURE
    detail: Any = {}
    response_payload: dict[str, Any] | None = None
    audit_id: int | None = None
    before_state: dict[str, Any] | None = None
    operation_created = False
    validated_operation_id = operation_id
    try:
        validated_operation_id = _validate_operation_id(operation_id)
        if confirm_job_id != job_id:
            raise OpsError(
                ErrorCode.CONFLICT_STATE_CHANGED,
                "确认的任务 ID 不匹配",
                details={"field": "confirm_job_id", "expected": job_id},
            )
        container.rate_limiter.check_or_raise(
            f"cancel:{identity.user_id or identity.username}",
            limit=CANCEL_RATE_LIMIT,
            window_seconds=CANCEL_RATE_WINDOW_SECONDS,
            message="取消操作过于频繁，请稍后再试",
        )
        _replay_or_conflict(container, validated_operation_id)

        source = container.source_repo
        if source is None:
            raise OpsError(
                ErrorCode.DEGRADED_READ_MODEL_ONLY, "数据源不可用，无法取消任务"
            )
        try:
            header = source.job_header(job_id)
        except SourceError as exc:
            from ..api.deps import source_ops_error

            raise source_ops_error(exc) from exc
        if header is None:
            raise OpsError(ErrorCode.NOT_FOUND, "任务不存在")
        actual_status = str(header.get("status") or "")
        read_model_row = container.repos.read_model.get_job(job_id)
        if read_model_row is not None:
            before_state = {
                "status": read_model_row.get("status"),
                "task_pending": read_model_row.get("task_pending"),
                "task_in_progress": read_model_row.get("task_in_progress"),
                "task_success": read_model_row.get("task_success"),
                "task_failure": read_model_row.get("task_failure"),
            }
        else:
            before_state = {"status": actual_status}
        if expected_status != actual_status:
            raise OpsError(
                ErrorCode.CONFLICT_STATE_CHANGED,
                details={"expected": expected_status, "actual": actual_status},
            )
        if actual_status in _TERMINAL_VALUES:
            raise OpsError(
                ErrorCode.CONFLICT_STATE_CHANGED,
                "任务已结束，无法取消",
                details={"actual": actual_status},
            )

        container.repos.operations.create_in_flight(
            validated_operation_id,
            action="job.cancel",
            request={
                "job_id": job_id,
                "confirm_job_id": confirm_job_id,
                "expected_status": expected_status,
            },
            user_id=identity.user_id,
        )
        operation_created = True

        from ..api.deps import upstream_target

        target = upstream_target(container)
        client = container.upstream_client
        if client is None:
            raise OpsError(ErrorCode.UPSTREAM_UNREACHABLE, "上游服务未配置")
        upstream = await client.cancel(target, job_id)
        if upstream.error_code is not None or not upstream.ok:
            raise _upstream_error_code(upstream)
        status = upstream.status or actual_status
        cancelled_tasks = int(upstream.cancelled_tasks)
        running_tasks = int(upstream.running_tasks)
        response_payload = {
            "job_id": job_id,
            "status": status,
            "cancelled_tasks": cancelled_tasks,
            "running_tasks": running_tasks,
            "audit_id": None,
        }
        result = AuditResult.SUCCESS
        detail = {
            "status": status,
            "cancelled_tasks": cancelled_tasks,
            "running_tasks": running_tasks,
            "service_request_id": upstream.http_status,
        }
        container.repos.operations.mark_done(
            validated_operation_id, response=response_payload
        )
        return response_payload
    except OpsError as exc:
        result = _audit_result_for_error(exc)
        detail = {"code": exc.code.value, "message": exc.message, **exc.details}
        if operation_created:
            container.repos.operations.mark_failed(
                validated_operation_id,
                response={"code": exc.code.value, "message": exc.message},
            )
        raise
    finally:
        try:
            row = container.audit_service.write(
                actor=AuditActor(
                    actor_id=identity.user_id,
                    actor_name=identity.username,
                    actor_role=identity.role.value,
                    auth_mode=identity.auth_mode.value,
                    ip=ip,
                ),
                action="job.cancel",
                target_type="job",
                target_ids=[job_id],
                params={
                    "expected_status": expected_status,
                    "operation_id": operation_id,
                    "confirm_job_id": confirm_job_id,
                },
                before_state=before_state,
                result=result,
                result_detail=detail,
                request_id=request_id,
                duration_ms=int((time.perf_counter() - started) * 1000),
                ip=ip,
            )
            audit_id = _int(row.get("id"))
        except Exception:  # pragma: no cover - audit must never break the response
            logger.exception("cancel_audit_failed")
        if response_payload is not None:
            response_payload["audit_id"] = audit_id


# ---------------------------------------------------------------------------
# Listing helper used by several routers
# ---------------------------------------------------------------------------
def list_job_summaries(
    container: AppContainer,
    *,
    db_now: datetime,
    **filters: Any,
) -> tuple[list[dict[str, Any]], int]:
    rows, total = container.repos.read_model.list_jobs(**filters)
    return [build_job_summary(row, db_now=db_now) for row in rows], total


def job_bounds_default(
    *, reference_now: datetime | None = None
) -> tuple[str, str | None]:
    """Default source wall-clock window (last 7 days, no artificial upper cut)."""
    reference = reference_now or utc_now()
    return source_iso(reference - timedelta(days=7)), None


__all__ = [
    "build_job_summary",
    "build_timeline",
    "cancel_job",
    "ensure_job_exists",
    "get_job_detail",
    "get_job_diff",
    "get_job_statistics",
    "get_job_tasks",
    "get_job_violations",
    "get_task_detail",
    "get_task_violations",
    "list_job_summaries",
    "task_summary_from_read_model",
    "task_summary_from_source",
]
