"""Merged-by-line parser for the playground response (§4.5).

The service merges violations per line and joins ``line_pos``, ``code``,
``description``, ``rule`` and ``severity_level`` with commas.  Commas inside a
description or ``line_pos`` are ambiguous, so this parser only splits
``code``, ``rule`` and ``severity_level``.  Descriptions are kept verbatim and
``line_pos`` is not split at all.

When the three splittable fields disagree in length we emit a parse warning and
keep the raw comma-joined strings instead of silently truncating.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

_NULL_LITERALS = frozenset({"null", "none"})


@dataclass(frozen=True, slots=True)
class PlaygroundLine:
    line_no: int
    codes: tuple[str, ...] = ()
    rules: tuple[str, ...] = ()
    severity_levels: tuple[str | None, ...] = ()
    description_merged: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "line_no": self.line_no,
            "codes": list(self.codes),
            "rules": list(self.rules),
            "severity_levels": list(self.severity_levels),
            "description_merged": self.description_merged,
        }


@dataclass(slots=True)
class PlaygroundParseResult:
    dialect: str
    elapsed_ms: int | None
    line_count: int
    lines: list[PlaygroundLine] = field(default_factory=list)
    parse_warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dialect": self.dialect,
            "elapsed_ms": self.elapsed_ms,
            "line_count": self.line_count,
            "lines": [line.to_dict() for line in self.lines],
            "parse_warnings": list(self.parse_warnings),
        }


def _raw(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return ",".join(_raw(item) for item in value)
    return str(value)


def _split_only(value: Any) -> list[str]:
    """Split only on ``,`` — used for code/rule/severity_level."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        items: Iterable[Any] = value
    else:
        items = str(value).split(",")
    return [str(item).strip() for item in items if str(item).strip()]


def _severity(value: Any) -> list[str | None]:
    levels: list[str | None] = []
    for item in _split_only(value):
        levels.append(None if item.lower() in _NULL_LITERALS else item)
    return levels


def _coerce_line_no(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _looks_presplit(item: Mapping[str, Any]) -> bool:
    return isinstance(item.get("codes"), Sequence) and not isinstance(item.get("codes"), str)


def _parse_presplit_line(item: Mapping[str, Any]) -> PlaygroundLine:
    codes = tuple(str(code) for code in item.get("codes") or () if str(code).strip())
    rules = tuple(str(rule) for rule in item.get("rules") or () if str(rule).strip())
    raw_levels = item.get("severity_levels") or ()
    severity_levels = tuple(
        None if level is None or str(level).lower() in _NULL_LITERALS else str(level)
        for level in raw_levels
    )
    return PlaygroundLine(
        line_no=_coerce_line_no(item.get("line_no", item.get("line", 0))),
        codes=codes,
        rules=rules,
        severity_levels=severity_levels,
        description_merged=_raw(item.get("description_merged", item.get("description"))),
    )


def _parse_raw_record(item: Mapping[str, Any], warnings: list[str]) -> PlaygroundLine:
    line_no = _coerce_line_no(item.get("line_no", item.get("line", 0)))
    raw_code = _raw(item.get("code", item.get("codes")))
    raw_rule = _raw(item.get("rule", item.get("rules")))
    raw_severity = _raw(item.get("severity_level"))
    description = _raw(item.get("description"))

    codes = _split_only(raw_code)
    rules = _split_only(raw_rule)
    severity_levels = _severity(raw_severity)

    lengths = {len(codes), len(rules), len(severity_levels)}
    if len(lengths) > 1:
        warnings.append(
            f"line {line_no}: code/rule/severity_level lengths differ "
            f"({len(codes)}/{len(rules)}/{len(severity_levels)}); kept raw strings"
        )
        codes = [raw_code] if raw_code else []
        rules = [raw_rule] if raw_rule else []
        severity_levels = _severity(raw_severity) if raw_severity else []
        if len(severity_levels) > 1:
            severity_levels = [raw_severity if raw_severity else None]

    return PlaygroundLine(
        line_no=line_no,
        codes=tuple(codes),
        rules=tuple(rules),
        severity_levels=tuple(severity_levels),
        description_merged=description,
    )


def _merge_lines(lines: Iterable[PlaygroundLine]) -> list[PlaygroundLine]:
    merged: dict[int, PlaygroundLine] = {}
    for line in lines:
        existing = merged.get(line.line_no)
        if existing is None:
            merged[line.line_no] = line
            continue
        descriptions = [
            text for text in (existing.description_merged, line.description_merged) if text
        ]
        merged[line.line_no] = PlaygroundLine(
            line_no=line.line_no,
            codes=existing.codes + line.codes,
            rules=existing.rules + line.rules,
            severity_levels=existing.severity_levels + line.severity_levels,
            description_merged=",".join(descriptions),
        )
    return [merged[key] for key in sorted(merged)]


def parse_playground_response(
    payload: Any,
    *,
    dialect: str,
    elapsed_ms: int | None = None,
    line_count: int | None = None,
) -> PlaygroundParseResult:
    """Parse either raw service violations or an already-merged line list."""
    warnings: list[str] = []
    records: list[Mapping[str, Any]] = []
    if isinstance(payload, Mapping):
        for key in ("violations", "results", "lines"):
            value = payload.get(key)
            if isinstance(value, (list, tuple)):
                records = [item for item in value if isinstance(item, Mapping)]
                break
        raw_elapsed = payload.get("elapsed_ms")
        if elapsed_ms is None and raw_elapsed is not None:
            try:
                elapsed_ms = int(raw_elapsed)
            except (TypeError, ValueError):
                elapsed_ms = None
        if line_count is None:
            raw_count = payload.get("line_count")
            if raw_count is not None:
                try:
                    line_count = int(raw_count)
                except (TypeError, ValueError):
                    line_count = None
        raw_warnings = payload.get("parse_warnings")
        if isinstance(raw_warnings, (list, tuple)):
            warnings.extend(str(item) for item in raw_warnings)
    elif isinstance(payload, (list, tuple)):
        records = [item for item in payload if isinstance(item, Mapping)]

    parsed: list[PlaygroundLine] = []
    for item in records:
        if _looks_presplit(item):
            parsed.append(_parse_presplit_line(item))
        else:
            parsed.append(_parse_raw_record(item, warnings))

    lines = _merge_lines(parsed)
    if line_count is None:
        line_count = max((line.line_no for line in lines), default=0)

    return PlaygroundParseResult(
        dialect=dialect,
        elapsed_ms=elapsed_ms,
        line_count=line_count,
        lines=lines,
        parse_warnings=warnings,
    )


__all__ = ["PlaygroundLine", "PlaygroundParseResult", "parse_playground_response"]
