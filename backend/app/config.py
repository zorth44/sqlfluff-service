"""Typed application settings.

All runtime knobs come from environment variables (see architecture §8.3).
``OPS_*`` variables use the default prefix; variables owned by the existing
service (``SERVICE_DATABASE_URL``, ``MYSQL_*``, ``SOURCE_*``, poll intervals)
are mapped explicitly via ``validation_alias``.

Never log this object: some fields are ``SecretStr`` and URLs may embed
credentials (I10).  Use the resolved URL accessors only where a driver needs
them.
"""

from __future__ import annotations

import ipaddress
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .domain.enums import AuthMode, Role

IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


class Settings(BaseSettings):
    """Environment-backed settings for the ops console."""

    model_config = SettingsConfigDict(
        env_prefix="OPS_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )

    # --- process ---------------------------------------------------------
    app_name: str = "sqlfluff-ops-console"
    version: str = "1.0.0"
    log_level: str = "INFO"
    ui_title: str = "SQL 核验运维台"
    data_dir: Path = Path("/data")
    static_dir: Path = Path("/app/static")
    port: int = 8080

    # --- demo ------------------------------------------------------------
    demo_mode: bool = False
    # OPS_DEMO_SEED is documented both as the deterministic seed (42) and as
    # an enable flag (true).  Accept both; see demo_seed_value/demo_seed_enabled.
    demo_seed: str | int | bool = "true"
    demo_reset_on_start: bool = False
    demo_latency_ms: int = 60
    demo_chaos: bool = False

    # --- databases -------------------------------------------------------
    console_database_url: str | None = Field(default=None, validation_alias="CONSOLE_DATABASE_URL")
    service_database_url: str | None = Field(default=None, validation_alias="SERVICE_DATABASE_URL")
    mysql_database_host: str | None = Field(default=None, validation_alias="MYSQL_DATABASE_HOST")
    mysql_database_port: int = Field(default=3306, validation_alias="MYSQL_DATABASE_PORT")
    mysql_database_username: str | None = Field(
        default=None, validation_alias="MYSQL_DATABASE_USERNAME"
    )
    mysql_database_password: SecretStr | None = Field(
        default=None, validation_alias="MYSQL_DATABASE_PASSWORD"
    )
    mysql_database_name: str | None = Field(default=None, validation_alias="MYSQL_DATABASE_NAME")

    # --- source engine / budget -----------------------------------------
    source_pool_size: int = Field(default=3, validation_alias="SOURCE_POOL_SIZE", ge=1, le=16)
    source_max_execution_ms: int = Field(
        default=2000, validation_alias="SOURCE_MAX_EXECUTION_MS", ge=1
    )
    source_statement_timeout_s: int = Field(
        default=3, validation_alias="SOURCE_STATEMENT_TIMEOUT_S", ge=1
    )

    # --- background loops ------------------------------------------------
    poll_interval_seconds: int = Field(default=15, validation_alias="POLL_INTERVAL_SECONDS", ge=1)
    rollup_interval_seconds: int = Field(
        default=300, validation_alias="ROLLUP_INTERVAL_SECONDS", ge=1
    )
    health_poll_interval_seconds: int = Field(
        default=60, validation_alias="HEALTH_POLL_INTERVAL_SECONDS", ge=1
    )
    worker_snapshot_interval_seconds: int = Field(
        default=60, validation_alias="WORKER_SNAPSHOT_INTERVAL_SECONDS", ge=1
    )
    backfill_active_hours: str = "01:00-06:00"

    # --- auth ------------------------------------------------------------
    # Offline intranet default: zero-login direct access.  Set
    # OPS_AUTH_MODE=local or proxy explicitly to require authentication.
    auth_mode: AuthMode = AuthMode.NONE
    allow_insecure: bool = False
    cookie_secure: bool = False
    session_ttl_hours: int = Field(default=12, ge=1)
    session_idle_minutes: int = Field(default=60, ge=1)
    proxy_header: str = "X-Auth-Request-User"
    proxy_trusted_cidrs: str = ""
    proxy_default_role: Role = Role.VIEWER
    proxy_autocreate: bool = False
    bootstrap_admin_user: str | None = None
    bootstrap_admin_password: SecretStr | None = None
    mutations_enabled: bool = True

    # --- upstream / target policy ---------------------------------------
    allow_private_targets: bool = True
    target_allowlist: str = ""
    tls_verify_default: bool = True
    playground_enabled: bool = True
    upstream_connect_timeout_s: float = Field(default=3.0, gt=0)
    upstream_read_timeout_s: float = Field(default=20.0, gt=0)
    upstream_export_timeout_s: float = Field(default=120.0, gt=0)

    # --- validation ------------------------------------------------------
    @field_validator("auth_mode", mode="before")
    @classmethod
    def _normalise_auth_mode(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("proxy_default_role", mode="before")
    @classmethod
    def _normalise_role(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("log_level")
    @classmethod
    def _normalise_log_level(cls, value: str) -> str:
        level = value.strip().upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("OPS_LOG_LEVEL must be DEBUG/INFO/WARNING/ERROR/CRITICAL")
        return level

    @model_validator(mode="after")
    def _validate_auth_mode(self) -> Settings:
        # ``OPS_AUTH_MODE=none`` is the offline-intranet default and boots
        # without extra flags.  Proxy mode still requires trusted CIDRs.
        if self.auth_mode is AuthMode.PROXY and not self.proxy_trusted_cidrs.strip():
            raise ValueError(
                "OPS_AUTH_MODE=proxy requires OPS_PROXY_TRUSTED_CIDRS to be configured"
            )
        return self

    # --- derived paths / URLs -------------------------------------------
    @property
    def data_path(self) -> Path:
        return self.data_dir.expanduser()

    @property
    def demo_dir(self) -> Path:
        return self.data_path / "demo"

    @property
    def resolved_console_database_url(self) -> str:
        if self.console_database_url:
            return self.console_database_url
        if self.demo_mode:
            return f"sqlite:///{self.demo_dir / 'console.db'}"
        return f"sqlite:///{self.data_path / 'console.db'}"

    @property
    def resolved_service_database_url(self) -> str | None:
        if self.demo_mode and not self.service_database_url:
            return f"sqlite:///{self.demo_dir / 'service.db'}"
        if self.service_database_url:
            return _append_mysql_charset(self.service_database_url)
        return self.mysql_database_url

    @property
    def mysql_database_url(self) -> str | None:
        if not (self.mysql_database_host and self.mysql_database_username):
            return None
        if not self.mysql_database_name:
            return None
        password = (
            self.mysql_database_password.get_secret_value()
            if self.mysql_database_password is not None
            else ""
        )
        credentials = quote_plus(self.mysql_database_username)
        if password:
            credentials = f"{credentials}:{quote_plus(password)}"
        return (
            "mysql+pymysql://"
            f"{credentials}@{self.mysql_database_host}:{self.mysql_database_port}/"
            f"{quote_plus(self.mysql_database_name)}?charset=utf8mb4"
        )

    @property
    def source_is_sqlite(self) -> bool:
        url = self.resolved_service_database_url
        return bool(url and url.startswith("sqlite"))

    @property
    def console_is_sqlite(self) -> bool:
        return self.resolved_console_database_url.startswith("sqlite")

    # --- auth helpers ----------------------------------------------------
    @property
    def session_cookie_name(self) -> str:
        # __Host- cookies require Secure, Path=/ and no Domain attribute.
        return "__Host-ops_session" if self.cookie_secure else "ops_session"

    @property
    def csrf_cookie_name(self) -> str:
        return "ops_csrf"

    @property
    def csrf_header_name(self) -> str:
        return "X-Ops-CSRF"

    @property
    def session_ttl_seconds(self) -> int:
        return self.session_ttl_hours * 3600

    @property
    def session_idle_seconds(self) -> int:
        return self.session_idle_minutes * 60

    @property
    def proxy_trusted_networks(self) -> tuple[IPNetwork, ...]:
        return _parse_networks(self.proxy_trusted_cidrs)

    @property
    def target_allowlist_networks(self) -> tuple[IPNetwork, ...]:
        return _parse_networks(self.target_allowlist, allow_hostnames=False)

    @property
    def demo_seed_enabled(self) -> bool:
        value = self.demo_seed
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return value != 0
        text = value.strip().lower()
        if text.isdigit():
            return int(text) != 0
        return text not in {"", "0", "false", "no", "off", "none"}

    @property
    def demo_seed_value(self) -> int:
        value = self.demo_seed
        if isinstance(value, bool):
            return 42
        if isinstance(value, int):
            return value
        try:
            return int(value.strip())
        except ValueError:
            return 42

    def backfill_window(self) -> tuple[int, int] | None:
        """Parse ``OPS_BACKFILL_ACTIVE_HOURS`` into (start_minute, end_minute)."""
        raw = self.backfill_active_hours.strip()
        try:
            start_s, end_s = raw.split("-", 1)
            start_h, start_m = (int(part) for part in start_s.split(":"))
            end_h, end_m = (int(part) for part in end_s.split(":"))
        except (ValueError, TypeError):
            return None
        if not (0 <= start_h <= 23 and 0 <= end_h <= 24):
            return None
        return start_h * 60 + start_m, end_h * 60 + end_m


def _parse_networks(raw: str, *, allow_hostnames: bool = True) -> tuple[IPNetwork, ...]:
    networks: list[IPNetwork] = []
    for part in raw.split(","):
        item = part.strip()
        if not item:
            continue
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            if allow_hostnames:
                # Hostname entries are matched separately by callers that
                # support them; never silently widen trust.
                continue
            continue
    return tuple(networks)


def _append_mysql_charset(url: str) -> str:
    if "mysql" not in url or "charset=" in url:
        return url
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}charset=utf8mb4"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings singleton (cache cleared in tests)."""
    return Settings()


__all__ = ["IPNetwork", "Settings", "get_settings"]
