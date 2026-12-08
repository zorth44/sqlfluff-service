"""Single failure classifier (§1.5).  Ordered rules, first match wins."""

from __future__ import annotations

from ..constants import (
    CANCELLED_MARKER,
    DEFAULT_MAX_RETRIES,
    JOB_CANCELLED_MARKER,
    LEASE_EXPIRED_MARKER,
    MAX_RETRIES_MARKER,
    SKIP_INVALID_SQL_MARKER,
)
from .enums import FailureClass, TaskStatus

# Rule 5 — permanent markers (English matching is case-insensitive).
_PERMANENT_MARKERS: tuple[str, ...] = (
    "SQL file not found",
    "illegal dialect",
    "无效方言",
    "unsupported dialect",
    "不支持的方言",
)

# Rule 7 — infrastructure markers.
_INFRA_MARKERS: tuple[str, ...] = (
    "nfs",
    "database",
    "connection",
    "operationalerror",
    "oserror",
    "i/o",
)

_TIMEOUT_MARKERS: tuple[str, ...] = ("timeout", "timed out", "超时")


def _primary_message(error_message: str | None, last_error: str | None) -> str:
    """Classifier input: ``error_message`` when present, otherwise ``last_error``."""
    if error_message:
        return str(error_message)
    if last_error:
        return str(last_error)
    return ""


def _contains_any(haystack: str, markers: tuple[str, ...]) -> bool:
    lowered = haystack.lower()
    return any(marker.lower() in lowered for marker in markers)


def classify_failure(
    error_message: str | None,
    last_error: str | None = None,
    *,
    status: str | TaskStatus | None = None,
    attempt_count: int | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> FailureClass:
    """Classify one task/job failure for display and aggregation only.

    Classification never drives automatic action.  Rule order is part of the
    contract and is covered by a table test.
    """
    message = _primary_message(error_message, last_error)

    # 1. skipped invalid SQL
    if SKIP_INVALID_SQL_MARKER in message:
        return FailureClass.SKIPPED_INVALID_SQL

    # 2. cancelled
    if CANCELLED_MARKER in message:
        return FailureClass.CANCELLED

    # 3. lease lost ("lease" is case-insensitive)
    if LEASE_EXPIRED_MARKER in message or "lease" in message.lower():
        return FailureClass.LEASE_LOST

    # 4. retry budget exhausted
    if MAX_RETRIES_MARKER in message:
        return FailureClass.PERMANENT

    # 5. permanently invalid input
    if _contains_any(message, _PERMANENT_MARKERS):
        return FailureClass.PERMANENT

    # 6. timeout
    if _contains_any(message, _TIMEOUT_MARKERS):
        return FailureClass.TIMEOUT

    # 7. infrastructure
    if _contains_any(message, _INFRA_MARKERS):
        return FailureClass.INFRA

    # 8. FAILURE with attempts beyond the retry budget
    status_value = str(status.value if isinstance(status, TaskStatus) else status or "").upper()
    if (
        status_value == TaskStatus.FAILURE.value
        and attempt_count is not None
        and int(attempt_count) > int(max_retries)
    ):
        return FailureClass.PERMANENT

    # 9. otherwise
    return FailureClass.UNKNOWN


def classify_task_failure(
    error_message: str | None,
    last_error: str | None = None,
    *,
    status: str | TaskStatus | None = None,
    attempt_count: int | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> FailureClass:
    """Alias used by the poller/completion sync."""
    return classify_failure(
        error_message,
        last_error,
        status=status,
        attempt_count=attempt_count,
        max_retries=max_retries,
    )


def is_skipped_invalid(message: str | None) -> bool:
    return bool(message) and SKIP_INVALID_SQL_MARKER in str(message)


def is_cancelled_task(message: str | None) -> bool:
    return bool(message) and CANCELLED_MARKER in str(message)


def job_cancelled(error_message: str | None) -> bool:
    """Job-level cancellation: ``instr(error_message, 'Job已取消') > 0``."""
    return bool(error_message) and JOB_CANCELLED_MARKER in str(error_message)


__all__ = [
    "classify_failure",
    "classify_task_failure",
    "is_cancelled_task",
    "is_skipped_invalid",
    "job_cancelled",
]
