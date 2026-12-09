"""Rule catalog, three-set coverage gaps and per-rule usage (§4.3)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from ...api.responses import freshness_payload
from ...clock import console_iso, utc_now
from ...domain.enums import Permission
from ...services import rule_service
from ..deps import (
    AppContainer,
    get_container,
    parse_analytics_window,
    parse_window_days,
    require_perm,
    source_clock,
    window_since_day,
)

router = APIRouter(tags=["rules"])


@router.get("/rules")
async def list_rules(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    catalog = await rule_service.get_catalog(container)
    return {
        "items": catalog.items,
        "as_of": console_iso(utc_now()),
        "freshness": freshness_payload("T0", 0, console_iso(utc_now())),
        "degraded": container.is_degraded(),
    }


@router.get("/rules/gaps")
async def rule_gaps(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
    window: Annotated[str, Query()] = "7d",
) -> dict[str, Any]:
    label, days = parse_window_days(window)
    return await rule_service.gaps(
        container,
        window=label,
        since_day=window_since_day(days, clock=source_clock(container)),
    )


@router.get("/rules/{rule_code}")
async def rule_detail(
    rule_code: str,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
    window: Annotated[str, Query()] = "7d",
) -> dict[str, Any]:
    label, days = parse_analytics_window(window)
    return await rule_service.rule_detail(
        container,
        rule_service.validate_rule_code(rule_code),
        window=label,
        since_day=window_since_day(days, clock=source_clock(container)),
    )


__all__ = ["router"]
