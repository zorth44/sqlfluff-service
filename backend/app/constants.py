"""Shared constants: limits, markers, canonical ordering and Chinese labels.

This module is the single backend source for the Appendix A label map.  The
frontend keeps the same strings in ``frontend/src/i18n/zh-CN.ts`` (I12).
"""

from __future__ import annotations

from .domain.enums import (
    AuditResult,
    AuthMode,
    FailureClass,
    FreshnessTier,
    HealthStatus,
    JobStatus,
    Permission,
    QueueLane,
    Role,
    SeverityLevel,
    SubmissionType,
    TaskStatus,
    WorkerState,
)

# --- timestamp formats -----------------------------------------------------
CONSOLE_TS_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"
SOURCE_TS_FORMAT = "%Y-%m-%dT%H:%M:%S.%f"

# --- query budget constants (§5.3) ----------------------------------------
SOURCE_POOL_SIZE = 3
SOURCE_MAX_EXECUTION_MS = 2000
SOURCE_STATEMENT_TIMEOUT_S = 3
REQUEST_DEADLINE_S = 5
MAX_IN_LIST = 200
PAGE_SIZE_MAX = 100
AGG_ROW_CAP = 1000
EXPORT_ROW_CAP = 50000
DEFAULT_WINDOW_DAYS = 7
MAX_WINDOW_DAYS = 31
LANE_SAMPLE_LIMIT = 50
IN_PROGRESS_SCAN_LIMIT = 500
INTEGRITY_SAMPLE_LIMIT = 20
SLOW_QUERY_THRESHOLD_MS = 500

# --- auth / mutation limits (§4.6) ---------------------------------------
LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 15 * 60
RETRY_BATCH_LIMIT = 100
RETRY_COOLDOWN_SECONDS = 10
CANCEL_RATE_LIMIT = 5
CANCEL_RATE_WINDOW_SECONDS = 60
PLAYGROUND_RATE_LIMIT = 10
PLAYGROUND_RATE_WINDOW_SECONDS = 60
PLAYGROUND_MAX_BYTES = 1024 * 1024
PASSWORD_MIN_LENGTH = 8

# --- failure classifier markers (§1.5) -----------------------------------
SKIP_INVALID_SQL_MARKER = "跳过无效的SQL文件"
JOB_CANCELLED_MARKER = "Job已取消"
CANCELLED_MARKER = "任务已取消"
LEASE_EXPIRED_MARKER = "租约过期"
MAX_RETRIES_MARKER = "超过最大重试次数"
DEFAULT_MAX_RETRIES = 3

# --- audit hash chain (§3) ------------------------------------------------
GENESIS_HASH = "0" * 64

# --- status groups --------------------------------------------------------
TERMINAL_JOB_STATUSES: frozenset[JobStatus] = frozenset(
    {JobStatus.COMPLETED, JobStatus.PARTIALLY_COMPLETED, JobStatus.FAILED}
)
ACTIVE_JOB_STATUSES: frozenset[JobStatus] = frozenset(
    {JobStatus.ACCEPTED, JobStatus.EXPANDING, JobStatus.PROCESSING}
)
TERMINAL_TASK_STATUSES: frozenset[TaskStatus] = frozenset({TaskStatus.SUCCESS, TaskStatus.FAILURE})

# --- permissions (§4.2) ---------------------------------------------------
ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.VIEWER: frozenset({Permission.READ_CORE}),
    Role.OPERATOR: frozenset(
        {
            Permission.READ_CORE,
            Permission.READ_SQL_TEXT,
            Permission.MUTATE_JOB,
            Permission.MUTATE_TASK,
            Permission.TOOLS_PLAYGROUND,
        }
    ),
    Role.ADMIN: frozenset(Permission),
}


def has_permission(role: Role | str, permission: Permission | str) -> bool:
    """RBAC check used by ``require_perm``; admin implicitly has everything."""
    try:
        role_enum = Role(role)
    except ValueError:
        return False
    try:
        permission_enum = Permission(permission)
    except ValueError:
        return False
    return permission_enum in ROLE_PERMISSIONS[role_enum]


# --- Chinese labels (Appendix A) -----------------------------------------
JOB_STATUS_LABELS: dict[JobStatus, str] = {
    JobStatus.ACCEPTED: "已受理",
    JobStatus.EXPANDING: "展开中",
    JobStatus.PROCESSING: "处理中",
    JobStatus.COMPLETED: "已完成",
    JobStatus.PARTIALLY_COMPLETED: "部分完成",
    JobStatus.FAILED: "失败",
}

TASK_STATUS_LABELS: dict[TaskStatus, str] = {
    TaskStatus.PENDING: "待处理",
    TaskStatus.IN_PROGRESS: "执行中",
    TaskStatus.SUCCESS: "成功",
    TaskStatus.FAILURE: "失败",
}

SUBMISSION_TYPE_LABELS: dict[SubmissionType, str] = {
    SubmissionType.SINGLE_FILE: "单文件",
    SubmissionType.ZIP_ARCHIVE: "ZIP 压缩包",
}

SEVERITY_LABELS: dict[str, str] = {
    "BLOCKER": "阻断",
    "CRITICAL": "严重",
    "MAJOR": "重要",
    "MINOR": "次要",
    "INFO": "提示",
    "UNKNOWN": "未分级",
}

FAILURE_CLASS_LABELS: dict[FailureClass, str] = {
    FailureClass.PERMANENT: "永久失败",
    FailureClass.LEASE_LOST: "租约丢失",
    FailureClass.TIMEOUT: "超时",
    FailureClass.CANCELLED: "已取消",
    FailureClass.SKIPPED_INVALID_SQL: "跳过无效 SQL",
    FailureClass.INFRA: "基础设施异常",
    FailureClass.UNKNOWN: "未知",
}

LANE_LABELS: dict[QueueLane, str] = {
    QueueLane.CLAIMABLE: "可领取",
    QueueLane.BACKOFF: "退避中",
    QueueLane.RUNNING: "执行中",
    QueueLane.EXPIRED_LEASE: "租约过期",
    QueueLane.NULL_LEASE: "不可回收",
}

ROLE_LABELS: dict[Role, str] = {
    Role.VIEWER: "查看者",
    Role.OPERATOR: "操作员",
    Role.ADMIN: "管理员",
}

AUTH_MODE_LABELS: dict[AuthMode, str] = {
    AuthMode.LOCAL: "本地登录",
    AuthMode.PROXY: "代理认证",
    AuthMode.NONE: "无认证（不安全）",
}

HEALTH_STATUS_LABELS: dict[HealthStatus, str] = {
    HealthStatus.HEALTHY: "正常",
    HealthStatus.WARNING: "告警",
    HealthStatus.UNHEALTHY: "异常",
    HealthStatus.UNREACHABLE: "不可达",
}

WORKER_STATE_LABELS: dict[WorkerState, str] = {
    WorkerState.ACTIVE: "活跃",
    WorkerState.SILENT: "静默",
    WorkerState.DEAD: "失联",
    WorkerState.STOPPED: "已停止",
}

AUDIT_RESULT_LABELS: dict[AuditResult, str] = {
    AuditResult.SUCCESS: "成功",
    AuditResult.PARTIAL: "部分成功",
    AuditResult.FAILURE: "失败",
    AuditResult.BLOCKED: "被阻止",
    AuditResult.ERROR: "错误",
}

FRESHNESS_TIER_LABELS: dict[FreshnessTier, str] = {
    FreshnessTier.T0: "T0 实时",
    FreshnessTier.T1: "T1 延迟",
    FreshnessTier.T2: "T2 5 分钟",
    FreshnessTier.T3: "T3 按需",
}

# KPI canonical severity order: BLOCKER > CRITICAL > MAJOR > MINOR > INFO > UNKNOWN.
SEVERITY_ORDER: tuple[str, ...] = ("BLOCKER", "CRITICAL", "MAJOR", "MINOR", "INFO", "UNKNOWN")


__all__ = [
    "ACTIVE_JOB_STATUSES",
    "AGG_ROW_CAP",
    "AUDIT_RESULT_LABELS",
    "AUTH_MODE_LABELS",
    "AuditResult",
    "AuthMode",
    "CANCELLED_MARKER",
    "CANCEL_RATE_LIMIT",
    "CANCEL_RATE_WINDOW_SECONDS",
    "CONSOLE_TS_FORMAT",
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_WINDOW_DAYS",
    "EXPORT_ROW_CAP",
    "FAILURE_CLASS_LABELS",
    "FRESHNESS_TIER_LABELS",
    "FailureClass",
    "FreshnessTier",
    "GENESIS_HASH",
    "HEALTH_STATUS_LABELS",
    "HealthStatus",
    "IN_PROGRESS_SCAN_LIMIT",
    "INTEGRITY_SAMPLE_LIMIT",
    "JOB_CANCELLED_MARKER",
    "JOB_STATUS_LABELS",
    "JobStatus",
    "LANE_LABELS",
    "LANE_SAMPLE_LIMIT",
    "LEASE_EXPIRED_MARKER",
    "LOGIN_MAX_FAILURES",
    "LOGIN_WINDOW_SECONDS",
    "MAX_IN_LIST",
    "MAX_RETRIES_MARKER",
    "MAX_WINDOW_DAYS",
    "PAGE_SIZE_MAX",
    "PASSWORD_MIN_LENGTH",
    "PLAYGROUND_MAX_BYTES",
    "PLAYGROUND_RATE_LIMIT",
    "PLAYGROUND_RATE_WINDOW_SECONDS",
    "Permission",
    "QueueLane",
    "REQUEST_DEADLINE_S",
    "RETRY_BATCH_LIMIT",
    "RETRY_COOLDOWN_SECONDS",
    "ROLE_LABELS",
    "ROLE_PERMISSIONS",
    "Role",
    "SEVERITY_LABELS",
    "SEVERITY_ORDER",
    "SKIP_INVALID_SQL_MARKER",
    "SLOW_QUERY_THRESHOLD_MS",
    "SOURCE_MAX_EXECUTION_MS",
    "SOURCE_POOL_SIZE",
    "SOURCE_STATEMENT_TIMEOUT_S",
    "SOURCE_TS_FORMAT",
    "SUBMISSION_TYPE_LABELS",
    "SeverityLevel",
    "SubmissionType",
    "TASK_STATUS_LABELS",
    "TERMINAL_JOB_STATUSES",
    "TERMINAL_TASK_STATUSES",
    "TaskStatus",
    "WORKER_STATE_LABELS",
    "WorkerState",
    "has_permission",
]
