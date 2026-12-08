"""Upstream service client protocol and typed results (§5.7, §7.3).

Both :class:`~app.upstream.http_client.HttpServiceClient` and
:class:`~app.upstream.demo_client.DemoServiceClient` implement this protocol, so
routes and services never know which transport is active.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from ..domain.health_parser import ParsedHealth
from ..domain.models import KnownIssue


@dataclass(frozen=True, slots=True)
class TargetRef:
    target_id: int | None
    name: str
    base_url: str
    tls_verify: bool = True
    ca_bundle_path: str | None = None

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> TargetRef:
        target_id = row.get("id", row.get("target_id"))
        return cls(
            target_id=int(target_id) if target_id is not None else None,
            name=str(row.get("name") or ""),
            base_url=str(row.get("base_url") or ""),
            tls_verify=bool(row.get("tls_verify", 1)),
            ca_bundle_path=(
                str(row["ca_bundle_path"]) if row.get("ca_bundle_path") else None
            ),
        )


@dataclass(frozen=True, slots=True)
class HealthResult:
    target: TargetRef
    http_status: int | None = None
    parsed: ParsedHealth | None = None
    response_ms: int | None = None
    error: str | None = None
    error_code: str | None = None

    @property
    def ok(self) -> bool:
        return self.parsed is not None and self.parsed.reachable

    @property
    def overall_status(self) -> str:
        return self.parsed.overall_status.value if self.parsed is not None else "unreachable"

    @property
    def checks(self) -> dict[str, Any]:
        return dict(self.parsed.checks) if self.parsed is not None else {}

    @property
    def known_issues(self) -> list[KnownIssue]:
        return list(self.parsed.known_issues) if self.parsed is not None else []


@dataclass(frozen=True, slots=True)
class JobDetailResult:
    job_id: str
    http_status: int | None = None
    payload: dict[str, Any] | None = None
    not_found: bool = False
    error: str | None = None
    error_code: str | None = None

    @property
    def ok(self) -> bool:
        return self.payload is not None and self.error_code is None


@dataclass(frozen=True, slots=True)
class TaskDetailResult:
    task_id: str
    http_status: int | None = None
    payload: dict[str, Any] | None = None
    not_found: bool = False
    error: str | None = None
    error_code: str | None = None

    @property
    def ok(self) -> bool:
        return self.payload is not None and self.error_code is None


@dataclass(frozen=True, slots=True)
class TaskLintResult:
    task_id: str
    http_status: int | None = None
    violations: list[dict[str, Any]] | None = None
    error: str | None = None
    error_code: str | None = None

    @property
    def ok(self) -> bool:
        return self.violations is not None and self.error_code is None


@dataclass(frozen=True, slots=True)
class ExportResult:
    job_id: str
    http_status: int | None = None
    content: bytes = b""
    content_type: str | None = None
    filename: str | None = None
    error: str | None = None
    error_code: str | None = None
    error_detail: Any = None
    too_large: bool = False

    @property
    def ok(self) -> bool:
        return self.error_code is None and bool(self.content)

    @property
    def is_json_error(self) -> bool:
        """The service returns HTTP 200 + JSON when HTML generation fails."""
        content_type = (self.content_type or "").lower()
        return "json" in content_type


@dataclass(frozen=True, slots=True)
class RetryResult:
    submitted_tasks: list[str] = field(default_factory=list)
    failed_submissions: list[dict[str, str]] = field(default_factory=list)
    http_status: int | None = None
    error: str | None = None
    error_code: str | None = None

    @property
    def ok(self) -> bool:
        return self.error_code is None


@dataclass(frozen=True, slots=True)
class CancelResult:
    job_id: str
    status: str | None = None
    cancelled_tasks: int = 0
    running_tasks: int = 0
    http_status: int | None = None
    error: str | None = None
    error_code: str | None = None
    conflict: bool = False
    not_found: bool = False

    @property
    def ok(self) -> bool:
        return self.error_code is None and self.status is not None


@dataclass(frozen=True, slots=True)
class SqlCheckResult:
    violations: list[dict[str, Any]] | None = None
    http_status: int | None = None
    elapsed_ms: int | None = None
    error: str | None = None
    error_code: str | None = None

    @property
    def ok(self) -> bool:
        return self.violations is not None and self.error_code is None


@runtime_checkable
class ServiceClient(Protocol):
    """Transport-neutral upstream surface."""

    async def health(self, target: TargetRef) -> HealthResult: ...

    async def job_detail(self, target: TargetRef, job_id: str) -> JobDetailResult: ...

    async def task_detail(self, target: TargetRef, task_id: str) -> TaskDetailResult: ...

    async def task_lint(self, target: TargetRef, task_id: str) -> TaskLintResult: ...

    async def export_csv(self, target: TargetRef, job_id: str) -> ExportResult: ...

    async def export_html(self, target: TargetRef, job_id: str) -> ExportResult: ...

    async def retry(
        self, target: TargetRef, task_ids: Sequence[str]
    ) -> RetryResult: ...

    async def cancel(self, target: TargetRef, job_id: str) -> CancelResult: ...

    async def sql_check(
        self, target: TargetRef, sql_content: str, dialect: str
    ) -> SqlCheckResult: ...

    async def aclose(self) -> None: ...


__all__ = [
    "CancelResult",
    "ExportResult",
    "HealthResult",
    "JobDetailResult",
    "RetryResult",
    "ServiceClient",
    "SqlCheckResult",
    "TargetRef",
    "TaskDetailResult",
    "TaskLintResult",
]
