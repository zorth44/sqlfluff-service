"""Demo mode reset (``POST /demo/reset``, §7.1).

Drops and reseeds the demo service DB, clears the console read model/rollup/
health demo state (users and audit history are preserved so the operator can
still log in and the append-only chain stays valid), seeds demo extras and runs
one initial poller/rollup/health pass so the UI is immediately populated.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy.engine import Engine

from ..clock import utc_now
from ..config import Settings
from ..errors import ErrorCode, OpsError
from ..source.engine import create_source_engine_gracefully
from ..source.repo import SourceRepo
from ..store.repos import Repos
from ..upstream.demo_client import DemoServiceClient
from .health_poller import HealthPoller
from .poller import Poller
from .rollup_service import RollupService

logger = logging.getLogger(__name__)


class DemoService:
    def __init__(
        self,
        settings: Settings,
        console_engine: Engine,
        repos: Repos,
    ) -> None:
        self._settings = settings
        self._console_engine = console_engine
        self._repos = repos

    async def reset(self) -> dict[str, Any]:
        if not self._settings.demo_mode:
            raise OpsError(ErrorCode.FORBIDDEN, "演示模式未启用")
        return await asyncio.to_thread(self.reset_sync)

    def reset_sync(self) -> dict[str, Any]:
        if not self._settings.demo_mode:
            raise OpsError(ErrorCode.FORBIDDEN, "演示模式未启用")

        from ..demo.seeder import clear_console_demo_data, seed_demo

        anchor = utc_now()
        cleared = clear_console_demo_data(self._console_engine)

        from .bootstrap import ensure_bootstrap_admin

        ensure_bootstrap_admin(self._settings, self._repos)
        summary = seed_demo(self._settings, self._console_engine, anchor=anchor)

        source_info = create_source_engine_gracefully(self._settings)
        initial: dict[str, Any] = {}
        client: DemoServiceClient | None = None
        try:
            if source_info.engine is not None:
                source = SourceRepo(
                    source_info.engine,
                    settings=self._settings,
                    diagnostics=self._repos.diagnostics,
                )
                Poller(self._settings, source, self._repos).run_initial_sync_sync()
                initial["rollup"] = RollupService(
                    self._settings, self._repos, source=source
                ).run_once()
                client = DemoServiceClient(
                    self._settings, diagnostics=self._repos.diagnostics
                )
                health = HealthPoller(self._settings, client, self._repos)
                initial["health"] = asyncio.run(health.poll_once())
        finally:
            if source_info.engine is not None:
                source_info.engine.dispose()
            if client is not None:
                asyncio.run(client.aclose())

        logger.info(
            "demo_reset",
            extra={
                "jobs": summary.jobs,
                "tasks": summary.tasks,
                "violations": summary.violations,
            },
        )
        return {
            "reset_at": anchor.isoformat(),
            "cleared": cleared,
            "seed": summary.to_dict(),
            "initial": initial,
        }


__all__ = ["DemoService"]
