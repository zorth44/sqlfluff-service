"""Streamed CSV exports and the sandboxed HTML attachment proxy (§4.5)."""

from __future__ import annotations

import logging
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Any

from fastapi import Response

from ..api.deps import source_ops_error, upstream_target
from ..constants import EXPORT_ROW_CAP
from ..domain.csv_export import JOB_CSV_COLUMNS, iter_csv_chunks
from ..errors import ErrorCode, OpsError
from ..source.budget import SourceError

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..api.deps import AppContainer

logger = logging.getLogger(__name__)

JOBS_EXPORT_COLUMNS: tuple[str, ...] = (
    "job_id",
    "status",
    "submission_type",
    "dialect",
    "user_id",
    "product_name",
    "boc_batch_number",
    "boc_task_number",
    "src_created_at",
    "task_total",
    "task_success",
    "task_failure",
    "violations_total",
    "blocking_total",
    "files_with_violations",
    "failure_class",
)

AUDIT_EXPORT_COLUMNS: tuple[str, ...] = (
    "id",
    "created_at",
    "actor_id",
    "actor_name",
    "actor_role",
    "auth_mode",
    "action",
    "target_type",
    "target_ids",
    "params",
    "before_state",
    "result",
    "result_detail",
    "service_request_id",
    "duration_ms",
    "request_id",
    "ip",
    "prev_hash",
    "entry_hash",
)


# ---------------------------------------------------------------------------
# Preflight checks (must run before the response starts)
# ---------------------------------------------------------------------------
def prepare_job_export(container: AppContainer, job_id: str) -> None:
    source = container.source_repo
    if source is None:
        raise OpsError(ErrorCode.DEGRADED_READ_MODEL_ONLY, "数据源不可用，无法导出")
    try:
        header = source.job_header(job_id)
    except SourceError as exc:
        raise source_ops_error(exc) from exc
    if header is None:
        raise OpsError(ErrorCode.NOT_FOUND, "任务不存在")
    row = container.repos.read_model.get_job(job_id)
    estimated = int((row or {}).get("violations_total") or 0)
    task_total = int((row or {}).get("task_total") or 0)
    if estimated > EXPORT_ROW_CAP or task_total > EXPORT_ROW_CAP:
        raise OpsError(
            ErrorCode.EXPORT_TOO_LARGE,
            f"导出数据超过 {EXPORT_ROW_CAP} 行上限",
            details={"limit": EXPORT_ROW_CAP, "estimated": max(estimated, task_total)},
        )


# ---------------------------------------------------------------------------
# Streaming generators (yield CSV bytes)
# ---------------------------------------------------------------------------
def job_csv_chunks(
    container: AppContainer,
    job_id: str,
    *,
    can_read_sql_text: bool,
    chunk_rows: int = 1000,
) -> Iterator[bytes]:
    source = container.source_repo
    if source is None:  # pragma: no cover - prepare_job_export guards this
        return
    rows = _job_export_rows(
        source, job_id, can_read_sql_text=can_read_sql_text, limit=EXPORT_ROW_CAP
    )
    for chunk in iter_csv_chunks(JOB_CSV_COLUMNS, rows, chunk_rows=chunk_rows):
        yield chunk.encode("utf-8")


def _job_export_rows(
    source: Any,
    job_id: str,
    *,
    can_read_sql_text: bool,
    limit: int,
) -> Iterator[tuple[Any, ...]]:
    try:
        tasks = source.all_tasks_for_job(job_id, max_rows=limit)
    except SourceError:
        logger.warning("job_export_tasks_failed", extra={"job_id": job_id})
        return
    emitted = 0
    for task in sorted(
        tasks, key=lambda row: (str(row.get("source_file_path") or ""), str(row.get("task_id") or ""))
    ):
        task_id = str(task.get("task_id") or "")
        file_name = task.get("file_name") or _basename(task.get("source_file_path"))
        status = task.get("status")
        after_id = 0
        try:
            violations = source.task_violations(task_id, after_id=0, limit=500)
        except SourceError:
            continue
        if not violations:
            yield (
                job_id,
                task_id,
                file_name,
                status,
                None,
                None,
                None,
                None,
                None,
                None,
                False,
                False,
                "" if not can_read_sql_text else None,
            )
            emitted += 1
            if emitted >= limit:
                return
            continue
        while True:
            for violation in violations:
                emitted += 1
                if emitted > limit:
                    return
                yield (
                    job_id,
                    task_id,
                    file_name,
                    status,
                    violation.get("severity_level"),
                    violation.get("rule_code"),
                    violation.get("rule_name"),
                    violation.get("line_no"),
                    violation.get("line_pos"),
                    violation.get("description"),
                    bool(violation.get("fixable")),
                    bool(violation.get("is_appealed")),
                    (
                        violation.get("sql_line")
                        if can_read_sql_text
                        else ""
                    ),
                )
            after_id = int(violations[-1].get("id") or after_id)
            try:
                violations = source.task_violations(task_id, after_id=after_id, limit=500)
            except SourceError:
                break
            if not violations:
                break


def jobs_csv_chunks(
    container: AppContainer,
    *,
    filters: Mapping[str, Any],
    page_size: int = 100,
    chunk_rows: int = 1000,
) -> Iterator[bytes]:
    rows = _jobs_export_rows(container, filters=filters, page_size=page_size)
    for chunk in iter_csv_chunks(JOBS_EXPORT_COLUMNS, rows, chunk_rows=chunk_rows):
        yield chunk.encode("utf-8")


def _jobs_export_rows(
    container: AppContainer, *, filters: Mapping[str, Any], page_size: int
) -> Iterator[tuple[Any, ...]]:
    page = 1
    emitted = 0
    while emitted < EXPORT_ROW_CAP:
        rows, total = container.repos.read_model.list_jobs(
            **dict(filters), page=page, page_size=page_size
        )
        if not rows:
            return
        for row in rows:
            emitted += 1
            if emitted > EXPORT_ROW_CAP:
                return
            yield tuple(row.get(column) for column in JOBS_EXPORT_COLUMNS)
        if page * page_size >= total:
            return
        page += 1


def audit_csv_chunks(
    container: AppContainer,
    *,
    filters: Mapping[str, Any],
    chunk_rows: int = 1000,
) -> Iterator[bytes]:
    rows = _audit_export_rows(container, filters=filters)
    for chunk in iter_csv_chunks(AUDIT_EXPORT_COLUMNS, rows, chunk_rows=chunk_rows):
        yield chunk.encode("utf-8")


def _audit_export_rows(
    container: AppContainer, *, filters: Mapping[str, Any]
) -> Iterator[tuple[Any, ...]]:
    for row in container.repos.audit.iter_entries(**dict(filters)):
        yield (
            row.get("id"),
            row.get("created_at"),
            row.get("actor_id"),
            row.get("actor_name"),
            row.get("actor_role"),
            row.get("auth_mode"),
            row.get("action"),
            row.get("target_type"),
            row.get("target_ids_json"),
            row.get("params_json"),
            row.get("before_state_json"),
            row.get("result"),
            row.get("result_detail_json"),
            row.get("service_request_id"),
            row.get("duration_ms"),
            row.get("request_id"),
            row.get("ip"),
            row.get("prev_hash"),
            row.get("entry_hash"),
        )


# ---------------------------------------------------------------------------
# HTML attachment proxy
# ---------------------------------------------------------------------------
def _safe_filename(value: str | None, fallback: str) -> str:
    candidate = (value or "").strip().replace('"', "").replace("\\", "")
    candidate = candidate.replace("\r", "").replace("\n", "")
    if not candidate:
        candidate = fallback
    return candidate[:200]


async def fetch_html_export(container: AppContainer, job_id: str) -> Response:
    """Proxy the service HTML export as a sandboxed attachment.

    The service returns HTTP 200 with a JSON body when generation fails; that
    case becomes ``502 EXPORT_GENERATION_FAILED`` with the parsed detail.
    """
    client = container.upstream_client
    if client is None:
        raise OpsError(ErrorCode.UPSTREAM_UNREACHABLE, "上游服务未配置")
    target = upstream_target(container)
    result = await client.export_html(target, job_id)
    if result.error_code is not None or not result.ok:
        code = result.error_code or ErrorCode.UPSTREAM_ERROR.value
        if code == ErrorCode.EXPORT_GENERATION_FAILED.value:
            raise OpsError(
                ErrorCode.EXPORT_GENERATION_FAILED,
                result.error or "导出生成失败",
                details={"upstream": result.error_detail},
            )
        if code == ErrorCode.EXPORT_TOO_LARGE.value:
            raise OpsError(ErrorCode.EXPORT_TOO_LARGE, result.error)
        if code == ErrorCode.NOT_FOUND.value:
            raise OpsError(ErrorCode.NOT_FOUND, "任务不存在")
        if code == ErrorCode.VALIDATION_ERROR.value:
            raise OpsError(ErrorCode.VALIDATION_ERROR, result.error)
        raise OpsError(ErrorCode.UPSTREAM_ERROR, result.error or "上游导出失败")
    if not result.content:
        raise OpsError(ErrorCode.EXPORT_GENERATION_FAILED, "导出内容为空")
    filename = _safe_filename(result.filename, f"job_{job_id}_report.html")
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Content-Type": "text/html; charset=utf-8",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox; default-src 'none'",
        "Cache-Control": "no-store",
    }
    return Response(content=result.content, media_type="text/html; charset=utf-8", headers=headers)


def csv_download_headers(*, filename: str, masked: bool) -> dict[str, str]:
    headers = {
        "Content-Disposition": f'attachment; filename="{_safe_filename(filename, "export.csv")}"',
        "Cache-Control": "no-store",
    }
    if masked:
        headers["X-Ops-Masked"] = "true"
    return headers


def _basename(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text.rsplit("/", 1)[-1] or None


__all__ = [
    "AUDIT_EXPORT_COLUMNS",
    "JOBS_EXPORT_COLUMNS",
    "audit_csv_chunks",
    "csv_download_headers",
    "fetch_html_export",
    "job_csv_chunks",
    "jobs_csv_chunks",
    "prepare_job_export",
]
