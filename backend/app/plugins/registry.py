"""Plugin registry with a one-file extension recipe.

Adding a new monitored service type:

1. create ``app/plugins/my_service_plugin.py`` with a
   :class:`~app.plugins.base.ServicePlugin` subclass;
2. return a :class:`~app.plugins.base.PluginMetadata` (including
   ``config_schema``) from :meth:`metadata`;
3. implement ``async probe(config) -> ProbeResult``;
4. register it in :func:`build_default_registry` below (one line).

The API and Service Hub discover everything else dynamically:

.. code-block:: python

    # app/plugins/my_service_plugin.py
    from .base import PluginFieldSpec, PluginMetadata, ProbeResult, ServicePlugin

    class MyServicePlugin(ServicePlugin):
        def metadata(self) -> PluginMetadata:
            return PluginMetadata(
                plugin_type="my_service",
                display_name="我的服务",
                category="内部服务",
                description="探测 MyService 的 /healthz",
                icon="pulse",
                capabilities=("health",),
                config_schema=(
                    PluginFieldSpec(key="base_url", label="服务地址", required=True),
                ),
            )

        async def probe(self, config) -> ProbeResult:
            ...  # never raise for network failures; return ProbeResult(...)

    # app/plugins/registry.py
    registry.register(MyServicePlugin())
"""

from __future__ import annotations

from .base import PluginMetadata, ServicePlugin
from .http_generic_plugin import HttpGenericPlugin
from .mysql_probe_plugin import MysqlProbePlugin
from .sqlfluff_plugin import SqlfluffPlugin


class PluginRegistry:
    """In-process registry keyed by ``plugin_type``."""

    def __init__(self) -> None:
        self._plugins: dict[str, ServicePlugin] = {}

    def register(self, plugin: ServicePlugin) -> None:
        plugin_type = plugin.metadata().plugin_type
        if not plugin_type:
            raise ValueError("plugin_type must not be empty")
        if plugin_type in self._plugins:
            raise ValueError(f"plugin already registered: {plugin_type}")
        self._plugins[plugin_type] = plugin

    def get(self, plugin_type: str) -> ServicePlugin | None:
        return self._plugins.get(str(plugin_type))

    def require(self, plugin_type: str) -> ServicePlugin:
        plugin = self.get(plugin_type)
        if plugin is None:
            raise KeyError(f"unknown plugin type: {plugin_type!r}")
        return plugin

    def list_metadata(self) -> list[PluginMetadata]:
        return [plugin.metadata() for plugin in self._plugins.values()]

    def plugin_types(self) -> list[str]:
        return sorted(self._plugins)

    def __len__(self) -> int:
        return len(self._plugins)


def build_default_registry() -> PluginRegistry:
    """Register every built-in plugin (add new plugins here)."""
    registry = PluginRegistry()
    registry.register(SqlfluffPlugin())
    registry.register(HttpGenericPlugin())
    registry.register(MysqlProbePlugin())
    return registry


_registry: PluginRegistry | None = None


def get_registry() -> PluginRegistry:
    """Process-wide singleton registry."""
    global _registry
    if _registry is None:
        _registry = build_default_registry()
    return _registry


__all__ = [
    "PluginRegistry",
    "build_default_registry",
    "get_registry",
]
