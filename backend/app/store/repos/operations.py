"""Mutation idempotency records and poller sync state."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

from ...clock import utc_now_iso
from ..models import mutation_operations, row_to_dict, rows_to_dicts, sync_state


def _json(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


class OperationsRepo:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    # --- mutation_operations (idempotency) -------------------------------
    def create_in_flight(
        self,
        operation_id: str,
        *,
        action: str,
        request: Any,
        user_id: int | None = None,
        created_at: str | None = None,
    ) -> dict[str, Any]:
        with self.engine.begin() as conn:
            conn.execute(
                sa.insert(mutation_operations).values(
                    operation_id=operation_id,
                    user_id=user_id,
                    action=action,
                    request_json=_json(request),
                    status="in_flight",
                    created_at=created_at or utc_now_iso(),
                )
            )
        row = self.get_operation(operation_id)
        if row is None:  # pragma: no cover - defensive
            raise RuntimeError("mutation insert succeeded but row is missing")
        return row

    def get_operation(self, operation_id: str) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                sa.select(mutation_operations).where(
                    mutation_operations.c.operation_id == operation_id
                )
            ).first()
        return row_to_dict(row) if row is not None else None

    def find_replay(self, operation_id: str, *, since: str) -> dict[str, Any] | None:
        """Return a completed operation created at/after ``since`` for replay."""
        stmt = (
            sa.select(mutation_operations)
            .where(
                mutation_operations.c.operation_id == operation_id,
                mutation_operations.c.status == "done",
                mutation_operations.c.created_at >= since,
            )
            .limit(1)
        )
        with self.engine.connect() as conn:
            row = conn.execute(stmt).first()
        return row_to_dict(row) if row is not None else None

    def mark_done(
        self,
        operation_id: str,
        *,
        response: Any,
        completed_at: str | None = None,
    ) -> bool:
        return self._finish(operation_id, "done", response, completed_at)

    def mark_failed(
        self,
        operation_id: str,
        *,
        response: Any = None,
        completed_at: str | None = None,
    ) -> bool:
        return self._finish(operation_id, "failed", response, completed_at)

    def _finish(
        self,
        operation_id: str,
        status: str,
        response: Any,
        completed_at: str | None,
    ) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.update(mutation_operations)
                .where(mutation_operations.c.operation_id == operation_id)
                .values(
                    status=status,
                    response_json=_json(response) if response is not None else None,
                    completed_at=completed_at or utc_now_iso(),
                )
            )
        return bool(result.rowcount)

    def prune_operations(self, *, before: str) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.delete(mutation_operations).where(
                    mutation_operations.c.created_at < before,
                    mutation_operations.c.status != "in_flight",
                )
            )
        return int(result.rowcount or 0)

    # --- sync_state ------------------------------------------------------
    def get_state(self, key: str) -> str | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                sa.select(sync_state.c.value_json).where(sync_state.c.key == key)
            ).first()
        return str(row[0]) if row is not None else None

    def get_state_json(self, key: str, default: Any = None) -> Any:
        raw = self.get_state(key)
        if raw is None:
            return default
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return default

    def set_state(
        self,
        key: str,
        value: Any,
        *,
        updated_at: str | None = None,
    ) -> None:
        values = {
            "key": key,
            "value_json": _json(value),
            "updated_at": updated_at or utc_now_iso(),
        }
        with self.engine.begin() as conn:
            conn.execute(
                sqlite_insert(sync_state)
                .values(**values)
                .on_conflict_do_update(
                    index_elements=[sync_state.c.key],
                    set_={
                        "value_json": values["value_json"],
                        "updated_at": values["updated_at"],
                    },
                )
            )

    def set_state_many(self, values: Mapping[str, Any], *, updated_at: str | None = None) -> None:
        if not values:
            return
        timestamp = updated_at or utc_now_iso()
        with self.engine.begin() as conn:
            for key, value in values.items():
                serialised = _json(value)
                conn.execute(
                    sqlite_insert(sync_state)
                    .values(key=key, value_json=serialised, updated_at=timestamp)
                    .on_conflict_do_update(
                        index_elements=[sync_state.c.key],
                        set_={"value_json": serialised, "updated_at": timestamp},
                    )
                )

    def all_state(self) -> dict[str, Any]:
        with self.engine.connect() as conn:
            rows = rows_to_dicts(conn.execute(sa.select(sync_state)))
        state: dict[str, Any] = {}
        for row in rows:
            try:
                state[row["key"]] = json.loads(row["value_json"])
            except (TypeError, ValueError):
                state[row["key"]] = row["value_json"]
        return state

    def delete_state(self, key: str) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(sa.delete(sync_state).where(sync_state.c.key == key))
        return bool(result.rowcount)


__all__ = ["OperationsRepo"]
