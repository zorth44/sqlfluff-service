"""Saved SQL catalog and read-only console execution history.

Both tables live in the console SQLite database.  ``sql_text`` is stored
verbatim so operators can recall exactly what ran; the API layer decides
whether the caller may see it (``read.sql_text``).
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from ...clock import utc_now_iso
from ..models import query_history, row_to_dict, rows_to_dicts, saved_queries


class QueriesRepo:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    # --- saved queries ----------------------------------------------------
    def create_saved(
        self,
        name: str,
        sql_text: str,
        *,
        description: str = "",
        category: str = "自定义",
        now: str | None = None,
    ) -> dict[str, Any]:
        timestamp = now or utc_now_iso()
        try:
            with self.engine.begin() as conn:
                result = conn.execute(
                    sa.insert(saved_queries).values(
                        name=name,
                        description=description,
                        sql_text=sql_text,
                        category=category,
                        created_at=timestamp,
                        updated_at=timestamp,
                    )
                )
                query_id = int(result.inserted_primary_key[0])
        except IntegrityError as exc:
            raise ValueError("a saved query with this name already exists") from exc
        row = self.get_saved(query_id)
        if row is None:  # pragma: no cover - defensive
            raise RuntimeError("saved query insert succeeded but row is missing")
        return row

    def get_saved(self, query_id: int) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                sa.select(saved_queries).where(saved_queries.c.id == int(query_id))
            ).first()
        return row_to_dict(row) if row is not None else None

    def get_saved_by_name(self, name: str) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                sa.select(saved_queries).where(saved_queries.c.name == name)
            ).first()
        return row_to_dict(row) if row is not None else None

    def list_saved(self) -> list[dict[str, Any]]:
        stmt = sa.select(saved_queries).order_by(
            saved_queries.c.updated_at.desc(), saved_queries.c.id.desc()
        )
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    def delete_saved(self, query_id: int) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.delete(saved_queries).where(saved_queries.c.id == int(query_id))
            )
        return bool(result.rowcount)

    # --- execution history ------------------------------------------------
    def record_history(
        self,
        sql_text: str,
        *,
        dialect: str | None,
        row_count: int,
        duration_ms: int,
        status: str,
        error: str | None = None,
        now: str | None = None,
    ) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.insert(query_history).values(
                    sql_text=sql_text,
                    dialect=dialect,
                    row_count=max(0, int(row_count)),
                    duration_ms=max(0, int(duration_ms)),
                    status=status,
                    error=error,
                    created_at=now or utc_now_iso(),
                )
            )
            return int(result.inserted_primary_key[0])

    def list_history(
        self, *, page: int = 1, page_size: int = 50
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = (
            sa.select(query_history)
            .order_by(query_history.c.created_at.desc(), query_history.c.id.desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        count_stmt = sa.select(sa.func.count()).select_from(query_history)
        with self.engine.connect() as conn:
            total = int(conn.execute(count_stmt).scalar_one())
            rows = rows_to_dicts(conn.execute(stmt))
        return rows, total

    def prune_history_before(self, *, cutoff: str) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.delete(query_history).where(query_history.c.created_at < cutoff)
            )
        return int(result.rowcount or 0)


__all__ = ["QueriesRepo"]
