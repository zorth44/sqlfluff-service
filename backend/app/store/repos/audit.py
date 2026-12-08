"""Audit log repository.  Append-only at the database level (I7)."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from ..models import audit_log, row_to_dict, rows_to_dicts

_FILTER_COLUMNS = {
    "action": audit_log.c.action,
    "actor_id": audit_log.c.actor_id,
    "actor_name": audit_log.c.actor_name,
    "target_type": audit_log.c.target_type,
    "result": audit_log.c.result,
    "request_id": audit_log.c.request_id,
}


class AuditRepo:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def append(self, entry: Mapping[str, Any]) -> dict[str, Any]:
        values = dict(entry)
        values.pop("id", None)
        with self.engine.begin() as conn:
            result = conn.execute(sa.insert(audit_log).values(**values))
            audit_id = int(result.inserted_primary_key[0])
        row = self.get(audit_id)
        if row is None:  # pragma: no cover - defensive
            raise RuntimeError("audit insert succeeded but row is missing")
        return row

    def get(self, audit_id: int) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(sa.select(audit_log).where(audit_log.c.id == audit_id)).first()
        return row_to_dict(row) if row is not None else None

    def last_entry_hash(self) -> str | None:
        stmt = sa.select(audit_log.c.entry_hash).order_by(audit_log.c.id.desc()).limit(1)
        with self.engine.connect() as conn:
            row = conn.execute(stmt).first()
        return str(row[0]) if row is not None else None

    def last_entry(self) -> dict[str, Any] | None:
        stmt = sa.select(audit_log).order_by(audit_log.c.id.desc()).limit(1)
        with self.engine.connect() as conn:
            row = conn.execute(stmt).first()
        return row_to_dict(row) if row is not None else None

    def count(self) -> int:
        with self.engine.connect() as conn:
            return int(conn.execute(sa.select(sa.func.count()).select_from(audit_log)).scalar_one())

    def _filtered_stmt(
        self,
        *,
        action: str | None = None,
        actor_id: int | None = None,
        actor_name: str | None = None,
        target_type: str | None = None,
        result: str | None = None,
        request_id: str | None = None,
        created_from: str | None = None,
        created_to: str | None = None,
    ) -> sa.Select[Any]:
        stmt = sa.select(audit_log)
        filters = {
            "action": action,
            "actor_id": actor_id,
            "actor_name": actor_name,
            "target_type": target_type,
            "result": result,
            "request_id": request_id,
        }
        for key, value in filters.items():
            if value is not None:
                stmt = stmt.where(_FILTER_COLUMNS[key] == value)
        if created_from is not None:
            stmt = stmt.where(audit_log.c.created_at >= created_from)
        if created_to is not None:
            stmt = stmt.where(audit_log.c.created_at <= created_to)
        return stmt

    def list_entries(
        self,
        *,
        action: str | None = None,
        actor_id: int | None = None,
        actor_name: str | None = None,
        target_type: str | None = None,
        result: str | None = None,
        request_id: str | None = None,
        created_from: str | None = None,
        created_to: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[dict[str, Any]], int]:
        base = self._filtered_stmt(
            action=action,
            actor_id=actor_id,
            actor_name=actor_name,
            target_type=target_type,
            result=result,
            request_id=request_id,
            created_from=created_from,
            created_to=created_to,
        )
        count_stmt = sa.select(sa.func.count()).select_from(base.subquery())
        page = max(1, page)
        page_size = max(1, page_size)
        stmt = base.order_by(audit_log.c.id.desc()).limit(page_size).offset((page - 1) * page_size)
        with self.engine.connect() as conn:
            total = int(conn.execute(count_stmt).scalar_one())
            rows = rows_to_dicts(conn.execute(stmt))
        return rows, total

    def iter_entries(
        self,
        *,
        order: str = "asc",
        action: str | None = None,
        actor_id: int | None = None,
        target_type: str | None = None,
        result: str | None = None,
        created_from: str | None = None,
        created_to: str | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Stream audit rows for chain verification / export."""
        base = self._filtered_stmt(
            action=action,
            actor_id=actor_id,
            target_type=target_type,
            result=result,
            created_from=created_from,
            created_to=created_to,
        )
        ordering = audit_log.c.id.asc() if order.lower() != "desc" else audit_log.c.id.desc()
        stmt = base.order_by(ordering)
        with self.engine.connect() as conn:
            for row in conn.execute(stmt):
                yield row_to_dict(row)

    def iter_all_for_actor(self, actor_id: int, *, limit: int = 100) -> Sequence[dict[str, Any]]:
        stmt = (
            sa.select(audit_log)
            .where(audit_log.c.actor_id == actor_id)
            .order_by(audit_log.c.id.desc())
            .limit(limit)
        )
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))


__all__ = ["AuditRepo"]
