"""Service monitoring plugin contracts.

A plugin is a single file that subclasses :class:`ServicePlugin` and returns a
:class:`PluginMetadata` describing its dynamic configuration form.  The Service
Hub stores plugin configs as opaque JSON, masks secret fields for every API
response and calls :meth:`ServicePlugin.probe` on a schedule.

See :mod:`app.plugins.registry` for the one-file recipe that adds a new service
type to the console.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlsplit

FieldType = Literal["text", "number", "password", "boolean", "select"]
ProbeStatus = Literal["healthy", "warning", "unhealthy", "unreachable"]

_SECRET_MASK = "***"
_TRUTHY = frozenset({"1", "true", "yes", "on", "y"})
_FALSY = frozenset({"0", "false", "no", "off", "n", ""})


class PluginConfigError(ValueError):
    """A plugin configuration value is missing or invalid."""

    def __init__(self, message: str, *, field_key: str | None = None) -> None:
        self.field_key = field_key
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class PluginFieldSpec:
    """One dynamic form field rendered by the frontend."""

    key: str
    label: str
    field_type: FieldType = "text"
    required: bool = False
    default: Any = None
    placeholder: str | None = None
    options: tuple[dict[str, str], ...] = ()
    help_text: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "field_type": self.field_type,
            "type": self.field_type,
            "required": self.required,
            "default": self.default,
            "placeholder": self.placeholder,
            "options": [dict(option) for option in self.options],
            "help_text": self.help_text,
        }


@dataclass(frozen=True, slots=True)
class PluginMetadata:
    """Everything the UI needs to render and filter a plugin."""

    plugin_type: str
    display_name: str
    category: str
    description: str
    icon: str
    capabilities: tuple[str, ...] = ()
    config_schema: tuple[PluginFieldSpec, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "plugin_type": self.plugin_type,
            "display_name": self.display_name,
            "category": self.category,
            "description": self.description,
            "icon": self.icon,
            "capabilities": list(self.capabilities),
            "config_schema": [spec.to_dict() for spec in self.config_schema],
        }


@dataclass(frozen=True, slots=True)
class ProbeResult:
    """Normalized result of one live probe."""

    status: ProbeStatus
    latency_ms: int | None = None
    summary: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)
    details: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "latency_ms": self.latency_ms,
            "summary": self.summary,
            "metrics": dict(self.metrics),
            "details": dict(self.details),
            "error": self.error,
        }


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value == "")


def _coerce_number(spec: PluginFieldSpec, raw: Any) -> int | float:
    try:
        number = float(raw)
    except (TypeError, ValueError) as exc:
        raise PluginConfigError(
            f"{spec.label} 必须是数字", field_key=spec.key
        ) from exc
    if number != number or number in (float("inf"), float("-inf")):
        raise PluginConfigError(f"{spec.label} 必须是有限数字", field_key=spec.key)
    if isinstance(spec.default, int) and not isinstance(spec.default, bool):
        if not number.is_integer():
            raise PluginConfigError(f"{spec.label} 必须是整数", field_key=spec.key)
        return int(number)
    return number


def _coerce_boolean(spec: PluginFieldSpec, raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    text = str(raw).strip().lower()
    if text in _TRUTHY:
        return True
    if text in _FALSY:
        return False
    raise PluginConfigError(f"{spec.label} 必须是布尔值", field_key=spec.key)


def _coerce_value(spec: PluginFieldSpec, raw: Any) -> Any:
    if spec.field_type == "number":
        return _coerce_number(spec, raw)
    if spec.field_type == "boolean":
        return _coerce_boolean(spec, raw)
    if spec.field_type == "select":
        value = str(raw).strip()
        allowed = {option["value"] for option in spec.options}
        if value not in allowed:
            raise PluginConfigError(
                f"{spec.label} 必须是 {', '.join(sorted(allowed))} 之一",
                field_key=spec.key,
            )
        return value
    if spec.field_type == "password":
        return str(raw)
    return str(raw).strip()


def require_http_url(value: Any, *, field_key: str = "base_url") -> str:
    """Validate an internal HTTP(S) base URL (no credentials/query/fragment)."""
    text = str(value or "").strip().rstrip("/")
    try:
        parts = urlsplit(text)
    except ValueError as exc:
        raise PluginConfigError("URL 格式无效", field_key=field_key) from exc
    if parts.scheme.lower() not in {"http", "https"}:
        raise PluginConfigError("URL 必须以 http:// 或 https:// 开头", field_key=field_key)
    if not parts.hostname:
        raise PluginConfigError("URL 缺少主机名", field_key=field_key)
    if parts.username is not None or parts.password is not None:
        raise PluginConfigError("URL 不能内嵌账号密码", field_key=field_key)
    if parts.query or parts.fragment:
        raise PluginConfigError("URL 不能包含查询参数或片段", field_key=field_key)
    return text


class ServicePlugin(ABC):
    """Contract implemented by every monitored service type."""

    @abstractmethod
    def metadata(self) -> PluginMetadata:
        """Static plugin descriptor and dynamic config schema."""

    def validate_config(self, config: Mapping[str, Any]) -> dict[str, Any]:
        """Return a normalized, fully-defaulted config or raise.

        Every built-in plugin uses this implementation; a plugin may override
        it to enforce protocol-specific constraints.
        """
        schema = self.metadata().config_schema
        normalized: dict[str, Any] = {}
        for spec in schema:
            raw = config.get(spec.key)
            blank = _is_blank(raw)
            if blank:
                if spec.required:
                    raise PluginConfigError(
                        f"{spec.label} 为必填项", field_key=spec.key
                    )
                normalized[spec.key] = spec.default
                continue
            normalized[spec.key] = _coerce_value(spec, raw)
        return normalized

    def mask_config(self, config: Mapping[str, Any]) -> dict[str, Any]:
        """Mask password fields before returning a config to the API."""
        masked: dict[str, Any] = {}
        for spec in self.metadata().config_schema:
            value = config.get(spec.key)
            if spec.field_type == "password" and not _is_blank(value):
                masked[spec.key] = _SECRET_MASK
            else:
                masked[spec.key] = value
        return masked

    @abstractmethod
    async def probe(self, config: Mapping[str, Any]) -> ProbeResult:
        """Run one live probe and never raise for network/driver failures."""


__all__ = [
    "FieldType",
    "PluginConfigError",
    "PluginFieldSpec",
    "PluginMetadata",
    "ProbeResult",
    "ProbeStatus",
    "ServicePlugin",
    "require_http_url",
]
