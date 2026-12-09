"""FastAPI application factory, lifespan boot and background loops (§1.1, §8).

Boot order is delegated to :func:`app.services.bootstrap.bootstrap`: console DB,
bootstrap admin, demo seed, source engine probe, services, then (demo only) one
poller/rollup/health pass.  A missing source never aborts boot (I8).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import FileResponse, Response

from .api.deps import AppContainer
from .api.middleware import DegradedState, install_middlewares
from .api.rate_limit import SlidingWindowRateLimiter
from .api.routers import build_router
from .api.singleflight import SingleFlightTTLCache
from .clock import (
    SourceClock,
    classify_worker_state,
    console_iso,
    parse_ts,
    utc_now,
    utc_now_iso,
    worker_heartbeat_age_s,
)
from .config import Settings, get_settings
from .errors import ErrorCode, OpsError, install_error_handlers
from .logging import configure_logging
from .services.audit_service import AuditService
from .services.auth_service import AuthService
from .services.bootstrap import BootstrapContext, bootstrap, shutdown
from .services.datasource_service import DatasourceService
from .services.explorer_service import ExplorerService
from .services.poller import TICK_BUSY
from .services.service_hub_service import ServiceHubService
from .source.budget import SourceError

logger = logging.getLogger(__name__)

SESSION_GC_INTERVAL_SECONDS = 300


def _build_container(
    settings: Settings, context: BootstrapContext, degraded_state: DegradedState
) -> AppContainer:
    auth_service = AuthService(settings, context.repos.users, context.repos.sessions)
    audit_service = AuditService(context.repos.audit)
    return AppContainer(
        settings=settings,
        console_engine=context.console_engine,
        repos=context.repos,
        source_engine=context.source_engine,
        source_repo=context.source,
        source_available=context.source_available,
        source_error=context.source_error,
        upstream_client=context.service_client,
        cache=SingleFlightTTLCache(max_entries=256),
        rate_limiter=SlidingWindowRateLimiter(),
        auth_service=auth_service,
        audit_service=audit_service,
        poller=context.poller,
        health_poller=context.health_poller,
        rollup_service=context.rollup_service,
        integrity_service=context.integrity_service,
        retention_service=context.retention_service,
        demo_service=context.demo_service,
        datasource_service=DatasourceService(settings, context.repos),
        explorer_service=ExplorerService(context.repos),
        service_hub_service=ServiceHubService(settings, context.repos),
        source_datasource_id=context.source_datasource_id,
        source_fingerprint=context.source_fingerprint,
        degraded_state=degraded_state,
        startup=dict(context.startup),
    )


# ---------------------------------------------------------------------------
# Background loops
# ---------------------------------------------------------------------------
async def _poller_loop(container: AppContainer) -> None:
    poller = container.poller
    if poller is None:
        return
    while True:
        try:
            stats = await poller.run_once()
            error = stats.get("error")
            if error == TICK_BUSY:
                # Another pass (backfill/manual refresh) owns the tick lock.
                await asyncio.sleep(container.settings.poll_interval_seconds)
                continue
            if container.source_repo is None:
                # Keep a specific activation/build error instead of replacing
                # it with the generic "not configured" poll message.
                container.source_available = False
                container.degraded_state.set(True)
            else:
                container.source_available = error is None
                container.source_error = str(error) if error else None
                container.degraded_state.set(error is not None)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("poller_loop_failed")
        await asyncio.sleep(container.settings.poll_interval_seconds)


async def _backfill_loop(container: AppContainer) -> None:
    poller = container.poller
    if poller is None:
        return
    try:
        await poller.run_backfill_forever()
    except asyncio.CancelledError:
        raise


async def _health_loop(container: AppContainer) -> None:
    poller = container.health_poller
    if poller is None:
        return
    await poller.run_forever()


async def _rollup_loop(container: AppContainer) -> None:
    await container.rollup_service.run_forever()


async def _retention_loop(container: AppContainer) -> None:
    await container.retention_service.run_forever()


async def _service_probe_loop(container: AppContainer) -> None:
    await container.service_hub_service.run_forever()


async def _session_gc_loop(container: AppContainer) -> None:
    while True:
        await asyncio.sleep(SESSION_GC_INTERVAL_SECONDS)
        try:
            await asyncio.to_thread(container.auth_service.gc_sessions)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("session_gc_failed")


def _snapshot_workers_sync(container: AppContainer) -> int:
    source = container.source_repo
    if source is None:
        return 0
    try:
        workers = source.workers()
    except SourceError:
        return 0
    try:
        clock: SourceClock | None = source.clock()
    except SourceError:
        clock = None
    now = utc_now()
    observed_at = utc_now_iso()
    written = 0
    for worker in workers:
        worker_id = str(worker.get("worker_id") or "")
        if not worker_id:
            continue
        heartbeat = parse_ts(worker.get("heartbeat_at"))
        clock_kwargs = {
            "console_now": now,
            "db_now": clock.db_now if clock is not None else None,
            "db_utc_now": clock.db_utc_now if clock is not None else None,
        }
        state = classify_worker_state(
            str(worker.get("status") or ""),
            heartbeat,
            stopped=worker.get("stopped_at") is not None,
            **clock_kwargs,
        )
        age = worker_heartbeat_age_s(heartbeat, **clock_kwargs)
        console_heartbeat = (
            now - timedelta(seconds=max(0, int(age))) if age is not None else None
        )
        container.repos.read_model.insert_worker_snapshot(
            worker_id,
            state=state,
            observed_at=observed_at,
            hostname=worker.get("hostname"),
            pid=int(worker.get("pid") or 0),
            status=worker.get("status"),
            heartbeat_at=(
                console_iso(console_heartbeat)
                if console_heartbeat is not None
                else None
            ),
            current_task_count=int(worker.get("current_task_count") or 0),
        )
        written += 1
    return written


async def _worker_snapshot_loop(container: AppContainer) -> None:
    while True:
        await asyncio.sleep(container.settings.worker_snapshot_interval_seconds)
        try:
            await asyncio.to_thread(_snapshot_workers_sync, container)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("worker_snapshot_failed")


def _start_background_tasks(container: AppContainer) -> list[asyncio.Task[Any]]:
    tasks: list[asyncio.Task[Any]] = [
        asyncio.create_task(_poller_loop(container), name="ops-poller"),
        asyncio.create_task(_backfill_loop(container), name="ops-backfill"),
        asyncio.create_task(_worker_snapshot_loop(container), name="ops-worker-snapshot"),
        asyncio.create_task(_rollup_loop(container), name="ops-rollup"),
        asyncio.create_task(_retention_loop(container), name="ops-retention"),
        asyncio.create_task(_service_probe_loop(container), name="ops-service-probe"),
        asyncio.create_task(_session_gc_loop(container), name="ops-session-gc"),
    ]
    if container.health_poller is not None:
        tasks.append(
            asyncio.create_task(_health_loop(container), name="ops-health-poller")
        )
    return tasks


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------
def _make_lifespan(
    app: FastAPI, degraded_state: DegradedState
) -> Any:
    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        settings: Settings = app.state.settings
        configure_logging(settings.log_level)
        context = await bootstrap(settings)
        container = _build_container(settings, context, degraded_state)
        app.state.container = container
        degraded_state.set(container.source_repo is None or not container.source_available)
        if settings.demo_mode:
            try:
                await container.rollup_service.run_once_async(days=90)
            except Exception:
                logger.exception("demo_initial_rollup_failed")
        tasks = _start_background_tasks(container)
        logger.info(
            "ops_console_started",
            extra={
                "demo_mode": settings.demo_mode,
                "source_configured": container.source_repo is not None,
                "source_available": container.source_available,
            },
        )
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            with contextlib.suppress(Exception):
                await container.datasource_service.aclose()
            with contextlib.suppress(Exception):
                if container.source_engine is not None:
                    container.source_engine.dispose()
            with contextlib.suppress(Exception):
                await shutdown(context)
            with contextlib.suppress(Exception):
                context.console_engine.dispose()
            app.state.container = None
            logger.info("ops_console_stopped")

    return lifespan


# ---------------------------------------------------------------------------
# SPA static serving
# ---------------------------------------------------------------------------
def _spa_response(static_dir: Path, full_path: str) -> Response:
    root = static_dir.resolve()
    candidate = (root / full_path).resolve() if full_path else root
    if full_path and root not in candidate.parents and candidate != root:
        raise OpsError(ErrorCode.NOT_FOUND)
    if full_path and candidate.is_file():
        cache = (
            "public, max-age=3600"
            if candidate.suffix not in {".html", ""}
            else "no-cache"
        )
        return FileResponse(candidate, headers={"Cache-Control": cache})
    index = root / "index.html"
    if index.is_file() and not Path(full_path).suffix:
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    raise OpsError(ErrorCode.NOT_FOUND)


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------
def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings or get_settings()
    degraded_state = DegradedState()

    app = FastAPI(
        title=resolved.ui_title,
        version=resolved.version,
        description="SQL 核验运维台 BFF",
        lifespan=None,
    )
    app.state.settings = resolved
    app.state.container = None
    app.state.degraded_state = degraded_state
    app.router.lifespan_context = _make_lifespan(app, degraded_state)

    install_error_handlers(app)
    install_middlewares(app, degraded_state=degraded_state)
    app.include_router(build_router())

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str) -> Response:
        if full_path == "ops-api" or full_path.startswith("ops-api/"):
            raise OpsError(ErrorCode.NOT_FOUND)
        static_dir = app.state.settings.static_dir
        if static_dir.is_dir():
            return _spa_response(static_dir, full_path)
        raise OpsError(ErrorCode.NOT_FOUND)

    return app


app = create_app()


__all__ = ["app", "create_app"]
