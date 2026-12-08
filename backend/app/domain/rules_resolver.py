"""Rule catalog / stack resolution (§4.5, §5.1).

* ``applicable_tech_stack`` may be a list, a comma string, or a dict-shaped
  stack (``{"0": "hive"}``); never resolved in SQL JSON.
* A rule matches a dialect as ``exact`` when the dialect is listed, ``all``
  when the stack contains ``all``, and ``ansi`` when the stack contains
  ``ansi``.  This mirrors ``rule_severity_mapper`` in the service.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from .enums import RuleMatch

DEFAULT_KNOWN_DIALECTS: tuple[str, ...] = ("ansi", "hive", "gbase8a")


def _flatten_strings(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        if text[:1] in "[{":
            try:
                return _flatten_strings(json.loads(text))
            except (ValueError, TypeError):
                return [text]
        return [part.strip() for part in text.split(",") if part.strip()]
    if isinstance(value, Mapping):
        return [item for item in _ordered_values(value) for item in _flatten_strings(item)]
    if isinstance(value, (list, tuple, set)):
        return [item for entry in value for item in _flatten_strings(entry)]
    return [str(value)]


def _ordered_values(mapping: Mapping[Any, Any]) -> list[Any]:
    keys = list(mapping.keys())
    try:
        keys.sort(key=lambda key: int(key))
    except (TypeError, ValueError):
        keys.sort(key=str)
    return [mapping[key] for key in keys]


def parse_tech_stack(raw: Any) -> list[str]:
    """Parse ``applicable_tech_stack`` into lower-case dialect names."""
    values = _flatten_strings(raw)
    seen: dict[str, None] = {}
    for value in values:
        seen.setdefault(value.lower(), None)
    return list(seen)


def parse_requested_rules(raw: Any) -> list[str]:
    """Parse a job's ``rules`` field (list, JSON string or dict-shaped stack)."""
    values = _flatten_strings(raw)
    seen: dict[str, None] = {}
    for value in values:
        seen.setdefault(value, None)
    return list(seen)


def matched_by(tech_stack: Any, dialect: str) -> RuleMatch | None:
    """Return how a rule matches ``dialect`` (``exact|all|ansi``) or ``None``."""
    stack = {item.lower() for item in parse_tech_stack(tech_stack)}
    target = (dialect or "").strip().lower()
    if target and target in stack:
        return RuleMatch.EXACT
    if "all" in stack:
        return RuleMatch.ALL
    if "ansi" in stack:
        return RuleMatch.ANSI
    return None


def effective_dialects(
    tech_stack: Any, known_dialects: Sequence[str] = DEFAULT_KNOWN_DIALECTS
) -> list[str]:
    return [dialect for dialect in known_dialects if matched_by(tech_stack, dialect) is not None]


def matched_by_map(
    tech_stack: Any, known_dialects: Sequence[str] = DEFAULT_KNOWN_DIALECTS
) -> dict[str, str]:
    resolved: dict[str, str] = {}
    for dialect in known_dialects:
        match = matched_by(tech_stack, dialect)
        if match is not None:
            resolved[dialect] = match.value
    return resolved


def is_rule_active(rule: Mapping[str, Any]) -> bool:
    value = rule.get("is_active", True)
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "off", ""}
    return bool(value)


def resolve_catalog_entry(
    rule: Mapping[str, Any],
    known_dialects: Sequence[str] = DEFAULT_KNOWN_DIALECTS,
) -> dict[str, Any]:
    """Shape one catalog row for ``GET /rules``."""
    stack = rule.get("applicable_tech_stack", rule.get("dialects"))
    return {
        "rule_code": str(rule.get("rule_code") or ""),
        "rule_name": rule.get("rule_name"),
        "severity_level": rule.get("severity_level"),
        "is_active": is_rule_active(rule),
        "in_catalog": True,
        "effective_dialects": effective_dialects(stack, known_dialects),
        "matched_by": matched_by_map(stack, known_dialects),
    }


def resolve_missing_rule(
    rule_code: str, known_dialects: Sequence[str] = DEFAULT_KNOWN_DIALECTS
) -> dict[str, Any]:
    """Represent a fired rule that is absent from ``rule_definitions``."""
    return {
        "rule_code": rule_code,
        "rule_name": None,
        "severity_level": None,
        "is_active": False,
        "in_catalog": False,
        "effective_dialects": list(known_dialects),
        "matched_by": {dialect: RuleMatch.ANSI.value for dialect in known_dialects},
    }


def is_rule_requested(
    rule_code: str,
    tech_stack: Any,
    requested: Sequence[str] | None,
) -> bool:
    """Whether a job's requested rule stack selects ``rule_code``.

    Empty/None means "service defaults" (all active catalog rules).  ``all`` is
    a wildcard; ``ansi`` selects rules whose stack contains ``ansi``/``all``.
    """
    if not requested:
        return True
    requested_lower = {value.strip().lower() for value in requested if value.strip()}
    code_lower = (rule_code or "").strip().lower()
    if "all" in requested_lower:
        return True
    if code_lower in requested_lower:
        return True
    if "ansi" in requested_lower:
        stack = {item.lower() for item in parse_tech_stack(tech_stack)}
        return "ansi" in stack or "all" in stack
    return False


def select_effective_rules(
    catalog: Sequence[Mapping[str, Any]],
    requested: Sequence[str] | None,
    dialect: str,
) -> list[dict[str, Any]]:
    """Active catalog rules that apply to ``dialect`` and were requested."""
    selected: list[dict[str, Any]] = []
    for rule in catalog:
        if not is_rule_active(rule):
            continue
        stack = rule.get("applicable_tech_stack", rule.get("dialects"))
        match = matched_by(stack, dialect)
        if match is None:
            continue
        code = str(rule.get("rule_code") or "")
        if not is_rule_requested(code, stack, requested):
            continue
        entry = resolve_catalog_entry(rule)
        entry["matched_by"] = {dialect: match.value}
        selected.append(entry)
    return selected


__all__ = [
    "DEFAULT_KNOWN_DIALECTS",
    "effective_dialects",
    "is_rule_active",
    "is_rule_requested",
    "matched_by",
    "matched_by_map",
    "parse_requested_rules",
    "parse_tech_stack",
    "resolve_catalog_entry",
    "resolve_missing_rule",
    "select_effective_rules",
]
