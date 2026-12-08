"""Console SQLite store: DDL, engine, Core tables and repositories."""

from __future__ import annotations

from .engine import (
    DDL_PATH,
    SCHEMA_VERSION,
    StoreHealth,
    check_store_health,
    create_console_engine,
    get_schema_version,
    init_console_store,
)
from .models import EXPECTED_TABLE_COUNT, TABLE_NAMES, metadata
from .repos import Repos

__all__ = [
    "DDL_PATH",
    "EXPECTED_TABLE_COUNT",
    "SCHEMA_VERSION",
    "TABLE_NAMES",
    "Repos",
    "StoreHealth",
    "check_store_health",
    "create_console_engine",
    "get_schema_version",
    "init_console_store",
    "metadata",
]
