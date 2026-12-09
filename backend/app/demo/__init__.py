"""Demo-mode fixtures and deterministic seeder (§7.2)."""

from __future__ import annotations

from .seeder import (
    DAYS,
    DEMO_SERVICES,
    EXPORT_HTML_FILE_LIMIT,
    JOBS_PER_DAY,
    SERVICE_SNAPSHOT_POINTS,
    SeedSummary,
    clear_console_demo_data,
    ensure_demo_services,
    ensure_demo_targets,
    reset_service_db,
    seed_console_extras,
    seed_demo,
    seed_service_db,
    service_db_has_rows,
)

__all__ = [
    "DAYS",
    "DEMO_SERVICES",
    "EXPORT_HTML_FILE_LIMIT",
    "JOBS_PER_DAY",
    "SERVICE_SNAPSHOT_POINTS",
    "SeedSummary",
    "clear_console_demo_data",
    "ensure_demo_services",
    "ensure_demo_targets",
    "reset_service_db",
    "seed_console_extras",
    "seed_demo",
    "seed_service_db",
    "service_db_has_rows",
]
