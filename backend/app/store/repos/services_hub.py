"""Monitored-service registry and 24 h probe snapshot history.

``config_json`` stores plugin connection settings (including secrets) so the
console can keep probing after a restart.  The service layer is responsible
for masking secrets before anything reaches the API.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from ...clock import utc_now_iso
from ..models import (
    monitored_services,
    row_to_dict,
    rows_to_dicts,
    service_probe_snapshots,
)

_UPDATABLE = frozenset(
    {
        "name",
        "plugin_type",
        "description",
        "group_name",
        "config_json",
        "enabled",
        "poll_interval_s",
        "updated_at",
    }
)


def _json(value: Mapping[str, Any] | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


class ServicesHubRepo:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    # --- registry ---------------------------------------------------------
    def create(
        self,
        name: str,
        plugin_type: str,
        config_json: Mapping[str, Any] | str,
        *,
        description: str = "",
        group_name: str = "默认分组",
        enabled: bool = True,
        poll_interval_s: int = 60,
        now: str | None = None,
    ) -> dict[str, Any]:
        timestamp = now or utc_now_iso()
        try:
            with self.engine.begin() as conn:
                result = conn.execute(
                    sa.insert(monitored_services).values(
                        name=name,
                        plugin_type=plugin_type,
                        description=description,
                        group_name=group_name,
                        config_json=_json(config_json) or "{}",
                        enabled=1 if enabled else 0,
                        poll_interval_s=max(1, int(poll_interval_s)),
                        created_at=timestamp,
                        updated_at=timestamp,
                    )
                )
                service_id = int(result.inserted_primary_key[0])
        except IntegrityError as exc:
            raise ValueError("a monitored service with this name already exists") from exc
        row = self.get(service_id)
        if row is None:  # pragma: no cover - defensive
            raise RuntimeError("monitored service insert succeeded but row is missing")
        return row

    def get(self, service_id: int) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                sa.select(monitored_services).where(
                    monitored_services.c.id == int(service_id)
                )
            ).first()
        return row_to_dict(row) if row is not None else None

    def get_by_name(self, name: str) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                sa.select(monitored_services).where(monitored_services.c.name == name)
            ).first()
        return row_to_dict(row) if row is not None else None

    def list_all(self, *, enabled_only: bool = False) -> list[dict[str, Any]]:
        stmt = sa.select(monitored_services).order_by(
            monitored_services.c.group_name, monitored_services.c.id
        )
        if enabled_only:
            stmt = stmt.where(monitored_services.c.enabled == 1)
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    def update(self, service_id: int, **fields: Any) -> dict[str, Any] | None:
        values = {key: value for key, value in fields.items() if key in _UPDATABLE}
        if "enabled" in values:
            values["enabled"] = 1 if values["enabled"] else 0
        if "config_json" in values:
            values["config_json"] = _json(values["config_json"])
        if "poll_interval_s" in values:
            values["poll_interval_s"] = max(1, int(values["poll_interval_s"]))
        values.setdefault("updated_at", utc_now_iso())
        with self.engine.begin() as conn:
            conn.execute(
                sa.update(monitored_services)
                .where(monitored_services.c.id == int(service_id))
                .values(**values)
            )
        return self.get(service_id)

    def delete(self, service_id: int) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.delete(monitored_services).where(
                    monitored_services.c.id == int(service_id)
                )
            )
        return bool(result.rowcount)

    # --- probe snapshots --------------------------------------------------
    def record_probe(
        self,
        service_id: int,
        *,
        status: str,
        latency_ms: int | None,
        summary: str,
        metrics: Mapping[str, Any] | str | None,
        error: str | None = None,
        probed_at: str | None = None,
    ) -> int:
        timestamp = probed_at or utc_now_iso()
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.insert(service_probe_snapshots).values(
                    service_id=int(service_id),
                    probed_at=timestamp,
                    status=status,
                    latency_ms=latency_ms,
                    summary=summary,
                    metrics_json=_json(metrics),
                    error=error,
                )
            )
            conn.execute(
                sa.update(monitored_services)
                .where(monitored_services.c.id == int(service_id))
                .values(
                    last_status=status,
                    last_latency_ms=latency_ms,
                    last_summary=summary,
                    last_metrics_json=_json(metrics),
                    last_error=error,
                    last_probed_at=timestamp,
                    updated_at=utc_now_iso(),
                )
            )
            return int(result.inserted_primary_key[0])

    def bulk_record_snapshots(
        self, service_id: int, rows: Sequence[Mapping[str, Any]]
    ) -> int:
        if not rows:
            return 0
        payload = [
            {
                "service_id": int(service_id),
                "probed_at": str(row["probed_at"]),
                "status": str(row["status"]),
                "latency_ms": row.get("latency_ms"),
                "summary": row.get("summary"),
                "metrics_json": _json(row.get("metrics")),
                "error": row.get("error"),
            }
            for row in rows
        ]
        with self.engine.begin() as conn:
            for index in range(0, len(payload), 500):
                conn.execute(
                    sa.insert(service_probe_snapshots),
                    payload[index : index + 500],
                )
        return len(payload)

    def set_last_probe(
        self,
        service_id: int,
        *,
        status: str,
        latency_ms: int | None,
        summary: str,
        metrics: Mapping[str, Any] | str | None,
        error: str | None = None,
        probed_at: str,
    ) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                sa.update(monitored_services)
                .where(monitored_services.c.id == int(service_id))
                .values(
                    last_status=status,
                    last_latency_ms=latency_ms,
                    last_summary=summary,
                    last_metrics_json=_json(metrics),
                    last_error=error,
                    last_probed_at=probed_at,
                    updated_at=utc_now_iso(),
                )
            )

    def history(
        self, service_id: int, *, since: str | None = None, limit: int = 500
    ) -> list[dict[str, Any]]:
        stmt = sa.select(service_probe_snapshots).where(
            service_probe_snapshots.c.service_id == int(service_id)
        )
        if since is not None:
            stmt = stmt.where(service_probe_snapshots.c.probed_at >= since)
        stmt = stmt.order_by(
            service_probe_snapshots.c.probed_at.desc(),
            service_probe_snapshots.c.id.desc(),
        ).limit(limit)
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    def probe_counts(self, *, since: str) -> dict[int, tuple[int, int]]:
        """``{service_id: (total, reachable)}`` since ``since``."""
        reachable = sa.func.sum(
            sa.case((service_probe_snapshots.c.status != "unreachable", 1), else_=0)
        )
        stmt = (
            sa.select(
                service_probe_snapshots.c.service_id,
                sa.func.count().label("total"),
                reachable.label("reachable"),
            )
            .where(service_probe_snapshots.c.probed_at >= since)
            .group_by(service_probe_snapshots.c.service_id)
        )
        with self.engine.connect() as conn:
            rows = conn.execute(stmt).all()
        return {
            int(row[0]): (int(row[1] or 0), int(row[2] or 0))
            for row in rows
        }

    def latest_snapshot(self, service_id: int) -> dict[str, Any] | None:
        stmt = (
            sa.select(service_probe_snapshots)
            .where(service_probe_snapshots.c.service_id == int(service_id))
            .order_by(
                service_probe_snapshots.c.probed_at.desc(),
                service_probe_snapshots.c.id.desc(),
            )
            .limit(1)
        )
        with self.engine.connect() as conn:
            row = conn.execute(stmt).first()
        return row_to_dict(row) if row is not None else None

    def count_snapshots(self, service_id: int) -> int:
        stmt = (
            sa.select(sa.func.count())
            .select_from(service_probe_snapshots)
            .where(service_probe_snapshots.c.service_id == int(service_id))
        )
        with self.engine.connect() as conn:
            return int(conn.execute(stmt).scalar_one())

    def prune_snapshots_before(self, *, cutoff: str) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.delete(service_probe_snapshots).where(
                    service_probe_snapshots.c.probed_at < cutoff
                )
            )
        return int(result.rowcount or 0)


__all__ = ["ServicesHubRepo"]
