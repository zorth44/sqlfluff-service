"""Diagnostics ring buffers and integrity-run bookkeeping."""

from __future__ import annotations

import json
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from ...clock import utc_now_iso
from ..models import (
    integrity_runs,
    row_to_dict,
    rows_to_dicts,
    slow_query_log,
    upstream_call_log,
)


def _json(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


class DiagnosticsRepo:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    # --- slow queries -----------------------------------------------------
    def record_slow_query(
        self,
        *,
        tier: str,
        statement_name: str,
        duration_ms: int,
        created_at: str | None = None,
        row_count: int | None = None,
        endpoint: str | None = None,
        request_id: str | None = None,
    ) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.insert(slow_query_log).values(
                    created_at=created_at or utc_now_iso(),
                    tier=tier,
                    statement_name=statement_name,
                    duration_ms=int(duration_ms),
                    row_count=row_count,
                    endpoint=endpoint,
                    request_id=request_id,
                )
            )
            return int(result.inserted_primary_key[0])

    def list_slow_queries(
        self,
        *,
        since: str | None = None,
        tier: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[dict[str, Any]], int]:
        conditions: list[sa.ColumnElement[bool]] = []
        if since is not None:
            conditions.append(slow_query_log.c.created_at >= since)
        if tier is not None:
            conditions.append(slow_query_log.c.tier == tier)
        stmt = (
            sa.select(slow_query_log)
            .where(*conditions)
            .order_by(slow_query_log.c.id.desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        count_stmt = sa.select(sa.func.count()).select_from(slow_query_log).where(*conditions)
        with self.engine.connect() as conn:
            total = int(conn.execute(count_stmt).scalar_one())
            rows = rows_to_dicts(conn.execute(stmt))
        return rows, total

    # --- upstream calls ---------------------------------------------------
    def record_upstream_call(
        self,
        *,
        method: str,
        path: str,
        created_at: str | None = None,
        target_id: int | None = None,
        http_status: int | None = None,
        duration_ms: int | None = None,
        service_request_id: str | None = None,
        request_id: str | None = None,
        error: str | None = None,
    ) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.insert(upstream_call_log).values(
                    created_at=created_at or utc_now_iso(),
                    target_id=target_id,
                    method=method,
                    path=path,
                    http_status=http_status,
                    duration_ms=duration_ms,
                    service_request_id=service_request_id,
                    request_id=request_id,
                    error=error,
                )
            )
            return int(result.inserted_primary_key[0])

    def list_upstream_calls(
        self,
        *,
        since: str | None = None,
        target_id: int | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[dict[str, Any]], int]:
        conditions: list[sa.ColumnElement[bool]] = []
        if since is not None:
            conditions.append(upstream_call_log.c.created_at >= since)
        if target_id is not None:
            conditions.append(upstream_call_log.c.target_id == target_id)
        stmt = (
            sa.select(upstream_call_log)
            .where(*conditions)
            .order_by(upstream_call_log.c.id.desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        count_stmt = sa.select(sa.func.count()).select_from(upstream_call_log).where(*conditions)
        with self.engine.connect() as conn:
            total = int(conn.execute(count_stmt).scalar_one())
            rows = rows_to_dicts(conn.execute(stmt))
        return rows, total

    # --- integrity runs ---------------------------------------------------
    def start_integrity_run(
        self, *, triggered_by: int | None = None, started_at: str | None = None
    ) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.insert(integrity_runs).values(
                    started_at=started_at or utc_now_iso(),
                    status="running",
                    triggered_by=triggered_by,
                )
            )
            return int(result.inserted_primary_key[0])

    def finish_integrity_run(
        self,
        run_id: int,
        *,
        status: str,
        results: Any = None,
        finished_at: str | None = None,
    ) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.update(integrity_runs)
                .where(integrity_runs.c.id == run_id)
                .values(
                    status=status,
                    results_json=_json(results),
                    finished_at=finished_at or utc_now_iso(),
                )
            )
        return bool(result.rowcount)

    def get_integrity_run(self, run_id: int) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                sa.select(integrity_runs).where(integrity_runs.c.id == run_id)
            ).first()
        return row_to_dict(row) if row is not None else None

    def latest_integrity_run(self, *, status: str | None = None) -> dict[str, Any] | None:
        stmt = sa.select(integrity_runs)
        if status is not None:
            stmt = stmt.where(integrity_runs.c.status == status)
        stmt = stmt.order_by(integrity_runs.c.id.desc()).limit(1)
        with self.engine.connect() as conn:
            row = conn.execute(stmt).first()
        return row_to_dict(row) if row is not None else None

    def list_integrity_runs(self, *, limit: int = 50) -> list[dict[str, Any]]:
        stmt = sa.select(integrity_runs).order_by(integrity_runs.c.id.desc()).limit(limit)
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    # --- retention --------------------------------------------------------
    def prune_logs(
        self,
        *,
        slow_before: str,
        upstream_before: str,
        integrity_before: str,
    ) -> tuple[int, int, int]:
        with self.engine.begin() as conn:
            slow = conn.execute(
                sa.delete(slow_query_log).where(slow_query_log.c.created_at < slow_before)
            )
            upstream = conn.execute(
                sa.delete(upstream_call_log).where(upstream_call_log.c.created_at < upstream_before)
            )
            runs = conn.execute(
                sa.delete(integrity_runs).where(
                    integrity_runs.c.started_at < integrity_before,
                    integrity_runs.c.status != "running",
                )
            )
        return (
            int(slow.rowcount or 0),
            int(upstream.rowcount or 0),
            int(runs.rowcount or 0),
        )


__all__ = ["DiagnosticsRepo"]
