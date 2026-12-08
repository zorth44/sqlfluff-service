"""Application bootstrap: console DB, bootstrap admin, demo seed and first sync.

Order matters:

1. create/init the console SQLite store;
2. create the bootstrap admin (first boot only);
3. when ``OPS_DEMO_MODE=true`` seed the demo service DB if empty (or reset),
   ensure the four demo targets and seed console extras;
4. build the read-only source engine + upstream client + services;
5. in demo mode run one poller/backfill, rollup and health pass so every screen
   renders immediately.

A missing or unreachable source never aborts boot (I8): the context still
carries the console store and a degraded source marker.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.engine import Engine

from ..api.security import hash_password, normalize_username
from ..config import Settings
from ..demo.seeder import (
    SeedSummary,
    clear_console_demo_data,
    ensure_demo_targets,
    seed_demo,
    service_db_has_rows,
)
from ..domain.enums import Role
from ..source.engine import (
    SourceEngineInfo,
    create_source_engine_gracefully,
    create_writable_sqlite_engine,
)
from ..source.repo import SourceRepo
from ..store import Repos, check_store_health, create_console_engine, init_console_store
from ..upstream.base import ServiceClient
from ..upstream.demo_client import DemoServiceClient
from ..upstream.http_client import HttpServiceClient
from .demo_service import DemoService
from .health_poller import HealthPoller
from .integrity_service import IntegrityService
from .poller import Poller
from .retention_service import RetentionService
from .rollup_service import RollupService

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class BootstrapContext:
    settings: Settings
    console_engine: Engine
    repos: Repos
    source: SourceRepo | None
    source_engine: Engine | None
    source_available: bool
    source_error: str | None
    service_client: ServiceClient | None
    poller: Poller | None
    health_poller: HealthPoller | None
    rollup_service: RollupService
    integrity_service: IntegrityService
    retention_service: RetentionService
    demo_service: DemoService
    demo_seeded: bool = False
    demo_summary: SeedSummary | None = None
    startup: dict[str, Any] = field(default_factory=dict)

    def source_status(self) -> dict[str, Any]:
        return {
            "configured": self.source is not None,
            "available": self.source_available,
            "error": self.source_error,
        }


def ensure_bootstrap_admin(settings: Settings, repos: Repos) -> dict[str, Any] | None:
    """Create the configured first-boot admin when it does not exist."""
    raw_username = settings.bootstrap_admin_user
    password = settings.bootstrap_admin_password
    if not raw_username or password is None:
        return None
    username = normalize_username(raw_username)
    if not username:
        logger.warning("bootstrap_admin_invalid_username")
        return None
    if repos.users.get_by_username(username) is not None:
        return None
    user = repos.users.create(
        username,
        hash_password(password.get_secret_value()),
        Role.ADMIN.value,
        display_name=username,
        must_change_password=False,
    )
    logger.info("bootstrap_admin_created", extra={"username": username})
    return user


def _service_db_empty(url: str) -> bool:
    engine = create_writable_sqlite_engine(url)
    try:
        return not service_db_has_rows(engine)
    finally:
        engine.dispose()


async def bootstrap(settings: Settings) -> BootstrapContext:
    if settings.demo_mode:
        settings.demo_dir.mkdir(parents=True, exist_ok=True)

    console_engine = create_console_engine(settings.resolved_console_database_url)
    init_console_store(console_engine)
    health = check_store_health(console_engine)
    if not health.ok:  # pragma: no cover - DDL failure is fatal by design
        raise RuntimeError(f"console store not healthy: {health.error}")
    repos = Repos.from_engine(console_engine)
    ensure_bootstrap_admin(settings, repos)

    startup: dict[str, Any] = {}
    demo_seeded = False
    demo_summary: SeedSummary | None = None
    if settings.demo_mode:
        url = settings.resolved_service_database_url
        if not url:
            raise RuntimeError("demo mode requires a service database URL")
        need_seed = settings.demo_reset_on_start or (
            settings.demo_seed_enabled and _service_db_empty(url)
        )
        if need_seed:
            if settings.demo_reset_on_start:
                clear_console_demo_data(console_engine)
            demo_summary = await asyncio.to_thread(seed_demo, settings, console_engine)
            demo_seeded = True
            startup["seeded"] = demo_summary.to_dict()
        ensure_demo_targets(console_engine)

    source_info: SourceEngineInfo = create_source_engine_gracefully(settings)
    source: SourceRepo | None = None
    if source_info.engine is not None:
        source = SourceRepo(
            source_info.engine, settings=settings, diagnostics=repos.diagnostics
        )

    service_client: ServiceClient | None
    if settings.demo_mode:
        service_client = DemoServiceClient(settings, diagnostics=repos.diagnostics)
    else:
        service_client = HttpServiceClient(settings, diagnostics=repos.diagnostics)

    poller = Poller(settings, source, repos)
    health_poller = HealthPoller(settings, service_client, repos)
    rollup_service = RollupService(settings, repos)
    integrity_service = IntegrityService(settings, repos, source)
    retention_service = RetentionService(settings, repos)
    demo_service = DemoService(settings, console_engine, repos)

    context = BootstrapContext(
        settings=settings,
        console_engine=console_engine,
        repos=repos,
        source=source,
        source_engine=source_info.engine,
        source_available=source_info.available,
        source_error=source_info.error,
        service_client=service_client,
        poller=poller,
        health_poller=health_poller,
        rollup_service=rollup_service,
        integrity_service=integrity_service,
        retention_service=retention_service,
        demo_service=demo_service,
        demo_seeded=demo_seeded,
        demo_summary=demo_summary,
        startup=startup,
    )

    if settings.demo_mode:
        context.startup["initial_sync"] = await _run_initial_demo_passes(context)
    return context


async def _run_initial_demo_passes(context: BootstrapContext) -> dict[str, Any]:
    """One poller/backfill, rollup and health pass; failures degrade, never abort."""
    result: dict[str, Any] = {}
    if context.poller is not None:
        try:
            result["poller"] = await context.poller.run_initial_sync()
        except Exception as exc:
            logger.warning("initial_poller_failed", extra={"error": type(exc).__name__})
            result["poller"] = {"error": type(exc).__name__}
    try:
        result["rollup"] = await context.rollup_service.run_once_async()
    except Exception as exc:
        logger.warning("initial_rollup_failed", extra={"error": type(exc).__name__})
        result["rollup"] = {"error": type(exc).__name__}
    if context.health_poller is not None:
        try:
            result["health"] = await context.health_poller.poll_once()
        except Exception as exc:
            logger.warning("initial_health_failed", extra={"error": type(exc).__name__})
            result["health"] = {"error": type(exc).__name__}
    try:
        result["integrity"] = await context.integrity_service.run()
    except Exception as exc:
        logger.warning("initial_integrity_failed", extra={"error": type(exc).__name__})
        result["integrity"] = {"error": type(exc).__name__}
    return result


def bootstrap_sync(settings: Settings) -> BootstrapContext:
    """Synchronous convenience wrapper for CLI/tests."""
    return asyncio.run(bootstrap(settings))


async def shutdown(context: BootstrapContext) -> None:
    """Best-effort shutdown for engines/clients owned by the context."""
    if context.service_client is not None:
        try:
            await context.service_client.aclose()
        except Exception:
            logger.debug("service_client_close_failed")
    if context.source_engine is not None:
        context.source_engine.dispose()


__all__ = [
    "BootstrapContext",
    "bootstrap",
    "bootstrap_sync",
    "ensure_bootstrap_admin",
    "shutdown",
]
