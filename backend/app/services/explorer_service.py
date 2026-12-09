"""Super Query Workbench: cross-job search, violation search and read-only SQL.

Three layers protect the read-only console:

1. :func:`app.source.guard.ensure_single_read_statement` rejects anything that
   is not exactly one ``SELECT`` / ``WITH`` / ``SHOW`` / ``EXPLAIN`` statement
   and refuses DDL/DML keywords outside string literals;
2. the source engine keeps its SELECT-only cursor guard and read-only session;
3. execution enforces a row cap and a 5 s statement deadline (MySQL hint /
   SQLite progress handler).

Viewers without ``read.sql_text`` still see result shapes, but ``sql_line`` and
``support`` columns are nulled (the query text itself stays in history for
operators/admins).
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Iterator, Mapping
from datetime import date, datetime, timedelta
from datetime import time as dt_time
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from ..clock import source_iso, utc_now
from ..constants import EXPORT_ROW_CAP
from ..domain.csv_export import iter_csv_chunks
from ..errors import ErrorCode, OpsError
from ..logging import redact
from ..source.budget import (
    CircuitOpenError,
    SourceBudgetExceededError,
    SourceError,
    SourceQueryError,
    SourceTimeoutError,
    SourceUnavailableError,
)
from ..source.dialect import DIALECT_MYSQL, DIALECT_NONE, DIALECT_SQLITE, dialect_name
from ..source.guard import SourceWriteAttempt, ensure_single_read_statement
from ..source.schema import linting_violations
from ..store.models import read_model_jobs, read_model_tasks
from ..store.repos import Repos

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..api.deps import AppContainer

READONLY_MAX_ROWS = 500
EXPORT_MAX_ROWS = 5000
STATEMENT_TIMEOUT_MS = 5000
MAX_VIOLATION_JOBS = 200
SQL_TEXT_COLUMNS: tuple[str, ...] = ("sql_line", "support")

TASK_CSV_COLUMNS: tuple[str, ...] = (
    "task_id",
    "job_id",
    "file_name",
    "status",
    "failure_class",
    "total_violations",
    "sev_blocker",
    "sev_critical",
    "sev_major",
    "sql_lines",
    "job_status",
    "product_name",
    "user_id",
    "dialect",
    "boc_batch_number",
    "error_message",
    "updated_at",
)

VIOLATION_CSV_COLUMNS: tuple[str, ...] = (
    "id",
    "job_id",
    "task_id",
    "rule_code",
    "rule_name",
    "severity_level",
    "line_no",
    "line_pos",
    "description",
    "fixable",
    "is_appealed",
    "sql_line",
    "support",
    "created_at",
)

_TASK_SORTS: dict[str, Any] = {
    "updated_at": sa.func.coalesce(
        read_model_tasks.c.src_updated_at, read_model_tasks.c.last_synced_at
    ),
    "created_at": read_model_tasks.c.src_created_at,
    "violations": sa.func.coalesce(read_model_tasks.c.total_violations, 0),
    "blocking": sa.func.coalesce(read_model_tasks.c.sev_blocker, 0)
    + sa.func.coalesce(read_model_tasks.c.sev_critical, 0),
    "sql_lines": sa.func.coalesce(read_model_tasks.c.sql_lines, 0),
    "file_name": read_model_tasks.c.file_name,
    "task_id": read_model_tasks.c.task_id,
}
_TASK_SORT_KEYS = frozenset(_TASK_SORTS)
_TIMEOUT_MARKERS = ("timeout", "timed out", "interrupted", "max_execution_time", "超时")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _like(column: sa.ColumnElement[Any], text: str) -> sa.ColumnElement[bool]:
    return column.like(f"%{_escape_like(text)}%", escape="\\")


def _window_start(days: int, reference_now: datetime | None = None) -> str:
    # Read-model timestamps are source wall times (no ``Z``).
    reference = reference_now or utc_now()
    return source_iso(reference.replace(microsecond=0) - timedelta(days=max(1, days)))


def _serialize_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (date, dt_time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
        text = raw.decode("utf-8", errors="replace")
        return text[:256] + ("..." if len(text) > 256 else "")
    return str(value)


def _serialize_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return {str(key): _serialize_value(value) for key, value in row.items()}


def _mask_rows(
    rows: list[dict[str, Any]], *, can_read_sql_text: bool
) -> tuple[list[dict[str, Any]], bool]:
    if can_read_sql_text:
        return rows, False
    masked = False
    output: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        for column in list(item):
            if column.lower() in SQL_TEXT_COLUMNS:
                item[column] = None
                masked = True
        output.append(item)
    return output, masked


def _source_ops_error(exc: SourceError) -> OpsError:
    if isinstance(exc, SourceTimeoutError):
        return OpsError(ErrorCode.SOURCE_TIMEOUT, details={"reason": str(exc)[:500]})
    if isinstance(exc, SourceBudgetExceededError):
        return OpsError(ErrorCode.SOURCE_BUDGET_EXCEEDED, details={"reason": str(exc)[:500]})
    if isinstance(exc, (SourceUnavailableError, CircuitOpenError)):
        return OpsError(
            ErrorCode.DEGRADED_READ_MODEL_ONLY, details={"reason": str(exc)[:500]}
        )
    if isinstance(exc, SourceQueryError):
        return OpsError(ErrorCode.SOURCE_UNAVAILABLE, details={"reason": str(exc)[:500]})
    return OpsError(ErrorCode.SOURCE_UNAVAILABLE, details={"reason": str(exc)[:500]})


def _is_timeout_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(marker in text for marker in _TIMEOUT_MARKERS)


# ---------------------------------------------------------------------------
# SQL templates (portable across MySQL 8 and SQLite)
# ---------------------------------------------------------------------------
SQL_TEMPLATES: tuple[dict[str, str], ...] = (
    {
        "id": "queue-pending-by-job",
        "title": "待处理任务按 Job 汇总",
        "category": "队列排障",
        "description": "定位积压最严重的 Job，按待处理任务数倒序排列。",
        "sql": """SELECT job_id,
       COUNT(*) AS pending_tasks,
       MIN(created_at) AS oldest_created_at
FROM linting_tasks
WHERE status = 'PENDING'
GROUP BY job_id
ORDER BY pending_tasks DESC
LIMIT 100""",
    },
    {
        "id": "queue-claimable-backlog",
        "title": "可领取任务积压分布",
        "category": "队列排障",
        "description": "按 next_attempt_at 分桶查看 PENDING 任务的领取时间分布。",
        "sql": """SELECT next_attempt_at,
       COUNT(*) AS task_count,
       MIN(created_at) AS oldest_created_at
FROM linting_tasks
WHERE status = 'PENDING'
GROUP BY next_attempt_at
ORDER BY next_attempt_at ASC
LIMIT 100""",
    },
    {
        "id": "queue-stale-in-progress",
        "title": "长时间未更新的执行中任务",
        "category": "队列排障",
        "description": "按 updated_at 升序找出最久没有心跳的执行中任务。",
        "sql": """SELECT task_id,
       job_id,
       source_file_path,
       claim_id,
       started_at,
       updated_at,
       attempt_count
FROM linting_tasks
WHERE status = 'IN_PROGRESS'
ORDER BY updated_at ASC
LIMIT 100""",
    },
    {
        "id": "lease-null-tasks",
        "title": "租约缺失的执行中任务",
        "category": "租约异常",
        "description": "lease_expires_at 为空的 IN_PROGRESS 任务不可被回收。",
        "sql": """SELECT task_id,
       job_id,
       claim_id,
       started_at,
       updated_at,
       attempt_count
FROM linting_tasks
WHERE status = 'IN_PROGRESS'
  AND lease_expires_at IS NULL
ORDER BY created_at ASC
LIMIT 100""",
    },
    {
        "id": "lease-expiry-scan",
        "title": "最早到期的租约",
        "category": "租约异常",
        "description": "按 lease_expires_at 升序检查即将或已经过期的租约。",
        "sql": """SELECT task_id,
       job_id,
       claim_id,
       lease_expires_at,
       status
FROM linting_tasks
WHERE status = 'IN_PROGRESS'
  AND lease_expires_at IS NOT NULL
ORDER BY lease_expires_at ASC
LIMIT 100""",
    },
    {
        "id": "lease-stuck-expansion",
        "title": "卡住的展开任务",
        "category": "租约异常",
        "description": "列出仍处于 EXPANDING 的 Job 及其展开租约时间。",
        "sql": """SELECT job_id,
       status,
       expansion_started_at,
       expansion_lease_expires_at,
       created_at,
       updated_at
FROM linting_jobs
WHERE status = 'EXPANDING'
ORDER BY expansion_lease_expires_at ASC
LIMIT 100""",
    },
    {
        "id": "violation-top-rules",
        "title": "规则命中 Top 20",
        "category": "违规分析",
        "description": "按命中次数排序的高频规则，附带覆盖文件数。",
        "sql": """SELECT rule_code,
       MAX(rule_name) AS rule_name,
       MAX(severity_level) AS severity_level,
       COUNT(*) AS hits,
       COUNT(DISTINCT task_id) AS files
FROM linting_violations
GROUP BY rule_code
ORDER BY hits DESC
LIMIT 20""",
    },
    {
        "id": "violation-severity-matrix",
        "title": "任务严重级别矩阵",
        "category": "违规分析",
        "description": "按任务查看 BLOCKER/CRITICAL/MAJOR 等严重级别分布。",
        "sql": """SELECT task_id,
       job_id,
       COALESCE(severity_blocker, 0) AS blocker,
       COALESCE(severity_critical, 0) AS critical,
       COALESCE(severity_major, 0) AS major,
       COALESCE(severity_minor, 0) AS minor,
       COALESCE(severity_info, 0) AS info
FROM linting_tasks
WHERE status = 'SUCCESS'
ORDER BY COALESCE(severity_blocker, 0) + COALESCE(severity_critical, 0) DESC
LIMIT 100""",
    },
    {
        "id": "violation-hot-files",
        "title": "违规最多的文件",
        "category": "违规分析",
        "description": "按总违规数排序，快速定位问题最集中的 SQL 文件。",
        "sql": """SELECT task_id,
       job_id,
       source_file_path,
       total_violations,
       severity_blocker,
       severity_critical,
       severity_major,
       status
FROM linting_tasks
WHERE total_violations IS NOT NULL
  AND total_violations > 0
ORDER BY total_violations DESC
LIMIT 100""",
    },
    {
        "id": "perf-largest-files",
        "title": "代码行数最大的文件",
        "category": "效能与热点",
        "description": "大文件通常是慢任务与超时的主要来源，按 sql_lines 排序。",
        "sql": """SELECT task_id,
       job_id,
       source_file_path,
       sql_lines,
       status
FROM linting_tasks
ORDER BY sql_lines DESC
LIMIT 100""",
    },
    {
        "id": "perf-retry-hotspots",
        "title": "重试热点任务",
        "category": "效能与热点",
        "description": "重试次数最多的任务，优先排查不稳定规则或基础设施问题。",
        "sql": """SELECT task_id,
       job_id,
       status,
       retry_count,
       attempt_count,
       error_message,
       updated_at
FROM linting_tasks
WHERE retry_count > 0
ORDER BY retry_count DESC
LIMIT 100""",
    },
    {
        "id": "worker-load",
        "title": "Worker 负载与心跳",
        "category": "Worker与规则",
        "description": "查看各 Worker 当前任务数、累计处理量与最近心跳时间。",
        "sql": """SELECT worker_id,
       hostname,
       status,
       current_task_count,
       total_tasks_processed,
       heartbeat_at,
       started_at
FROM worker_registry
ORDER BY current_task_count DESC, total_tasks_processed DESC
LIMIT 50""",
    },
)

TEMPLATE_CATEGORIES: tuple[str, ...] = (
    "队列排障",
    "租约异常",
    "违规分析",
    "效能与热点",
    "Worker与规则",
)


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------
class ExplorerService:
    def __init__(self, repos: Repos) -> None:
        self._repos = repos

    # --- task search ------------------------------------------------------
    def _task_query(
        self,
        *,
        text: str | None = None,
        status: str | None = None,
        failure_class: str | None = None,
        product_name: str | None = None,
        user_id: str | None = None,
        dialect: str | None = None,
        boc_batch_number: str | None = None,
        min_violations: int = 0,
        only_blocking: bool = False,
        window_days: int = 7,
        reference_now: datetime | None = None,
    ) -> tuple[Any, list[sa.ColumnElement[bool]]]:
        join = read_model_tasks.join(
            read_model_jobs, read_model_tasks.c.job_id == read_model_jobs.c.job_id
        )
        task = read_model_tasks
        job = read_model_jobs
        conditions: list[sa.ColumnElement[bool]] = [
            job.c.src_created_at >= _window_start(
                window_days, reference_now=reference_now
            )
        ]
        if status:
            conditions.append(task.c.status == status)
        if failure_class:
            conditions.append(task.c.failure_class == failure_class)
        if product_name:
            conditions.append(job.c.product_name == product_name)
        if user_id:
            conditions.append(job.c.user_id == user_id)
        if dialect:
            conditions.append(job.c.dialect == dialect)
        if boc_batch_number:
            conditions.append(job.c.boc_batch_number == boc_batch_number)
        if min_violations > 0:
            conditions.append(
                sa.func.coalesce(task.c.total_violations, 0) >= int(min_violations)
            )
        if only_blocking:
            conditions.append(
                sa.func.coalesce(task.c.sev_blocker, 0)
                + sa.func.coalesce(task.c.sev_critical, 0)
                > 0
            )
        if text:
            conditions.append(
                sa.or_(
                    _like(task.c.task_id, text),
                    _like(task.c.job_id, text),
                    _like(task.c.file_name, text),
                    _like(task.c.error_message, text),
                    _like(task.c.last_error, text),
                    _like(job.c.error_message, text),
                )
            )
        return join, conditions

    @staticmethod
    def _task_select(join: Any) -> sa.Select[Any]:
        task = read_model_tasks
        job = read_model_jobs
        return sa.select(
            task,
            job.c.status.label("job_status"),
            job.c.product_name,
            job.c.user_id,
            job.c.dialect,
            job.c.boc_batch_number,
            job.c.src_created_at.label("job_created_at"),
            job.c.error_message.label("job_error_message"),
        ).select_from(join)

    def search_tasks(
        self,
        *,
        text: str | None = None,
        status: str | None = None,
        failure_class: str | None = None,
        product_name: str | None = None,
        user_id: str | None = None,
        dialect: str | None = None,
        boc_batch_number: str | None = None,
        min_violations: int = 0,
        only_blocking: bool = False,
        window_days: int = 7,
        sort: str = "updated_at",
        order: str = "desc",
        page: int = 1,
        page_size: int = 50,
        reference_now: datetime | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        if sort not in _TASK_SORT_KEYS:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                "sort 不受支持",
                details={"field": "sort", "allowed": sorted(_TASK_SORT_KEYS)},
            )
        join, conditions = self._task_query(
            text=text,
            status=status,
            failure_class=failure_class,
            product_name=product_name,
            user_id=user_id,
            dialect=dialect,
            boc_batch_number=boc_batch_number,
            min_violations=min_violations,
            only_blocking=only_blocking,
            window_days=window_days,
            reference_now=reference_now,
        )
        sort_column = _TASK_SORTS[sort]
        order_clause = (
            sort_column.desc().nulls_last()
            if order.lower() != "asc"
            else sort_column.asc().nulls_last()
        )
        stmt = (
            self._task_select(join)
            .where(*conditions)
            .order_by(order_clause, read_model_tasks.c.task_id.asc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        count_stmt = sa.select(sa.func.count()).select_from(join).where(*conditions)
        with self._repos.read_model.engine.connect() as conn:
            total = int(conn.execute(count_stmt).scalar_one())
            rows = [dict(row._mapping) for row in conn.execute(stmt)]
        return rows, total

    def export_tasks_csv(
        self, *, can_read_sql_text: bool = True, **filters: Any
    ) -> Iterator[str]:
        join, conditions = self._task_query(
            text=filters.get("text"),
            status=filters.get("status"),
            failure_class=filters.get("failure_class"),
            product_name=filters.get("product_name"),
            user_id=filters.get("user_id"),
            dialect=filters.get("dialect"),
            boc_batch_number=filters.get("boc_batch_number"),
            min_violations=int(filters.get("min_violations") or 0),
            only_blocking=bool(filters.get("only_blocking")),
            window_days=int(filters.get("window_days") or 7),
            reference_now=filters.get("reference_now"),
        )
        stmt = (
            self._task_select(join)
            .where(*conditions)
            .order_by(
                read_model_tasks.c.src_updated_at.desc().nulls_last(),
                read_model_tasks.c.task_id.asc(),
            )
            .limit(EXPORT_ROW_CAP)
        )
        with self._repos.read_model.engine.connect() as conn:
            rows = [dict(row._mapping) for row in conn.execute(stmt)]
        rows, _masked = _mask_rows(rows, can_read_sql_text=can_read_sql_text)
        return iter_csv_chunks(
            TASK_CSV_COLUMNS,
            ([row.get(column) for column in TASK_CSV_COLUMNS] for row in rows),
        )

    # --- violation search -------------------------------------------------
    def _recent_job_ids(
        self,
        *,
        product_name: str | None = None,
        user_id: str | None = None,
        dialect: str | None = None,
        boc_batch_number: str | None = None,
        window_days: int = 7,
        reference_now: datetime | None = None,
    ) -> list[str]:
        conditions: list[sa.ColumnElement[bool]] = [
            read_model_jobs.c.src_created_at
            >= _window_start(window_days, reference_now=reference_now)
        ]
        if product_name:
            conditions.append(read_model_jobs.c.product_name == product_name)
        if user_id:
            conditions.append(read_model_jobs.c.user_id == user_id)
        if dialect:
            conditions.append(read_model_jobs.c.dialect == dialect)
        if boc_batch_number:
            conditions.append(read_model_jobs.c.boc_batch_number == boc_batch_number)
        stmt = (
            sa.select(read_model_jobs.c.job_id)
            .where(*conditions)
            .order_by(read_model_jobs.c.src_created_at.desc())
            .limit(MAX_VIOLATION_JOBS)
        )
        with self._repos.read_model.engine.connect() as conn:
            return [str(row[0]) for row in conn.execute(stmt)]

    @staticmethod
    def _violation_statement(
        job_ids: list[str],
        *,
        rule_code: str | None = None,
        severity_level: str | None = None,
        include_appealed: bool = False,
        text: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> sa.Select[Any]:
        statement = sa.select(linting_violations).where(
            linting_violations.c.job_id.in_(job_ids)
        )
        if rule_code:
            statement = statement.where(linting_violations.c.rule_code == rule_code)
        if severity_level:
            statement = statement.where(
                linting_violations.c.severity_level == severity_level
            )
        if not include_appealed:
            statement = statement.where(
                sa.func.coalesce(linting_violations.c.is_appealed, 0) == 0
            )
        if text:
            statement = statement.where(
                sa.or_(
                    _like(linting_violations.c.rule_code, text),
                    _like(linting_violations.c.rule_name, text),
                    _like(linting_violations.c.description, text),
                    _like(linting_violations.c.sql_line, text),
                    _like(linting_violations.c.task_id, text),
                )
            )
        statement = statement.order_by(
            linting_violations.c.created_at.desc(), linting_violations.c.id.desc()
        )
        if limit is not None:
            statement = statement.limit(limit)
        if offset:
            statement = statement.offset(offset)
        return statement

    @staticmethod
    def _violation_count_statement(
        job_ids: list[str],
        *,
        rule_code: str | None = None,
        severity_level: str | None = None,
        include_appealed: bool = False,
        text: str | None = None,
    ) -> sa.Select[Any]:
        statement = (
            sa.select(sa.func.count())
            .select_from(linting_violations)
            .where(linting_violations.c.job_id.in_(job_ids))
        )
        if rule_code:
            statement = statement.where(linting_violations.c.rule_code == rule_code)
        if severity_level:
            statement = statement.where(
                linting_violations.c.severity_level == severity_level
            )
        if not include_appealed:
            statement = statement.where(
                sa.func.coalesce(linting_violations.c.is_appealed, 0) == 0
            )
        if text:
            statement = statement.where(
                sa.or_(
                    _like(linting_violations.c.rule_code, text),
                    _like(linting_violations.c.rule_name, text),
                    _like(linting_violations.c.description, text),
                    _like(linting_violations.c.sql_line, text),
                    _like(linting_violations.c.task_id, text),
                )
            )
        return statement

    def _violations(
        self,
        container: AppContainer,
        *,
        rule_code: str | None = None,
        severity_level: str | None = None,
        include_appealed: bool = False,
        text: str | None = None,
        product_name: str | None = None,
        user_id: str | None = None,
        dialect: str | None = None,
        boc_batch_number: str | None = None,
        window_days: int = 7,
        page: int = 1,
        page_size: int = 50,
        can_read_sql_text: bool = True,
        reference_now: datetime | None = None,
    ) -> tuple[list[dict[str, Any]], int, int]:
        source = container.source_repo
        if source is None:
            raise OpsError(
                ErrorCode.DEGRADED_READ_MODEL_ONLY, "数据源不可用，无法跨 Job 搜索违规"
            )
        if reference_now is None:
            from ..api.deps import db_now

            reference_now = db_now(container)
        job_ids = self._recent_job_ids(
            product_name=product_name,
            user_id=user_id,
            dialect=dialect,
            boc_batch_number=boc_batch_number,
            window_days=window_days,
            reference_now=reference_now,
        )
        if not job_ids:
            return [], 0, 0
        statement = self._violation_statement(
            job_ids,
            rule_code=rule_code,
            severity_level=severity_level,
            include_appealed=include_appealed,
            text=text,
            limit=page_size,
            offset=(page - 1) * page_size,
        )
        count_statement = self._violation_count_statement(
            job_ids,
            rule_code=rule_code,
            severity_level=severity_level,
            include_appealed=include_appealed,
            text=text,
        )
        try:
            rows = source.fetch_rows(
                "explorer_violations", statement, max_rows=page_size
            )
            total = int(source.scalar("explorer_violations_count", count_statement) or 0)
        except SourceError as exc:
            raise _source_ops_error(exc) from exc
        items = [dict(row) for row in rows]
        self._attach_job_dimensions(items)
        items, _masked = _mask_rows(items, can_read_sql_text=can_read_sql_text)
        return items, total, len(job_ids)

    def _attach_job_dimensions(self, rows: list[dict[str, Any]]) -> None:
        job_ids = sorted({str(row.get("job_id")) for row in rows if row.get("job_id")})
        if not job_ids:
            return
        jobs = {
            str(job["job_id"]): job
            for job in self._repos.read_model.get_jobs_by_ids(job_ids)
        }
        for row in rows:
            job = jobs.get(str(row.get("job_id")))
            if job is None:
                continue
            row["product_name"] = job.get("product_name")
            row["user_id"] = job.get("user_id")
            row["dialect"] = job.get("dialect")
            row["boc_batch_number"] = job.get("boc_batch_number")
            row["job_status"] = job.get("status")

    def search_violations(
        self,
        container: AppContainer,
        *,
        rule_code: str | None = None,
        severity_level: str | None = None,
        include_appealed: bool = False,
        text: str | None = None,
        product_name: str | None = None,
        user_id: str | None = None,
        dialect: str | None = None,
        boc_batch_number: str | None = None,
        window_days: int = 7,
        page: int = 1,
        page_size: int = 50,
        can_read_sql_text: bool = True,
        reference_now: datetime | None = None,
    ) -> tuple[list[dict[str, Any]], int, int]:
        return self._violations(
            container,
            rule_code=rule_code,
            severity_level=severity_level,
            include_appealed=include_appealed,
            text=text,
            product_name=product_name,
            user_id=user_id,
            dialect=dialect,
            boc_batch_number=boc_batch_number,
            window_days=window_days,
            page=page,
            page_size=page_size,
            can_read_sql_text=can_read_sql_text,
            reference_now=reference_now,
        )

    def export_violations_csv(
        self,
        container: AppContainer,
        *,
        rule_code: str | None = None,
        severity_level: str | None = None,
        include_appealed: bool = False,
        text: str | None = None,
        product_name: str | None = None,
        user_id: str | None = None,
        dialect: str | None = None,
        boc_batch_number: str | None = None,
        window_days: int = 7,
        can_read_sql_text: bool = True,
        reference_now: datetime | None = None,
    ) -> Iterator[str]:
        source = container.source_repo
        if source is None:
            raise OpsError(
                ErrorCode.DEGRADED_READ_MODEL_ONLY, "数据源不可用，无法跨 Job 搜索违规"
            )
        if reference_now is None:
            from ..api.deps import db_now

            reference_now = db_now(container)
        job_ids = self._recent_job_ids(
            product_name=product_name,
            user_id=user_id,
            dialect=dialect,
            boc_batch_number=boc_batch_number,
            window_days=window_days,
            reference_now=reference_now,
        )
        if not job_ids:
            return iter_csv_chunks(VIOLATION_CSV_COLUMNS, ())
        statement = self._violation_statement(
            job_ids,
            rule_code=rule_code,
            severity_level=severity_level,
            include_appealed=include_appealed,
            text=text,
            limit=EXPORT_ROW_CAP,
        )
        try:
            rows = source.fetch_rows(
                "explorer_violations_export", statement, max_rows=EXPORT_ROW_CAP
            )
        except SourceError as exc:
            raise _source_ops_error(exc) from exc
        items = [dict(row) for row in rows]
        self._attach_job_dimensions(items)
        items, _masked = _mask_rows(items, can_read_sql_text=can_read_sql_text)
        return iter_csv_chunks(
            VIOLATION_CSV_COLUMNS,
            ([row.get(column) for column in VIOLATION_CSV_COLUMNS] for row in items),
        )

    # --- templates --------------------------------------------------------
    @staticmethod
    def list_sql_templates(dialect: str = DIALECT_NONE) -> list[dict[str, Any]]:
        return [
            {**template, "dialect": dialect or DIALECT_NONE}
            for template in SQL_TEMPLATES
        ]

    # --- read-only console ------------------------------------------------
    def run_readonly_sql(
        self,
        container: AppContainer,
        sql_text: str,
        *,
        max_rows: int = READONLY_MAX_ROWS,
        can_read_sql_text: bool = True,
    ) -> dict[str, Any]:
        limit = max(1, min(int(max_rows), READONLY_MAX_ROWS))
        return self._execute(
            container,
            sql_text,
            max_rows=limit,
            can_read_sql_text=can_read_sql_text,
        )

    def export_readonly_sql_csv(
        self,
        container: AppContainer,
        sql_text: str,
        *,
        max_rows: int = EXPORT_MAX_ROWS,
        can_read_sql_text: bool = True,
    ) -> Iterator[str]:
        limit = max(1, min(int(max_rows), EXPORT_MAX_ROWS))
        payload = self._execute(
            container,
            sql_text,
            max_rows=limit,
            can_read_sql_text=can_read_sql_text,
        )
        columns = [str(column) for column in payload["columns"]]
        rows = payload["rows"]
        return iter_csv_chunks(
            columns,
            ([row.get(column) for column in columns] for row in rows),
        )

    def _execute(
        self,
        container: AppContainer,
        sql_text: str,
        *,
        max_rows: int,
        can_read_sql_text: bool,
    ) -> dict[str, Any]:
        engine = container.source_engine
        if engine is None:
            raise OpsError(
                ErrorCode.DEGRADED_READ_MODEL_ONLY, "数据源不可用，无法执行 SQL"
            )
        dialect = dialect_name(engine)
        started = time.perf_counter()
        status = "error"
        error_text: str | None = None
        row_count = 0
        try:
            ensure_single_read_statement(sql_text)
            columns, raw_rows, truncated = self._fetch(
                engine, dialect, sql_text, max_rows
            )
            rows = [_serialize_row(row) for row in raw_rows]
            rows, masked = _mask_rows(rows, can_read_sql_text=can_read_sql_text)
            row_count = len(rows)
            duration_ms = int((time.perf_counter() - started) * 1000)
            status = "success"
            return {
                "columns": columns,
                "rows": rows,
                "row_count": row_count,
                "truncated": truncated,
                "duration_ms": duration_ms,
                "dialect": dialect,
                "max_rows": max_rows,
                "masked": masked,
            }
        except SourceWriteAttempt as exc:
            status = "blocked"
            error_text = f"blocked:{exc.keyword or 'statement'}"
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                "仅允许单条只读查询（SELECT / WITH / SHOW / EXPLAIN）",
                details={"reason": exc.keyword or "statement"},
            ) from exc
        except sa.exc.SQLAlchemyError as exc:
            status = "error"
            message = redact(f"{type(exc).__name__}: {exc}")
            error_text = message[:1000]
            if _is_timeout_error(exc):
                raise OpsError(
                    ErrorCode.SOURCE_TIMEOUT,
                    "SQL 执行超时（5 秒）",
                    details={"reason": message[:500]},
                ) from exc
            raise OpsError(
                ErrorCode.SOURCE_UNAVAILABLE,
                "SQL 执行失败",
                details={"reason": message[:500]},
            ) from exc
        finally:
            duration_ms = int((time.perf_counter() - started) * 1000)
            with contextlib.suppress(Exception):
                # History must never mask the execution error.
                self._repos.queries.record_history(
                    str(sql_text),
                    dialect=dialect,
                    row_count=row_count,
                    duration_ms=duration_ms,
                    status=status,
                    error=error_text,
                )

    @staticmethod
    def _fetch(
        engine: Engine,
        dialect: str,
        statement: str,
        max_rows: int,
    ) -> tuple[list[str], list[dict[str, Any]], bool]:
        deadline = time.perf_counter() + STATEMENT_TIMEOUT_MS / 1000.0
        executable = statement
        if dialect == DIALECT_MYSQL:
            executable = f"/*+ MAX_EXECUTION_TIME({STATEMENT_TIMEOUT_MS}) */ {statement}"
        with engine.connect() as conn:
            raw_connection = getattr(conn.connection, "dbapi_connection", None)
            progress_installed = False
            if (
                dialect == DIALECT_SQLITE
                and raw_connection is not None
                and hasattr(raw_connection, "set_progress_handler")
            ):
                raw_connection.set_progress_handler(
                    lambda: 1 if time.perf_counter() > deadline else 0, 10_000
                )
                progress_installed = True
            try:
                result = conn.exec_driver_sql(executable)
                columns = [str(column) for column in result.keys()]  # noqa: SIM118
                fetched = result.fetchmany(max_rows + 1)
            finally:
                if progress_installed and raw_connection is not None:
                    raw_connection.set_progress_handler(None, 0)
        truncated = len(fetched) > max_rows
        rows = [dict(row._mapping) for row in fetched[:max_rows]]
        return columns, rows, truncated


__all__ = [
    "EXPORT_MAX_ROWS",
    "MAX_VIOLATION_JOBS",
    "READONLY_MAX_ROWS",
    "SQL_TEMPLATES",
    "STATEMENT_TIMEOUT_MS",
    "TEMPLATE_CATEGORIES",
    "ExplorerService",
]
