"""Append-only audit log with a SHA-256 hash chain (I6/I7, §3).

``entry_hash = sha256_hex(prev_hash + canonical_json(payload))`` where
``payload`` is every column except ``id``/``prev_hash``/``entry_hash``.
Canonical JSON is ``sort_keys=True, separators=(",",":"), ensure_ascii=False``.
Genesis ``prev_hash`` is 64 zeros.  A single process-wide lock serializes
writers (single-process assumption, I11).
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any

from ..clock import utc_now_iso
from ..constants import GENESIS_HASH
from ..domain.enums import AuditResult
from ..logging import redact
from ..store.repos.audit import AuditRepo

_HASH_EXCLUDED = frozenset({"id", "prev_hash", "entry_hash"})
# One process-wide writer lock, shared by every AuditService instance (I7/I11).
_AUDIT_WRITE_LOCK = threading.Lock()
_SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "token",
    "secret",
    "authorization",
    "cookie",
    "csrf",
    "api_key",
    "apikey",
    "credential",
)
_REDACTED = "[REDACTED]"


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def _storage_json(value: Any) -> str:
    return canonical_json(value)


def redact_structure(value: Any) -> Any:
    """Recursively redact secrets before they are persisted in the audit log."""
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            if any(part in key_text.lower() for part in _SENSITIVE_KEY_PARTS):
                result[key_text] = _REDACTED
            else:
                result[key_text] = redact_structure(item)
        return result
    if isinstance(value, list):
        return [redact_structure(item) for item in value]
    if isinstance(value, tuple):
        return [redact_structure(item) for item in value]
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, Enum):
        return value.value
    return value


def audit_payload(entry: Mapping[str, Any]) -> dict[str, Any]:
    return {key: entry[key] for key in sorted(entry) if key not in _HASH_EXCLUDED}


def compute_entry_hash(prev_hash: str, payload: Mapping[str, Any]) -> str:
    material = f"{prev_hash}{canonical_json(payload)}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class AuditActor:
    actor_id: int | None
    actor_name: str
    actor_role: str
    auth_mode: str
    ip: str | None = None


@dataclass(frozen=True, slots=True)
class AuditVerification:
    ok: bool
    checked: int
    first_bad_id: int | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "checked": self.checked,
            "first_bad_id": self.first_bad_id,
            "error": self.error,
        }


class AuditService:
    def __init__(self, repo: AuditRepo) -> None:
        self._repo = repo
        self._lock = _AUDIT_WRITE_LOCK

    def write(
        self,
        *,
        actor: AuditActor,
        action: str,
        target_type: str,
        request_id: str,
        result: AuditResult | str,
        target_ids: Iterable[str] = (),
        params: Mapping[str, Any] | None = None,
        before_state: Mapping[str, Any] | None = None,
        result_detail: Any = None,
        service_request_id: str | None = None,
        duration_ms: int | None = None,
        ip: str | None = None,
        created_at: str | None = None,
    ) -> dict[str, Any]:
        """Write one chained entry and return the stored row.

        Callers must invoke this in a ``finally`` block so failed/blocked
        mutations are audited too (I6).
        """
        try:
            result_value = AuditResult(result).value
        except ValueError as exc:
            raise ValueError(f"invalid audit result: {result!r}") from exc

        entry: dict[str, Any] = {
            "created_at": created_at or utc_now_iso(),
            "actor_id": actor.actor_id,
            "actor_name": actor.actor_name,
            "actor_role": actor.actor_role,
            "auth_mode": actor.auth_mode,
            "action": action,
            "target_type": target_type,
            "target_ids_json": _storage_json([str(item) for item in target_ids]),
            "params_json": _storage_json(redact_structure(dict(params or {}))),
            "before_state_json": (
                _storage_json(redact_structure(dict(before_state)))
                if before_state is not None
                else None
            ),
            "result": result_value,
            "result_detail_json": (
                _storage_json(redact_structure(result_detail))
                if result_detail is not None
                else None
            ),
            "service_request_id": service_request_id,
            "duration_ms": int(duration_ms) if duration_ms is not None else None,
            "request_id": request_id,
            "ip": ip if ip is not None else actor.ip,
        }

        with self._lock:
            prev_hash = self._repo.last_entry_hash() or GENESIS_HASH
            payload = audit_payload(entry)
            entry["prev_hash"] = prev_hash
            entry["entry_hash"] = compute_entry_hash(prev_hash, payload)
            return self._repo.append(entry)

    def verify_chain(self) -> AuditVerification:
        """Recompute every hash and link from genesis; return first failure."""
        checked = 0
        expected_prev = GENESIS_HASH
        for row in self._repo.iter_entries(order="asc"):
            checked += 1
            if str(row.get("prev_hash")) != expected_prev:
                return AuditVerification(
                    ok=False,
                    checked=checked,
                    first_bad_id=_row_id(row),
                    error="prev_hash does not link to the previous entry",
                )
            payload = audit_payload(row)
            expected_hash = compute_entry_hash(expected_prev, payload)
            if str(row.get("entry_hash")) != expected_hash:
                return AuditVerification(
                    ok=False,
                    checked=checked,
                    first_bad_id=_row_id(row),
                    error="entry_hash mismatch",
                )
            expected_prev = str(row["entry_hash"])
        return AuditVerification(ok=True, checked=checked)


def _row_id(row: Mapping[str, Any]) -> int | None:
    value = row.get("id")
    return int(value) if value is not None else None


__all__ = [
    "AuditActor",
    "AuditService",
    "AuditVerification",
    "audit_payload",
    "canonical_json",
    "compute_entry_hash",
    "redact_structure",
]
