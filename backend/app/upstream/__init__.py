"""Upstream service clients and the fixed endpoint allowlist (§4.5, §5.7, §7.3)."""

from __future__ import annotations

from .base import (
    CancelResult,
    ExportResult,
    HealthResult,
    JobDetailResult,
    RetryResult,
    ServiceClient,
    SqlCheckResult,
    TargetRef,
    TaskDetailResult,
    TaskLintResult,
)
from .demo_client import DemoServiceClient
from .endpoints import (
    HEALTH_PATH,
    SQL_CHECK_PATH,
    TASK_LINT_PATH,
    TASK_RETRY_PATH,
    allowed_endpoints,
    is_allowed,
    job_cancel_path,
    job_export_csv_path,
    job_export_html_path,
    validate_job_id,
    validate_task_id,
)
from .http_client import HttpServiceClient
from .ssrf import PinnedTarget, SSRFError, TargetPolicy, validate_target_url

__all__ = [
    "HEALTH_PATH",
    "SQL_CHECK_PATH",
    "TASK_LINT_PATH",
    "TASK_RETRY_PATH",
    "CancelResult",
    "DemoServiceClient",
    "ExportResult",
    "HealthResult",
    "HttpServiceClient",
    "JobDetailResult",
    "PinnedTarget",
    "RetryResult",
    "SSRFError",
    "ServiceClient",
    "SqlCheckResult",
    "TargetPolicy",
    "TargetRef",
    "TaskDetailResult",
    "TaskLintResult",
    "allowed_endpoints",
    "is_allowed",
    "job_cancel_path",
    "job_export_csv_path",
    "job_export_html_path",
    "validate_job_id",
    "validate_target_url",
    "validate_task_id",
]
