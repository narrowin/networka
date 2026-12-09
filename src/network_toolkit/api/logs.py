# SPDX-License-Identifier: Apache-2.0
"""Build a deterministic log report from saved Log Analytics replies."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from network_toolkit.api.logs_readers import Evidence, LogRow, read_rows
from network_toolkit.exceptions import NetworkToolkitError

_DIGITS = re.compile(r"\d+")
_RANKS = {1: "High", 2: "High", 3: "Medium", 4: "Medium", 5: "Medium"}
_FINDINGS = {
    "outage-above-limit": "Outage above its limit",
    "outage-unrecovered": "Outage with no recorded recovery",
}


class Match(BaseModel):
    """Which saved rows a log rule reads, by exact value or literal text."""

    model_config = ConfigDict(extra="forbid")
    ip: list[str] = Field(default_factory=list)
    host: list[str] = Field(default_factory=list)
    app: list[str] = Field(default_factory=list)
    severity: list[str] = Field(default_factory=list)
    max_severity_code: int | None = None
    contains_all: list[str] = Field(default_factory=list)
    contains_any: list[str] = Field(default_factory=list)
    not_contains: list[str] = Field(default_factory=list)
    ignore_case: bool = False

    def selects(self, row: LogRow) -> bool:
        if self.ip and row.source not in self.ip:
            return False
        if self.host and row.host not in self.host:
            return False
        if self.app and row.app not in self.app:
            return False
        if self.severity and row.severity not in self.severity:
            return False
        if self.max_severity_code is not None and (
            row.severity_code is None or row.severity_code > self.max_severity_code
        ):
            return False
        text = row.message.casefold() if self.ignore_case else row.message
        terms = (
            [term.casefold() for term in self.contains_all]
            if self.ignore_case
            else self.contains_all
        )
        if any(term not in text for term in terms):
            return False
        options = (
            [term.casefold() for term in self.contains_any]
            if self.ignore_case
            else self.contains_any
        )
        if options and not any(term in text for term in options):
            return False
        rejected = (
            [term.casefold() for term in self.not_contains]
            if self.ignore_case
            else self.not_contains
        )
        return all(term not in text for term in rejected)


class Between(BaseModel):
    """Literal text that brackets a value inside a log message."""

    model_config = ConfigDict(extra="forbid")
    after: str
    before: str

    def read(self, message: str) -> str | None:
        _head, found, tail = message.partition(self.after)
        if not found:
            return None
        value, found, _ = tail.partition(self.before)
        return value if found and value else None


class Outages(BaseModel):
    """How a rule pairs its down and up rows into measured outages."""

    model_config = ConfigDict(extra="forbid")
    down: Match
    up: Match
    port_between: Between | None = None
    limit_seconds: float | None = None
    limit_reason: str | None = None
    limit_source: str | None = None
    coalesce_seconds: float = 0.0

    @model_validator(mode="after")
    def _limit_is_sourced(self) -> Outages:
        if self.limit_seconds is not None and not (
            self.limit_reason and self.limit_source
        ):
            msg = "limit_seconds needs limit_reason and limit_source"
            raise ValueError(msg)
        return self


class LogRule(BaseModel):
    """A text the log of one or every device must or must not contain."""

    model_config = ConfigDict(extra="forbid")
    name: str
    rank: int = Field(ge=1, le=9)
    title: str | None = None
    match: Match = Field(default_factory=Match)
    match_any: list[Match] = Field(default_factory=list)
    outages: Outages | None = None
    cause: str | None = None
    next_step: str | None = None

    def selects(self, row: LogRow) -> bool:
        """Select a row the rule's own match keeps and any alternative allows."""
        if not self.match.selects(row):
            return False
        return not self.match_any or any(
            alternative.selects(row) for alternative in self.match_any
        )


class Window(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: AwareDatetime
    end: AwareDatetime

    @model_validator(mode="after")
    def _ordered(self) -> Window:
        if self.end <= self.start:
            msg = "window end must follow its start"
            raise ValueError(msg)
        return self


class ReportMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")
    window: Window
    title: str = "Log review"
    aliases: dict[str, str] = Field(default_factory=dict)
    expected_sources: list[str] = Field(default_factory=list)
    expected_silent: list[str] = Field(default_factory=list)
    log_rules: list[LogRule] = Field(default_factory=list)

    @model_validator(mode="after")
    def _names_are_unique(self) -> ReportMetadata:
        names = [rule.name for rule in self.log_rules]
        if len(set(names)) != len(names):
            msg = "duplicate log rule name"
            raise ValueError(msg)
        return self


def _names(rows: list[LogRow], metadata: ReportMetadata) -> dict[str, str]:
    """Name each source: a declared alias, else the hostname the server resolved."""
    hosts: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        if row.host:
            hosts[row.source][row.host] += 1
    names = {
        source: seen.most_common(1)[0][0] for source, seen in sorted(hosts.items())
    }
    return {**names, **metadata.aliases}


def _name(value: str, names: dict[str, str]) -> str:
    return names.get(value, value)


def _signature(message: str) -> str:
    return _DIGITS.sub("N", message)


def _at(value: datetime) -> str:
    return value.isoformat()


def _sources(rows: list[LogRow], names: dict[str, str]) -> list[dict[str, Any]]:
    counts: dict[str, list[LogRow]] = defaultdict(list)
    for row in rows:
        counts[row.source].append(row)
    return [
        {
            "source": source,
            "name": _name(source, names),
            "count": len(group),
            "first": _at(group[0].at),
            "last": _at(group[-1].at),
        }
        for source, group in sorted(counts.items())
    ]


def _signatures(rows: list[LogRow]) -> list[dict[str, Any]]:
    groups: dict[tuple[str | None, str], list[LogRow]] = defaultdict(list)
    for row in rows:
        groups[row.app, _signature(row.message)].append(row)
    return sorted(
        (
            {
                "app": app,
                "signature": signature,
                "count": len(group),
                "sources": len({row.source for row in group}),
                "example": group[0].message,
                "evidence": group[0].reference(),
            }
            for (app, signature), group in groups.items()
        ),
        key=lambda item: (-item["count"], item["app"] or "", item["signature"]),
    )


def _outages(
    rows: list[LogRow], rule: LogRule, names: dict[str, str]
) -> list[dict[str, Any]]:
    declared = rule.outages
    if declared is None:
        return []
    keys: dict[tuple[str, str | None], list[tuple[LogRow, bool]]] = defaultdict(list)
    unresolved = 0
    for row in rows:
        is_down = declared.down.selects(row)
        if not is_down and not declared.up.selects(row):
            continue
        port = row.app
        if declared.port_between is not None:
            read = declared.port_between.read(row.message)
            unresolved += read is None
            port = read or row.app
        keys[row.source, port].append((row, is_down))
    report = []
    for (source, port), events in sorted(
        keys.items(), key=lambda item: (item[0][0], item[0][1] or "")
    ):
        intervals: list[dict[str, Any]] = []
        opened: LogRow | None = None
        coalesced = repeated = unmatched_up = 0
        for row, is_down in sorted(events, key=lambda item: (item[0].at, item[0].raw)):
            if is_down:
                if opened is None:
                    opened = row
                elif (row.at - opened.at).total_seconds() <= declared.coalesce_seconds:
                    # One transition logged twice by the same device.
                    coalesced += 1
                else:
                    # The open outage never recovered; measure from the later
                    # down, which is the lower bound of what the log proves.
                    repeated += 1
                    opened = row
            elif opened is None:
                unmatched_up += 1
            else:
                seconds = (row.at - opened.at).total_seconds()
                intervals.append(
                    {
                        "started": _at(opened.at),
                        "ended": _at(row.at),
                        "lower_seconds": round(seconds, 6),
                        "upper_seconds": round(seconds, 6),
                        "basis": "ingest",
                        "down_evidence": opened.reference(),
                        "up_evidence": row.reference(),
                    }
                )
                opened = None
        longest = max(intervals, key=lambda item: item["lower_seconds"], default=None)
        report.append(
            {
                "source": source,
                "name": _name(source, names),
                "port": port,
                "outages": len(intervals),
                "unrecovered": _at(opened.at) if opened is not None else None,
                "coalesced_downs": coalesced,
                "repeated_downs": repeated,
                "unmatched_ups": unmatched_up,
                "ports_unresolved": unresolved,
                "longest_seconds": longest["lower_seconds"] if longest else None,
                "intervals": intervals,
            }
        )
    return report


def _findings(
    rule: LogRule, outages: list[dict[str, Any]]
) -> list[tuple[int, str, str]]:
    declared = rule.outages
    results = []
    if declared is not None and any(port["unrecovered"] for port in outages):
        ports = ", ".join(
            f"{port['name']}/{port['port']}" for port in outages if port["unrecovered"]
        )
        results.append((1, "outage-unrecovered", f"No recorded recovery on {ports}"))
    if declared is not None and declared.limit_seconds is not None:
        over = [
            port
            for port in outages
            if port["longest_seconds"] is not None
            and port["longest_seconds"] > declared.limit_seconds
        ]
        if over:
            worst = max(over, key=lambda port: port["longest_seconds"])
            reason = str(declared.limit_reason).rstrip(".")
            results.append(
                (
                    1,
                    "outage-above-limit",
                    (
                        f"{worst['name']}/{worst['port']} was down "
                        f"{worst['longest_seconds']:.2f} s against a limit of "
                        f"{declared.limit_seconds:g} s. {reason}. "
                        f"Limit source: {declared.limit_source}"
                    ),
                )
            )
    return results


def _coverage(
    rows: list[LogRow],
    evidence: list[Evidence],
    metadata: ReportMetadata,
    names: dict[str, str],
) -> dict[str, Any]:
    seen = _sources(rows, names)
    present = {item["source"] for item in seen}
    silent = [
        {
            "source": source,
            "name": _name(source, names),
            "verdict": "expected-silent"
            if source in metadata.expected_silent
            else "silent",
        }
        for source in sorted(set(metadata.expected_sources) - present)
    ]
    return {
        "sources": seen,
        "expected": len(metadata.expected_sources),
        "silent": silent,
        "evidence": [
            {
                "source": item.source,
                "rows": item.rows,
                "total_count": item.total_count,
                "truncated": item.truncated,
                "query": item.query,
            }
            for item in evidence
        ],
    }


def _rule_report(
    rule: LogRule, rows: list[LogRow], names: dict[str, str], truncated: set[str]
) -> dict[str, Any]:
    matched = [row for row in rows if rule.selects(row)]
    outages = _outages(matched, rule, names)
    findings = sorted(_findings(rule, outages))
    rank = min([rule.rank, *(item[0] for item in findings)])
    used = sorted({row.origin for row in matched} & truncated)
    return {
        "name": rule.name,
        "title": rule.title or rule.name,
        "rank": 9 if not matched else rank,
        "declared_rank": rule.rank,
        "status": "no-match" if not matched else "truncated" if used else "complete",
        "count": len(matched),
        "first": _at(matched[0].at) if matched else None,
        "last": _at(matched[-1].at) if matched else None,
        "sources": _sources(matched, names),
        "signatures": _signatures(matched),
        "ports": outages,
        "findings": [
            {"rank": rank, "finding": finding, "detail": detail}
            for rank, finding, detail in findings
        ],
        "truncated_evidence": used,
        "cause": rule.cause,
        "next_step": rule.next_step,
    }


def build_log_report(paths: list[Path], *, metadata_path: Path) -> dict[str, Any]:
    """Rank saved log rows by declared log rules, measured outages and coverage."""
    try:
        data = yaml.safe_load(metadata_path.read_text(encoding="utf-8"))
        metadata = ReportMetadata.model_validate(data or {})
        if not metadata.log_rules:
            msg = "the metadata declares no log rules"
            raise ValueError(msg)
        rows, evidence, issues = read_rows(paths)
        if not rows:
            msg = "no saved log rows in the given evidence"
            raise ValueError(msg)
        window = metadata.window
        inside = [row for row in rows if window.start <= row.at < window.end]
        if not inside:
            msg = (
                f"no saved log rows inside {_at(window.start)}..{_at(window.end)}; "
                f"the evidence spans {_at(rows[0].at)}..{_at(rows[-1].at)}"
            )
            raise ValueError(msg)
        names = _names(rows, metadata)
        truncated = {item.source for item in evidence if item.truncated}
        rules = sorted(
            (
                _rule_report(rule, inside, names, truncated)
                for rule in metadata.log_rules
            ),
            key=lambda item: (item["rank"], item["name"]),
        )
        ports = [
            (port["source"], port["port"])
            for rule in rules
            for port in rule["ports"]
            if port["outages"] or port["unrecovered"]
        ]
        return {
            "title": metadata.title,
            "window": {"start": _at(window.start), "end": _at(window.end)},
            "totals": {
                "rows": len(inside),
                "rows_outside_window": len(rows) - len(inside),
                "outages": sum(
                    port["outages"] for rule in rules for port in rule["ports"]
                ),
                "ports": len(set(ports)),
            },
            "rules": rules,
            "coverage": _coverage(inside, evidence, metadata, names),
            "issues": issues,
        }
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise NetworkToolkitError(str(error)) from error


def priority(rank: int) -> str:
    """Name the rank band used in a report."""
    return _RANKS.get(rank, "Low")


def finding_label(name: str) -> str:
    """Name a finding for report text."""
    return _FINDINGS.get(name, name)
