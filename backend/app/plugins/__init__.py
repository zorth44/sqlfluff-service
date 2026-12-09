"""Extensible multi-service monitoring plugins (built-ins + registry)."""

from __future__ import annotations

from .base import (
    FieldType,
    PluginConfigError,
    PluginFieldSpec,
    PluginMetadata,
    ProbeResult,
    ProbeStatus,
    ServicePlugin,
    require_http_url,
)
from .http_generic_plugin import HttpGenericPlugin
from .mysql_probe_plugin import MysqlProbePlugin
from .registry import PluginRegistry, build_default_registry, get_registry
from .sqlfluff_plugin import SqlfluffPlugin

__all__ = [
    "FieldType",
    "HttpGenericPlugin",
    "MysqlProbePlugin",
    "PluginConfigError",
    "PluginFieldSpec",
    "PluginMetadata",
    "PluginRegistry",
    "ProbeResult",
    "ProbeStatus",
    "ServicePlugin",
    "SqlfluffPlugin",
    "build_default_registry",
    "get_registry",
    "require_http_url",
]
