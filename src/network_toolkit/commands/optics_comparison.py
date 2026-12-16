# SPDX-License-Identifier: Apache-2.0
"""Present the comparison of two saved optics inventories."""

from collections import Counter
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any

from network_toolkit.commands.optics_markdown import markdown_table, markdown_text
from network_toolkit.commands.optics_media import (
    media_details_markdown,
    media_markdown,
    module_media_labels,
)

_DETAIL_ROWS = 8
_FINDING_ENTRIES = 12
_GAP_REASONS = 4
_DIAGNOSTIC_COUNTERS = {
    "frame-errors",
    "uncorrectable-errors",
    "interface-errors",
    "discards",
}
_STATUSES = {
    "modules": ("installed", "removed", "replaced", "unchanged", "unavailable"),
    "power": ("comparable", "unavailable"),
    "counters": ("comparable", "unavailable"),
    "findings": ("new", "persistent", "recovered", "not-reassessed"),
}


def _at(value: str | None) -> str:
    if value is None:
        return "Unknown"
    return (
        datetime.fromisoformat(value).astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    )


def _duration(seconds: float | None) -> str:
    if seconds is None:
        return "Unknown"
    minutes, remainder = divmod(seconds, 60)
    hours, minutes = divmod(int(minutes), 60)
    days, hours = divmod(hours, 24)
    parts = [
        f"{n:,} {unit}"
        for n, unit in ((days, "d"), (hours, "h"), (minutes, "min"))
        if n
    ]
    if remainder or not parts:
        parts.append(f"{remainder:.6f}".rstrip("0").rstrip(".") + " s")
    return " ".join(parts)


def _number(value: int | float | list[int] | None, *, signed: bool = False) -> str:
    if value is None:
        return "—"
    if isinstance(value, list):
        return "[" + ", ".join(_number(item, signed=signed) for item in value) + "]"
    if isinstance(value, int):
        return format(value, "+," if signed else ",")
    return format(value, "+.7g" if signed else ".7g")


def _device_coverage(devices: dict[str, Any]) -> str:
    measured = f"{devices['measured']:,} measured"
    if devices["targets"] is not None:
        measured += f" of {devices['targets']:,} targeted"
    else:
        measured += " with target count unknown"
    gaps = [
        f"{devices[status]:,} {status}"
        for status in ("partial", "failed", "unmeasured")
        if devices[status]
    ]
    return ", ".join([measured, *gaps])


def _module(state: dict[str, Any] | None) -> str:
    if not state or state["presence"] == "unknown":
        return "Unknown"
    if state["presence"] == "absent":
        return "Empty"
    identity = state.get("identity") or {}
    name = " ".join(
        str(identity[key])
        for key in ("vendor_name", "part_number")
        if identity.get(key)
    )
    serial = identity.get("serial_number")
    label = " · ".join(
        part for part in (name, f"S/N {serial}" if serial else "") if part
    )
    return " · ".join(
        [label or "Installed", *module_media_labels(state.get("media") or {})]
    )


def _port(row: dict[str, Any]) -> str:
    location = f"{row['device']}/{row['port']}"
    if row.get("interface") and row["interface"] != row["port"]:
        location += f" ({row['interface']})"
    if row.get("lane") is not None:
        location += f" · lane {row['lane']}"
    return location


def _evidence_labels(
    items: Iterable[dict[str, Any] | None],
    sources: dict[tuple[str, str, str | None, str], int],
) -> str:
    keys = dict.fromkeys(
        (
            item["source"],
            item.get("command") or "",
            item.get("at"),
            item.get("time_basis") or "",
        )
        for item in items
        if item and item.get("source")
    )
    labels = [f"E{sources.setdefault(key, len(sources) + 1)}" for key in list(keys)[:3]]
    if len(keys) > 3:
        labels.append(f"+{len(keys) - 3} more")
    return ", ".join(labels) or "—"


def _changed(row: dict[str, Any]) -> bool:
    delta = row["delta"]
    return row["status"] == "comparable" and (
        any(delta) if isinstance(delta, list) else bool(delta)
    )


def _metric(
    row: dict[str, Any], kind: str, sources: dict[tuple[str, str, str | None, str], int]
) -> tuple[str, ...]:
    label = (
        f"{row['direction'].upper()} · {row['basis']}"
        if kind == "power"
        else f"{row['native_name']} · {row['layer']}"
    )
    unit = "dBm" if kind == "power" else row["unit"]
    earlier = _evidence_labels([row.get("before_evidence")], sources)
    later = _evidence_labels([row.get("after_evidence")], sources)
    return (
        _port(row),
        label,
        f"{_number(row['before'])} {unit}",
        f"{_number(row['after'])} {unit}",
        f"{_number(row['delta'], signed=True)} {row['unit']}",
        _duration(row["elapsed_seconds"]),
        f"{earlier} → {later}",
    )


def _coverage_gaps(
    comparison: dict[str, Any],
) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    for kind, label in (
        ("modules", "Physical ports"),
        ("power", "Power readings"),
        ("counters", "Counters"),
    ):
        reasons = Counter(
            row["reason"] for row in comparison[kind] if row["status"] == "unavailable"
        )
        listed = sorted(reasons.items(), key=lambda item: (-item[1], item[0]))[
            :_GAP_REASONS
        ]
        rows.extend((label, reason, f"{count:,}") for reason, count in listed)
        other = reasons.total() - sum(count for _, count in listed)
        if other:
            rows.append((label, "Other unavailable comparisons", f"{other:,}"))
    return rows


def comparison_raw(comparison: dict[str, Any]) -> str:
    """Return tab-separated section, status and count rows."""
    coverage = comparison["coverage"]
    return "".join(
        f"{section}\t{status}\t{coverage[section].get(status, 0)}\n"
        for section, statuses in _STATUSES.items()
        for status in statuses
    )


def comparison_documents(
    comparison: dict[str, Any],
    *,
    describe_finding: Callable[[dict[str, Any]], tuple[str, str]],
    has_result_file: bool,
) -> tuple[str, str]:
    """Render the comparison and its Markdown reference."""
    coverage = comparison["coverage"]
    module_counts = coverage["modules"]
    findings = coverage["findings"]
    unmapped = coverage["unmapped"]
    duration = _duration(comparison["elapsed_seconds"])
    sources: dict[tuple[str, str, str | None, str], int] = {}
    lines = [
        "# Optics comparison",
        "",
        f"Time between the last readings in each inventory — {duration}.",
        "",
    ]
    if has_result_file:
        lines += [
            "[Comparison details](details.md) · [Structured results](result.json)",
            "",
        ]
    windows = []
    for key, label in (("before", "Earlier"), ("after", "Later")):
        window = comparison[key]
        devices = _device_coverage(coverage[f"{key}_devices"])
        windows.append(
            (label, _at(window["first_at"]), _at(window["last_at"]), devices)
        )
    lines += [
        *markdown_table(
            ("Inventory", "First reading", "Last reading", "Devices"), windows
        ),
        "- **Module changes** — "
        + ", ".join(
            f"{module_counts.get(status, 0):,} {status}"
            for status in _STATUSES["modules"]
        )
        + " physical ports.",
        "- **Findings** — "
        + ", ".join(
            f"{findings.get(status, 0):,} {status.replace('-', ' ')}"
            for status in _STATUSES["findings"]
        )
        + ".",
        (
            f"- **Comparable readings** — {coverage['power'].get('comparable', 0):,} optical power readings and "
            f"{coverage['counters'].get('comparable', 0):,} counters."
        ),
    ]
    if unmapped["before"] or unmapped["after"]:
        lines.append(
            f"- **Installed modules with unknown physical ports** — {unmapped['before']:,} earlier, "
            f"{unmapped['after']:,} later."
        )
    lines.append("")
    finding_changes = comparison["findings"]
    if finding_changes:
        lines += ["## Finding changes", ""]
        for row in finding_changes[:_FINDING_ENTRIES]:
            before, after = row["before"], row["after"]
            old_location, old_summary = (
                describe_finding(before) if before else ("", "—")
            )
            new_location, new_summary = describe_finding(after) if after else ("", "—")
            prior = _evidence_labels((row["before"] or {}).get("evidence", []), sources)
            latest = _evidence_labels((row["after"] or {}).get("evidence", []), sources)
            assessment_items: list[dict[str, Any]] = [
                item for item in row["evidence"] if item
            ]
            assessment_items.sort(key=lambda item: item.get("at") or "", reverse=True)
            assessment = _evidence_labels(assessment_items, sources)
            status = row["status"].replace("-", " ").capitalize()
            lines += [
                f"### {status} · {markdown_text(new_location or old_location)}",
                "",
                f"- Earlier — {markdown_text(old_summary)}",
                f"- Later — {markdown_text(new_summary)}",
                f"- {markdown_text(row['reason'])}",
                f"- Finding sources — {prior} → {latest}",
            ]
            if row["evidence"]:
                lines.append(f"- Assessment sources — {assessment}")
            lines.append("")
        if len(finding_changes) > _FINDING_ENTRIES:
            lines += [
                f"Showing {_FINDING_ENTRIES} of {len(finding_changes):,} finding changes.",
                "",
            ]
    else:
        lines += [
            "## Finding changes",
            "",
            "No finding changes in the saved readings.",
            "",
        ]
    earlier_media, later_media = (
        comparison["media"]["before"],
        comparison["media"]["after"],
    )
    lines.extend(media_markdown(later_media, earlier=earlier_media))
    if has_result_file and later_media["unidentified_parts"]:
        lines += ["[Parts to verify first](details.md#parts-to-verify-first)", ""]
    changes = [
        row
        for row in comparison["modules"]
        if row["status"] in ("installed", "removed", "replaced")
    ]
    if changes:
        module_rows = [
            (
                _port(row),
                row["status"],
                _module(row["before"]),
                _module(row["after"]),
                " → ".join(
                    _evidence_labels(
                        [
                            *(row[key] or {}).get("identity_evidence", []),
                            *(row[key] or {}).get("media_evidence", []),
                            (row[key] or {}).get("evidence"),
                        ],
                        sources,
                    )
                    for key in ("before", "after")
                ),
            )
            for row in changes[:_DETAIL_ROWS]
        ]
        lines += [
            "## Module changes",
            "",
            *markdown_table(
                ("Physical port", "Change", "Earlier", "Later", "Evidence"), module_rows
            ),
        ]
        if len(changes) > _DETAIL_ROWS:
            lines += [f"Showing {_DETAIL_ROWS} of {len(changes):,} module changes.", ""]
    reference = media_details_markdown(later_media, earlier=earlier_media)
    for kind, title in (
        ("power", "Optical power changes"),
        ("counters", "Counter changes"),
    ):
        readings = [row for row in comparison[kind] if _changed(row)]
        if kind == "power":
            readings.sort(key=lambda row: -abs(row["delta"]))
        else:
            readings.sort(
                key=lambda row: row.get("category") not in _DIAGNOSTIC_COUNTERS
            )
        if not readings:
            continue
        heading = (
            "Counter change examples"
            if kind == "counters" and len(readings) > _DETAIL_ROWS
            else title
        )
        reference += [
            f"## {heading}",
            "",
            *markdown_table(
                (
                    "Physical port",
                    "Reading",
                    "Earlier",
                    "Later",
                    "Change",
                    "Elapsed time",
                    "Evidence",
                ),
                [_metric(row, kind, sources) for row in readings[:_DETAIL_ROWS]],
                right=(2, 3, 4),
            ),
        ]
        if len(readings) > _DETAIL_ROWS:
            reference += [
                f"Showing {_DETAIL_ROWS} of {len(readings):,} changed readings.",
                "",
            ]
    if gaps := _coverage_gaps(comparison):
        lines += [
            "## Coverage gaps",
            "",
            *markdown_table(("Scope", "Reason", "Count"), gaps, right=(2,)),
        ]
    if sources:
        if has_result_file:
            lines += [
                "[Evidence index for the displayed rows](details.md#evidence)",
                "",
            ]
        reference += ["## Evidence", ""]
        for (locator, command, at, time_basis), index in sources.items():
            detail = " · ".join(
                markdown_text(part)
                for part in (locator, command, _at(at) if at else "", time_basis)
                if part
            )
            reference.append(f"- **E{index}** — {detail}")
        reference.append("")
    if not has_result_file:
        lines += [
            *reference,
            "Use `--output-mode json` for all comparisons and evidence.",
            "",
        ]
        return "\n".join(lines), ""
    details = [
        "# Optics comparison details",
        "",
        "[Comparison report](report.md) · [Structured results](result.json)",
        "",
        *reference,
        "",
    ]
    return "\n".join(lines), "\n".join(details)
