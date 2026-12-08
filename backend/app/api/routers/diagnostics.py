"""Admin diagnostics ring buffers (§4.3)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from ...domain.enums import Permission
from ..deps import (
    AppContainer,
    get_container,
    list_response,
    require_perm,
    validate_page,
    validate_page_size,
)

router = APIRouter(tags=["diagnostics"])


@router.get("/diagnostics/slow-queries")
async def slow_queries(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.ADMIN_DIAGNOSTICS)),
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query()] = 50,
) -> dict[str, Any]:
    page = validate_page(page)
    page_size = validate_page_size(page_size)
    rows, total = container.repos.diagnostics.list_slow_queries(
        page=page, page_size=page_size
    )
    items = [
        {
            "id": int(row.get("id") or 0),
            "created_at": row.get("created_at"),
            "tier": str(row.get("tier") or ""),
            "statement_name": str(row.get("statement_name") or ""),
            "duration_ms": int(row.get("duration_ms") or 0),
            "row_count": row.get("row_count"),
            "endpoint": row.get("endpoint"),
            "request_id": str(row.get("request_id") or ""),
        }
        for row in rows
    ]
    return list_response(
        items, page=page, page_size=page_size, total=total, container=container, tier="T1"
    )


@router.get("/diagnostics/upstream-calls")
async def upstream_calls(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.ADMIN_DIAGNOSTICS)),
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query()] = 50,
) -> dict[str, Any]:
    page = validate_page(page)
    page_size = validate_page_size(page_size)
    rows, total = container.repos.diagnostics.list_upstream_calls(
        page=page, page_size=page_size
    )
    items = [
        {
            "id": int(row.get("id") or 0),
            "created_at": row.get("created_at"),
            "target_id": row.get("target_id"),
            "method": str(row.get("method") or ""),
            "path": str(row.get("path") or ""),
            "http_status": row.get("http_status"),
            "duration_ms": row.get("duration_ms"),
            "service_request_id": row.get("service_request_id"),
            "request_id": str(row.get("request_id") or ""),
            "error": row.get("error"),
        }
        for row in rows
    ]
    return list_response(
        items, page=page, page_size=page_size, total=total, container=container, tier="T1"
    )


__all__ = ["router"]
