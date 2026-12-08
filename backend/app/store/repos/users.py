"""Users repository (console SQLite)."""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from ...clock import utc_now_iso
from ..models import row_to_dict, rows_to_dicts, users

_UPDATABLE = frozenset(
    {
        "username",
        "display_name",
        "password_hash",
        "role",
        "is_active",
        "must_change_password",
        "auth_source",
        "last_login_at",
        "updated_at",
    }
)


class UsersRepo:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def create(
        self,
        username: str,
        password_hash: str | None,
        role: str,
        *,
        display_name: str = "",
        auth_source: str = "local",
        is_active: bool = True,
        must_change_password: bool = False,
        now: str | None = None,
    ) -> dict[str, Any]:
        timestamp = now or utc_now_iso()
        values = {
            "username": username,
            "display_name": display_name,
            "password_hash": password_hash,
            "role": role,
            "is_active": 1 if is_active else 0,
            "must_change_password": 1 if must_change_password else 0,
            "auth_source": auth_source,
            "created_at": timestamp,
            "updated_at": timestamp,
        }
        with self.engine.begin() as conn:
            result = conn.execute(sa.insert(users).values(**values))
            user_id = int(result.inserted_primary_key[0])
        row = self.get_by_id(user_id)
        if row is None:  # pragma: no cover - defensive
            raise RuntimeError("user insert succeeded but row is missing")
        return row

    def get_by_id(self, user_id: int) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(sa.select(users).where(users.c.id == user_id)).first()
        return row_to_dict(row) if row is not None else None

    def get_by_username(self, username: str) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(sa.select(users).where(users.c.username == username)).first()
        return row_to_dict(row) if row is not None else None

    def list(
        self,
        *,
        active_only: bool = False,
        role: str | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        stmt = sa.select(users).order_by(users.c.id)
        if active_only:
            stmt = stmt.where(users.c.is_active == 1)
        if role is not None:
            stmt = stmt.where(users.c.role == role)
        stmt = stmt.limit(limit).offset(offset)
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    def count(self, *, active_only: bool = False) -> int:
        stmt = sa.select(sa.func.count()).select_from(users)
        if active_only:
            stmt = stmt.where(users.c.is_active == 1)
        with self.engine.connect() as conn:
            return int(conn.execute(stmt).scalar_one())

    def count_active_admins(self) -> int:
        stmt = (
            sa.select(sa.func.count())
            .select_from(users)
            .where(users.c.role == "admin", users.c.is_active == 1)
        )
        with self.engine.connect() as conn:
            return int(conn.execute(stmt).scalar_one())

    def update(self, user_id: int, **fields: Any) -> dict[str, Any] | None:
        values = {
            key: (value.value if hasattr(value, "value") else value)
            for key, value in fields.items()
            if key in _UPDATABLE
        }
        if "is_active" in values:
            values["is_active"] = 1 if values["is_active"] else 0
        if "must_change_password" in values:
            values["must_change_password"] = 1 if values["must_change_password"] else 0
        values.setdefault("updated_at", utc_now_iso())
        if not values:
            return self.get_by_id(user_id)
        with self.engine.begin() as conn:
            conn.execute(sa.update(users).where(users.c.id == user_id).values(**values))
        return self.get_by_id(user_id)

    def set_password(
        self,
        user_id: int,
        password_hash: str,
        *,
        must_change_password: bool = False,
        now: str | None = None,
    ) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.update(users)
                .where(users.c.id == user_id)
                .values(
                    password_hash=password_hash,
                    must_change_password=1 if must_change_password else 0,
                    updated_at=now or utc_now_iso(),
                )
            )
        return bool(result.rowcount)

    def set_role(self, user_id: int, role: str, *, now: str | None = None) -> bool:
        return self._set_fields(user_id, role=role, updated_at=now or utc_now_iso())

    def set_active(self, user_id: int, active: bool, *, now: str | None = None) -> bool:
        return self._set_fields(
            user_id, is_active=1 if active else 0, updated_at=now or utc_now_iso()
        )

    def touch_login(self, user_id: int, *, now: str | None = None) -> bool:
        timestamp = now or utc_now_iso()
        return self._set_fields(user_id, last_login_at=timestamp, updated_at=timestamp)

    def _set_fields(self, user_id: int, **fields: Any) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(sa.update(users).where(users.c.id == user_id).values(**fields))
        return bool(result.rowcount)

    def delete(self, user_id: int) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(sa.delete(users).where(users.c.id == user_id))
        return bool(result.rowcount)


__all__ = ["UsersRepo"]
