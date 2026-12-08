"""CSV export helpers: UTF-8 BOM and spreadsheet formula-injection guard (§4.5)."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import datetime
from enum import Enum
from typing import Any

CSV_BOM = "﻿"
CSV_CONTENT_TYPE = "text/csv; charset=utf-8"
CSV_LINE_TERMINATOR = "\r\n"
_DANGEROUS_PREFIXES = ("=", "+", "-", "@")

# Canonical job export columns (§4.5).
JOB_CSV_COLUMNS: tuple[str, ...] = (
    "job_id",
    "task_id",
    "file_name",
    "status",
    "severity_level",
    "rule_code",
    "rule_name",
    "line_no",
    "line_pos",
    "description",
    "fixable",
    "is_appealed",
    "sql_line",
)


def sanitize_cell(value: Any) -> str:
    """Render one cell, prefixing ``= + - @`` starts with an apostrophe."""
    if value is None:
        text = ""
    elif isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, Enum):
        text = str(value.value)
    elif isinstance(value, datetime):
        text = value.isoformat()
    else:
        text = str(value)
    if text.startswith(_DANGEROUS_PREFIXES):
        return "'" + text
    return text


def write_csv(
    buffer: io.StringIO,
    header: Sequence[str],
    rows: Iterable[Sequence[Any]],
) -> None:
    writer = csv.writer(buffer, lineterminator=CSV_LINE_TERMINATOR)
    writer.writerow([sanitize_cell(cell) for cell in header])
    for row in rows:
        writer.writerow([sanitize_cell(cell) for cell in row])


def encode_csv(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> bytes:
    """Full CSV document as UTF-8 bytes, BOM included."""
    buffer = io.StringIO(newline="")
    buffer.write(CSV_BOM)
    write_csv(buffer, header, rows)
    return buffer.getvalue().encode("utf-8")


def render_csv(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    buffer = io.StringIO(newline="")
    buffer.write(CSV_BOM)
    write_csv(buffer, header, rows)
    return buffer.getvalue()


def iter_csv_chunks(
    header: Sequence[str],
    rows: Iterable[Sequence[Any]],
    *,
    chunk_rows: int = 1000,
) -> Iterator[str]:
    """Stream CSV text in chunks; the first chunk carries the BOM and header."""
    buffer = io.StringIO(newline="")
    buffer.write(CSV_BOM)
    writer = csv.writer(buffer, lineterminator=CSV_LINE_TERMINATOR)
    writer.writerow([sanitize_cell(cell) for cell in header])
    count = 0
    for row in rows:
        writer.writerow([sanitize_cell(cell) for cell in row])
        count += 1
        if count >= chunk_rows:
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate(0)
            count = 0
    if count or buffer.tell() > 0:
        yield buffer.getvalue()


def rows_from_dicts(
    columns: Sequence[str], records: Iterable[Mapping[str, Any]]
) -> Iterator[tuple[Any, ...]]:
    for record in records:
        yield tuple(record.get(column) for column in columns)


__all__ = [
    "CSV_BOM",
    "CSV_CONTENT_TYPE",
    "CSV_LINE_TERMINATOR",
    "JOB_CSV_COLUMNS",
    "encode_csv",
    "iter_csv_chunks",
    "render_csv",
    "rows_from_dicts",
    "sanitize_cell",
    "write_csv",
]
