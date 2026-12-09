# SPDX-License-Identifier: Apache-2.0
"""Read saved Log Analytics replies into rows a log report can rank."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

_ROW_KEYS = ("_time", "_msg")


@dataclass(frozen=True)
class LogRow:
    """One saved log row, with the provenance needed to cite it."""

    at: datetime
    source: str
    host: str | None
    app: str | None
    severity: str | None
    severity_code: int | None
    facility: str | None
    message: str
    raw: str
    log_format: str | None
    device_at: datetime | None
    stream_id: str | None
    origin: str

    @property
    def identity(self) -> tuple[str, str | None, str]:
        """Identify the row itself, so one reply read twice counts once."""
        return self.at.isoformat(), self.stream_id, self.raw

    def reference(self) -> dict[str, str]:
        return {"source": self.origin, "at": self.at.isoformat()}


@dataclass(frozen=True)
class Evidence:
    """One saved reply: what it held and whether it held all of it."""

    source: str
    rows: int
    total_count: int | None
    query: str | None

    @property
    def truncated(self) -> bool:
        return self.total_count is not None and self.total_count > self.rows


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.utcoffset() is not None else None


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _code(value: object) -> int | None:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _page(record: object) -> tuple[list[Any], int | None, str | None]:
    """Unwrap a reply: an nwosctl envelope, a controller page, or bare rows."""
    if isinstance(record, list):
        return record, None, None
    if not isinstance(record, dict):
        msg = "expected saved log rows, a log page, or an nwosctl envelope"
        raise ValueError(msg)
    if isinstance(record.get("data"), dict | list):
        return _page(record["data"])
    rows = record.get("logs")
    if rows is None and all(key in record for key in _ROW_KEYS):
        return [record], None, None
    if not isinstance(rows, list):
        msg = "saved reply has no logs array"
        raise ValueError(msg)
    meta = record.get("query_meta")
    query = _text(meta.get("effective_query")) if isinstance(meta, dict) else None
    return rows, _code(record.get("total_count")), query


def _row(entry: object, origin: str) -> LogRow | None:
    if not isinstance(entry, dict):
        return None
    at = _timestamp(entry.get("_time"))
    raw = _text(entry.get("_msg"))
    if at is None or raw is None:
        return None
    device = entry.get("device")
    host = _text(device.get("hostname")) if isinstance(device, dict) else None
    return LogRow(
        at=at,
        source=_text(entry.get("remote_ip")) or host or "unknown",
        host=host or _text(entry.get("sl_hostname")),
        app=_text(entry.get("sl_app_name")),
        severity=_text(entry.get("severity")),
        severity_code=_code(entry.get("severity_code")),
        facility=_text(entry.get("facility")),
        message=_text(entry.get("sl_message")) or raw,
        raw=raw,
        log_format=_text(entry.get("sl_format")),
        device_at=_timestamp(entry.get("sl_timestamp")),
        stream_id=_text(entry.get("_stream_id")),
        origin=origin,
    )


def _files(path: Path) -> list[Path]:
    if not path.is_dir():
        return [path]
    return sorted(
        child
        for pattern in ("*.json", "*.jsonl")
        for child in path.rglob(pattern)
        if child.is_file()
    )


def read_rows(
    paths: list[Path],
) -> tuple[list[LogRow], list[Evidence], list[dict[str, str]]]:
    """Read every saved reply under the paths, keeping each row once."""
    rows: dict[tuple[str, str | None, str], LogRow] = {}
    evidence: list[Evidence] = []
    issues: list[dict[str, str]] = []
    for path in paths:
        for file in _files(path):
            try:
                content = file.read_text(encoding="utf-8")
            except OSError as error:
                issues.append({"source": str(file), "error": str(error)})
                continue
            pages: list[tuple[object, str]] = []
            if file.suffix == ".jsonl":
                for number, line in enumerate(content.splitlines(), 1):
                    if line.strip():
                        pages.append((line, f"{file}:{number}"))
            else:
                pages.append((content, str(file)))
            for text, origin in pages:
                try:
                    entries, total, query = _page(json.loads(str(text)))
                except ValueError as error:
                    issues.append({"source": origin, "error": str(error)})
                    continue
                kept = [row for entry in entries if (row := _row(entry, origin))]
                evidence.append(Evidence(origin, len(kept), total, query))
                for row in kept:
                    rows.setdefault(row.identity, row)
    return (
        sorted(rows.values(), key=lambda row: (row.at, row.source, row.raw)),
        evidence,
        issues,
    )
