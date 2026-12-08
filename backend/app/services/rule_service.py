"""Rule catalog with a 10-minute cache and three-set coverage analysis (§4.5)."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

import sqlalchemy as sa

from ..api.responses import freshness_payload
from ..clock import utc_now_iso
from ..domain.rules_resolver import (
    DEFAULT_KNOWN_DIALECTS,
    parse_requested_rules,
    resolve_catalog_entry,
    resolve_missing_rule,
)
from ..errors import ErrorCode, OpsError
from ..source.budget import SourceError
from ..store.models import agg_daily_rules, read_model_jobs

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..api.deps import AppContainer

CACHE_KEY = "rules:catalog"
CACHE_TTL_SECONDS = 600.0

_WILDCARDS = frozenset({"all", "ansi", "hive", "gbase8a"})
_RULE_CODE_RE = re.compile(r"^[A-Za-z]{1,10}\d{1,4}$")
_REQUESTED_SCAN_LIMIT = 5000


@dataclass(slots=True)
class RuleCatalog:
    items: list[dict[str, Any]] = field(default_factory=list)
    codes: dict[str, dict[str, Any]] = field(default_factory=dict)

    def names(self) -> dict[str, str]:
        return {
            code: str(entry.get("rule_name") or "")
            for code, entry in self.codes.items()
            if entry.get("rule_name")
        }

    def active_codes(self) -> list[str]:
        return [
            code
            for code, entry in self.codes.items()
            if bool(entry.get("is_active"))
        ]


def _resolve(rows: Sequence[Mapping[str, Any]]) -> RuleCatalog:
    items: list[dict[str, Any]] = []
    codes: dict[str, dict[str, Any]] = {}
    for row in rows:
        entry = resolve_catalog_entry(row, DEFAULT_KNOWN_DIALECTS)
        entry["description"] = row.get("rule_description")
        items.append(entry)
        codes[str(entry["rule_code"])] = entry
    items.sort(key=lambda item: str(item.get("rule_code") or ""))
    return RuleCatalog(items=items, codes=codes)


async def get_catalog(container: AppContainer, *, force: bool = False) -> RuleCatalog:
    """Return the resolved catalog from the 10-minute single-flight cache."""
    source = container.source_repo
    if source is None:
        return RuleCatalog()

    async def factory() -> RuleCatalog:
        rows = await asyncio.to_thread(source.rule_definitions)
        return _resolve(rows)

    try:
        catalog = await container.cache.get_or_run(
            CACHE_KEY, CACHE_TTL_SECONDS, factory, force_refresh=force
        )
    except SourceError:
        return RuleCatalog()
    return cast(RuleCatalog, catalog)


def rule_names(catalog: RuleCatalog) -> dict[str, str]:
    return catalog.names()


# ---------------------------------------------------------------------------
# Coverage gaps
# ---------------------------------------------------------------------------
def _window_start(since_day: str) -> str:
    return f"{since_day}T00:00:00.000000"


def _rule_hits(
    container: AppContainer, since_day: str
) -> tuple[dict[str, dict[str, Any]], int, int]:
    stmt = (
        sa.select(
            agg_daily_rules.c.rule_code,
            sa.func.coalesce(sa.func.sum(agg_daily_rules.c.hits), 0).label("hits"),
            sa.func.coalesce(sa.func.sum(agg_daily_rules.c.files), 0).label("files"),
            sa.func.coalesce(sa.func.sum(agg_daily_rules.c.appealed_hits), 0).label(
                "appealed_hits"
            ),
            sa.func.coalesce(sa.func.sum(agg_daily_rules.c.unmapped_hits), 0).label(
                "unmapped_hits"
            ),
            sa.func.max(agg_daily_rules.c.severity_level).label("severity_level"),
        )
        .where(agg_daily_rules.c.day >= since_day)
        .group_by(agg_daily_rules.c.rule_code)
    )
    with container.console_engine.connect() as conn:
        rows = [dict(row._mapping) for row in conn.execute(stmt)]
    by_code: dict[str, dict[str, Any]] = {}
    total_hits = 0
    unmapped_hits = 0
    for row in rows:
        code = str(row.get("rule_code") or "")
        if not code:
            continue
        hits = int(row.get("hits") or 0)
        by_code[code] = row
        total_hits += hits
        unmapped_hits += int(row.get("unmapped_hits") or 0)
    return by_code, total_hits, unmapped_hits


def _requested_codes(container: AppContainer, since_day: str) -> list[str]:
    stmt = (
        sa.select(read_model_jobs.c.rules_json)
        .where(read_model_jobs.c.src_created_at >= _window_start(since_day))
        .limit(_REQUESTED_SCAN_LIMIT)
    )
    with container.console_engine.connect() as conn:
        raw_values = [row[0] for row in conn.execute(stmt)]
    seen: dict[str, None] = {}
    for raw in raw_values:
        if raw is None:
            continue
        parsed = raw
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
            except (TypeError, ValueError):
                parsed = raw
        for token in parse_requested_rules(parsed):
            text = str(token).strip()
            if not text or text.lower() in _WILDCARDS:
                continue
            if not _RULE_CODE_RE.match(text):
                continue
            seen.setdefault(text, None)
    return list(seen)


def _null_appealed_count(container: AppContainer, since_day: str) -> int:
    stmt = sa.select(
        sa.func.coalesce(sa.func.sum(read_model_jobs.c.appealed_null), 0)
    ).where(read_model_jobs.c.src_created_at >= _window_start(since_day))
    with container.console_engine.connect() as conn:
        return int(conn.execute(stmt).scalar_one())


def _gap_entry(
    code: str,
    *,
    catalog: RuleCatalog,
    hits: int | None = None,
    files: int | None = None,
) -> dict[str, Any]:
    entry = catalog.codes.get(code)
    result: dict[str, Any] = {"rule_code": code}
    if entry is not None:
        result["rule_name"] = entry.get("rule_name")
        result["severity_level"] = entry.get("severity_level")
    else:
        result["rule_name"] = None
        result["severity_level"] = None
    if hits is not None:
        result["hits"] = hits
    if files is not None:
        result["files"] = files
    return result


async def gaps(
    container: AppContainer,
    *,
    window: str,
    since_day: str,
) -> dict[str, Any]:
    catalog = await get_catalog(container)
    hits_by_code, total_hits, unmapped_hits = _rule_hits(container, since_day)
    fired_codes = {
        code for code, row in hits_by_code.items() if int(row.get("hits") or 0) > 0
    }
    fired_unmapped = [
        _gap_entry(
            code,
            catalog=catalog,
            hits=int(row.get("hits") or 0),
            files=int(row.get("files") or 0),
        )
        for code, row in hits_by_code.items()
        if int(row.get("unmapped_hits") or 0) > 0
    ]
    fired_unmapped.sort(key=lambda item: int(item.get("hits") or 0), reverse=True)

    catalog_never_fired = [
        _gap_entry(code, catalog=catalog, hits=0, files=0)
        for code in catalog.active_codes()
        if code not in fired_codes
    ]
    catalog_never_fired.sort(key=lambda item: str(item.get("rule_code") or ""))

    requested = _requested_codes(container, since_day)
    requested_never_fired = [
        _gap_entry(code, catalog=catalog, hits=0, files=0)
        for code in requested
        if code not in fired_codes
    ]
    requested_never_fired.sort(key=lambda item: str(item.get("rule_code") or ""))

    share = round(unmapped_hits / total_hits, 4) if total_hits > 0 else 0.0
    return {
        "window": window,
        "fired_unmapped": fired_unmapped,
        "catalog_never_fired": catalog_never_fired,
        "requested_never_fired": requested_never_fired,
        "null_severity_share": share,
        "null_appealed_count": _null_appealed_count(container, since_day),
        "as_of": utc_now_iso(),
        "freshness": freshness_payload("T2", 0, utc_now_iso()),
    }


# ---------------------------------------------------------------------------
# Detail
# ---------------------------------------------------------------------------
async def rule_detail(
    container: AppContainer,
    rule_code: str,
    *,
    window: str,
    since_day: str,
) -> dict[str, Any]:
    catalog = await get_catalog(container)
    entry = catalog.codes.get(rule_code)
    if entry is None:
        entry = resolve_missing_rule(rule_code, DEFAULT_KNOWN_DIALECTS)
        entry["description"] = None
    usage_stmt = sa.select(agg_daily_rules).where(
        agg_daily_rules.c.rule_code == rule_code,
        agg_daily_rules.c.day >= since_day,
    )
    with container.console_engine.connect() as conn:
        rows = [dict(row._mapping) for row in conn.execute(usage_stmt)]
    hits = sum(int(row.get("hits") or 0) for row in rows)
    files = sum(int(row.get("files") or 0) for row in rows)
    appealed = sum(int(row.get("appealed_hits") or 0) for row in rows)
    unmapped = sum(int(row.get("unmapped_hits") or 0) for row in rows)
    by_day_map: dict[str, int] = {}
    for row in rows:
        day = str(row.get("day") or "")
        by_day_map[day] = by_day_map.get(day, 0) + int(row.get("hits") or 0)
    by_day = [
        {"day": day, "hits": by_day_map[day]} for day in sorted(by_day_map)
    ]
    return {
        "rule": entry,
        "usage": {
            "window": window,
            "hits": hits,
            "files": files,
            "appealed_hits": appealed,
            "unmapped_hits": unmapped,
            "by_day": by_day,
        },
        "as_of": utc_now_iso(),
        "freshness": freshness_payload("T3", 0, utc_now_iso()),
    }


def validate_rule_code(rule_code: str) -> str:
    text = (rule_code or "").strip()
    if not text or len(text) > 64:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "规则编号无效",
            details={"field": "rule_code"},
        )
    return text


__all__ = [
    "CACHE_KEY",
    "CACHE_TTL_SECONDS",
    "RuleCatalog",
    "gaps",
    "get_catalog",
    "rule_detail",
    "rule_names",
    "validate_rule_code",
]
