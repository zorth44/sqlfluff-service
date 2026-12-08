"""Canonical severity ordering, grouping and KPI helpers (§1.6)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from ..constants import SEVERITY_LABELS
from .enums import SeverityLevel

# BLOCKER > CRITICAL > MAJOR > MINOR > INFO > UNKNOWN
SEVERITY_ORDER: tuple[SeverityLevel, ...] = (
    SeverityLevel.BLOCKER,
    SeverityLevel.CRITICAL,
    SeverityLevel.MAJOR,
    SeverityLevel.MINOR,
    SeverityLevel.INFO,
    SeverityLevel.UNKNOWN,
)

_RANK: dict[SeverityLevel, int] = {level: index for index, level in enumerate(SEVERITY_ORDER)}

# Values SQLFluff/service payloads may contain besides the canonical set.
_NULLISH = frozenset({"", "null", "none", "n/a"})


def normalize_severity_level(value: Any) -> SeverityLevel | None:
    """Return a canonical level or ``None`` for NULL/unmapped values.

    SQLFluff severity literals (error/warning/info) are not severity levels, so
    they normalize to ``None``; explicit ``"UNKNOWN"`` maps to the canonical
    UNKNOWN bucket.  Unmapped KPI counts are derived from SQL ``IS NULL`` (or
    from values that fail this normalization), never from ``critical_violations``.
    """
    if value is None:
        return None
    if isinstance(value, SeverityLevel):
        return value
    text = str(value).strip()
    if text.lower() in _NULLISH:
        return None
    try:
        return SeverityLevel(text.upper())
    except ValueError:
        return None


def severity_rank(value: Any) -> int:
    """Rank for sorting; unknown/invalid values always sort last."""
    level = normalize_severity_level(value)
    return _RANK[level] if level is not None else _RANK[SeverityLevel.UNKNOWN]


def severity_sort_key(value: Any) -> tuple[int, str]:
    return severity_rank(value), str(value or "")


def sorted_levels(levels: Iterable[Any]) -> list[str]:
    """Sort severity literals in canonical order, preserving unknown strings."""
    return [str(level) for level in sorted(levels, key=severity_sort_key)]


def severity_label(value: Any) -> str:
    level = normalize_severity_level(value)
    if level is None:
        return SEVERITY_LABELS["UNKNOWN"]
    return SEVERITY_LABELS[level.value]


def is_blocking_level(value: Any) -> bool:
    return normalize_severity_level(value) in {SeverityLevel.BLOCKER, SeverityLevel.CRITICAL}


def blocking_count(blocker: int, critical: int) -> int:
    """``blocking = severity_blocker + severity_critical``."""
    return int(blocker or 0) + int(critical or 0)


def total_violations(counts: Mapping[str, Any]) -> int:
    """Sum the six severity counters — never ``critical_violations``."""
    return sum(
        int(counts.get(key, 0) or 0)
        for key in ("info", "minor", "major", "blocker", "critical", "unknown")
    )


def severity_counts(
    *,
    info: int = 0,
    minor: int = 0,
    major: int = 0,
    blocker: int = 0,
    critical: int = 0,
    unknown: int = 0,
    appealed: int = 0,
    unmapped: int = 0,
) -> dict[str, int]:
    return {
        "info": int(info),
        "minor": int(minor),
        "major": int(major),
        "blocker": int(blocker),
        "critical": int(critical),
        "unknown": int(unknown),
        "blocking": blocking_count(blocker, critical),
        "appealed": int(appealed),
        "unmapped": int(unmapped),
    }


def severity_counts_from_row(row: Mapping[str, Any]) -> dict[str, int]:
    """Build ``SeverityCounts`` data from a ``read_model_jobs`` row."""
    return severity_counts(
        info=row.get("sev_info") or 0,
        minor=row.get("sev_minor") or 0,
        major=row.get("sev_major") or 0,
        blocker=row.get("sev_blocker") or 0,
        critical=row.get("sev_critical") or 0,
        unknown=row.get("sev_unknown") or 0,
        appealed=row.get("appealed_total") or 0,
        unmapped=row.get("unmapped_total") or 0,
    )


def is_clean_file(status: str | None, total: int | None) -> bool:
    """clean file = ``SUCCESS`` and ``COALESCE(total_violations,0)=0``."""
    return str(status or "").upper() == "SUCCESS" and int(total or 0) == 0


def failure_rate(task_success: int, task_failure: int) -> float | None:
    """``failure / (success + failure)``; skipped-invalid tasks are excluded upstream."""
    denominator = int(task_success or 0) + int(task_failure or 0)
    if denominator <= 0:
        return None
    return int(task_failure or 0) / denominator


def clean_rate(clean_files: int, task_success: int) -> float | None:
    if int(task_success or 0) <= 0:
        return None
    return int(clean_files or 0) / int(task_success)


__all__ = [
    "SEVERITY_ORDER",
    "blocking_count",
    "clean_rate",
    "failure_rate",
    "is_blocking_level",
    "is_clean_file",
    "normalize_severity_level",
    "severity_counts",
    "severity_counts_from_row",
    "severity_label",
    "severity_rank",
    "severity_sort_key",
    "sorted_levels",
    "total_violations",
]
