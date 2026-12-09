"""Multi-service monitoring hub: CRUD, live probes, history and availability.

The hub is deliberately plugin-agnostic: it stores JSON configs, delegates
validation/masking/probing to :class:`~app.plugins.base.ServicePlugin` and keeps
a rolling 24 h availability view per service.  A background loop re-probes every
enabled service on its own ``poll_interval_s`` cadence.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from ..clock import console_iso, parse_ts, utc_now, utc_now_iso
from ..config import Settings
from ..errors import ErrorCode, OpsError
from ..logging import redact
from ..plugins import (
    PluginConfigError,
    PluginMetadata,
    PluginRegistry,
    ProbeResult,
    ServicePlugin,
    get_registry,
)
from ..store.repos import Repos

logger = logging.getLogger(__name__)

PROBE_LOOP_INTERVAL_SECONDS = 60
AVAILABILITY_WINDOW_HOURS = 24
PROBE_CONCURRENCY = 4


def _load_json(raw: Any) -> dict[str, Any]:
    if isinstance(raw, Mapping):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return dict(parsed) if isinstance(parsed, Mapping) else {}
    return {}


def _availability_pct(total: int, reachable: int) -> float | None:
    if total <= 0:
        return None
    return round(reachable * 100.0 / total, 2)


class ServiceHubService:
    def __init__(
        self,
        settings: Settings,
        repos: Repos,
        registry: PluginRegistry | None = None,
    ) -> None:
        self._settings = settings
        self._repos = repos
        self._registry = registry or get_registry()

    # --- plugins ----------------------------------------------------------
    def list_plugins(self) -> list[dict[str, Any]]:
        return [metadata.to_dict() for metadata in self._registry.list_metadata()]

    def _plugin(self, plugin_type: str) -> ServicePlugin:
        plugin = self._registry.get(plugin_type)
        if plugin is None:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                f"未注册的插件类型: {plugin_type}",
                details={"field": "plugin_type"},
            )
        return plugin

    @staticmethod
    def _validate(plugin: ServicePlugin, config: Mapping[str, Any]) -> dict[str, Any]:
        try:
            return plugin.validate_config(config)
        except PluginConfigError as exc:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                str(exc),
                details={"field": exc.field_key} if exc.field_key else {},
            ) from exc

    # --- payloads ---------------------------------------------------------
    def _availability_map(self) -> dict[int, tuple[int, int]]:
        since = console_iso(utc_now() - timedelta(hours=AVAILABILITY_WINDOW_HOURS))
        return self._repos.services.probe_counts(since=since)

    def _service_payload(
        self,
        row: Mapping[str, Any],
        availability: Mapping[int, tuple[int, int]] | None = None,
    ) -> dict[str, Any]:
        service_id = int(row["id"])
        plugin_type = str(row.get("plugin_type") or "")
        plugin = self._registry.get(plugin_type)
        metadata: PluginMetadata | None = plugin.metadata() if plugin else None
        config = _load_json(row.get("config_json"))
        masked_config = plugin.mask_config(config) if plugin is not None else {}
        total, reachable = (availability or {}).get(service_id, (0, 0))
        last_metrics = _load_json(row.get("last_metrics_json"))
        return {
            "id": service_id,
            "name": str(row.get("name") or ""),
            "plugin_type": plugin_type,
            "plugin_display_name": metadata.display_name if metadata else None,
            "category": metadata.category if metadata else None,
            "icon": metadata.icon if metadata else None,
            "capabilities": list(metadata.capabilities) if metadata else [],
            "description": str(row.get("description") or ""),
            "group_name": str(row.get("group_name") or "默认分组"),
            "config": masked_config,
            "enabled": bool(int(row.get("enabled") or 0)),
            "poll_interval_s": int(row.get("poll_interval_s") or 60),
            "last_status": row.get("last_status"),
            "status": row.get("last_status"),
            "last_latency_ms": row.get("last_latency_ms"),
            "last_summary": row.get("last_summary"),
            "last_metrics": last_metrics,
            "metrics": last_metrics,
            "last_error": row.get("last_error"),
            "last_probed_at": row.get("last_probed_at"),
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at"),
            "availability_pct": _availability_pct(total, reachable),
            "availability_window_hours": AVAILABILITY_WINDOW_HOURS,
            "probe_count": total,
        }

    def list_services(self) -> list[dict[str, Any]]:
        availability = self._availability_map()
        return [
            self._service_payload(row, availability)
            for row in self._repos.services.list_all()
        ]

    def _service_or_404(self, service_id: int) -> dict[str, Any]:
        row = self._repos.services.get(int(service_id))
        if row is None:
            raise OpsError(ErrorCode.NOT_FOUND, "被监控服务不存在")
        return row

    def _payload_for_id(self, service_id: int) -> dict[str, Any]:
        row = self._service_or_404(service_id)
        return self._service_payload(row, self._availability_map())

    # --- live probes ------------------------------------------------------
    async def test_service(
        self, plugin_type: str, config: Mapping[str, Any]
    ) -> dict[str, Any]:
        plugin = self._plugin(plugin_type)
        normalized = self._validate(plugin, config)
        result = await self._safe_probe(plugin, normalized)
        return {
            "plugin_type": plugin_type,
            "config": plugin.mask_config(normalized),
            "probe": result.to_dict(),
        }

    async def probe_service(self, service_id: int) -> dict[str, Any]:
        row = self._service_or_404(service_id)
        plugin_type = str(row.get("plugin_type") or "")
        plugin = self._registry.get(plugin_type)
        if plugin is None:
            result = ProbeResult(
                status="unreachable",
                latency_ms=0,
                summary="插件未注册",
                error=f"unknown plugin type: {plugin_type}",
            )
        else:
            result = await self._safe_probe(plugin, _load_json(row.get("config_json")))
        snapshot_id = self._repos.services.record_probe(
            int(service_id),
            status=result.status,
            latency_ms=result.latency_ms,
            summary=result.summary,
            metrics=result.metrics,
            error=result.error,
        )
        refreshed = self._repos.services.get(int(service_id)) or row
        return {
            "service_id": int(service_id),
            "snapshot_id": snapshot_id,
            "probe": result.to_dict(),
            "item": self._service_payload(refreshed, self._availability_map()),
        }

    async def _safe_probe(
        self, plugin: ServicePlugin, config: Mapping[str, Any]
    ) -> ProbeResult:
        try:
            return await plugin.probe(config)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - plugins must not raise
            message = redact(f"{type(exc).__name__}: {exc}")
            logger.warning(
                "service_probe_failed",
                extra={"plugin_type": plugin.metadata().plugin_type, "error": message},
            )
            return ProbeResult(
                status="unreachable",
                latency_ms=0,
                summary="探测异常",
                error=message[:500],
            )

    async def probe_all_enabled(self) -> dict[str, Any]:
        rows = self._repos.services.list_all(enabled_only=True)
        semaphore = asyncio.Semaphore(PROBE_CONCURRENCY)

        async def _run(row: Mapping[str, Any]) -> dict[str, Any]:
            async with semaphore:
                return await self.probe_service(int(row["id"]))

        results = await asyncio.gather(
            *(_run(row) for row in rows), return_exceptions=True
        )
        items: list[dict[str, Any]] = []
        by_status: dict[str, int] = {}
        errors = 0
        for result in results:
            if isinstance(result, BaseException):
                errors += 1
                continue
            items.append(result)
            status = str(result["probe"]["status"])
            by_status[status] = by_status.get(status, 0) + 1
        return {
            "checked": len(rows),
            "by_status": by_status,
            "errors": errors,
            "items": items,
            "as_of": utc_now_iso(),
        }

    async def probe_due(self) -> dict[str, Any]:
        now = utc_now()
        due: list[dict[str, Any]] = []
        for row in self._repos.services.list_all(enabled_only=True):
            interval = max(1, int(row.get("poll_interval_s") or 60))
            last = parse_ts(row.get("last_probed_at"))
            if last is None or (now - last) >= timedelta(seconds=interval):
                due.append(row)
        if not due:
            return {"checked": 0, "by_status": {}, "errors": 0, "items": []}
        semaphore = asyncio.Semaphore(PROBE_CONCURRENCY)

        async def _run(row: Mapping[str, Any]) -> dict[str, Any]:
            async with semaphore:
                return await self.probe_service(int(row["id"]))

        results = await asyncio.gather(
            *(_run(row) for row in due), return_exceptions=True
        )
        items: list[dict[str, Any]] = []
        by_status: dict[str, int] = {}
        errors = 0
        for result in results:
            if isinstance(result, BaseException):
                errors += 1
                continue
            items.append(result)
            status = str(result["probe"]["status"])
            by_status[status] = by_status.get(status, 0) + 1
        return {
            "checked": len(due),
            "by_status": by_status,
            "errors": errors,
            "items": items,
        }

    async def run_forever(self) -> None:
        while True:
            await asyncio.sleep(PROBE_LOOP_INTERVAL_SECONDS)
            try:
                await self.probe_due()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("service_probe_loop_failed")

    # --- CRUD -------------------------------------------------------------
    async def create_service(
        self,
        *,
        name: str,
        plugin_type: str,
        config: Mapping[str, Any],
        description: str = "",
        group_name: str = "默认分组",
        enabled: bool = True,
        poll_interval_s: int = 60,
    ) -> dict[str, Any]:
        clean_name = str(name).strip()
        if not clean_name:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR, "服务名称不能为空", details={"field": "name"}
            )
        plugin = self._plugin(plugin_type)
        normalized = self._validate(plugin, config)
        if self._repos.services.get_by_name(clean_name) is not None:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                "被监控服务名称已存在",
                details={"field": "name"},
            )
        try:
            row = self._repos.services.create(
                clean_name,
                plugin_type,
                normalized,
                description=description,
                group_name=group_name or "默认分组",
                enabled=enabled,
                poll_interval_s=poll_interval_s,
            )
        except ValueError as exc:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                "被监控服务名称已存在",
                details={"field": "name"},
            ) from exc
        probed = await self.probe_service(int(row["id"]))
        return {"item": probed["item"], "probe": probed["probe"]}

    async def update_service(
        self,
        service_id: int,
        *,
        fields: Mapping[str, Any],
        config_patch: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        row = self._service_or_404(service_id)
        plugin_type = str(fields.get("plugin_type") or row.get("plugin_type") or "")
        plugin = self._plugin(plugin_type)

        changes: dict[str, Any] = {}
        for key in ("description", "group_name", "enabled", "poll_interval_s"):
            if key in fields and fields[key] is not None:
                changes[key] = fields[key]
        if "plugin_type" in fields and fields["plugin_type"] is not None:
            changes["plugin_type"] = plugin_type
        if "name" in fields and fields["name"] is not None:
            clean_name = str(fields["name"]).strip()
            if not clean_name:
                raise OpsError(
                    ErrorCode.VALIDATION_ERROR,
                    "服务名称不能为空",
                    details={"field": "name"},
                )
            existing = self._repos.services.get_by_name(clean_name)
            if existing is not None and int(existing["id"]) != int(service_id):
                raise OpsError(
                    ErrorCode.VALIDATION_ERROR,
                    "被监控服务名称已存在",
                    details={"field": "name"},
                )
            changes["name"] = clean_name

        existing_config = _load_json(row.get("config_json"))
        merged = dict(existing_config)
        if config_patch is not None:
            for spec in plugin.metadata().config_schema:
                if spec.key not in config_patch:
                    continue
                value = config_patch[spec.key]
                if spec.field_type == "password" and (
                    value is None or str(value) == ""
                ):
                    # Blank password on edit means "keep the stored secret".
                    continue
                merged[spec.key] = value
        normalized = self._validate(plugin, merged)
        changes["config_json"] = normalized

        updated = self._repos.services.update(int(service_id), **changes)
        if updated is None:  # pragma: no cover - row existed above
            raise OpsError(ErrorCode.NOT_FOUND, "被监控服务不存在")
        probed = await self.probe_service(int(service_id))
        return {"item": probed["item"], "probe": probed["probe"]}

    def delete_service(self, service_id: int) -> bool:
        self._service_or_404(service_id)
        return self._repos.services.delete(int(service_id))

    # --- history ----------------------------------------------------------
    def history(
        self, service_id: int, *, window_hours: int = 24, limit: int = 500
    ) -> dict[str, Any]:
        row = self._service_or_404(service_id)
        hours = max(1, min(int(window_hours), AVAILABILITY_WINDOW_HOURS * 7))
        since_dt: datetime = utc_now() - timedelta(hours=hours)
        since = console_iso(since_dt)
        rows = self._repos.services.history(int(service_id), since=since, limit=limit)
        items = [
            {
                "id": snapshot.get("id"),
                "probed_at": snapshot.get("probed_at"),
                "status": snapshot.get("status"),
                "latency_ms": snapshot.get("latency_ms"),
                "summary": snapshot.get("summary"),
                "metrics": _load_json(snapshot.get("metrics_json")),
                "error": snapshot.get("error"),
            }
            for snapshot in rows
        ]
        chronological = list(reversed(items))
        reachable = sum(
            1 for item in items if str(item.get("status")) != "unreachable"
        )
        total = len(items)
        sparkline = [item.get("latency_ms") for item in chronological]
        return {
            "service_id": int(row["id"]),
            "name": str(row.get("name") or ""),
            "plugin_type": str(row.get("plugin_type") or ""),
            "window_hours": hours,
            "since": since,
            "items": items,
            "sparkline": sparkline,
            "latency_sparkline": sparkline,
            "availability_pct": _availability_pct(total, reachable),
            "probe_count": total,
        }


__all__ = [
    "AVAILABILITY_WINDOW_HOURS",
    "PROBE_CONCURRENCY",
    "PROBE_LOOP_INTERVAL_SECONDS",
    "ServiceHubService",
]
