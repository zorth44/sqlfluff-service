"""T2 rollup repository: idempotent per-day replace plus read queries."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from ...clock import utc_now_iso
from ..models import (
    agg_daily_dim,
    agg_daily_rules,
    agg_daily_totals,
    agg_sla_daily,
    read_model_job_rules,
    read_model_jobs,
    rows_to_dicts,
)


def _rate(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return numerator / denominator


def _weighted_average(rows: Sequence[Mapping[str, Any]], column: str) -> int | None:
    weighted = 0.0
    weight = 0
    for row in rows:
        value = row.get(column)
        count = int(row.get("n_tasks") or 0)
        if value is None or count <= 0:
            continue
        weighted += float(value) * count
        weight += count
    if weight <= 0:
        return None
    return int(round(weighted / weight))


class RollupsRepo:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    # --- writes (poller/rollup service) ----------------------------------
    def replace_daily_totals(self, day: str, row: Mapping[str, Any]) -> None:
        values = {"day": day, "computed_at": row.get("computed_at") or utc_now_iso()}
        values.update({key: value for key, value in row.items() if key != "day"})
        with self.engine.begin() as conn:
            conn.execute(sa.delete(agg_daily_totals).where(agg_daily_totals.c.day == day))
            conn.execute(sa.insert(agg_daily_totals).values(**values))

    def replace_daily_dim(self, day: str, rows: Sequence[Mapping[str, Any]]) -> int:
        computed_at = utc_now_iso()
        values = [
            {
                **{key: value for key, value in row.items() if key != "day"},
                "day": day,
                "computed_at": row.get("computed_at") or computed_at,
            }
            for row in rows
        ]
        with self.engine.begin() as conn:
            conn.execute(sa.delete(agg_daily_dim).where(agg_daily_dim.c.day == day))
            if values:
                conn.execute(sa.insert(agg_daily_dim), values)
        return len(values)

    def replace_daily_rules(self, day: str, rows: Sequence[Mapping[str, Any]]) -> int:
        computed_at = utc_now_iso()
        values = [
            {
                **{key: value for key, value in row.items() if key != "day"},
                "day": day,
                "computed_at": row.get("computed_at") or computed_at,
            }
            for row in rows
        ]
        with self.engine.begin() as conn:
            conn.execute(sa.delete(agg_daily_rules).where(agg_daily_rules.c.day == day))
            if values:
                conn.execute(sa.insert(agg_daily_rules), values)
        return len(values)

    def replace_sla_daily(self, day: str, rows: Sequence[Mapping[str, Any]]) -> int:
        computed_at = utc_now_iso()
        values = [
            {
                **{key: value for key, value in row.items() if key != "day"},
                "day": day,
                "computed_at": row.get("computed_at") or computed_at,
            }
            for row in rows
        ]
        with self.engine.begin() as conn:
            conn.execute(sa.delete(agg_sla_daily).where(agg_sla_daily.c.day == day))
            if values:
                conn.execute(sa.insert(agg_sla_daily), values)
        return len(values)

    def delete_rollups_before(self, *, cutoff_day: str) -> None:
        with self.engine.begin() as conn:
            for table in (agg_daily_totals, agg_daily_dim, agg_daily_rules, agg_sla_daily):
                conn.execute(sa.delete(table).where(table.c.day < cutoff_day))

    # --- reads ------------------------------------------------------------
    def trends(
        self,
        *,
        since_day: str,
        product: str | None = None,
        dialect: str | None = None,
    ) -> list[dict[str, Any]]:
        if product and dialect:
            points = self._trends_from_jobs(since_day, product=product, dialect=dialect)
        elif product or dialect:
            points = self._trends_from_dim(
                since_day,
                dim_type="product" if product else "dialect",
                dim_value=str(product or dialect),
            )
        else:
            points = self._trends_from_totals(since_day)
        return points

    def _trends_from_totals(self, since_day: str) -> list[dict[str, Any]]:
        stmt = (
            sa.select(agg_daily_totals)
            .where(agg_daily_totals.c.day >= since_day)
            .order_by(agg_daily_totals.c.day)
        )
        with self.engine.connect() as conn:
            rows = rows_to_dicts(conn.execute(stmt))
        return [self._total_point(row) for row in rows]

    def _trends_from_dim(
        self, since_day: str, *, dim_type: str, dim_value: str
    ) -> list[dict[str, Any]]:
        stmt = (
            sa.select(
                agg_daily_dim.c.day,
                sa.func.coalesce(sa.func.sum(agg_daily_dim.c.jobs_created), 0).label("jobs"),
                sa.func.coalesce(sa.func.sum(agg_daily_dim.c.tasks_total), 0).label("tasks"),
                sa.func.coalesce(sa.func.sum(agg_daily_dim.c.tasks_success), 0).label(
                    "tasks_success"
                ),
                sa.func.coalesce(sa.func.sum(agg_daily_dim.c.tasks_failure), 0).label(
                    "tasks_failure"
                ),
                sa.func.coalesce(sa.func.sum(agg_daily_dim.c.violations_total), 0).label(
                    "violations"
                ),
                sa.func.coalesce(sa.func.sum(agg_daily_dim.c.blocking_total), 0).label("blocking"),
                sa.func.coalesce(sa.func.sum(agg_daily_dim.c.unmapped_total), 0).label("unmapped"),
                sa.func.coalesce(sa.func.sum(agg_daily_dim.c.clean_files), 0).label("clean_files"),
            )
            .where(
                agg_daily_dim.c.dim_type == dim_type,
                agg_daily_dim.c.dim_value == dim_value,
                agg_daily_dim.c.day >= since_day,
            )
            .group_by(agg_daily_dim.c.day)
            .order_by(agg_daily_dim.c.day)
        )
        with self.engine.connect() as conn:
            rows = rows_to_dicts(conn.execute(stmt))
        return [self._dim_point(row) for row in rows]

    def _trends_from_jobs(
        self, since_day: str, *, product: str, dialect: str
    ) -> list[dict[str, Any]]:
        day = sa.func.substr(read_model_jobs.c.src_created_at, 1, 10).label("day")
        stmt = (
            sa.select(
                day,
                sa.func.count().label("jobs"),
                sa.func.coalesce(sa.func.sum(read_model_jobs.c.task_total), 0).label("tasks"),
                sa.func.coalesce(sa.func.sum(read_model_jobs.c.task_success), 0).label(
                    "tasks_success"
                ),
                sa.func.coalesce(sa.func.sum(read_model_jobs.c.task_failure), 0).label(
                    "tasks_failure"
                ),
                sa.func.coalesce(sa.func.sum(read_model_jobs.c.violations_total), 0).label(
                    "violations"
                ),
                sa.func.coalesce(sa.func.sum(read_model_jobs.c.blocking_total), 0).label(
                    "blocking"
                ),
                sa.func.coalesce(sa.func.sum(read_model_jobs.c.unmapped_total), 0).label(
                    "unmapped"
                ),
                sa.func.coalesce(sa.func.sum(read_model_jobs.c.task_clean), 0).label("clean_files"),
            )
            .where(
                read_model_jobs.c.product_name == product,
                read_model_jobs.c.dialect == dialect,
                read_model_jobs.c.src_created_at >= f"{since_day}T00:00:00.000000",
            )
            .group_by(day)
            .order_by(day)
        )
        with self.engine.connect() as conn:
            rows = rows_to_dicts(conn.execute(stmt))
        return [self._dim_point(row) for row in rows]

    @staticmethod
    def _total_point(row: Mapping[str, Any]) -> dict[str, Any]:
        success = int(row.get("tasks_success") or 0)
        failure = int(row.get("tasks_failure") or 0)
        return {
            "day": row.get("day"),
            "jobs": int(row.get("jobs_created") or 0),
            "tasks": int(row.get("tasks_total") or 0),
            "violations": int(row.get("violations_total") or 0),
            "blocking": int(row.get("blocking_total") or 0),
            "unmapped": int(row.get("unmapped_total") or 0),
            "clean_files": int(row.get("clean_files") or 0),
            "failure_rate": _rate(failure, success + failure),
            "clean_rate": _rate(int(row.get("clean_files") or 0), success),
        }

    @staticmethod
    def _dim_point(row: Mapping[str, Any]) -> dict[str, Any]:
        success = int(row.get("tasks_success") or 0)
        failure = int(row.get("tasks_failure") or 0)
        clean_files = int(row.get("clean_files") or 0)
        return {
            "day": row.get("day"),
            "jobs": int(row.get("jobs") or 0),
            "tasks": int(row.get("tasks") or 0),
            "violations": int(row.get("violations") or 0),
            "blocking": int(row.get("blocking") or 0),
            "unmapped": int(row.get("unmapped") or 0),
            "clean_files": clean_files,
            "failure_rate": _rate(failure, success + failure),
            "clean_rate": _rate(clean_files, success),
        }

    def scorecards(
        self,
        *,
        dim_type: str,
        since_day: str,
        midpoint_day: str | None = None,
        limit: int = 100,
        sort: str = "violations",
    ) -> list[dict[str, Any]]:
        stmt = (
            sa.select(agg_daily_dim)
            .where(
                agg_daily_dim.c.dim_type == dim_type,
                agg_daily_dim.c.day >= since_day,
            )
            .order_by(agg_daily_dim.c.day)
        )
        with self.engine.connect() as conn:
            rows = rows_to_dicts(conn.execute(stmt))

        aggregated: dict[str, dict[str, Any]] = {}
        for row in rows:
            value = str(row["dim_value"])
            entry = aggregated.setdefault(
                value,
                {
                    "value": value,
                    "jobs": 0,
                    "tasks": 0,
                    "tasks_success": 0,
                    "tasks_failure": 0,
                    "violations": 0,
                    "blocking": 0,
                    "unmapped": 0,
                    "clean_files": 0,
                    "_prev_violations": 0,
                    "_cur_violations": 0,
                },
            )
            violations = int(row.get("violations_total") or 0)
            entry["jobs"] += int(row.get("jobs_created") or 0)
            entry["tasks"] += int(row.get("tasks_total") or 0)
            entry["tasks_success"] += int(row.get("tasks_success") or 0)
            entry["tasks_failure"] += int(row.get("tasks_failure") or 0)
            entry["violations"] += violations
            entry["blocking"] += int(row.get("blocking_total") or 0)
            entry["unmapped"] += int(row.get("unmapped_total") or 0)
            entry["clean_files"] += int(row.get("clean_files") or 0)
            if midpoint_day is not None and str(row["day"]) < midpoint_day:
                entry["_prev_violations"] += violations
            else:
                entry["_cur_violations"] += violations

        results: list[dict[str, Any]] = []
        for entry in aggregated.values():
            previous = int(entry.pop("_prev_violations"))
            current = int(entry.pop("_cur_violations"))
            if midpoint_day is None:
                trend_pct: float | None = None
            elif previous > 0:
                trend_pct = round((current - previous) / previous * 100, 2)
            else:
                trend_pct = 100.0 if current > 0 else 0.0
            success = int(entry["tasks_success"])
            failure = int(entry["tasks_failure"])
            results.append(
                {
                    "value": entry["value"],
                    "jobs": entry["jobs"],
                    "tasks": entry["tasks"],
                    "violations": entry["violations"],
                    "blocking": entry["blocking"],
                    "unmapped": entry["unmapped"],
                    "clean_rate": _rate(int(entry["clean_files"]), success),
                    "failure_rate": _rate(failure, success + failure),
                    "trend_pct": trend_pct,
                }
            )

        sort_keys = {
            "violations": lambda item: item["violations"],
            "blocking": lambda item: item["blocking"],
            "clean_rate": lambda item: item["clean_rate"] or 0.0,
            "jobs": lambda item: item["jobs"],
        }
        results.sort(key=sort_keys.get(sort, sort_keys["violations"]), reverse=True)
        return results[:limit]

    def sla(self, *, since_day: str, group_by: str = "overall") -> list[dict[str, Any]]:
        stmt = sa.select(agg_sla_daily).where(agg_sla_daily.c.day >= since_day)
        with self.engine.connect() as conn:
            rows = rows_to_dicts(conn.execute(stmt))

        if group_by == "day":
            selected = [row for row in rows if row["group_type"] == "overall"]
            grouped: dict[str, list[dict[str, Any]]] = {}
            for row in selected:
                grouped.setdefault(str(row["day"]), []).append(row)
            return [self._sla_row(day, group) for day, group in sorted(grouped.items())]

        if group_by in {"dialect", "product"}:
            selected = [row for row in rows if row["group_type"] == group_by]
            by_value: dict[str, list[dict[str, Any]]] = {}
            for row in selected:
                by_value.setdefault(str(row["group_value"]), []).append(row)
            result = [self._sla_row(value, group) for value, group in sorted(by_value.items())]
            return result

        overall = [row for row in rows if row["group_type"] == "overall"]
        return [self._sla_row("overall", overall)]

    @staticmethod
    def _sla_row(group: str, rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        return {
            "group": group,
            "n_tasks": sum(int(row.get("n_tasks") or 0) for row in rows),
            "queue_p50_ms": _weighted_average(rows, "queue_p50_ms"),
            "queue_p95_ms": _weighted_average(rows, "queue_p95_ms"),
            "proc_p50_ms": _weighted_average(rows, "proc_p50_ms"),
            "proc_p95_ms": _weighted_average(rows, "proc_p95_ms"),
            "over_30m": sum(int(row.get("over_30m") or 0) for row in rows),
        }

    def rule_hotspots(
        self,
        *,
        since_day: str,
        product: str | None = None,
        dialect: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        if product or dialect:
            conditions: list[sa.ColumnElement[bool]] = [
                read_model_jobs.c.src_created_at >= f"{since_day}T00:00:00.000000"
            ]
            if product:
                conditions.append(read_model_jobs.c.product_name == product)
            if dialect:
                conditions.append(read_model_jobs.c.dialect == dialect)
            join = read_model_job_rules.join(
                read_model_jobs,
                read_model_job_rules.c.job_id == read_model_jobs.c.job_id,
            )
            stmt = (
                sa.select(
                    read_model_job_rules.c.rule_code,
                    read_model_job_rules.c.severity_level,
                    sa.func.coalesce(sa.func.sum(read_model_job_rules.c.hits), 0).label("hits"),
                    sa.func.coalesce(sa.func.sum(read_model_job_rules.c.files), 0).label("files"),
                    sa.func.coalesce(sa.func.sum(read_model_job_rules.c.appealed_hits), 0).label(
                        "appealed_hits"
                    ),
                )
                .select_from(join)
                .where(*conditions)
                .group_by(
                    read_model_job_rules.c.rule_code,
                    read_model_job_rules.c.severity_level,
                )
                .order_by(sa.func.sum(read_model_job_rules.c.hits).desc())
                .limit(limit)
            )
            with self.engine.connect() as conn:
                rows = rows_to_dicts(conn.execute(stmt))
            for row in rows:
                row["unmapped_hits"] = 0
                row["rule_name"] = None
            return rows

        stmt = (
            sa.select(
                agg_daily_rules.c.rule_code,
                agg_daily_rules.c.severity_level,
                sa.func.coalesce(sa.func.sum(agg_daily_rules.c.hits), 0).label("hits"),
                sa.func.coalesce(sa.func.sum(agg_daily_rules.c.files), 0).label("files"),
                sa.func.coalesce(sa.func.sum(agg_daily_rules.c.appealed_hits), 0).label(
                    "appealed_hits"
                ),
                sa.func.coalesce(sa.func.sum(agg_daily_rules.c.unmapped_hits), 0).label(
                    "unmapped_hits"
                ),
            )
            .where(agg_daily_rules.c.day >= since_day)
            .group_by(agg_daily_rules.c.rule_code, agg_daily_rules.c.severity_level)
            .order_by(sa.func.sum(agg_daily_rules.c.hits).desc())
            .limit(limit)
        )
        with self.engine.connect() as conn:
            rows = rows_to_dicts(conn.execute(stmt))
        for row in rows:
            row["rule_name"] = None
        return rows


__all__ = ["RollupsRepo"]
