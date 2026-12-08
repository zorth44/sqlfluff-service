"""Saved views repository (own views + shared views)."""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from ...clock import utc_now_iso
from ..models import row_to_dict, rows_to_dicts, saved_views

_UPDATABLE = frozenset({"name", "query_json", "is_shared", "updated_at"})


class ViewsRepo:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def create(
        self,
        owner_id: int | None,
        module: str,
        name: str,
        query_json: str,
        *,
        is_shared: bool = False,
        now: str | None = None,
    ) -> dict[str, Any]:
        timestamp = now or utc_now_iso()
        try:
            with self.engine.begin() as conn:
                result = conn.execute(
                    sa.insert(saved_views).values(
                        owner_id=owner_id,
                        module=module,
                        name=name,
                        query_json=query_json,
                        is_shared=1 if is_shared else 0,
                        created_at=timestamp,
                        updated_at=timestamp,
                    )
                )
                view_id = int(result.inserted_primary_key[0])
        except IntegrityError as exc:
            raise ValueError("a view with this name already exists in this module") from exc
        row = self.get(view_id)
        if row is None:  # pragma: no cover - defensive
            raise RuntimeError("view insert succeeded but row is missing")
        return row

    def get(self, view_id: int) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(sa.select(saved_views).where(saved_views.c.id == view_id)).first()
        return row_to_dict(row) if row is not None else None

    def list_for_user(
        self,
        user_id: int,
        *,
        module: str | None = None,
        include_shared: bool = True,
        include_all: bool = False,
    ) -> list[dict[str, Any]]:
        stmt = sa.select(saved_views)
        if not include_all:
            visibility = saved_views.c.owner_id == user_id
            if include_shared:
                visibility = sa.or_(visibility, saved_views.c.is_shared == 1)
            stmt = stmt.where(visibility)
        if module is not None:
            stmt = stmt.where(saved_views.c.module == module)
        stmt = stmt.order_by(saved_views.c.module, saved_views.c.name)
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    def list_shared(self, *, module: str | None = None) -> list[dict[str, Any]]:
        stmt = sa.select(saved_views).where(saved_views.c.is_shared == 1)
        if module is not None:
            stmt = stmt.where(saved_views.c.module == module)
        stmt = stmt.order_by(saved_views.c.module, saved_views.c.name)
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    def update(self, view_id: int, **fields: Any) -> dict[str, Any] | None:
        values = {key: value for key, value in fields.items() if key in _UPDATABLE}
        if "is_shared" in values:
            values["is_shared"] = 1 if values["is_shared"] else 0
        values.setdefault("updated_at", utc_now_iso())
        try:
            with self.engine.begin() as conn:
                conn.execute(
                    sa.update(saved_views).where(saved_views.c.id == view_id).values(**values)
                )
        except IntegrityError as exc:
            raise ValueError("a view with this name already exists in this module") from exc
        return self.get(view_id)

    def delete(self, view_id: int) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(sa.delete(saved_views).where(saved_views.c.id == view_id))
        return bool(result.rowcount)


__all__ = ["ViewsRepo"]
