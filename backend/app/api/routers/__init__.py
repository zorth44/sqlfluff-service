"""Router registry: every router mounts under ``/ops-api/v1`` (§4.1)."""

from __future__ import annotations

from fastapi import APIRouter

from . import (
    analytics,
    audit,
    auth,
    datasources,
    demo,
    diagnostics,
    explorer,
    failures,
    instances,
    integrity,
    jobs,
    meta,
    playground,
    pulse,
    queue,
    rules,
    services,
    settings,
    tasks,
    users,
    views,
    workers,
)

API_PREFIX = "/ops-api/v1"

_MODULES = (
    meta,
    auth,
    pulse,
    queue,
    workers,
    instances,
    datasources,
    explorer,
    services,
    jobs,
    tasks,
    failures,
    analytics,
    rules,
    integrity,
    audit,
    playground,
    views,
    users,
    settings,
    diagnostics,
    demo,
)


def build_router() -> APIRouter:
    api = APIRouter(prefix=API_PREFIX)
    for module in _MODULES:
        api.include_router(module.router)
    return api


__all__ = ["API_PREFIX", "build_router"]
