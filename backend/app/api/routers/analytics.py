"""Analytics trends, scorecards, SLA, rule hotspots and aggregate CSV (§4.3)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from ...domain.csv_export import iter_csv_chunks
from ...domain.enums import Permission
from ...services import analytics_service, rule_service
from ...services.export_service import csv_download_headers
from ..deps import (
    AppContainer,
    get_container,
    parse_analytics_window,
    require_perm,
)

router = APIRouter(tags=["analytics"])


@router.get("/analytics/trends")
async def analytics_trends(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
    window: Annotated[str, Query()] = "7d",
    product: Annotated[str | None, Query()] = None,
    dialect: Annotated[str | None, Query()] = None,
) -> dict[str, Any]:
    label, days = parse_analytics_window(window)
    return analytics_service.trends(
        container,
        window=label,
        days=days,
        product=product or None,
        dialect=dialect or None,
    )


@router.get("/analytics/scorecards")
async def analytics_scorecards(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
    dim: Annotated[str, Query()] = "product",
    window: Annotated[str, Query()] = "7d",
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    sort: Annotated[str, Query()] = "violations",
) -> dict[str, Any]:
    label, days = parse_analytics_window(window)
    return analytics_service.scorecards(
        container,
        dim=analytics_service.validate_dim(dim),
        window=label,
        days=days,
        limit=limit,
        sort=analytics_service.validate_sort(sort),
    )


@router.get("/analytics/sla")
async def analytics_sla(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
    window: Annotated[str, Query()] = "7d",
    group_by: Annotated[str, Query()] = "overall",
) -> dict[str, Any]:
    label, days = parse_analytics_window(window)
    return analytics_service.sla(
        container,
        window=label,
        days=days,
        group_by=analytics_service.validate_group_by(group_by),
    )


@router.get("/analytics/rules")
async def analytics_rules(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
    window: Annotated[str, Query()] = "7d",
    product: Annotated[str | None, Query()] = None,
    dialect: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
) -> dict[str, Any]:
    label, days = parse_analytics_window(window)
    catalog = await rule_service.get_catalog(container)
    return analytics_service.rule_hotspots(
        container,
        window=label,
        days=days,
        product=product or None,
        dialect=dialect or None,
        limit=limit,
        rule_names=catalog.names(),
    )


@router.get("/analytics/export.csv")
async def analytics_export_csv(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
    window: Annotated[str, Query()] = "7d",
    product: Annotated[str | None, Query()] = None,
    dialect: Annotated[str | None, Query()] = None,
) -> StreamingResponse:
    _label, days = parse_analytics_window(window)
    rows = analytics_service.analytics_csv_rows(
        container, days=days, product=product or None, dialect=dialect or None
    )
    chunks = (
        chunk.encode("utf-8")
        for chunk in iter_csv_chunks(analytics_service.analytics_csv_header(), rows)
    )
    return StreamingResponse(
        chunks,
        media_type="text/csv; charset=utf-8",
        headers=csv_download_headers(filename="analytics_export.csv", masked=False),
    )


__all__ = ["router"]
