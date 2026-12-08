"""Authentication/session orchestration for local, proxy and insecure modes.

This module owns:
* local login with scrypt verification and durable login throttling,
* session validation (absolute TTL + idle timeout),
* proxy header identity and optional auto-provisioning,
* the synthetic admin used by ``OPS_AUTH_MODE=none``,
* password change/creation/reset helpers and permission checks.

Passwords and raw session tokens are never logged or audited (I10).
"""

from __future__ import annotations

import secrets
from contextlib import suppress
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy.exc import IntegrityError

from ..api.security import (
    LoginRateLimiter,
    constant_time_compare,
    generate_csrf_token,
    generate_session_token,
    hash_password,
    hash_session_token,
    needs_rehash,
    normalize_username,
    safe_ip,
    safe_user_agent,
    validate_csrf,
    validate_new_password,
    verify_password,
)
from ..clock import console_iso, parse_console_ts, utc_now
from ..config import Settings
from ..constants import has_permission
from ..domain.enums import AuthMode, Permission, Role
from ..errors import ErrorCode, OpsError
from ..store.repos.sessions import SessionsRepo
from ..store.repos.users import UsersRepo

# Verified against when a username does not exist, to keep timing uniform.
_DUMMY_HASH = hash_password("dummy-password-for-timing-only")
_TOUCH_INTERVAL_SECONDS = 60

SYNTHETIC_ADMIN_USERNAME = "insecure-admin"


@dataclass(frozen=True, slots=True)
class AuthIdentity:
    user_id: int | None
    username: str
    display_name: str
    role: Role
    auth_source: str
    must_change_password: bool
    auth_mode: AuthMode
    session_id: str | None = None
    csrf_token: str | None = None
    synthetic: bool = False

    def has_permission(self, permission: Permission | str) -> bool:
        return has_permission(self.role, permission)

    def require_permission(self, permission: Permission | str) -> None:
        if not self.has_permission(permission):
            raise OpsError(ErrorCode.FORBIDDEN, details={"permission": str(permission)})


@dataclass(frozen=True, slots=True)
class LoginResult:
    identity: AuthIdentity
    session_token: str
    csrf_token: str
    expires_at: str
    max_age: int


def public_user(row: dict[str, Any]) -> dict[str, Any]:
    """Whitelist user fields for API responses (never ``password_hash``)."""
    return {
        "id": row.get("id"),
        "username": row.get("username"),
        "display_name": row.get("display_name"),
        "role": row.get("role"),
        "is_active": bool(row.get("is_active")),
        "must_change_password": bool(row.get("must_change_password")),
        "auth_source": row.get("auth_source"),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
        "last_login_at": row.get("last_login_at"),
    }


def identity_from_user(
    row: dict[str, Any],
    *,
    auth_mode: AuthMode,
    session_id: str | None = None,
    csrf_token: str | None = None,
) -> AuthIdentity:
    return AuthIdentity(
        user_id=int(row["id"]) if row.get("id") is not None else None,
        username=str(row.get("username") or ""),
        display_name=str(row.get("display_name") or ""),
        role=Role(str(row.get("role") or Role.VIEWER.value)),
        auth_source=str(row.get("auth_source") or "local"),
        must_change_password=bool(row.get("must_change_password")),
        auth_mode=auth_mode,
        session_id=session_id,
        csrf_token=csrf_token,
    )


def synthetic_admin() -> AuthIdentity:
    return AuthIdentity(
        user_id=None,
        username=SYNTHETIC_ADMIN_USERNAME,
        display_name="无认证管理员",
        role=Role.ADMIN,
        auth_source="proxy",
        must_change_password=False,
        auth_mode=AuthMode.NONE,
        synthetic=True,
    )


class AuthService:
    def __init__(
        self,
        settings: Settings,
        users: UsersRepo,
        sessions: SessionsRepo,
        *,
        login_limiter: LoginRateLimiter | None = None,
    ) -> None:
        self._settings = settings
        self._users = users
        self._sessions = sessions
        self._login_limiter = login_limiter or LoginRateLimiter(sessions)

    # --- local login -----------------------------------------------------
    def login_local(
        self,
        username: str,
        password: str,
        *,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> LoginResult:
        if self._settings.auth_mode is not AuthMode.LOCAL:
            raise OpsError(ErrorCode.FORBIDDEN, "本地登录已禁用")
        candidate = normalize_username(username)
        rate_key = candidate or (username or "")[:128]
        self._login_limiter.check(rate_key, ip)

        user = self._users.get_by_username(candidate) if candidate else None
        if user is None or not user.get("is_active"):
            verify_password(password, _DUMMY_HASH)
            self._login_limiter.record(rate_key, ip, success=False)
            raise OpsError(ErrorCode.AUTH_INVALID)

        encoded = user.get("password_hash")
        if not encoded:
            verify_password(password, _DUMMY_HASH)
            self._login_limiter.record(rate_key, ip, success=False)
            raise OpsError(ErrorCode.AUTH_INVALID)

        if not verify_password(password, str(encoded)):
            self._login_limiter.record(rate_key, ip, success=False)
            raise OpsError(ErrorCode.AUTH_INVALID)

        if needs_rehash(str(encoded)):
            self._users.set_password(
                int(user["id"]),
                hash_password(password),
                must_change_password=bool(user.get("must_change_password")),
            )

        now = utc_now()
        expires = now + timedelta(seconds=self._settings.session_ttl_seconds)
        session_token = generate_session_token()
        csrf_token = generate_csrf_token()
        session_id = hash_session_token(session_token)
        self._sessions.create(
            session_id,
            int(user["id"]),
            csrf_token,
            created_at=console_iso(now),
            expires_at=console_iso(expires),
            last_seen_at=console_iso(now),
            ip=safe_ip(ip),
            user_agent=safe_user_agent(user_agent),
        )
        self._users.touch_login(int(user["id"]), now=console_iso(now))
        self._login_limiter.record(rate_key, ip, success=True, now=console_iso(now))

        identity = identity_from_user(
            user,
            auth_mode=AuthMode.LOCAL,
            session_id=session_id,
            csrf_token=csrf_token,
        )
        return LoginResult(
            identity=identity,
            session_token=session_token,
            csrf_token=csrf_token,
            expires_at=console_iso(expires),
            max_age=self._settings.session_ttl_seconds,
        )

    # --- sessions --------------------------------------------------------
    def authenticate_session(self, session_token: str | None) -> AuthIdentity:
        if not session_token:
            raise OpsError(ErrorCode.AUTH_REQUIRED)
        session_id = hash_session_token(session_token)
        row = self._sessions.get(session_id)
        if row is None:
            raise OpsError(ErrorCode.AUTH_REQUIRED)

        now = utc_now()
        expires_at = parse_console_ts(row.get("expires_at"))
        last_seen_at = parse_console_ts(row.get("last_seen_at"))
        if (
            expires_at is None
            or expires_at <= now
            or last_seen_at is None
            or (now - last_seen_at).total_seconds() > self._settings.session_idle_seconds
        ):
            self._sessions.delete(session_id)
            raise OpsError(ErrorCode.AUTH_REQUIRED)

        user = self._users.get_by_id(int(row["user_id"]))
        if user is None or not user.get("is_active"):
            self._sessions.delete(session_id)
            raise OpsError(ErrorCode.AUTH_REQUIRED)

        if (now - last_seen_at).total_seconds() >= _TOUCH_INTERVAL_SECONDS:
            self._sessions.touch(session_id, last_seen_at=console_iso(now))

        return identity_from_user(
            user,
            auth_mode=AuthMode.LOCAL,
            session_id=session_id,
            csrf_token=str(row["csrf_token"]),
        )

    def logout(self, session_token: str | None) -> bool:
        if not session_token:
            return False
        return self._sessions.delete(hash_session_token(session_token))

    def gc_sessions(self) -> dict[str, int]:
        """Delete absolutely-expired and idle sessions (session_gc loop)."""
        now = utc_now()
        expired = self._sessions.delete_expired(now=console_iso(now))
        idle_cutoff = console_iso(now - timedelta(seconds=self._settings.session_idle_seconds))
        idle = self._sessions.delete_idle_before(cutoff=idle_cutoff)
        return {"expired": expired, "idle": idle}

    # --- proxy / none ----------------------------------------------------
    def login_proxy(self, username: str | None, *, ip: str | None = None) -> AuthIdentity:
        if self._settings.auth_mode is not AuthMode.PROXY:
            raise OpsError(ErrorCode.AUTH_REQUIRED)
        normalized = normalize_username(username)
        if not normalized:
            raise OpsError(ErrorCode.AUTH_REQUIRED)

        user = self._users.get_by_username(normalized)
        if user is None:
            if not self._settings.proxy_autocreate:
                raise OpsError(ErrorCode.FORBIDDEN, "用户未授权")
            with suppress(IntegrityError):
                # A concurrent first request may create the same user; the
                # subsequent lookup resolves the race.
                self._users.create(
                    normalized,
                    None,
                    self._settings.proxy_default_role.value,
                    display_name=normalized,
                    auth_source="proxy",
                )
            user = self._users.get_by_username(normalized)
            if user is None:  # pragma: no cover - defensive
                raise OpsError(ErrorCode.FORBIDDEN, "用户未授权")

        if not user.get("is_active"):
            raise OpsError(ErrorCode.FORBIDDEN, "用户已禁用")
        return identity_from_user(user, auth_mode=AuthMode.PROXY)

    def resolve_identity(
        self,
        *,
        session_token: str | None = None,
        proxy_username: str | None = None,
    ) -> AuthIdentity:
        mode = self._settings.auth_mode
        if mode is AuthMode.LOCAL:
            return self.authenticate_session(session_token)
        if mode is AuthMode.PROXY:
            return self.login_proxy(proxy_username)
        if not self._settings.allow_insecure:
            raise OpsError(ErrorCode.FORBIDDEN)
        return synthetic_admin()

    def validate_request_csrf(
        self,
        identity: AuthIdentity,
        *,
        header_value: str | None,
        cookie_value: str | None,
    ) -> None:
        validate_csrf(
            auth_mode=identity.auth_mode,
            header_value=header_value,
            cookie_value=cookie_value,
            session_csrf=identity.csrf_token,
        )

    # --- permissions / kill switch --------------------------------------
    @staticmethod
    def require_permission(identity: AuthIdentity, permission: Permission | str) -> None:
        identity.require_permission(permission)

    def require_mutations_enabled(self) -> None:
        if not self._settings.mutations_enabled:
            raise OpsError(ErrorCode.MUTATIONS_DISABLED)

    # --- passwords / users ----------------------------------------------
    def change_password(
        self,
        identity: AuthIdentity,
        *,
        current_password: str,
        new_password: str,
    ) -> None:
        if identity.user_id is None or identity.auth_mode is not AuthMode.LOCAL:
            raise OpsError(ErrorCode.FORBIDDEN)
        user = self._users.get_by_id(identity.user_id)
        if user is None or not user.get("is_active"):
            raise OpsError(ErrorCode.AUTH_REQUIRED)
        if not verify_password(current_password, user.get("password_hash")):
            raise OpsError(ErrorCode.AUTH_INVALID, "当前密码错误")
        validate_new_password(new_password)
        self._users.set_password(
            identity.user_id, hash_password(new_password), must_change_password=False
        )
        for row in self._sessions.list_for_user(identity.user_id):
            if row.get("id") != identity.session_id:
                self._sessions.delete(str(row["id"]))

    def create_user(
        self,
        username: str,
        password: str,
        *,
        role: Role | str = Role.VIEWER,
        display_name: str = "",
        must_change_password: bool = True,
    ) -> dict[str, Any]:
        normalized = normalize_username(username)
        if not normalized:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                "用户名无效",
                details={"field": "username"},
            )
        validate_new_password(password)
        try:
            role_value = Role(role).value
        except ValueError as exc:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                "角色无效",
                details={"field": "role"},
            ) from exc
        try:
            row = self._users.create(
                normalized,
                hash_password(password),
                role_value,
                display_name=display_name,
                must_change_password=must_change_password,
            )
        except IntegrityError as exc:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                "用户名已存在",
                details={"field": "username"},
            ) from exc
        return public_user(row)

    def reset_password(
        self, user_id: int, *, new_password: str | None = None
    ) -> tuple[str, dict[str, Any]]:
        """Admin reset; returns the one-time plaintext password (caller must not log it)."""
        password = new_password or secrets.token_urlsafe(12)
        validate_new_password(password)
        if not self._users.set_password(
            user_id, hash_password(password), must_change_password=True
        ):
            raise OpsError(ErrorCode.NOT_FOUND, "用户不存在")
        self._sessions.delete_for_user(user_id)
        user = self._users.get_by_id(user_id)
        return password, public_user(user or {})

    def set_user_active(self, user_id: int, active: bool) -> dict[str, Any]:
        if not self._users.set_active(user_id, active):
            raise OpsError(ErrorCode.NOT_FOUND, "用户不存在")
        if not active:
            self._sessions.delete_for_user(user_id)
        user = self._users.get_by_id(user_id)
        return public_user(user or {})

    def set_user_role(self, user_id: int, role: Role | str) -> dict[str, Any]:
        try:
            role_value = Role(role).value
        except ValueError as exc:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                "角色无效",
                details={"field": "role"},
            ) from exc
        if not self._users.set_role(user_id, role_value):
            raise OpsError(ErrorCode.NOT_FOUND, "用户不存在")
        user = self._users.get_by_id(user_id)
        return public_user(user or {})

    @staticmethod
    def csrf_matches(left: str | None, right: str | None) -> bool:
        return constant_time_compare(left, right)


__all__ = [
    "AuthIdentity",
    "AuthService",
    "LoginResult",
    "SYNTHETIC_ADMIN_USERNAME",
    "identity_from_user",
    "public_user",
    "synthetic_admin",
]
