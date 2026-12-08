"""Upstream target registry and health snapshot repository."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from ...clock import utc_now_iso
from ..models import health_snapshots, row_to_dict, rows_to_dicts, targets

_UPDATABLE = frozenset(
    {
        "name",
        "base_url",
        "enabled",
        "tls_verify",
        "ca_bundle_path",
        "resolved_ip",
        "resolved_at",
        "service_version",
        "environment",
        "updated_at",
    }
)


def _json(value: Mapping[str, Any] | str) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


class TargetsRepo:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    # --- targets ---------------------------------------------------------
    def create(
        self,
        name: str,
        base_url: str,
        *,
        enabled: bool = True,
        tls_verify: bool = True,
        ca_bundle_path: str | None = None,
        environment: str | None = None,
        created_by: int | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        timestamp = now or utc_now_iso()
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.insert(targets).values(
                    name=name,
                    base_url=base_url,
                    enabled=1 if enabled else 0,
                    tls_verify=1 if tls_verify else 0,
                    ca_bundle_path=ca_bundle_path,
                    environment=environment,
                    created_at=timestamp,
                    updated_at=timestamp,
                    created_by=created_by,
                )
            )
            target_id = int(result.inserted_primary_key[0])
        row = self.get(target_id)
        if row is None:  # pragma: no cover - defensive
            raise RuntimeError("target insert succeeded but row is missing")
        return row

    def get(self, target_id: int) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(sa.select(targets).where(targets.c.id == target_id)).first()
        return row_to_dict(row) if row is not None else None

    def get_by_name(self, name: str) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(sa.select(targets).where(targets.c.name == name)).first()
        return row_to_dict(row) if row is not None else None

    def list_targets(self, *, enabled_only: bool = False) -> list[dict[str, Any]]:
        stmt = sa.select(targets).order_by(targets.c.id)
        if enabled_only:
            stmt = stmt.where(targets.c.enabled == 1)
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    def update(self, target_id: int, **fields: Any) -> dict[str, Any] | None:
        values = {key: value for key, value in fields.items() if key in _UPDATABLE}
        for flag in ("enabled", "tls_verify"):
            if flag in values:
                values[flag] = 1 if values[flag] else 0
        values.setdefault("updated_at", utc_now_iso())
        with self.engine.begin() as conn:
            conn.execute(sa.update(targets).where(targets.c.id == target_id).values(**values))
        return self.get(target_id)

    def set_resolution(
        self,
        target_id: int,
        *,
        resolved_ip: str | None,
        resolved_at: str | None,
        now: str | None = None,
    ) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.update(targets)
                .where(targets.c.id == target_id)
                .values(
                    resolved_ip=resolved_ip,
                    resolved_at=resolved_at,
                    updated_at=now or utc_now_iso(),
                )
            )
        return bool(result.rowcount)

    def set_service_meta(
        self,
        target_id: int,
        *,
        service_version: str | None,
        environment: str | None,
        now: str | None = None,
    ) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.update(targets)
                .where(targets.c.id == target_id)
                .values(
                    service_version=service_version,
                    environment=environment,
                    updated_at=now or utc_now_iso(),
                )
            )
        return bool(result.rowcount)

    def delete(self, target_id: int) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(sa.delete(targets).where(targets.c.id == target_id))
        return bool(result.rowcount)

    # --- health snapshots ------------------------------------------------
    def record_health(
        self,
        target_id: int,
        *,
        checked_at: str,
        http_status: int | None,
        response_ms: int | None,
        overall_status: str,
        checks: Mapping[str, Any] | str,
        service_version: str | None = None,
        error: str | None = None,
    ) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.insert(health_snapshots).values(
                    target_id=target_id,
                    checked_at=checked_at,
                    http_status=http_status,
                    response_ms=response_ms,
                    overall_status=overall_status,
                    service_version=service_version,
                    checks_json=_json(checks),
                    error=error,
                )
            )
            return int(result.inserted_primary_key[0])

    def latest_health(self, target_id: int) -> dict[str, Any] | None:
        stmt = (
            sa.select(health_snapshots)
            .where(health_snapshots.c.target_id == target_id)
            .order_by(health_snapshots.c.checked_at.desc(), health_snapshots.c.id.desc())
            .limit(1)
        )
        with self.engine.connect() as conn:
            row = conn.execute(stmt).first()
        return row_to_dict(row) if row is not None else None

    def latest_health_all(self) -> list[dict[str, Any]]:
        latest = (
            sa.select(
                health_snapshots.c.target_id.label("target_id"),
                sa.func.max(health_snapshots.c.checked_at).label("max_checked_at"),
            )
            .group_by(health_snapshots.c.target_id)
            .subquery()
        )
        stmt = (
            sa.select(health_snapshots)
            .join(
                latest,
                sa.and_(
                    health_snapshots.c.target_id == latest.c.target_id,
                    health_snapshots.c.checked_at == latest.c.max_checked_at,
                ),
            )
            .order_by(health_snapshots.c.target_id)
        )
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    def health_history(
        self, target_id: int, *, since: str | None = None, limit: int = 500
    ) -> list[dict[str, Any]]:
        stmt = sa.select(health_snapshots).where(health_snapshots.c.target_id == target_id)
        if since is not None:
            stmt = stmt.where(health_snapshots.c.checked_at >= since)
        stmt = stmt.order_by(
            health_snapshots.c.checked_at.desc(), health_snapshots.c.id.desc()
        ).limit(limit)
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    def prune_health_snapshots(self, *, before: str) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.delete(health_snapshots).where(health_snapshots.c.checked_at < before)
            )
        return int(result.rowcount or 0)


__all__ = ["TargetsRepo"]
