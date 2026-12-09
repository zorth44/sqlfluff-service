"""Super Query Workbench & read-only SQL console (``/ops-api/v1/explorer``)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from ...constants import has_permission
from ...domain.csv_export import CSV_CONTENT_TYPE
from ...domain.enums import Permission
from ...errors import ErrorCode, OpsError
from ...services.auth_service import AuthIdentity
from ...source.dialect import DIALECT_NONE, dialect_name
from ...source.guard import SourceWriteAttempt, ensure_single_read_statement
from ..deps import AppContainer, db_now, get_container, list_response, require_perm

router = APIRouter(tags=["explorer"])

_CSV_HEADERS = {"Cache-Control": "no-store", "Content-Disposition": 'attachment; filename="explorer.csv"'}


def _can_read_sql_text(identity: AuthIdentity) -> bool:
    return has_permission(identity.role, Permission.READ_SQL_TEXT)


def _csv_headers(*, masked: bool) -> dict[str, str]:
    headers = dict(_CSV_HEADERS)
    if masked:
        headers["X-Ops-Masked"] = "true"
    return headers


def _dialect_of(container: AppContainer) -> str:
    if container.source_engine is None:
        return DIALECT_NONE
    return dialect_name(container.source_engine)


class SqlRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sql: str = Field(min_length=1, max_length=100_000)
    max_rows: int = Field(default=500, ge=1, le=500)


class SqlExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sql: str = Field(min_length=1, max_length=100_000)


class SavedQueryCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    sql_text: str = Field(
        min_length=1,
        max_length=100_000,
        validation_alias=AliasChoices("sql_text", "sql"),
    )
    description: str = Field(default="", max_length=500)
    category: str = Field(default="自定义", max_length=50)


# ---------------------------------------------------------------------------
# Cross-job task search
# ---------------------------------------------------------------------------
@router.get("/explorer/tasks")
async def search_tasks(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
    q: Annotated[str | None, Query(max_length=200)] = None,
    text: Annotated[str | None, Query(max_length=200)] = None,
    status: Annotated[str | None, Query(max_length=32)] = None,
    failure_class: Annotated[str | None, Query(max_length=64)] = None,
    product_name: Annotated[str | None, Query(max_length=255)] = None,
    user_id: Annotated[str | None, Query(max_length=255)] = None,
    dialect: Annotated[str | None, Query(max_length=50)] = None,
    boc_batch_number: Annotated[str | None, Query(max_length=255)] = None,
    min_violations: Annotated[int, Query(ge=0)] = 0,
    only_blocking: bool = False,
    window_days: Annotated[int, Query(ge=1, le=31)] = 7,
    sort: str = "updated_at",
    order: str = "desc",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    items, total = container.explorer_service.search_tasks(
        text=q or text,
        status=status,
        failure_class=failure_class,
        product_name=product_name,
        user_id=user_id,
        dialect=dialect,
        boc_batch_number=boc_batch_number,
        min_violations=min_violations,
        only_blocking=only_blocking,
        window_days=window_days,
        sort=sort,
        order=order,
        page=page,
        page_size=page_size,
        reference_now=db_now(container),
    )
    return list_response(
        items,
        page=page,
        page_size=page_size,
        total=total,
        container=container,
        tier="T1",
    )


@router.get("/explorer/tasks/export.csv")
async def export_tasks_csv(
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(require_perm(Permission.READ_CORE)),
    q: Annotated[str | None, Query(max_length=200)] = None,
    text: Annotated[str | None, Query(max_length=200)] = None,
    status: Annotated[str | None, Query(max_length=32)] = None,
    failure_class: Annotated[str | None, Query(max_length=64)] = None,
    product_name: Annotated[str | None, Query(max_length=255)] = None,
    user_id: Annotated[str | None, Query(max_length=255)] = None,
    dialect: Annotated[str | None, Query(max_length=50)] = None,
    boc_batch_number: Annotated[str | None, Query(max_length=255)] = None,
    min_violations: Annotated[int, Query(ge=0)] = 0,
    only_blocking: bool = False,
    window_days: Annotated[int, Query(ge=1, le=31)] = 7,
) -> StreamingResponse:
    chunks: Iterator[str] = container.explorer_service.export_tasks_csv(
        text=q or text,
        status=status,
        failure_class=failure_class,
        product_name=product_name,
        user_id=user_id,
        dialect=dialect,
        boc_batch_number=boc_batch_number,
        min_violations=min_violations,
        only_blocking=only_blocking,
        window_days=window_days,
        can_read_sql_text=_can_read_sql_text(identity),
        reference_now=db_now(container),
    )
    return StreamingResponse(
        chunks, media_type=CSV_CONTENT_TYPE, headers=_csv_headers(masked=False)
    )


# ---------------------------------------------------------------------------
# Cross-job violation search
# ---------------------------------------------------------------------------
@router.get("/explorer/violations")
async def search_violations(
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(require_perm(Permission.READ_CORE)),
    rule_code: Annotated[str | None, Query(max_length=50)] = None,
    severity_level: Annotated[str | None, Query(max_length=20)] = None,
    include_appealed: bool = False,
    q: Annotated[str | None, Query(max_length=200)] = None,
    text: Annotated[str | None, Query(max_length=200)] = None,
    product_name: Annotated[str | None, Query(max_length=255)] = None,
    user_id: Annotated[str | None, Query(max_length=255)] = None,
    dialect: Annotated[str | None, Query(max_length=50)] = None,
    boc_batch_number: Annotated[str | None, Query(max_length=255)] = None,
    window_days: Annotated[int, Query(ge=1, le=31)] = 7,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    can_read = _can_read_sql_text(identity)
    items, total, scanned_jobs = container.explorer_service.search_violations(
        container,
        rule_code=rule_code,
        severity_level=severity_level,
        include_appealed=include_appealed,
        text=q or text,
        product_name=product_name,
        user_id=user_id,
        dialect=dialect,
        boc_batch_number=boc_batch_number,
        window_days=window_days,
        page=page,
        page_size=page_size,
        can_read_sql_text=can_read,
        reference_now=db_now(container),
    )
    return list_response(
        items,
        page=page,
        page_size=page_size,
        total=total,
        container=container,
        tier="T1",
        masked=not can_read,
        scanned_jobs=scanned_jobs,
    )


@router.get("/explorer/violations/export.csv")
async def export_violations_csv(
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(require_perm(Permission.READ_CORE)),
    rule_code: Annotated[str | None, Query(max_length=50)] = None,
    severity_level: Annotated[str | None, Query(max_length=20)] = None,
    include_appealed: bool = False,
    q: Annotated[str | None, Query(max_length=200)] = None,
    text: Annotated[str | None, Query(max_length=200)] = None,
    product_name: Annotated[str | None, Query(max_length=255)] = None,
    user_id: Annotated[str | None, Query(max_length=255)] = None,
    dialect: Annotated[str | None, Query(max_length=50)] = None,
    boc_batch_number: Annotated[str | None, Query(max_length=255)] = None,
    window_days: Annotated[int, Query(ge=1, le=31)] = 7,
) -> StreamingResponse:
    can_read = _can_read_sql_text(identity)
    chunks = container.explorer_service.export_violations_csv(
        container,
        rule_code=rule_code,
        severity_level=severity_level,
        include_appealed=include_appealed,
        text=q or text,
        product_name=product_name,
        user_id=user_id,
        dialect=dialect,
        boc_batch_number=boc_batch_number,
        window_days=window_days,
        can_read_sql_text=can_read,
        reference_now=db_now(container),
    )
    return StreamingResponse(
        chunks, media_type=CSV_CONTENT_TYPE, headers=_csv_headers(masked=not can_read)
    )


# ---------------------------------------------------------------------------
# SQL templates / read-only console
# ---------------------------------------------------------------------------
@router.get("/explorer/sql/templates")
async def list_sql_templates(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    dialect = _dialect_of(container)
    templates = container.explorer_service.list_sql_templates(dialect)
    return {
        "items": templates,
        "templates": templates,
        "dialect": dialect,
        "categories": sorted({str(item["category"]) for item in templates}),
    }


@router.post("/explorer/sql/run")
async def run_sql(
    body: SqlRunRequest,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    return await asyncio.to_thread(
        container.explorer_service.run_readonly_sql,
        container,
        body.sql,
        max_rows=body.max_rows,
        can_read_sql_text=_can_read_sql_text(identity),
    )


@router.post("/explorer/sql/export.csv")
async def export_sql_csv(
    body: SqlExportRequest,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(require_perm(Permission.READ_CORE)),
) -> StreamingResponse:
    chunks = await asyncio.to_thread(
        container.explorer_service.export_readonly_sql_csv,
        container,
        body.sql,
        can_read_sql_text=_can_read_sql_text(identity),
    )
    return StreamingResponse(
        chunks,
        media_type=CSV_CONTENT_TYPE,
        headers=_csv_headers(masked=not _can_read_sql_text(identity)),
    )


# ---------------------------------------------------------------------------
# Saved queries / execution history
# ---------------------------------------------------------------------------
@router.get("/explorer/sql/saved")
async def list_saved_queries(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    return {"items": container.repos.queries.list_saved()}


@router.post("/explorer/sql/saved")
async def create_saved_query(
    body: SavedQueryCreateRequest,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    clean_name = body.name.strip()
    if not clean_name:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR, "查询名称不能为空", details={"field": "name"}
        )
    try:
        ensure_single_read_statement(body.sql_text)
    except SourceWriteAttempt as exc:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "仅允许保存单条只读查询（SELECT / WITH / SHOW / EXPLAIN）",
            details={"field": "sql_text", "reason": exc.keyword or "statement"},
        ) from exc
    try:
        row = container.repos.queries.create_saved(
            clean_name,
            body.sql_text,
            description=body.description,
            category=body.category or "自定义",
        )
    except ValueError as exc:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "保存的查询名称已存在",
            details={"field": "name"},
        ) from exc
    return {"item": row}


@router.delete("/explorer/sql/saved/{query_id}")
async def delete_saved_query(
    query_id: int,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    deleted = container.repos.queries.delete_saved(query_id)
    if not deleted:
        raise OpsError(ErrorCode.NOT_FOUND, "保存的查询不存在")
    return {"ok": True}


@router.get("/explorer/sql/history")
async def query_history(
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(require_perm(Permission.READ_CORE)),
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    rows, total = container.repos.queries.list_history(page=page, page_size=page_size)
    can_read = _can_read_sql_text(identity)
    items: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        if not can_read:
            item["sql_text"] = None
        items.append(item)
    return list_response(
        items,
        page=page,
        page_size=page_size,
        total=total,
        container=container,
        tier="T0",
        masked=not can_read,
    )


__all__ = ["router"]
