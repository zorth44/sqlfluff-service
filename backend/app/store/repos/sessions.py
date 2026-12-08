"""Sessions and login-attempt repository."""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from ...clock import utc_now_iso
from ..models import login_attempts, row_to_dict, rows_to_dicts, sessions


class SessionsRepo:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    # --- sessions --------------------------------------------------------
    def create(
        self,
        session_id: str,
        user_id: int,
        csrf_token: str,
        *,
        created_at: str,
        expires_at: str,
        last_seen_at: str | None = None,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> dict[str, Any]:
        values = {
            "id": session_id,
            "user_id": user_id,
            "csrf_token": csrf_token,
            "created_at": created_at,
            "expires_at": expires_at,
            "last_seen_at": last_seen_at or created_at,
            "ip": ip,
            "user_agent": user_agent,
        }
        with self.engine.begin() as conn:
            conn.execute(sa.insert(sessions).values(**values))
        row = self.get(session_id)
        if row is None:  # pragma: no cover - defensive
            raise RuntimeError("session insert succeeded but row is missing")
        return row

    def get(self, session_id: str) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(sa.select(sessions).where(sessions.c.id == session_id)).first()
        return row_to_dict(row) if row is not None else None

    def touch(self, session_id: str, *, last_seen_at: str | None = None) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.update(sessions)
                .where(sessions.c.id == session_id)
                .values(last_seen_at=last_seen_at or utc_now_iso())
            )
        return bool(result.rowcount)

    def delete(self, session_id: str) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(sa.delete(sessions).where(sessions.c.id == session_id))
        return bool(result.rowcount)

    def delete_for_user(self, user_id: int) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(sa.delete(sessions).where(sessions.c.user_id == user_id))
        return int(result.rowcount or 0)

    def delete_expired(self, *, now: str | None = None) -> int:
        cutoff = now or utc_now_iso()
        with self.engine.begin() as conn:
            result = conn.execute(sa.delete(sessions).where(sessions.c.expires_at <= cutoff))
        return int(result.rowcount or 0)

    def delete_idle_before(self, *, cutoff: str) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(sa.delete(sessions).where(sessions.c.last_seen_at < cutoff))
        return int(result.rowcount or 0)

    def list_for_user(self, user_id: int) -> list[dict[str, Any]]:
        stmt = (
            sa.select(sessions)
            .where(sessions.c.user_id == user_id)
            .order_by(sessions.c.last_seen_at.desc())
        )
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    # --- login attempts (rate limit) ------------------------------------
    def record_login_attempt(
        self,
        username: str,
        ip: str | None,
        success: bool,
        *,
        created_at: str | None = None,
    ) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.insert(login_attempts).values(
                    username=username,
                    ip=ip,
                    success=1 if success else 0,
                    created_at=created_at or utc_now_iso(),
                )
            )
            return int(result.inserted_primary_key[0])

    def count_recent_failures(self, username: str, ip: str | None, *, since: str) -> int:
        stmt = (
            sa.select(sa.func.count())
            .select_from(login_attempts)
            .where(
                login_attempts.c.username == username,
                login_attempts.c.success == 0,
                login_attempts.c.created_at >= since,
            )
        )
        if ip is None:
            stmt = stmt.where(login_attempts.c.ip.is_(None))
        else:
            stmt = stmt.where(login_attempts.c.ip == ip)
        with self.engine.connect() as conn:
            return int(conn.execute(stmt).scalar_one())

    def latest_attempt(self, username: str, ip: str | None) -> dict[str, Any] | None:
        stmt = sa.select(login_attempts).where(login_attempts.c.username == username)
        if ip is None:
            stmt = stmt.where(login_attempts.c.ip.is_(None))
        else:
            stmt = stmt.where(login_attempts.c.ip == ip)
        stmt = stmt.order_by(login_attempts.c.id.desc()).limit(1)
        with self.engine.connect() as conn:
            row = conn.execute(stmt).first()
        return row_to_dict(row) if row is not None else None

    def prune_login_attempts(self, *, before: str, keep_success: bool = True) -> int:
        stmt = sa.delete(login_attempts).where(login_attempts.c.created_at < before)
        if keep_success:
            stmt = stmt.where(login_attempts.c.success == 0)
        with self.engine.begin() as conn:
            result = conn.execute(stmt)
        return int(result.rowcount or 0)


__all__ = ["SessionsRepo"]
