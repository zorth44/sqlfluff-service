"""In-process ``ServiceClient`` backed by the demo SQLite service database (§7.3).

Implements the exact protocol used by :class:`HttpServiceClient`:

* health for the four demo targets without any network;
* job/task detail, task lint, CSV/HTML exports (including the documented
  ``HTTP 200 + JSON`` HTML-generation error for jobs with >100 files);
* interactive retry/cancel that mutate the demo service database;
* a deterministic line-based SQL analyzer producing the service's
  merged-by-line response.

All latency is simulated; ``OPS_DEMO_CHAOS=true`` randomly returns 503/504 from
the playground.
"""

from __future__ import annotations

import asyncio
import csv
import html
import io
import json
import math
import random
import re
import threading
import time
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

import sqlalchemy as sa

from ..clock import utc_now
from ..config import Settings
from ..domain.enums import HealthStatus
from ..domain.health_parser import parse_health_response
from ..errors import ErrorCode
from ..source.engine import create_writable_sqlite_engine
from ..source.schema import linting_jobs, linting_tasks, linting_violations, worker_registry
from ..store.repos.diagnostics import DiagnosticsRepo
from . import endpoints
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

EXPORT_HTML_FILE_LIMIT = 100
EXPORT_ROW_CAP = 50_000
LATENCY_MIN_S = 0.03
LATENCY_MAX_S = 0.12

CSV_HEADERS: tuple[str, ...] = (
    "文件路径",
    "文件名",
    "代码行数",
    "行号",
    "列号",
    "规则编号",
    "规则名称",
    "严重级别",
    "问题描述",
    "是否可修复",
    "SQL代码行",
)

_TARGET_STATES: dict[str, str] = {
    "demo-a": "healthy",
    "demo-b": "warning",
    "demo-c": "unhealthy",
    "demo-d": "unreachable",
}

_LOWERCASE_KEYWORD = re.compile(
    r"\b(select|from|where|group\s+by|order\s+by|join|on|and|or|insert|update|delete)\b"
)
_COMMA_NO_SPACE = re.compile(r",(?=\S)")
_SELECT_STAR = re.compile(r"\bselect\s+\*", re.IGNORECASE)


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _as_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def _json_value(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


class DemoServiceClient(ServiceClient):
    """Protocol-compatible demo transport (no HTTP, no SSRF surface)."""

    def __init__(
        self,
        settings: Settings,
        *,
        service_url: str | None = None,
        diagnostics: DiagnosticsRepo | None = None,
        seed: int | None = None,
    ) -> None:
        url = service_url or settings.resolved_service_database_url
        if not url:
            raise ValueError("demo client requires a service database URL")
        self._settings = settings
        self._diagnostics = diagnostics
        self._url = url
        self._engine = create_writable_sqlite_engine(url)
        self._seed = settings.demo_seed_value if seed is None else int(seed)
        self._rng = random.Random(self._seed ^ 0x5EED)
        self._mutation_lock = threading.Lock()
        self._latency_lock = threading.Lock()
        self._latency_ms = max(0, int(settings.demo_latency_ms))

    # --- lifecycle --------------------------------------------------------
    async def aclose(self) -> None:
        self._engine.dispose()

    async def _simulate_latency(self) -> None:
        if self._latency_ms <= 0:
            return
        with self._latency_lock:
            factor = self._rng.uniform(0.5, 1.5)
        await asyncio.sleep((self._latency_ms / 1000.0) * factor)

    # --- health -----------------------------------------------------------
    @staticmethod
    def _target_state(target: TargetRef) -> str:
        name = (target.name or "").strip().lower()
        if name in _TARGET_STATES:
            return _TARGET_STATES[name]
        for marker in ("unreachable", "unhealthy", "warning"):
            if marker in name:
                return marker
        if name.endswith("-d"):
            return "unreachable"
        if name.endswith("-c"):
            return "unhealthy"
        if name.endswith("-b"):
            return "warning"
        return "healthy"

    def _worker_payload(self) -> list[dict[str, Any]]:
        stmt = sa.select(worker_registry).where(
            worker_registry.c.status == "RUNNING"
        ).order_by(worker_registry.c.worker_id)
        with self._engine.connect() as conn:
            rows = [dict(row._mapping) for row in conn.execute(stmt)]
        cutoff = utc_now() - timedelta(seconds=90)
        active: list[dict[str, Any]] = []
        for row in rows:
            heartbeat = _as_datetime(row.get("heartbeat_at"))
            if heartbeat is None or heartbeat < cutoff:
                continue
            active.append(
                {
                    "worker_id": row["worker_id"],
                    "hostname": row["hostname"],
                    "current_tasks": int(row.get("current_task_count") or 0),
                    "last_heartbeat": _iso(heartbeat),
                }
            )
        return active

    @staticmethod
    def _check(status: str, message: str, **extra: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "status": status,
            "message": message,
            "checked_at": utc_now().isoformat(),
        }
        payload.update(extra)
        return payload

    def _health_object(self, target: TargetRef, state: str) -> dict[str, Any]:
        checks_timestamp = utc_now().isoformat()
        workers = self._worker_payload()
        warning = state == "warning"
        unhealthy = state == "unhealthy"
        database = self._check("healthy", "数据库连接正常")
        workers_check = self._check(
            "warning" if warning else "healthy",
            f"{len(workers)} active worker(s)",
            workers=workers,
        )
        nfs = self._check(
            "healthy",
            "NFS 共享存储可读写",
            path="/data/nfs/demo",
        )
        disk = self._check(
            "healthy",
            "磁盘空间充足",
            available_gb=128.5,
            total_gb=256.0,
            usage_percent=49.8,
        )
        resources = (
            self._check(
                "warning",
                "System resources check",
                cpu_usage_percent=92.4,
                memory_usage_percent=88.1,
                disk_usage_percent=77.0,
                memory_available_gb=1.6,
            )
            if warning
            else self._check(
                "healthy",
                "System resources check",
                cpu_usage_percent=12.3,
                memory_usage_percent=35.6,
                disk_usage_percent=41.2,
                memory_available_gb=9.8,
            )
        )
        configuration = (
            self._check(
                "unhealthy",
                "Missing required configurations: ['DATABASE_URL']",
                environment="demo",
                debug_mode=False,
                log_level="INFO",
            )
            if unhealthy
            else self._check(
                "healthy",
                "Application configuration check",
                environment="demo",
                debug_mode=False,
                log_level="INFO",
            )
        )
        overall = (
            HealthStatus.WARNING.value
            if warning
            else HealthStatus.UNHEALTHY.value
            if unhealthy
            else HealthStatus.HEALTHY.value
        )
        return {
            "status": overall,
            "timestamp": checks_timestamp,
            "version": "1.0.0",
            "service": "sql-linting-service",
            "checks": {
                "database": database,
                "workers": workers_check,
                "nfs": nfs,
                "disk_space": disk,
                "system_resources": resources,
                "configuration": configuration,
            },
        }

    async def health(self, target: TargetRef) -> HealthResult:
        await self._simulate_latency()
        state = self._target_state(target)
        if state == "unreachable":
            return HealthResult(
                target=target,
                error="连接超时：目标不可达",
                error_code=ErrorCode.UPSTREAM_UNREACHABLE.value,
            )
        payload = self._health_object(target, state)
        http_status = 503 if state == "unhealthy" else 200
        body: dict[str, Any] = payload
        if http_status == 503:
            body = {"detail": payload, "request_id": uuid.uuid4().hex}
        parsed = parse_health_response(http_status, body)
        return HealthResult(
            target=target,
            http_status=http_status,
            parsed=parsed,
            response_ms=int(self._rng.uniform(40, 240)),
            error=parsed.error,
        )

    # --- job / task detail -------------------------------------------------
    def _load_job(self, job_id: str) -> dict[str, Any] | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                sa.select(linting_jobs).where(linting_jobs.c.job_id == job_id)
            ).first()
        return dict(row._mapping) if row is not None else None

    def _load_task(self, task_id: str) -> dict[str, Any] | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                sa.select(linting_tasks).where(linting_tasks.c.task_id == task_id)
            ).first()
        return dict(row._mapping) if row is not None else None

    @staticmethod
    def _job_payload(job: Mapping[str, Any], tasks: Sequence[Mapping[str, Any]], total: int) -> dict[str, Any]:
        size = 10
        pages = math.ceil(total / size) if total else 0
        return {
            "job_id": job["job_id"],
            "job_status": job["status"],
            "submission_type": job["submission_type"],
            "source_path": job["source_path"],
            "dialect": job["dialect"],
            "user_id": job["user_id"],
            "product_name": job["product_name"],
            "boc_batch_number": job.get("boc_batch_number"),
            "boc_task_number": job.get("boc_task_number"),
            "rules": _json_value(job.get("rules")),
            "created_at": _iso(job.get("created_at")),
            "updated_at": _iso(job.get("updated_at")),
            "error_message": job.get("error_message"),
            "sub_tasks": {
                "total": total,
                "page": 1,
                "size": size,
                "pages": pages,
                "has_next": pages > 1,
                "has_prev": False,
                "items": [
                    {
                        "task_id": task["task_id"],
                        "file_name": str(task["source_file_path"]).rsplit("/", 1)[-1],
                        "status": task["status"],
                        "result_file_path": task.get("result_file_path"),
                        "error_message": task.get("error_message"),
                        "created_at": _iso(task.get("created_at")),
                        "updated_at": _iso(task.get("updated_at")),
                    }
                    for task in tasks
                ],
            },
        }

    async def job_detail(self, target: TargetRef, job_id: str) -> JobDetailResult:
        del target
        await self._simulate_latency()
        try:
            valid_id = endpoints.validate_job_id(job_id)
        except ValueError as exc:
            return JobDetailResult(
                job_id=job_id, error=str(exc), error_code=ErrorCode.VALIDATION_ERROR.value
            )
        job = self._load_job(valid_id)
        if job is None:
            return JobDetailResult(job_id=valid_id, http_status=404, not_found=True)
        with self._engine.connect() as conn:
            total = int(
                conn.execute(
                    sa.select(sa.func.count())
                    .select_from(linting_tasks)
                    .where(linting_tasks.c.job_id == valid_id)
                ).scalar_one()
            )
            tasks = [
                dict(row._mapping)
                for row in conn.execute(
                    sa.select(linting_tasks)
                    .where(linting_tasks.c.job_id == valid_id)
                    .order_by(
                        linting_tasks.c.created_at.asc(), linting_tasks.c.task_id.asc()
                    )
                    .limit(10)
                )
            ]
        return JobDetailResult(
            job_id=valid_id,
            http_status=200,
            payload=self._job_payload(job, tasks, total),
        )

    async def task_detail(self, target: TargetRef, task_id: str) -> TaskDetailResult:
        del target
        await self._simulate_latency()
        try:
            valid_id = endpoints.validate_task_id(task_id)
        except ValueError as exc:
            return TaskDetailResult(
                task_id=task_id, error=str(exc), error_code=ErrorCode.VALIDATION_ERROR.value
            )
        task = self._load_task(valid_id)
        if task is None:
            return TaskDetailResult(task_id=valid_id, http_status=404, not_found=True)
        started = _as_datetime(task.get("started_at"))
        finished = _as_datetime(task.get("finished_at")) or _as_datetime(
            task.get("updated_at")
        )
        duration = (
            (finished - started).total_seconds()
            if started is not None and finished is not None
            else None
        )
        return TaskDetailResult(
            task_id=valid_id,
            http_status=200,
            payload={
                "task_id": task["task_id"],
                "job_id": task["job_id"],
                "status": task["status"],
                "source_file_path": task["source_file_path"],
                "result_file_path": task.get("result_file_path"),
                "error_message": task.get("error_message"),
                "created_at": _iso(task.get("created_at")),
                "updated_at": _iso(task.get("updated_at")),
                "file_size": int(task.get("sql_lines") or 0) * 48,
                "processing_duration": duration,
                "sql_lines": task.get("sql_lines"),
                "total_violations": task.get("total_violations"),
                "critical_violations": task.get("critical_violations"),
                "severity_info": task.get("severity_info"),
                "severity_minor": task.get("severity_minor"),
                "severity_major": task.get("severity_major"),
                "severity_blocker": task.get("severity_blocker"),
                "severity_critical": task.get("severity_critical"),
                "severity_unknown": task.get("severity_unknown"),
            },
        )

    async def task_lint(self, target: TargetRef, task_id: str) -> TaskLintResult:
        del target
        await self._simulate_latency()
        try:
            valid_id = endpoints.validate_task_id(task_id)
        except ValueError as exc:
            return TaskLintResult(
                task_id=task_id, error=str(exc), error_code=ErrorCode.VALIDATION_ERROR.value
            )
        task = self._load_task(valid_id)
        if task is None:
            return TaskLintResult(
                task_id=valid_id,
                http_status=404,
                error=f"任务不存在: {valid_id}",
                error_code=ErrorCode.NOT_FOUND.value,
            )
        status = str(task["status"])
        if status == "FAILURE":
            return TaskLintResult(
                task_id=valid_id,
                http_status=409,
                error=f"任务执行失败: {task.get('error_message') or '未知错误'}",
                error_code=ErrorCode.CONFLICT_STATE_CHANGED.value,
            )
        if status in {"PENDING", "IN_PROGRESS"}:
            return TaskLintResult(
                task_id=valid_id,
                http_status=409,
                error="任务还在处理中，请稍后再试",
                error_code=ErrorCode.CONFLICT_STATE_CHANGED.value,
            )
        with self._engine.connect() as conn:
            rows = [
                dict(row._mapping)
                for row in conn.execute(
                    sa.select(linting_violations)
                    .where(linting_violations.c.task_id == valid_id)
                    .order_by(linting_violations.c.id.asc())
                )
            ]
        violations = [
            {
                "violation_id": int(row["id"]),
                "is_appealed": bool(row.get("is_appealed")),
                "line_no": row.get("line_no"),
                "line_pos": row.get("line_pos"),
                "code": row["rule_code"],
                "description": row.get("description"),
                "rule": row.get("rule_name"),
                "severity": row.get("severity"),
                "severity_level": row.get("severity_level"),
                "fixable": bool(row.get("fixable")),
                "sql_line": row.get("sql_line"),
                "support": row.get("support") or "",
            }
            for row in rows
        ]
        return TaskLintResult(task_id=valid_id, http_status=200, violations=violations)

    # --- exports -----------------------------------------------------------
    async def export_csv(self, target: TargetRef, job_id: str) -> ExportResult:
        del target
        await self._simulate_latency()
        try:
            valid_id = endpoints.validate_job_id(job_id)
        except ValueError as exc:
            return ExportResult(
                job_id=job_id, error=str(exc), error_code=ErrorCode.VALIDATION_ERROR.value
            )
        job = self._load_job(valid_id)
        if job is None:
            return ExportResult(
                job_id=valid_id,
                http_status=404,
                error="job not found",
                error_code=ErrorCode.NOT_FOUND.value,
            )
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\r\n")
        writer.writerow(CSV_HEADERS)
        row_count = 0
        with self._engine.connect() as conn:
            tasks = [
                dict(row._mapping)
                for row in conn.execute(
                    sa.select(linting_tasks)
                    .where(linting_tasks.c.job_id == valid_id)
                    .order_by(
                        linting_tasks.c.source_file_path.asc(),
                        linting_tasks.c.task_id.asc(),
                    )
                )
            ]
            for task in tasks:
                violations = [
                    dict(row._mapping)
                    for row in conn.execute(
                        sa.select(linting_violations)
                        .where(linting_violations.c.task_id == task["task_id"])
                        .order_by(
                            linting_violations.c.line_no.asc(),
                            linting_violations.c.id.asc(),
                        )
                    )
                ]
                file_path = task["source_file_path"]
                file_name = str(file_path).rsplit("/", 1)[-1]
                if not violations:
                    writer.writerow(
                        [
                            file_path,
                            file_name,
                            task.get("sql_lines"),
                            "",
                            "",
                            "",
                            "",
                            "",
                            "无违规项",
                            "",
                            "",
                        ]
                    )
                    row_count += 1
                else:
                    for violation in violations:
                        writer.writerow(
                            [
                                file_path,
                                file_name,
                                task.get("sql_lines"),
                                violation.get("line_no"),
                                violation.get("line_pos"),
                                violation.get("rule_code"),
                                violation.get("rule_name"),
                                violation.get("severity_level"),
                                violation.get("description"),
                                "true" if violation.get("fixable") else "false",
                                violation.get("sql_line"),
                            ]
                        )
                        row_count += 1
                if row_count > EXPORT_ROW_CAP:
                    return ExportResult(
                        job_id=valid_id,
                        http_status=200,
                        error="export exceeds row cap",
                        error_code=ErrorCode.EXPORT_TOO_LARGE.value,
                        too_large=True,
                    )
        return ExportResult(
            job_id=valid_id,
            http_status=200,
            content=buffer.getvalue().encode("utf-8"),
            content_type="text/csv; charset=utf-8",
            filename=f"job_{valid_id}_report.csv",
        )

    async def export_html(self, target: TargetRef, job_id: str) -> ExportResult:
        del target
        await self._simulate_latency()
        try:
            valid_id = endpoints.validate_job_id(job_id)
        except ValueError as exc:
            return ExportResult(
                job_id=job_id, error=str(exc), error_code=ErrorCode.VALIDATION_ERROR.value
            )
        job = self._load_job(valid_id)
        if job is None:
            return ExportResult(
                job_id=valid_id,
                http_status=404,
                error="job not found",
                error_code=ErrorCode.NOT_FOUND.value,
            )
        with self._engine.connect() as conn:
            file_count = int(
                conn.execute(
                    sa.select(sa.func.count())
                    .select_from(linting_tasks)
                    .where(linting_tasks.c.job_id == valid_id)
                ).scalar_one()
            )
        if file_count > EXPORT_HTML_FILE_LIMIT:
            detail = {
                "error": "导出失败",
                "message": f"文件数量超过限制（{EXPORT_HTML_FILE_LIMIT}），请缩小导出范围。",
                "job_id": valid_id,
                "file_count": file_count,
            }
            return ExportResult(
                job_id=valid_id,
                http_status=200,
                content=json.dumps(detail, ensure_ascii=False).encode("utf-8"),
                content_type="application/json; charset=utf-8",
                error=str(detail["message"]),
                error_code=ErrorCode.EXPORT_GENERATION_FAILED.value,
                error_detail=detail,
            )
        with self._engine.connect() as conn:
            tasks = [
                dict(row._mapping)
                for row in conn.execute(
                    sa.select(linting_tasks)
                    .where(linting_tasks.c.job_id == valid_id)
                    .order_by(linting_tasks.c.source_file_path.asc())
                )
            ]
            violations = [
                dict(row._mapping)
                for row in conn.execute(
                    sa.select(linting_violations)
                    .where(linting_violations.c.job_id == valid_id)
                    .order_by(
                        linting_violations.c.task_id.asc(),
                        linting_violations.c.line_no.asc(),
                    )
                )
            ]
        body = self._render_html(job, tasks, violations)
        return ExportResult(
            job_id=valid_id,
            http_status=200,
            content=body.encode("utf-8"),
            content_type="text/html; charset=utf-8",
            filename=f"job_{valid_id}_report.html",
        )

    @staticmethod
    def _render_html(
        job: Mapping[str, Any],
        tasks: Sequence[Mapping[str, Any]],
        violations: Sequence[Mapping[str, Any]],
    ) -> str:
        rows: list[str] = []
        for violation in violations:
            rows.append(
                "<tr>"
                f"<td>{html.escape(str(violation.get('task_id') or ''))}</td>"
                f"<td>{html.escape(str(violation.get('rule_code') or ''))}</td>"
                f"<td>{html.escape(str(violation.get('severity_level') or 'UNKNOWN'))}</td>"
                f"<td>{html.escape(str(violation.get('line_no') or ''))}</td>"
                f"<td>{html.escape(str(violation.get('description') or ''))}</td>"
                "</tr>"
            )
        return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>核验报告 {html.escape(str(job.get('job_id') or ''))}</title>
<style>
body {{ font-family: -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif; margin: 24px; color: #1b1e24; }}
h1 {{ font-size: 20px; }}
table {{ border-collapse: collapse; width: 100%; font-size: 12px; }}
th, td {{ border: 1px solid #ddd; padding: 6px 8px; text-align: left; }}
th {{ background: #f5f5f2; }}
.meta {{ color: #646a73; margin-bottom: 16px; }}
</style>
</head>
<body>
<h1>SQL 核验报告</h1>
<div class="meta">
<p>Job: {html.escape(str(job.get('job_id') or ''))}</p>
<p>产品: {html.escape(str(job.get('product_name') or ''))} · 方言: {html.escape(str(job.get('dialect') or ''))} · 状态: {html.escape(str(job.get('status') or ''))}</p>
<p>文件数: {len(tasks)} · 违规数: {len(violations)}</p>
</div>
<table>
<thead><tr><th>Task</th><th>规则</th><th>级别</th><th>行号</th><th>描述</th></tr></thead>
<tbody>
{''.join(rows)}
</tbody>
</table>
</body>
</html>
"""

    # --- mutations ---------------------------------------------------------
    async def retry(self, target: TargetRef, task_ids: Sequence[str]) -> RetryResult:
        del target
        ids = [str(task_id) for task_id in task_ids]
        if not ids:
            return RetryResult(
                error="任务ID列表不能为空", error_code=ErrorCode.VALIDATION_ERROR.value
            )
        if len(ids) > 100:
            return RetryResult(
                error="一次最多重试100个任务",
                error_code=ErrorCode.VALIDATION_ERROR.value,
            )
        await self._simulate_latency()
        return await asyncio.to_thread(self._retry_sync, ids)

    def _retry_sync(self, task_ids: Sequence[str]) -> RetryResult:
        submitted: list[str] = []
        failed: list[dict[str, str]] = []
        affected_jobs: set[str] = set()
        now = utc_now()
        with self._mutation_lock, self._engine.begin() as conn:
            for task_id in task_ids:
                row = conn.execute(
                    sa.select(linting_tasks).where(linting_tasks.c.task_id == task_id)
                ).first()
                if row is None or str(row.status) != "FAILURE":
                    failed.append(
                        {
                            "task_id": task_id,
                            "reason": "任务不存在或状态不允许重试",
                        }
                    )
                    continue
                conn.execute(
                    sa.update(linting_tasks)
                    .where(linting_tasks.c.task_id == task_id)
                    .values(
                        status="PENDING",
                        claim_id=None,
                        claimed_at=None,
                        error_message=None,
                        result_file_path=None,
                        lease_token=None,
                        lease_expires_at=None,
                        last_error=None,
                        finished_at=None,
                        started_at=None,
                        retry_count=0,
                        attempt_count=0,
                        next_attempt_at=now,
                        total_violations=None,
                        critical_violations=None,
                        severity_info=None,
                        severity_minor=None,
                        severity_major=None,
                        severity_blocker=None,
                        severity_critical=None,
                        severity_unknown=None,
                        updated_at=now,
                    )
                )
                conn.execute(
                    sa.delete(linting_violations).where(
                        linting_violations.c.task_id == task_id
                    )
                )
                submitted.append(task_id)
                affected_jobs.add(str(row.job_id))
            for job_id in affected_jobs:
                conn.execute(
                    sa.update(linting_jobs)
                    .where(linting_jobs.c.job_id == job_id)
                    .values(status="PROCESSING", updated_at=now)
                )
        return RetryResult(
            submitted_tasks=submitted,
            failed_submissions=failed,
            http_status=200,
        )

    async def cancel(self, target: TargetRef, job_id: str) -> CancelResult:
        del target
        try:
            valid_id = endpoints.validate_job_id(job_id)
        except ValueError as exc:
            return CancelResult(
                job_id=job_id, error=str(exc), error_code=ErrorCode.VALIDATION_ERROR.value
            )
        await self._simulate_latency()
        return await asyncio.to_thread(self._cancel_sync, valid_id)

    def _cancel_sync(self, job_id: str) -> CancelResult:
        now = utc_now()
        message = "任务已取消（Job被取消，未执行）"
        with self._mutation_lock, self._engine.begin() as conn:
            job = conn.execute(
                sa.select(linting_jobs).where(linting_jobs.c.job_id == job_id)
            ).first()
            if job is None:
                return CancelResult(
                    job_id=job_id,
                    http_status=404,
                    not_found=True,
                    error_code=ErrorCode.NOT_FOUND.value,
                )
            if str(job.status) in {"COMPLETED", "PARTIALLY_COMPLETED"}:
                return CancelResult(
                    job_id=job_id,
                    http_status=409,
                    conflict=True,
                    error="已完成的任务无法取消",
                    error_code=ErrorCode.CONFLICT_STATE_CHANGED.value,
                )
            cancelled = conn.execute(
                sa.update(linting_tasks)
                .where(
                    linting_tasks.c.job_id == job_id,
                    linting_tasks.c.status == "PENDING",
                )
                .values(
                    status="FAILURE",
                    error_message=message,
                    last_error=message,
                    finished_at=now,
                    updated_at=now,
                )
            ).rowcount
            running = int(
                conn.execute(
                    sa.select(sa.func.count())
                    .select_from(linting_tasks)
                    .where(
                        linting_tasks.c.job_id == job_id,
                        linting_tasks.c.status == "IN_PROGRESS",
                    )
                ).scalar_one()
            )
            new_status = "PROCESSING" if running else "FAILED"
            conn.execute(
                sa.update(linting_jobs)
                .where(linting_jobs.c.job_id == job_id)
                .values(
                    status=new_status,
                    error_message="Job已取消，未执行的任务已标记为失败",
                    updated_at=now,
                )
            )
        return CancelResult(
            job_id=job_id,
            status=new_status,
            cancelled_tasks=int(cancelled or 0),
            running_tasks=running,
            http_status=200,
        )

    # --- playground --------------------------------------------------------
    async def sql_check(
        self, target: TargetRef, sql_content: str, dialect: str
    ) -> SqlCheckResult:
        del target
        started = time.perf_counter()
        if self._settings.demo_chaos:
            with self._latency_lock:
                chaos = self._rng.random()
            if chaos < 0.1:
                return SqlCheckResult(
                    http_status=503,
                    error="实时 SQL 检查繁忙，请稍后重试",
                    error_code=ErrorCode.PLAYGROUND_BUSY.value,
                )
            if chaos < 0.2:
                return SqlCheckResult(
                    http_status=504,
                    error="SQL 分析超时",
                    error_code=ErrorCode.UPSTREAM_TIMEOUT.value,
                )
        await self._simulate_latency()
        violations = self._analyze_sql(sql_content)
        elapsed_ms = int((time.perf_counter() - started) * 1000) + int(
            self._rng.uniform(40, 260)
        )
        return SqlCheckResult(violations=violations, http_status=200, elapsed_ms=elapsed_ms)

    @staticmethod
    def _analyze_sql(sql_content: str) -> list[dict[str, Any]]:
        merged: dict[int, dict[str, list[str]]] = {}
        for index, line in enumerate(sql_content.splitlines(), start=1):
            findings: list[tuple[int, str, str, str | None, str]] = []
            for match in _LOWERCASE_KEYWORD.finditer(line):
                token = match.group(0)
                if token != token.upper():
                    findings.append(
                        (
                            match.start() + 1,
                            "L010",
                            "capitalisation.keywords",
                            None,
                            "Keywords must be consistently upper case.",
                        )
                    )
            for match in _COMMA_NO_SPACE.finditer(line):
                findings.append(
                    (
                        match.start() + 1,
                        "L008",
                        "layout.commas",
                        None,
                        "Expected single whitespace after comma.",
                    )
                )
            if line != line.rstrip():
                findings.append(
                    (
                        len(line.rstrip()) + 1,
                        "L001",
                        "layout.spacing",
                        None,
                        "Trailing whitespace found.",
                    )
                )
            if _SELECT_STAR.search(line):
                findings.append(
                    (
                        max(1, line.lower().find("select") + 1),
                        "L044",
                        "queries.select_star",
                        None,
                        "SELECT * obscures the result shape.",
                    )
                )
            if not findings:
                continue
            entry = merged.setdefault(
                index,
                {"line_pos": [], "code": [], "rule": [], "severity": [], "description": []},
            )
            for position, code, rule, severity, description in findings:
                entry["line_pos"].append(str(position))
                entry["code"].append(code)
                entry["rule"].append(rule)
                entry["severity"].append("null" if severity is None else severity)
                entry["description"].append(description)
        return [
            {
                "line_no": line_no,
                "line_pos": ",".join(entry["line_pos"]),
                "code": ",".join(entry["code"]),
                "description": ",".join(entry["description"]),
                "rule": ",".join(entry["rule"]),
                "severity_level": ",".join(entry["severity"]),
            }
            for line_no, entry in sorted(merged.items())
        ]


__all__ = [
    "CSV_HEADERS",
    "DemoServiceClient",
    "EXPORT_HTML_FILE_LIMIT",
    "EXPORT_ROW_CAP",
]
