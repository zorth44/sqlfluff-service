"""Alert threshold storage (effective defaults are resolved by the API layer)."""

from __future__ import annotations

import json
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

from ...clock import utc_now_iso
from ..models import alert_thresholds, rows_to_dicts


def _json(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


class SettingsRepo:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def get(self, key: str) -> Any | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                sa.select(alert_thresholds.c.value_json).where(alert_thresholds.c.key == key)
            ).first()
        if row is None:
            return None
        try:
            return json.loads(row[0])
        except (TypeError, ValueError):
            return row[0]

    def list_all(self) -> dict[str, Any]:
        with self.engine.connect() as conn:
            rows = rows_to_dicts(conn.execute(sa.select(alert_thresholds)))
        values: dict[str, Any] = {}
        for row in rows:
            try:
                values[row["key"]] = json.loads(row["value_json"])
            except (TypeError, ValueError):
                values[row["key"]] = row["value_json"]
        return values

    def put(
        self,
        key: str,
        value: Any,
        *,
        updated_by: int | None = None,
        updated_at: str | None = None,
    ) -> dict[str, Any]:
        timestamp = updated_at or utc_now_iso()
        serialised = _json(value)
        with self.engine.begin() as conn:
            conn.execute(
                sqlite_insert(alert_thresholds)
                .values(
                    key=key,
                    value_json=serialised,
                    updated_by=updated_by,
                    updated_at=timestamp,
                )
                .on_conflict_do_update(
                    index_elements=[alert_thresholds.c.key],
                    set_={
                        "value_json": serialised,
                        "updated_by": updated_by,
                        "updated_at": timestamp,
                    },
                )
            )
            row = conn.execute(
                sa.select(alert_thresholds).where(alert_thresholds.c.key == key)
            ).first()
        if row is None:  # pragma: no cover - defensive
            raise RuntimeError("threshold upsert succeeded but row is missing")
        return dict(row._mapping)

    def put_many(
        self,
        values: dict[str, Any],
        *,
        updated_by: int | None = None,
        updated_at: str | None = None,
    ) -> int:
        timestamp = updated_at or utc_now_iso()
        with self.engine.begin() as conn:
            for key, value in values.items():
                serialised = _json(value)
                conn.execute(
                    sqlite_insert(alert_thresholds)
                    .values(
                        key=key,
                        value_json=serialised,
                        updated_by=updated_by,
                        updated_at=timestamp,
                    )
                    .on_conflict_do_update(
                        index_elements=[alert_thresholds.c.key],
                        set_={
                            "value_json": serialised,
                            "updated_by": updated_by,
                            "updated_at": timestamp,
                        },
                    )
                )
        return len(values)

    def delete(self, key: str) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(sa.delete(alert_thresholds).where(alert_thresholds.c.key == key))
        return bool(result.rowcount)


__all__ = ["SettingsRepo"]
