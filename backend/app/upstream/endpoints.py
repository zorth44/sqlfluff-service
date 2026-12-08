"""The fixed upstream endpoint allowlist (non-goal: no paths outside this file).

Only these public service endpoints may ever be called by the console:

===============================  ======  =====================================
Template                         Method  Purpose
===============================  ======  =====================================
``/api/v1/health``               GET     deep health poller
``/api/v1/jobs``                 GET     T0 job header (``?job_id=``)
``/api/v1/tasks``                GET     T0 task detail (``?task_id=``)
``/api/v1/tasks/result/lint``    GET     task lint result
``/api/v1/jobs/{id}/export/csv`` GET     canonical CSV export
``/api/v1/jobs/{id}/export/html/standalone``  GET  standalone HTML export
``/api/v1/jobs/{id}/cancel``     POST    compare-and-act cancel
``/api/v1/tasks/retry``          POST    chunked retry (≤100)
``/api/v1/sql/check``            POST    playground
===============================  ======  =====================================

Internal/hidden service routes (status mutation, pending queue, severity
backfill) are deliberately absent and must never be added here.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from urllib.parse import quote

HEALTH_PATH = "/api/v1/health"
JOB_DETAIL_PATH = "/api/v1/jobs"
TASK_DETAIL_PATH = "/api/v1/tasks"
TASK_LINT_PATH = "/api/v1/tasks/result/lint"
TASK_RETRY_PATH = "/api/v1/tasks/retry"
SQL_CHECK_PATH = "/api/v1/sql/check"
JOB_EXPORT_CSV_TEMPLATE = "/api/v1/jobs/{job_id}/export/csv"
JOB_EXPORT_HTML_TEMPLATE = "/api/v1/jobs/{job_id}/export/html/standalone"
JOB_CANCEL_TEMPLATE = "/api/v1/jobs/{job_id}/cancel"

_ALLOWED: dict[str, frozenset[str]] = {
    HEALTH_PATH: frozenset({"GET"}),
    JOB_DETAIL_PATH: frozenset({"GET"}),
    TASK_DETAIL_PATH: frozenset({"GET"}),
    TASK_LINT_PATH: frozenset({"GET"}),
    TASK_RETRY_PATH: frozenset({"POST"}),
    SQL_CHECK_PATH: frozenset({"POST"}),
    JOB_EXPORT_CSV_TEMPLATE: frozenset({"GET"}),
    JOB_EXPORT_HTML_TEMPLATE: frozenset({"GET"}),
    JOB_CANCEL_TEMPLATE: frozenset({"POST"}),
}

_PLACEHOLDER = re.compile(r"\{[a-z_]+\}")


def _template_regex(template: str) -> re.Pattern[str]:
    parts = _PLACEHOLDER.split(template)
    return re.compile("^" + "[^/]+".join(re.escape(part) for part in parts) + "$")


_STATIC_ALLOWED: dict[str, frozenset[str]] = {
    path: methods for path, methods in _ALLOWED.items() if "{" not in path
}
_TEMPLATE_ALLOWED: tuple[tuple[re.Pattern[str], str, frozenset[str]], ...] = tuple(
    (_template_regex(template), template, methods)
    for template, methods in _ALLOWED.items()
    if "{" in template
)

_UUID_PART = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
JOB_ID_RE = re.compile(rf"^job-{_UUID_PART}$")
TASK_ID_RE = re.compile(rf"^task-{_UUID_PART}$")

assert _STATIC_ALLOWED and _TEMPLATE_ALLOWED, "endpoint allowlist must not be empty"


class EndpointNotAllowedError(ValueError):
    """An upstream path/method outside the fixed allowlist was requested."""


def validate_job_id(job_id: str) -> str:
    candidate = (job_id or "").strip()
    if not JOB_ID_RE.match(candidate):
        raise ValueError(f"invalid job_id: {job_id!r}")
    return candidate


def validate_task_id(task_id: str) -> str:
    candidate = (task_id or "").strip()
    if not TASK_ID_RE.match(candidate):
        raise ValueError(f"invalid task_id: {task_id!r}")
    return candidate


def job_export_csv_path(job_id: str) -> str:
    return JOB_EXPORT_CSV_TEMPLATE.format(job_id=quote(validate_job_id(job_id), safe=""))


def job_export_html_path(job_id: str) -> str:
    return JOB_EXPORT_HTML_TEMPLATE.format(job_id=quote(validate_job_id(job_id), safe=""))


def job_cancel_path(job_id: str) -> str:
    return JOB_CANCEL_TEMPLATE.format(job_id=quote(validate_job_id(job_id), safe=""))


def is_allowed(method: str, path: str) -> bool:
    """True only for an exact static path or a template match."""
    clean_path = path.split("?", 1)[0]
    methods = _STATIC_ALLOWED.get(clean_path)
    if methods is not None:
        return method.upper() in methods
    for pattern, _template, template_methods in _TEMPLATE_ALLOWED:
        if pattern.match(clean_path):
            return method.upper() in template_methods
    return False


def template_for_path(path: str) -> str:
    """Map a concrete allowlisted path to its template for logging."""
    clean_path = path.split("?", 1)[0]
    if clean_path in _STATIC_ALLOWED:
        return clean_path
    for pattern, template, _methods in _TEMPLATE_ALLOWED:
        if pattern.match(clean_path):
            return template
    return clean_path


def ensure_allowed(method: str, path: str) -> None:
    if not is_allowed(method, path):
        raise EndpointNotAllowedError(f"upstream path not allowlisted: {method} {path}")


def allowed_endpoints() -> Mapping[str, frozenset[str]]:
    """Read-only view used by tests/diagnostics."""
    return dict(_ALLOWED)


__all__ = [
    "EndpointNotAllowedError",
    "HEALTH_PATH",
    "JOB_CANCEL_TEMPLATE",
    "JOB_DETAIL_PATH",
    "JOB_EXPORT_CSV_TEMPLATE",
    "JOB_EXPORT_HTML_TEMPLATE",
    "JOB_ID_RE",
    "SQL_CHECK_PATH",
    "TASK_DETAIL_PATH",
    "TASK_ID_RE",
    "TASK_LINT_PATH",
    "TASK_RETRY_PATH",
    "allowed_endpoints",
    "ensure_allowed",
    "is_allowed",
    "job_cancel_path",
    "job_export_csv_path",
    "job_export_html_path",
    "template_for_path",
    "validate_job_id",
    "validate_task_id",
]
