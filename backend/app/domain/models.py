"""Pydantic DTOs (exact field names from §4.4).  Shared contract — frozen after Stream A."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

from ..clock import console_iso
from .enums import JobStatus, TaskStatus


def _serialize_utc_datetime(value: datetime) -> str:
    return console_iso(value)


UtcDatetime = Annotated[
    datetime,
    PlainSerializer(_serialize_utc_datetime, return_type=str, when_used="json"),
]


class OpsModel(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class Freshness(OpsModel):
    tier: Literal["T0", "T1", "T2", "T3"]
    lag_seconds: int = Field(ge=0)
    as_of: UtcDatetime


class TaskCounts(OpsModel):
    total: int = 0
    pending: int = 0
    in_progress: int = 0
    success: int = 0
    failure: int = 0
    skipped_invalid: int = 0
    clean: int = 0


class SeverityCounts(OpsModel):
    info: int = 0
    minor: int = 0
    major: int = 0
    blocker: int = 0
    critical: int = 0
    unknown: int = 0
    blocking: int = 0
    appealed: int = 0
    unmapped: int = 0


class StuckInfo(OpsModel):
    kind: Literal[
        "expansion_lease_expired",
        "expansion_lease_null",
        "finalizing",
        "accepted_too_long",
    ]
    since: UtcDatetime | None = None
    detail: str


class TimelinePhase(OpsModel):
    phase: Literal["ACCEPTED", "EXPANDING", "PROCESSING", "FINALIZING", "TERMINAL"]
    started_at: UtcDatetime | None = None
    ended_at: UtcDatetime | None = None
    duration_ms: int | None = None
    inferred: bool = False


class ExpansionInfo(OpsModel):
    lease_expires_at: UtcDatetime | None = None
    started_at: UtcDatetime | None = None
    lease_remaining_s: int | None = None
    expired: bool = False
    null_lease: bool = False


class JobSummary(OpsModel):
    job_id: str
    status: JobStatus
    submission_type: str
    dialect: str
    user_id: str
    product_name: str
    boc_batch_number: str | None = None
    boc_task_number: str | None = None
    src_created_at: UtcDatetime
    src_updated_at: UtcDatetime
    created_age_s: int
    tasks: TaskCounts
    severity: SeverityCounts
    sql_lines: int
    files_with_violations: int
    failure_class: str | None = None
    cancelled: bool = False
    is_terminal: bool = False
    finalizing: bool = False
    finalizing_for_s: int | None = None
    stuck: StuckInfo | None = None


class JobDetail(OpsModel):
    job: JobSummary
    source_path: str
    rules: list[str] | None = None
    error_message: str | None = None
    expansion: ExpansionInfo
    timeline: list[TimelinePhase] = Field(default_factory=list)
    freshness: Freshness


class TaskSummary(OpsModel):
    task_id: str
    job_id: str
    status: TaskStatus
    file_name: str | None = None
    sql_lines: int | None = None
    total_violations: int | None = None
    severity: SeverityCounts | None = None
    attempt_count: int = 0
    retry_count: int = 0
    failure_class: str | None = None
    error_message: str | None = None
    last_error: str | None = None
    src_created_at: UtcDatetime
    started_at: UtcDatetime | None = None
    finished_at: UtcDatetime | None = None
    src_updated_at: UtcDatetime | None = None
    queue_wait_ms: int | None = None
    processing_ms: int | None = None
    worker_id: str | None = None
    lease_remaining_s: int | None = None
    next_attempt_in_s: int | None = None


class ViolationItem(OpsModel):
    violation_id: int
    task_id: str
    rule_code: str
    rule_name: str | None = None
    severity: str | None = None
    severity_level: str | None = None
    line_no: int | None = None
    line_pos: int | None = None
    description: str | None = None
    sql_line: str | None = None
    fixable: bool = False
    is_appealed: bool = False
    support: str | None = None


class TaskRef(OpsModel):
    task_id: str
    job_id: str
    status: TaskStatus
    file_name: str | None = None
    worker_id: str | None = None
    claimed_at: UtcDatetime | None = None
    lease_remaining_s: int | None = None


class WorkerInfo(OpsModel):
    worker_id: str
    hostname: str
    pid: int
    status: str
    state: Literal["active", "silent", "dead", "stopped"]
    heartbeat_age_s: int
    current_task_count: int
    tasks: list[TaskRef] = Field(default_factory=list)
    version: str | None = None


class QueueSummary(OpsModel):
    as_of: UtcDatetime
    db_now: UtcDatetime
    pending_total: int
    claimable: int
    backoff: int
    running: int
    expired_lease: int
    null_lease: int
    oldest_pending_created_at: UtcDatetime | None = None
    oldest_pending_age_s: int | None = None
    claim_rate_60s: float
    degraded: bool = False


class KnownIssue(OpsModel):
    check: str
    note: str


class InstanceHealth(OpsModel):
    target_id: int
    name: str
    base_url: str
    enabled: bool
    reachable: bool
    http_status: int | None = None
    response_ms: int | None = None
    overall_status: Literal["healthy", "warning", "unhealthy", "unreachable"]
    service_version: str | None = None
    environment: str | None = None
    checks: dict[str, Any] = Field(default_factory=dict)
    known_issues: list[KnownIssue] = Field(default_factory=list)
    checked_at: UtcDatetime
    error: str | None = None


__all__ = [
    "ExpansionInfo",
    "Freshness",
    "InstanceHealth",
    "JobDetail",
    "JobSummary",
    "KnownIssue",
    "OpsModel",
    "QueueSummary",
    "SeverityCounts",
    "StuckInfo",
    "TaskCounts",
    "TaskRef",
    "TaskSummary",
    "TimelinePhase",
    "UtcDatetime",
    "ViolationItem",
    "WorkerInfo",
]
