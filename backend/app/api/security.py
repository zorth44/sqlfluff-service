"""Authentication primitives: scrypt, sessions, CSRF, proxy/none modes, login limits.

The service never stores raw session tokens (only ``sha256(token)``) and never
logs passwords, tokens or password hashes (I10).  CSRF uses the double-submit
cookie pattern; in ``local`` mode the header must additionally match the CSRF
token stored on the session row.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import secrets
from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import Any, Protocol

from starlette.responses import Response

from ..clock import console_iso, utc_now
from ..config import IPNetwork, Settings
from ..constants import (
    LOGIN_MAX_FAILURES,
    LOGIN_WINDOW_SECONDS,
    PASSWORD_MIN_LENGTH,
)
from ..domain.enums import AuthMode
from ..errors import ErrorCode, OpsError

SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
SCRYPT_SALT_BYTES = 16
_MAX_PASSWORD_BYTES = 1024
_MAX_USERNAME_LENGTH = 128
_MAX_USER_AGENT_LENGTH = 512

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


# ---------------------------------------------------------------------------
# Password hashing
# ---------------------------------------------------------------------------
def hash_password(
    password: str,
    *,
    n: int = SCRYPT_N,
    r: int = SCRYPT_R,
    p: int = SCRYPT_P,
) -> str:
    """Hash a password as ``scrypt$N$r$p$salt_hex$hash_hex``."""
    if not isinstance(password, str) or not password:
        raise ValueError("password must be a non-empty string")
    if len(password.encode("utf-8")) > _MAX_PASSWORD_BYTES:
        raise ValueError("password is too long")
    salt = secrets.token_bytes(SCRYPT_SALT_BYTES)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=SCRYPT_DKLEN,
    )
    return f"scrypt${n}${r}${p}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str | None) -> bool:
    """Constant-time scrypt verification; malformed hashes fail closed."""
    if not encoded or not isinstance(encoded, str):
        return False
    if not isinstance(password, str) or not password:
        return False
    if len(password.encode("utf-8")) > _MAX_PASSWORD_BYTES:
        return False
    parts = encoded.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n, r, p = (int(parts[1]), int(parts[2]), int(parts[3]))
        salt = bytes.fromhex(parts[4])
        expected = bytes.fromhex(parts[5])
    except (TypeError, ValueError):
        return False
    # Bound attacker-controlled cost parameters embedded in a stolen hash.
    if not (2**12 <= n <= 2**17 and 1 <= r <= 16 and 1 <= p <= 4):
        return False
    if not salt or not expected:
        return False
    try:
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=len(expected),
        )
    except (ValueError, MemoryError):
        return False
    return hmac.compare_digest(actual, expected)


def needs_rehash(encoded: str | None) -> bool:
    if not encoded:
        return True
    parts = encoded.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return True
    try:
        return (int(parts[1]), int(parts[2]), int(parts[3])) != (
            SCRYPT_N,
            SCRYPT_R,
            SCRYPT_P,
        )
    except ValueError:
        return True


def validate_new_password(password: str) -> None:
    """Minimal password policy; messages never echo the password (I10)."""
    if not isinstance(password, str) or len(password) < PASSWORD_MIN_LENGTH:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            f"密码长度至少为 {PASSWORD_MIN_LENGTH} 位",
            details={"min_length": PASSWORD_MIN_LENGTH},
        )
    if len(password.encode("utf-8")) > _MAX_PASSWORD_BYTES:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "密码过长",
            details={"max_bytes": _MAX_PASSWORD_BYTES},
        )


# ---------------------------------------------------------------------------
# Tokens / cookies
# ---------------------------------------------------------------------------
def generate_session_token() -> str:
    return secrets.token_urlsafe(32)


def hash_session_token(token: str) -> str:
    """Session rows store ``sha256(cookie token)`` hex (never the raw token)."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def constant_time_compare(left: str | None, right: str | None) -> bool:
    if not left or not right:
        return False
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def set_session_cookies(
    response: Response,
    *,
    session_token: str,
    csrf_token: str,
    max_age: int,
    settings: Settings,
) -> None:
    response.set_cookie(
        settings.session_cookie_name,
        session_token,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        settings.csrf_cookie_name,
        csrf_token,
        max_age=max_age,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def ensure_csrf_cookie(
    response: Response,
    *,
    existing: str | None,
    settings: Settings,
    max_age: int | None = None,
) -> str:
    """Return an existing CSRF cookie or mint/set a new one (proxy/none modes)."""
    token = existing or generate_csrf_token()
    if existing is None:
        response.set_cookie(
            settings.csrf_cookie_name,
            token,
            max_age=max_age,
            httponly=False,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/",
        )
    return token


def clear_session_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        settings.session_cookie_name,
        path="/",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    response.delete_cookie(
        settings.csrf_cookie_name,
        path="/",
        secure=settings.cookie_secure,
        samesite="lax",
    )


# ---------------------------------------------------------------------------
# CSRF
# ---------------------------------------------------------------------------
def csrf_required(method: str) -> bool:
    return method.upper() not in _SAFE_METHODS


def validate_csrf(
    *,
    auth_mode: AuthMode | str,
    header_value: str | None,
    cookie_value: str | None,
    session_csrf: str | None = None,
) -> None:
    """Double-submit check; local mode also checks the session row token.

    ``none`` mode is a trusted offline-intranet mode, so CSRF is skipped
    entirely instead of requiring a cookie/header pair from direct API calls.
    """
    try:
        mode = AuthMode(auth_mode)
    except ValueError:
        mode = AuthMode.LOCAL
    if mode is AuthMode.NONE:
        return
    if not constant_time_compare(header_value, cookie_value):
        raise OpsError(ErrorCode.CSRF_INVALID)
    if mode is AuthMode.LOCAL and not constant_time_compare(header_value, session_csrf):
        raise OpsError(ErrorCode.CSRF_INVALID)


# ---------------------------------------------------------------------------
# Client / proxy identity
# ---------------------------------------------------------------------------
def safe_ip(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return text[:128]


def client_ip(request: Any) -> str | None:
    client = getattr(request, "client", None)
    return safe_ip(getattr(client, "host", None))


def safe_user_agent(value: str | None) -> str | None:
    if not value:
        return None
    return value[:_MAX_USER_AGENT_LENGTH]


def _header_lookup(headers: Mapping[str, Any], name: str) -> str | None:
    try:
        value = headers.get(name)
        if value is None:
            value = headers.get(name.lower())
        if value is not None:
            return str(value)
    except AttributeError:
        pass
    target = name.lower()
    for key, value in headers.items():
        if str(key).lower() == target:
            return str(value)
    return None


def normalize_username(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    if not text or len(text) > _MAX_USERNAME_LENGTH:
        return None
    if any(ord(char) < 32 for char in text):
        return None
    return text


def extract_proxy_username(headers: Mapping[str, Any], settings: Settings) -> str | None:
    return normalize_username(_header_lookup(headers, settings.proxy_header))


def client_is_trusted(client_host: str | None, networks: Sequence[IPNetwork]) -> bool:
    if not client_host or not networks:
        return False
    try:
        address = ipaddress.ip_address(client_host.split("%", 1)[0])
    except ValueError:
        return False
    return any(address in network for network in networks)


def resolve_proxy_username(
    headers: Mapping[str, Any], client_host: str | None, settings: Settings
) -> str | None:
    """Header value only when the direct peer is inside a trusted CIDR."""
    if not client_is_trusted(client_host, settings.proxy_trusted_networks):
        return None
    return extract_proxy_username(headers, settings)


# ---------------------------------------------------------------------------
# Login rate limit (durable, per username+IP: 5 failures / 15 min)
# ---------------------------------------------------------------------------
class LoginAttemptRepo(Protocol):
    def count_recent_failures(self, username: str, ip: str | None, *, since: str) -> int: ...

    def record_login_attempt(
        self,
        username: str,
        ip: str | None,
        success: bool,
        *,
        created_at: str | None = None,
    ) -> int: ...


class LoginRateLimiter:
    def __init__(
        self,
        repo: LoginAttemptRepo,
        *,
        max_failures: int = LOGIN_MAX_FAILURES,
        window_seconds: int = LOGIN_WINDOW_SECONDS,
    ) -> None:
        self._repo = repo
        self._max_failures = max_failures
        self._window_seconds = window_seconds

    def check(self, username: str, ip: str | None) -> None:
        since = console_iso(utc_now() - timedelta(seconds=self._window_seconds))
        failures = self._repo.count_recent_failures(username, ip, since=since)
        if failures >= self._max_failures:
            raise OpsError(
                ErrorCode.RATE_LIMITED,
                "登录失败次数过多，请稍后再试",
                details={"retry_after_s": self._window_seconds},
                headers={"Retry-After": str(self._window_seconds)},
            )

    def record(
        self,
        username: str,
        ip: str | None,
        *,
        success: bool,
        now: str | None = None,
    ) -> None:
        self._repo.record_login_attempt(username, ip, success, created_at=now)


__all__ = [
    "LoginAttemptRepo",
    "LoginRateLimiter",
    "SCRYPT_DKLEN",
    "SCRYPT_N",
    "SCRYPT_P",
    "SCRYPT_R",
    "client_ip",
    "client_is_trusted",
    "clear_session_cookies",
    "constant_time_compare",
    "csrf_required",
    "ensure_csrf_cookie",
    "extract_proxy_username",
    "generate_csrf_token",
    "generate_session_token",
    "hash_password",
    "hash_session_token",
    "needs_rehash",
    "normalize_username",
    "resolve_proxy_username",
    "safe_ip",
    "safe_user_agent",
    "set_session_cookies",
    "validate_csrf",
    "validate_new_password",
    "verify_password",
]
