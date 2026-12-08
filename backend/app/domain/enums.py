"""Canonical enums shared by every backend stream.

Enum values (not the Python member names) are what cross the API and the DB.
Chinese labels live in :mod:`app.constants`; enums themselves are never
translated (Appendix A).
"""

from __future__ import annotations

from enum import StrEnum


class JobStatus(StrEnum):
    ACCEPTED = "ACCEPTED"
    EXPANDING = "EXPANDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    PARTIALLY_COMPLETED = "PARTIALLY_COMPLETED"
    FAILED = "FAILED"


class TaskStatus(StrEnum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    SUCCESS = "SUCCESS"
    FAILURE = "FAILURE"


class SubmissionType(StrEnum):
    SINGLE_FILE = "SINGLE_FILE"
    ZIP_ARCHIVE = "ZIP_ARCHIVE"


class Role(StrEnum):
    VIEWER = "viewer"
    OPERATOR = "operator"
    ADMIN = "admin"


class AuthSource(StrEnum):
    LOCAL = "local"
    PROXY = "proxy"


class AuthMode(StrEnum):
    LOCAL = "local"
    PROXY = "proxy"
    NONE = "none"


class FailureClass(StrEnum):
    PERMANENT = "PERMANENT"
    LEASE_LOST = "LEASE_LOST"
    TIMEOUT = "TIMEOUT"
    CANCELLED = "CANCELLED"
    SKIPPED_INVALID_SQL = "SKIPPED_INVALID_SQL"
    INFRA = "INFRA"
    UNKNOWN = "UNKNOWN"


class SeverityLevel(StrEnum):
    BLOCKER = "BLOCKER"
    CRITICAL = "CRITICAL"
    MAJOR = "MAJOR"
    MINOR = "MINOR"
    INFO = "INFO"
    UNKNOWN = "UNKNOWN"


class RuleMatch(StrEnum):
    EXACT = "exact"
    ALL = "all"
    ANSI = "ansi"


class FreshnessTier(StrEnum):
    T0 = "T0"
    T1 = "T1"
    T2 = "T2"
    T3 = "T3"


class HealthStatus(StrEnum):
    HEALTHY = "healthy"
    WARNING = "warning"
    UNHEALTHY = "unhealthy"
    UNREACHABLE = "unreachable"


class WorkerState(StrEnum):
    ACTIVE = "active"
    SILENT = "silent"
    DEAD = "dead"
    STOPPED = "stopped"


class AuditResult(StrEnum):
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILURE = "failure"
    BLOCKED = "blocked"
    ERROR = "error"


class OperationStatus(StrEnum):
    IN_FLIGHT = "in_flight"
    DONE = "done"
    FAILED = "failed"


class QueueLane(StrEnum):
    CLAIMABLE = "claimable"
    BACKOFF = "backoff"
    RUNNING = "running"
    EXPIRED_LEASE = "expired_lease"
    NULL_LEASE = "null_lease"


class Permission(StrEnum):
    READ_CORE = "read.core"
    READ_SQL_TEXT = "read.sql_text"
    MUTATE_JOB = "mutate.job"
    MUTATE_TASK = "mutate.task"
    TOOLS_PLAYGROUND = "tools.playground"
    ADMIN_INSTANCES = "admin.instances"
    ADMIN_USERS = "admin.users"
    ADMIN_AUDIT = "admin.audit"
    ADMIN_DIAGNOSTICS = "admin.diagnostics"
    ADMIN_SETTINGS = "admin.settings"


__all__ = [
    "AuditResult",
    "AuthMode",
    "AuthSource",
    "FailureClass",
    "FreshnessTier",
    "HealthStatus",
    "JobStatus",
    "OperationStatus",
    "Permission",
    "QueueLane",
    "Role",
    "RuleMatch",
    "SeverityLevel",
    "SubmissionType",
    "TaskStatus",
    "WorkerState",
]
