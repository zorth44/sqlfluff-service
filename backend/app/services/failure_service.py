"""Failure triage, normalized error grouping and guarded batch retry (§4.5, §4.6)."""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa

from ..api.responses import freshness_payload
from ..clock import SourceClock, source_iso, utc_now, utc_now_iso
from ..constants import (
    CANCELLED_MARKER,
    RETRY_BATCH_LIMIT,
    RETRY_COOLDOWN_SECONDS,
)
from ..domain.enums import AuditResult, TaskStatus
from ..errors import ErrorCode, OpsError
from ..store.models import read_model_jobs, read_model_tasks
from .audit_service import AuditActor

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..api.deps import AppContainer
    from ..services.auth_service import AuthIdentity

logger = logging.getLogger(__name__)

_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
_WHITESPACE_RE = re.compile(r"\s+")
_MAX_NORMALIZED_LENGTH = 300


def normalize_error(message: str | None) -> str:
    """Collapse UUIDs/numbers so near-identical errors group together (§4.5)."""
    if not message:
        return ""
    text = _UUID_RE.sub("<uuid>", str(message))
    text = _NUMBER_RE.sub("<n>", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    return text[:_MAX_NORMALIZED_LENGTH]


# ---------------------------------------------------------------------------
# Failure list
# ---------------------------------------------------------------------------
def list_failures(
    container: AppContainer,
    *,
    failure_classes: Sequence[str] | None,
    job_id: str | None,
    product_name: str | None,
    user_id: str | None,
    dialect: str | None,
    created_from: str | None,
    created_to: str | None,
    retryable_only: bool,
    page: int,
    page_size: int,
) -> tuple[list[dict[str, Any]], int]:
    rows, total = container.repos.read_model.list_failures(
        failure_classes=failure_classes,
        job_id=job_id,
        product_name=product_name,
        user_id=user_id,
        dialect=dialect,
        created_from=created_from,
        created_to=created_to,
        # The triage list is scoped to FAILURE tasks; ``retryable`` is derived
        # from that same status (§4.5).
        retryable_only=True,
        page=page,
        page_size=page_size,
    )
    items = [
        {
            "task_id": str(row.get("task_id") or ""),
            "job_id": str(row.get("job_id") or ""),
            "status": str(row.get("status") or TaskStatus.FAILURE.value),
            "file_name": row.get("file_name"),
            "failure_class": row.get("failure_class"),
            "error_message": row.get("error_message"),
            "last_error": row.get("last_error"),
            "attempt_count": _int(row.get("attempt_count")),
            "retry_count": _int(row.get("retry_count")),
            "src_created_at": _iso(row.get("src_created_at")) or "",
            "finished_at": _iso(row.get("finished_at")),
            "worker_id": row.get("worker_id"),
            "product_name": str(row.get("product_name") or ""),
            "user_id": str(row.get("user_id") or ""),
            "dialect": str(row.get("dialect") or ""),
            "retryable": str(row.get("status") or "") == TaskStatus.FAILURE.value,
            "is_skipped_invalid": bool(_int(row.get("is_skipped_invalid"))),
        }
        for row in rows
    ]
    return items, total


# ---------------------------------------------------------------------------
# Failure summary
# ---------------------------------------------------------------------------
def failure_summary(
    container: AppContainer,
    *,
    created_from: str,
    created_to: str | None,
) -> dict[str, Any]:
    join = read_model_tasks.join(
        read_model_jobs, read_model_tasks.c.job_id == read_model_jobs.c.job_id
    )
    base_conditions: list[sa.ColumnElement[bool]] = [
        read_model_tasks.c.status == TaskStatus.FAILURE.value,
        read_model_tasks.c.src_created_at >= created_from,
    ]
    if created_to is not None:
        base_conditions.append(read_model_tasks.c.src_created_at <= created_to)
    by_class_stmt = (
        sa.select(
            read_model_tasks.c.failure_class,
            sa.func.count().label("count"),
        )
        .select_from(join)
        .where(*base_conditions)
        .group_by(read_model_tasks.c.failure_class)
    )
    by_product_stmt = (
        sa.select(
            read_model_jobs.c.product_name,
            sa.func.count().label("count"),
        )
        .select_from(join)
        .where(*base_conditions)
        .group_by(read_model_jobs.c.product_name)
        .order_by(sa.func.count().desc())
        .limit(20)
    )
    message = sa.func.coalesce(
        read_model_tasks.c.error_message, read_model_tasks.c.last_error
    )
    messages_stmt = (
        sa.select(message.label("message"), read_model_tasks.c.failure_class)
        .select_from(join)
        .where(*base_conditions, message.is_not(None))
        .limit(5000)
    )
    with container.console_engine.connect() as conn:
        by_class: dict[str, int] = {}
        for row in conn.execute(by_class_stmt):
            key = str(row.failure_class) if row.failure_class is not None else "UNKNOWN"
            by_class[key] = int(row._mapping["count"])
        by_product = [
            {"product_name": str(row.product_name or ""), "count": int(row._mapping["count"])}
            for row in conn.execute(by_product_stmt)
        ]
        messages = [
            {"message": str(row.message or ""), "class": row.failure_class}
            for row in conn.execute(messages_stmt)
        ]

    grouped: Counter[tuple[str, str | None]] = Counter()
    for item in messages:
        normalized = normalize_error(item["message"])
        if not normalized:
            continue
        grouped[(normalized, item["class"])] += 1
    top_errors = [
        {"message": key[0], "count": count, "class": key[1]}
        for key, count in sorted(grouped.items(), key=lambda entry: entry[1], reverse=True)[:10]
    ]
    return {
        "by_class": by_class,
        "top_errors": top_errors,
        "by_product": by_product,
        "as_of": utc_now_iso(),
        "freshness": freshness_payload("T2", 0, utc_now_iso()),
    }


# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------
def _task_rows(container: AppContainer, task_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
    if not task_ids:
        return {}
    stmt = sa.select(read_model_tasks).where(
        read_model_tasks.c.task_id.in_(list(task_ids))
    )
    with container.console_engine.connect() as conn:
        return {str(row._mapping["task_id"]): dict(row._mapping) for row in conn.execute(stmt)}


def retry_preflight(
    container: AppContainer, task_ids: Sequence[str]
) -> dict[str, Any]:
    unique = _dedupe(task_ids)
    if len(unique) > RETRY_BATCH_LIMIT:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            f"一次最多重试 {RETRY_BATCH_LIMIT} 个任务",
            details={"field": "task_ids", "max": RETRY_BATCH_LIMIT},
        )
    rows = _task_rows(container, unique)
    eligible: list[dict[str, Any]] = []
    ineligible: list[dict[str, Any]] = []
    by_class: dict[str, int] = {}
    cancelled = False
    for task_id in unique:
        row = rows.get(task_id)
        if row is None:
            ineligible.append(
                {
                    "task_id": task_id,
                    "reason": "TASK_NOT_FOUND",
                    "current_status": TaskStatus.FAILURE.value,
                }
            )
            continue
        status = str(row.get("status") or TaskStatus.PENDING.value)
        if status != TaskStatus.FAILURE.value:
            ineligible.append(
                {
                    "task_id": task_id,
                    "reason": "STATUS_NOT_FAILURE",
                    "current_status": status,
                }
            )
            continue
        failure_class = row.get("failure_class") or "UNKNOWN"
        by_class[str(failure_class)] = by_class.get(str(failure_class), 0) + 1
        if str(failure_class) == "CANCELLED" or CANCELLED_MARKER in str(
            row.get("error_message") or ""
        ):
            cancelled = True
        eligible.append(
            {
                "task_id": task_id,
                "job_id": str(row.get("job_id") or ""),
                "failure_class": row.get("failure_class"),
                "attempt_count": _int(row.get("attempt_count")),
                "current_status": status,
            }
        )
    warnings = ["RETRY_DELETES_VIOLATIONS", "JOB_STATUS_BECOMES_PROCESSING"]
    if cancelled:
        warnings.append("CANCELLED_TASKS_WILL_RERUN")
    return {
        "requested": len(unique),
        "eligible": eligible,
        "ineligible": ineligible,
        "by_class": by_class,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Retry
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


def _replay(container: AppContainer, operation_id: str) -> None:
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


def _audit_for_error(exc: OpsError) -> AuditResult:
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


def _map_upstream_error(code: str | None, message: str | None) -> OpsError:
    try:
        error_code = ErrorCode(code or ErrorCode.UPSTREAM_ERROR.value)
    except ValueError:
        error_code = ErrorCode.UPSTREAM_ERROR
    return OpsError(error_code, message, details={"service": message})


async def retry_failures(
    container: AppContainer,
    identity: AuthIdentity,
    *,
    task_ids: Sequence[str],
    operation_id: str,
    confirm: bool,
    request_id: str,
    ip: str | None,
) -> dict[str, Any]:
    """Chunked (≤100) retry with idempotency, rate limiting, partial results and audit.

    Blocked attempts (validation, rate limit, replay, no eligible tasks) are
    audited alongside successes and failures (§4.6).
    """
    started = time.perf_counter()
    raw_ids = [str(value).strip() for value in task_ids if str(value).strip()]
    result = AuditResult.FAILURE
    detail: Any = {}
    response_payload: dict[str, Any] | None = None
    audit_id: int | None = None
    before_state: dict[str, Any] | None = None
    unique: list[str] = _dedupe(raw_ids)
    submitted: list[str] = []
    failed_submissions: list[dict[str, str]] = []
    eligible_count = 0
    operation_created = False
    validated_operation_id = operation_id
    try:
        validated_operation_id = _validate_operation_id(operation_id)
        if confirm is not True:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                "必须确认重试操作",
                details={"field": "confirm"},
            )
        unique = _dedupe(task_ids)
        if not unique:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                "task_ids 不能为空",
                details={"field": "task_ids"},
            )
        if len(unique) > RETRY_BATCH_LIMIT:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                f"一次最多重试 {RETRY_BATCH_LIMIT} 个任务",
                details={"field": "task_ids", "max": RETRY_BATCH_LIMIT},
            )
        container.rate_limiter.check_or_raise(
            f"retry:{identity.user_id or identity.username}",
            limit=1,
            window_seconds=RETRY_COOLDOWN_SECONDS,
            message="重试操作过于频繁，请稍后再试",
        )
        _replay(container, validated_operation_id)

        preflight = retry_preflight(container, unique)
        eligible_ids = [item["task_id"] for item in preflight["eligible"]]
        eligible_count = len(eligible_ids)
        for item in preflight["ineligible"]:
            reason = (
                "任务不存在"
                if item["reason"] == "TASK_NOT_FOUND"
                else "任务状态不允许重试"
            )
            failed_submissions.append(
                {"task_id": str(item["task_id"]), "reason": reason}
            )

        before_state = {
            "statuses": {
                str(item["task_id"]): str(item["current_status"])
                for item in preflight["eligible"]
            }
        }
        container.repos.operations.create_in_flight(
            validated_operation_id,
            action="failure.retry",
            request={"task_ids": unique, "operation_id": validated_operation_id},
            user_id=identity.user_id,
        )
        operation_created = True

        upstream_error: OpsError | None = None
        if eligible_ids:
            from ..api.deps import upstream_target

            target = upstream_target(container)
            client = container.upstream_client
            if client is None:
                raise OpsError(ErrorCode.UPSTREAM_UNREACHABLE, "上游服务未配置")
            for chunk in _chunks(eligible_ids, RETRY_BATCH_LIMIT):
                response = await client.retry(target, chunk)
                if response.error_code is not None or not response.ok:
                    upstream_error = _map_upstream_error(
                        response.error_code, response.error
                    )
                    failed_submissions.extend(
                        {
                            "task_id": task_id,
                            "reason": response.error or "上游服务拒绝重试",
                        }
                        for task_id in chunk
                    )
                    if not submitted:
                        raise upstream_error
                    continue
                submitted.extend(response.submitted_tasks)
                failed_submissions.extend(
                    {
                        "task_id": item.get("task_id", ""),
                        "reason": item.get("reason", "上游服务拒绝重试"),
                    }
                    for item in response.failed_submissions
                )
        if not submitted and eligible_ids and upstream_error is not None:
            raise upstream_error
        if not submitted:
            result = AuditResult.BLOCKED
            detail = {
                "submitted": 0,
                "failed": len(failed_submissions),
                "reason": "NO_ELIGIBLE_TASKS",
            }
        elif failed_submissions:
            result = AuditResult.PARTIAL
            detail = {"submitted": len(submitted), "failed": len(failed_submissions)}
        else:
            result = AuditResult.SUCCESS
            detail = {"submitted": len(submitted), "failed": 0}
        duration_ms = int((time.perf_counter() - started) * 1000)
        response_payload = {
            "operation_id": validated_operation_id,
            "submitted": submitted,
            "failed_submissions": failed_submissions,
            "audit_id": None,
            "duration_ms": duration_ms,
        }
        container.repos.operations.mark_done(
            validated_operation_id, response=response_payload
        )
        return response_payload
    except OpsError as exc:
        result = _audit_for_error(exc)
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
                action="failure.retry",
                target_type="task",
                target_ids=raw_ids[:RETRY_BATCH_LIMIT],
                params={
                    "operation_id": operation_id,
                    "count": len(unique),
                    "eligible": eligible_count,
                    "submitted": len(submitted),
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
            logger.exception("retry_audit_failed")
        if response_payload is not None:
            response_payload["audit_id"] = audit_id


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _dedupe(values: Sequence[str]) -> list[str]:
    seen: dict[str, None] = {}
    for value in values:
        text = str(value).strip()
        if text:
            seen.setdefault(text, None)
    return list(seen)


def _chunks(values: Sequence[str], size: int) -> list[Sequence[str]]:
    return [values[index : index + size] for index in range(0, len(values), size)]


def _int(value: Any, default: int = 0) -> int:
    if value is None or isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return source_iso(value)
    return str(value)


def failure_window_bounds(
    days: int,
    *,
    clock: SourceClock | None = None,
    reference_now: datetime | None = None,
) -> tuple[str, str | None]:
    """Source wall-clock window for ``/failures/summary``.

    Anchored to source ``db_now`` and left open at the top so failures created
    in the newest eight hours (CST wall time) are never sliced off.
    """
    from datetime import timedelta

    reference = (
        reference_now or (clock.db_now if clock is not None else None) or utc_now()
    )
    return source_iso(reference - timedelta(days=days)), None


__all__ = [
    "failure_summary",
    "failure_window_bounds",
    "list_failures",
    "normalize_error",
    "retry_failures",
    "retry_preflight",
]
