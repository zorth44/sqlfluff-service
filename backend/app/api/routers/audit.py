"""Audit log listing, chain verification and full export (§4.3)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from ...domain.enums import Permission
from ...errors import ErrorCode, OpsError
from ...services import export_service
from ..deps import (
    AppContainer,
    get_container,
    list_response,
    require_perm,
    validate_page,
    validate_page_size,
)
from ._shared import audit_entry_list, audit_entry_payload

router = APIRouter(tags=["audit"])


def _filters(
    *,
    action: str | None,
    actor_id: int | None,
    result: str | None,
    target_type: str | None,
    created_from: str | None,
    created_to: str | None,
) -> dict[str, Any]:
    return {
        "action": action or None,
        "actor_id": actor_id,
        "target_type": target_type or None,
        "result": result or None,
        "created_from": created_from or None,
        "created_to": created_to or None,
    }


@router.get("/audit")
async def list_audit(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.ADMIN_AUDIT)),
    action: Annotated[str | None, Query()] = None,
    actor_id: Annotated[int | None, Query()] = None,
    result: Annotated[str | None, Query()] = None,
    target_type: Annotated[str | None, Query()] = None,
    created_from: Annotated[str | None, Query()] = None,
    created_to: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query()] = 50,
) -> dict[str, Any]:
    page = validate_page(page)
    page_size = validate_page_size(page_size)
    rows, total = container.repos.audit.list_entries(
        **_filters(
            action=action,
            actor_id=actor_id,
            result=result,
            target_type=target_type,
            created_from=created_from,
            created_to=created_to,
        ),
        page=page,
        page_size=page_size,
    )
    return list_response(
        audit_entry_list(rows),
        page=page,
        page_size=page_size,
        total=total,
        container=container,
        tier="T1",
    )


@router.get("/audit/verify")
async def verify_audit(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.ADMIN_AUDIT)),
) -> dict[str, Any]:
    verification = container.audit_service.verify_chain()
    return {
        "ok": verification.ok,
        "checked": verification.checked,
        "broken_at": verification.first_bad_id,
        "message": (
            "审计链完整"
            if verification.ok
            else f"审计链在第 {verification.first_bad_id} 条记录处断裂：{verification.error}"
        ),
    }


@router.get("/audit/export.csv")
async def export_audit_csv(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.ADMIN_AUDIT)),
    action: Annotated[str | None, Query()] = None,
    actor_id: Annotated[int | None, Query()] = None,
    result: Annotated[str | None, Query()] = None,
    target_type: Annotated[str | None, Query()] = None,
    created_from: Annotated[str | None, Query()] = None,
    created_to: Annotated[str | None, Query()] = None,
) -> StreamingResponse:
    filters = _filters(
        action=action,
        actor_id=actor_id,
        result=result,
        target_type=target_type,
        created_from=created_from,
        created_to=created_to,
    )
    return StreamingResponse(
        export_service.audit_csv_chunks(container, filters=filters),
        media_type="text/csv; charset=utf-8",
        headers=export_service.csv_download_headers(
            filename="audit_export.csv", masked=False
        ),
    )


@router.get("/audit/{audit_id}")
async def get_audit_entry(
    audit_id: int,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.ADMIN_AUDIT)),
) -> dict[str, Any]:
    row = container.repos.audit.get(audit_id)
    if row is None:
        raise OpsError(ErrorCode.NOT_FOUND, "审计记录不存在")
    return audit_entry_payload(row)


__all__ = ["router"]
