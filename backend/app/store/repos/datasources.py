"""Hot-swappable source datasource registry (console SQLite only).

A datasource row stores either structured MySQL/SQLite connection fields or a
``raw_url``.  Passwords are stored in the console database so the console can
reconnect after a restart; the API layer never returns them (only
``has_password`` and a masked URL).
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from ...clock import utc_now_iso
from ..models import datasources, row_to_dict, rows_to_dicts

_UPDATABLE = frozenset(
    {
        "name",
        "db_type",
        "host",
        "port",
        "username",
        "password",
        "database_name",
        "raw_url",
        "is_active",
        "last_status",
        "last_error",
        "last_tested_at",
        "updated_at",
    }
)


class DatasourcesRepo:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    # --- reads ------------------------------------------------------------
    def list_all(self) -> list[dict[str, Any]]:
        with self.engine.connect() as conn:
            return rows_to_dicts(
                conn.execute(sa.select(datasources).order_by(datasources.c.id))
            )

    def get(self, datasource_id: int) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                sa.select(datasources).where(datasources.c.id == int(datasource_id))
            ).first()
        return row_to_dict(row) if row is not None else None

    def get_active(self) -> dict[str, Any] | None:
        stmt = (
            sa.select(datasources)
            .where(datasources.c.is_active == 1)
            .order_by(datasources.c.id)
            .limit(1)
        )
        with self.engine.connect() as conn:
            row = conn.execute(stmt).first()
        return row_to_dict(row) if row is not None else None

    def get_by_name(self, name: str) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                sa.select(datasources).where(datasources.c.name == name)
            ).first()
        return row_to_dict(row) if row is not None else None

    # --- writes -----------------------------------------------------------
    def create(
        self,
        name: str,
        *,
        db_type: str = "mysql",
        host: str | None = None,
        port: int | None = 3306,
        username: str | None = None,
        password: str | None = None,
        database_name: str | None = None,
        raw_url: str | None = None,
        is_active: bool = False,
        now: str | None = None,
    ) -> dict[str, Any]:
        timestamp = now or utc_now_iso()
        with self.engine.begin() as conn:
            if is_active:
                conn.execute(
                    sa.update(datasources)
                    .where(datasources.c.is_active == 1)
                    .values(is_active=0, updated_at=timestamp)
                )
            result = conn.execute(
                sa.insert(datasources).values(
                    name=name,
                    db_type=db_type,
                    host=host,
                    port=port,
                    username=username,
                    password=password,
                    database_name=database_name,
                    raw_url=raw_url,
                    is_active=1 if is_active else 0,
                    created_at=timestamp,
                    updated_at=timestamp,
                )
            )
            datasource_id = int(result.inserted_primary_key[0])
        row = self.get(datasource_id)
        if row is None:  # pragma: no cover - defensive
            raise RuntimeError("datasource insert succeeded but row is missing")
        return row

    def update(self, datasource_id: int, **fields: Any) -> dict[str, Any] | None:
        values = {key: value for key, value in fields.items() if key in _UPDATABLE}
        if "is_active" in values:
            values["is_active"] = 1 if values["is_active"] else 0
        values.setdefault("updated_at", utc_now_iso())
        with self.engine.begin() as conn:
            conn.execute(
                sa.update(datasources)
                .where(datasources.c.id == int(datasource_id))
                .values(**values)
            )
        return self.get(datasource_id)

    def delete(self, datasource_id: int) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.delete(datasources).where(datasources.c.id == int(datasource_id))
            )
        return bool(result.rowcount)

    def set_active(self, datasource_id: int) -> dict[str, Any] | None:
        """Activate one row and deactivate every other row atomically."""
        target = int(datasource_id)
        timestamp = utc_now_iso()
        with self.engine.begin() as conn:
            exists = conn.execute(
                sa.select(datasources.c.id).where(datasources.c.id == target)
            ).first()
            if exists is None:
                return None
            conn.execute(
                sa.update(datasources)
                .where(datasources.c.id != target, datasources.c.is_active == 1)
                .values(is_active=0, updated_at=timestamp)
            )
            conn.execute(
                sa.update(datasources)
                .where(datasources.c.id == target)
                .values(is_active=1, updated_at=timestamp)
            )
        return self.get(target)

    def record_test_result(
        self,
        datasource_id: int,
        *,
        status: str,
        error: str | None = None,
        tested_at: str | None = None,
    ) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.update(datasources)
                .where(datasources.c.id == int(datasource_id))
                .values(
                    last_status=status,
                    last_error=error,
                    last_tested_at=tested_at or utc_now_iso(),
                    updated_at=utc_now_iso(),
                )
            )
        return bool(result.rowcount)


__all__ = ["DatasourcesRepo"]
