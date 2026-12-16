# SPDX-License-Identifier: Apache-2.0
"""Generate reports from saved Networka evidence."""

import json
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from html import escape
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any

import typer
from rich.markdown import Markdown
from rich.table import Table
from rich.text import Text

from network_toolkit.api.logs import build_log_report, finding_label, priority
from network_toolkit.api.optics import (
    build_optics_comparison,
    build_optics_report,
    reported_port_speed,
)
from network_toolkit.api.optics_inventory import build_optics_inventory
from network_toolkit.commands.optics_comparison import (
    comparison_documents,
    comparison_raw,
)
from network_toolkit.commands.optics_markdown import markdown_table, markdown_text
from network_toolkit.commands.optics_media import (
    media_details_markdown,
    media_markdown,
    module_media_labels,
)
from network_toolkit.common.command_helpers import CommandContext
from network_toolkit.common.output import OutputMode
from network_toolkit.common.output_storage import trusted_output_root
from network_toolkit.exceptions import NetworkToolkitError

_PRIORITIES = ("High", "Medium", "Low")
_SIGNATURES = 5
_NUMBERS = re.compile(r"(\d+)")

_FINDINGS = {
    "carrier-down": "A link expected to be up is down",
    "rx-fcs-or-crc-increased": "Received frames failed their integrity check",
    "frame-errors-increased": "The port counted new frame errors",
    "uncorrectable-errors-increased": "The port counted new uncorrectable errors",
    "interface-errors-increased": "The interface error count increased",
    "repeated-ingress-discards": "The port repeatedly dropped incoming packets",
    "optical-signal-fault": "The module reported a signal fault",
    "optical-limit-crossed": "Optical power crossed a limit",
    "optical-warning-crossed": "Optical power crossed a warning threshold",
}


def _cell(text: str) -> str:
    return escape(" ".join(text.splitlines())).replace("|", "\\|")


def _count_text(value: int | list[int], *, signed: bool = False) -> str:
    fmt = "+," if signed else ","
    if isinstance(value, list):
        return "[" + ", ".join(format(item, fmt) for item in value) + "]"
    return format(value, fmt)


def _optics_readings(finding: dict[str, Any]) -> list[str]:
    facts = [
        f"{counter['native_name']} {_count_text(counter['before'])} → "
        f"{_count_text(counter['after'])} "
        f"({_count_text(counter['delta'], signed=True)} {counter['unit']} in "
        f"{counter['seconds']:g} s, {counter['layer']})"
        for counter in finding["counters"]
    ]
    if power := finding["optical"]:
        limit = power["limit"]
        facts.append(
            f"{power['value']:+g} dBm · {limit['kind'].replace('-', ' ')} "
            f"{limit['value']:+g} dBm ({_limit_origin(limit)}) · {power['margin']:+g} dB margin"
        )
        if part := limit.get("part"):
            facts.append(f"{limit['maker']} {part}")
        if limit.get("test_conditions"):
            facts.append(limit["test_conditions"])
    if finding["context"].get("frame_errors_flat"):
        facts.append("frame-error counters stayed flat")
    if finding["context"].get("cause") == "unresolved":
        facts.append("cause and service impact are unknown")
    return facts


def _optics_endpoint(finding: dict[str, Any]) -> str:
    endpoint = finding["endpoint"]
    location = f"{endpoint['device']}/{endpoint['port']}"
    if finding["direction"] in ("rx", "tx"):
        location += f" {finding['direction'].upper()}"
    if lane := finding["lane"]:
        location += f" {lane}"
    return location


def _optics_module(finding: dict[str, Any]) -> str:
    module = finding["module_identity"] or {}
    identity = " ".join(
        module[key] for key in ("vendor_name", "part_number") if key in module
    )
    serial = f"S/N {module['serial_number']}" if module.get("serial_number") else None
    medium = module.get("standard") or module.get("form_factor")
    return " · ".join(part for part in (identity, serial, medium) if part)


def _speed_label(breakout: bool, rates: Sequence[int | None]) -> str:
    if not rates:
        return "Unreported"
    parts = []
    for rate, members in Counter(rates).items():
        if rate is None:
            label = "unreported"
        elif rate >= 10**9:
            label = f"{rate / 10**9:g} Gb/s"
        elif rate >= 10**6:
            label = f"{rate / 10**6:g} Mb/s"
        else:
            label = f"{rate:,} b/s"
        parts.append(
            f"{members} \N{MULTIPLICATION SIGN} {label}" if breakout else label
        )
    return " + ".join(parts) + " breakout" if breakout else ", ".join(parts)


def _inventory_row(cage: dict[str, Any]) -> tuple[str, ...]:
    identity = cage.get("identity") or {}
    classification = cage.get("classification") or {}
    parts = [identity.get("part_number"), identity.get("revision")]
    media = [identity.get("form_factor") or identity.get("identifier_raw")]
    media.extend(
        module_media_labels(
            {
                **identity,
                "connector": identity.get("connector_reported"),
                "standard": classification.get("standard"),
                "assembly_type": classification.get("assembly_type"),
                "classification_status": classification.get("status"),
            },
            include_reach=True,
        )
    )
    fields = (
        cage["cage"]
        if cage["mapping"] == "physical"
        else f"{cage['cage']} (reported interface)",
        identity.get("vendor_name"),
        " · ".join(part for part in parts if part),
        identity.get("serial_number"),
        " · ".join(item for item in media if item),
        _speed_label(*reported_port_speed(cage)),
    )
    return tuple(value or "—" for value in fields)


def _optics_inventory_markdown(inventory: dict[str, Any]) -> list[str]:
    cages = sorted(
        inventory["cages"],
        key=lambda cage: (cage["device"], _natural(cage["cage"])),
    )
    lines = [
        "## Installed modules",
        "",
    ]
    if not cages:
        return [*lines, "The saved replies identify no installed modules."]
    lines += [
        "Locations without a confirmed cage are labeled as reported interfaces.",
        "",
    ]
    for device, group in groupby(cages, key=lambda cage: cage["device"]):
        lines += [
            f"### {markdown_text(device)}",
            "",
            *markdown_table(
                (
                    "Port",
                    "Vendor",
                    "Part / revision",
                    "Serial number",
                    "Module and media",
                    "Link speed",
                ),
                (_inventory_row(cage) for cage in group),
            ),
        ]
    return lines


def _finding_title(finding: dict[str, Any]) -> str:
    reason = finding["reason"]
    if reason == "rx-fcs-or-crc-increased" and finding["optical"]:
        return "Weak receive signal and damaged frames"
    if reason in ("optical-limit-crossed", "optical-warning-crossed"):
        kind = finding["optical"]["limit"]["kind"]
        direction = "Transmit" if finding["direction"] == "tx" else "Receive"
        side = "above" if kind.startswith("high-") else "below"
        return f"{direction} power is {side} {_limit_label(kind)}"
    if reason == "optical-signal-fault" and finding["direction"] == "rx":
        return "The receiver reported loss of signal"
    return _FINDINGS[reason]


def _describe_comparison_finding(finding: dict[str, Any]) -> tuple[str, str]:
    return _optics_endpoint(finding), " · ".join(
        [finding["priority"], _finding_title(finding), *_optics_readings(finding)]
    )


def _limit_label(kind: str) -> str:
    if kind == "receiver-sensitivity":
        return "the published receiver sensitivity"
    return "the module's " + kind.replace("-", " ") + " threshold"


def _limit_origin(limit: dict[str, Any]) -> str:
    return (
        "module-reported" if limit["device_threshold"] else "operator-entered metadata"
    )


def _finding_explanation(finding: dict[str, Any]) -> tuple[str, str]:
    reason = finding["reason"]
    context = finding["context"]
    counters = finding["counters"]
    sentences: list[str] = []
    if reason == "repeated-ingress-discards":
        counts: dict[str, list[str]] = defaultdict(list)
        for counter in counters:
            if counter["native_name"].startswith("stats64."):
                label = "The Linux interface counter"
            elif counter["layer"] == "asic":
                label = "The switch hardware counter"
            else:
                label = f"The {counter['native_name']} counter"
            counts[label].append(
                f"{_count_text(counter['delta'])} {counter['unit']} in {counter['seconds']:,g} seconds"
            )
        sentences.extend(
            f"{label} rose by {' and '.join(windows)}."
            for label, windows in counts.items()
        )
        why = "Drops recurred across separate measurements. The counters leave the cause and service impact open."
    elif counters:
        counter = counters[0]
        if reason == "rx-fcs-or-crc-increased":
            counter = next(
                c for c in counters if c["name"] in ("rx-fcs-error", "rx-crc-errors")
            )
        change = _count_text(counter["delta"])
        if (
            reason == "rx-fcs-or-crc-increased"
            and isinstance(counter["delta"], int)
            and counter["unit"] == "frames"
        ):
            frame = _plural(counter["delta"], "frame", "frames")
            sentences.append(
                f"{change} incoming {frame} failed the frame integrity check in {counter['seconds']:g} seconds."
            )
        else:
            sentences.append(
                f"The {counter['native_name']} counter rose by {change} {counter['unit']} in {counter['seconds']:g} seconds."
            )
        why = {
            "rx-fcs-or-crc-increased": "The port received damaged frames during the measured interval.",
            "frame-errors-increased": "New frame errors appeared during the measured interval.",
            "uncorrectable-errors-increased": "The interface recorded errors it could not correct during the measured interval.",
            "interface-errors-increased": "The count confirms new errors. A more specific counter is needed to identify their cause.",
        }[reason]
        if finding["optical"]:
            why = "The rising error count and weak light at the same receiver make the incoming optical path the first place to investigate."
    elif reason == "carrier-down":
        sentences.append(
            "The interface reported no carrier. The link mapping says it should be up."
        )
        why = "The observed link state conflicts with its expected service state."
    elif reason == "optical-signal-fault":
        if finding["direction"] == "rx":
            sentences.append("The installed module reported loss of incoming light.")
        else:
            sentences.append(
                "The installed module reported a fault on the transmit side."
            )
        if context.get("carrier") is False and context.get("expected_up") is None:
            why = "The link is down and its service assignment is unknown. Confirm whether it should be carrying traffic."
        elif context.get("carrier") is True:
            why = "The module signalled a fault while the link was up."
        else:
            why = "The saved link state does not establish an outage on a link expected to be up."
    elif context.get("carrier") is True:
        why = "The reading crossed a limit on an operating link."
    else:
        why = "The reading crossed a limit, but the saved link state does not establish that the port was carrying traffic."
    if power := finding["optical"]:
        limit = power["limit"]
        kind = limit["kind"]
        side = "above" if kind.startswith("high-") else "below"
        direction = "Transmit" if finding["direction"] == "tx" else "Receive"
        sentences.append(
            f"{direction} power measured {power['value']:+g} dBm, {abs(power['margin']):g} dB {side} "
            f"{_limit_label(kind)} of {limit['value']:+g} dBm ({_limit_origin(limit)})."
        )
        if context.get("frame_errors_flat"):
            why += " The measured frame-error counters stayed flat."
    return " ".join(sentences), why


def _source_lines(finding: dict[str, Any]) -> list[str]:
    labels: dict[str, list[str]] = defaultdict(list)
    for counter in finding["counters"]:
        labels[counter["before_evidence"]["source"]].append("Starting counter")
        labels[counter["after_evidence"]["source"]].append("Ending counter")
    if power := finding["optical"]:
        labels[power["evidence"]["source"]].append("Power reading")
        limit = power["limit"]
        source = limit["source"]
        labels[source["source"] if isinstance(source, dict) else source].append(
            "Module-reported threshold"
            if limit["device_threshold"]
            else "Published receiver limit citation"
        )
    sources = list(finding["evidence"])
    if identity := (finding["module_identity"] or {}).get("evidence"):
        labels[identity["source"]].append("Module identity")
        if identity not in sources:
            sources.append(identity)
    lines = []
    for item in sources:
        locator = item["source"]
        label = " / ".join(dict.fromkeys(labels[locator])) or "Switch reading"
        time = (
            " · " + item["at"].replace("T", " ").replace("+00:00", " UTC")
            if item.get("at")
            else ""
        )
        lines.append(f"- {label} — {markdown_text(locator)}{time}")
    return lines


def _finding_markdown(number: int, finding: dict[str, Any]) -> list[str]:
    priority = finding["priority"]
    action = {"High": "Inspect first", "Medium": "Investigate", "Low": "Verify status"}[
        priority
    ]
    observed, why = _finding_explanation(finding)
    lines = [
        f"### {number}. {_finding_title(finding)}",
        "",
        f"**{priority} · {action}** — {markdown_text(_optics_endpoint(finding))}",
        "",
        markdown_text(observed),
        "",
        f"**Why {priority.lower()} priority?** {markdown_text(why)}",
        "",
        f"**Next check.** {markdown_text(finding['next_check'])}",
        "",
    ]
    if module := _optics_module(finding):
        lines += [f"**Module.** {markdown_text(module)}", ""]
    return [*lines, f"[Readings and sources](details.md#finding-{number})", ""]


def _fleet_overview(result: dict[str, Any]) -> list[str]:
    fleet = result["inventory"]["summary"]
    devices = result["coverage"]["devices"]
    findings = result["findings"]
    priorities = Counter(f["priority"] for f in findings)
    measured = f"{devices['measured']:,} devices supplied readings"
    if devices["targets"] is not None:
        measured = f"{devices['measured']:,} of {devices['targets']:,} target devices supplied readings"
    lines = [
        "# Fleet optics report",
        "",
        "Saved switch readings show where to investigate link faults and which modules and cable assemblies are installed.",
        "",
        "[Findings](#findings) · [Optics and cabling](#optics-and-cabling) · [Collection coverage](#collection-coverage) · [Port inventory](details.md#installed-modules)",
        "",
        "## At a glance",
        "",
        f"- **Installed hardware.** {fleet['occupied_ports']:,} physical ports with installed modules across {fleet['devices']:,} devices.",
        f"- **Module vendors.** {fleet['vendors']:,} reported vendors and {fleet['vendor_parts']:,} distinct vendor and part number combinations.",
        f"- **Collection coverage.** {measured}.",
    ]
    if fleet["unmapped_records"]:
        lines.append(
            f"- **Port mapping gap.** {fleet['unmapped_records']:,} additional module records lack a confirmed physical port. "
            "Look them up by reported interface in the [port inventory](details.md#installed-modules)."
        )
    if findings:
        counts = ", ".join(
            f"{priorities[p]:,} {p.lower()}" for p in _PRIORITIES if priorities[p]
        )
        first = findings[0]
        lines.append(
            f"- **Findings.** {len(findings):,} ({counts}). Start with {markdown_text(_optics_endpoint(first))} — {_finding_title(first).lower()}."
        )
    else:
        lines.append("- **Findings.** No ranked findings in the available readings.")
    return [*lines, ""]


def _optics_markdown(result: dict[str, Any]) -> str:
    coverage = result["coverage"]
    devices = coverage["devices"]
    lines = [
        *_fleet_overview(result),
        "## Findings",
        "",
    ]
    if result["findings"]:
        for number, finding in enumerate(result["findings"], start=1):
            lines.extend(_finding_markdown(number, finding))
    else:
        lines += ["No ranked findings in the available readings.", ""]
    fleet = result["inventory"]["summary"]
    lines.extend(
        media_markdown(fleet)
        or ["## Optics and cabling", "", "No occupied physical ports identified.", ""]
    )
    if fleet["unidentified_parts"]:
        lines += ["[Parts to verify first](details.md#parts-to-verify-first)", ""]
    if fleet["by_speed"]:
        lines += [
            "### Reported link speeds",
            "",
            *markdown_table(
                ("Reported link speed", "Occupied ports"),
                (
                    (
                        _speed_label(row["breakout"], row["rates_bps"]),
                        f"{row['occupied_ports']:,}",
                    )
                    for row in fleet["by_speed"]
                ),
                right=(1,),
            ),
            "[Module forms by speed](details.md#module-forms-by-speed) · [Vendor counts](details.md#module-vendors)",
            "",
        ]
    counters = coverage["counter_intervals"]
    device_count = (
        f"{devices['measured']:,} of {devices['targets']:,} targets supplied usable readings"
        if devices["targets"] is not None
        else f"{devices['measured']:,} devices supplied usable readings. Target count is unknown"
    )
    lines += [
        "",
        "## Collection coverage",
        "",
        (
            f"- {device_count}. {devices['failed']:,} failed and {devices['partial']:,} "
            f"supplied readings with issues. {devices['unmeasured']:,} have no supported readings."
        ),
    ]
    for direction, values in coverage["optical_power"].items():
        lines.append(
            f"- {values['with_applicable_limit']:,} of {values['eligible']:,} eligible "
            f"{direction.upper()} power readings have an applicable limit. "
            f"{values['inapplicable_medium']:,} excluded based on medium."
        )
    if result["issues"]:
        lines.append(f"- {len(result['issues']):,} collection or reply-reading issues.")
    lines += [
        "",
        "### Counter sampling and peer mapping",
        "",
        (
            f"- {counters['latest_comparable_interfaces']:,} of {counters['eligible_interfaces']:,} "
            "interfaces have a usable latest counter interval."
        ),
        f"- {coverage['mapped_links']:,} mapped links and {coverage['unpaired_endpoints']:,} unpaired endpoints.",
    ]
    if unknown_occupancy := counters["latest_status_counts"].get(
        "occupancy-unconfirmed"
    ):
        lines.append(
            f"- Module occupancy is unconfirmed for {unknown_occupancy:,} counter intervals."
        )
    lines += [
        "",
        "[Finding evidence, counter status and directional link readings](result.json)",
        "",
    ]
    return "\n".join(lines)


def _optics_details_markdown(result: dict[str, Any]) -> str:
    fleet = result["inventory"]["summary"]
    lines = [
        "# Optics inventory and evidence",
        "",
        "[Fleet report](report.md) · [Structured results](result.json)",
        "",
    ]
    if result["findings"]:
        lines += ["## Finding readings and sources", ""]
        for number, finding in enumerate(result["findings"], start=1):
            lines += [
                f"### Finding {number}",
                "",
                f"{_finding_title(finding)} — {markdown_text(_optics_endpoint(finding))}",
                "",
                *(f"- {markdown_text(fact)}" for fact in _optics_readings(finding)),
                *_source_lines(finding),
                "",
            ]
    if fleet["by_speed"]:
        lines += [
            "## Module forms by speed",
            "",
            "A combined form label means the switch identified the module family. A breakout cage counts once.",
            "",
            *markdown_table(
                ("Reported link speed", "Module form", "Ports"),
                (
                    (
                        _speed_label(speed["breakout"], speed["rates_bps"]),
                        form["form_factor"] or "Unknown",
                        f"{form['occupied_ports']:,}",
                    )
                    for speed in fleet["by_speed"]
                    for form in speed["by_form_factor"]
                ),
                right=(2,),
            ),
            "## Module vendors",
            "",
            *markdown_table(
                ("Vendor", "Occupied ports"),
                (
                    (row["vendor"] or "Unknown", f"{row['occupied_ports']:,}")
                    for row in fleet["by_vendor"]
                ),
                right=(1,),
            ),
        ]
    return "\n".join(
        [
            *lines,
            *media_details_markdown(fleet),
            *_optics_inventory_markdown(result["inventory"]),
            "",
        ]
    )


def _save_report(
    files: dict[str, str], directory: Path, *, private: bool = False
) -> None:
    parent = directory.parent
    if private:
        parent = trusted_output_root(parent)
    else:
        parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".report-", dir=parent) as temp:
        staging = Path(temp) / "report"
        staging.mkdir(mode=0o700)
        for name, content in files.items():
            (staging / name).write_text(content, encoding="utf-8")
        staging.rename(parent / directory.name)


def _plural(count: int, one: str, many: str) -> str:
    return one if count == 1 else many


def _prose(text: str) -> str:
    """Keep text the operator wrote in the metadata readable in a table."""
    return " ".join(text.split()).replace("|", "\\|")


def _natural(text: str) -> tuple[object, ...]:
    parts = _NUMBERS.split(text)
    return tuple(int(part) if part.isdigit() else part for part in parts)


def _clock(value: str | None) -> str:
    return value.replace("T", " ").replace("+00:00", "Z")[:19] if value else "—"


def _seconds(value: float | None) -> str:
    return f"{value:.2f} s" if value is not None else "—"


def _logs_overview(rules: list[dict[str, Any]]) -> list[str]:
    lines = [
        "| Priority | Incident | Systems and ports |",
        "| --- | --- | --- |",
    ]
    for rule in rules:
        ports = sorted(
            {
                f"{port['name']}/{port['port']}"
                for port in rule["ports"]
                if port["outages"] or port["unrecovered"]
            }
            or {source["name"] for source in rule["sources"]},
            key=_natural,
        )
        shown = ", ".join(ports[:4])
        if len(ports) > 4:
            shown += f" and {len(ports) - 4:,} more"
        lines.append(
            f"| {priority(rule['rank'])} | {_prose(rule['title'])} | {_cell(shown)} |"
        )
    return lines


def _logs_rule(rule: dict[str, Any]) -> list[str]:
    lines = [f"### {_prose(rule['title'])}", ""]
    sources = rule["sources"]
    lines.append(
        f"**Logged** — {rule['count']:,} rows from {len(sources):,} "
        f"{_plural(len(sources), 'source', 'sources')}, "
        f"{_clock(rule['first'])} to {_clock(rule['last'])} UTC."
    )
    for finding in rule["findings"]:
        lines.append(
            f"- **{finding_label(finding['finding'])}** — {_prose(finding['detail'])}"
        )
    ports = [port for port in rule["ports"] if port["outages"] or port["unrecovered"]]
    if ports:
        lines += [
            "",
            "| Logging device | Port | Outages | Longest down |",
            "| --- | --- | ---: | ---: |",
        ]
        for port in sorted(
            ports,
            key=lambda item: (_natural(item["name"]), _natural(item["port"] or "")),
        ):
            longest = _seconds(port["longest_seconds"])
            if port["unrecovered"]:
                longest = f"open since {_clock(port['unrecovered'])}"
            lines.append(
                f"| {_cell(port['name'])} | {_cell(port['port'] or '—')} "
                f"| {port['outages']:,} | {longest} |"
            )
        doubled = sum(port["coalesced_downs"] for port in ports)
        repeated = sum(port["repeated_downs"] for port in ports)
        if doubled or repeated:
            lines += [
                "",
                (
                    f"- {doubled:,} down rows repeat a transition already logged; "
                    f"{repeated:,} outages had no recorded recovery before the next drop."
                ),
            ]
    if rule["signatures"]:
        lines += [
            "",
            "| Count | Devices | Application | Message |",
            "| ---: | ---: | --- | --- |",
        ]
        for signature in rule["signatures"][:_SIGNATURES]:
            lines.append(
                f"| {signature['count']:,} | {signature['sources']:,} "
                f"| {_cell(signature['app'] or '—')} | {_cell(signature['example'])} |"
            )
        hidden = len(rule["signatures"]) - _SIGNATURES
        if hidden > 0:
            lines += ["", f"- {hidden:,} further messages are in the evidence."]
    if rule["cause"]:
        lines += ["", f"**Cause** — {_prose(rule['cause'])}"]
    if rule["next_step"]:
        lines += ["", f"**Next step** — {_prose(rule['next_step'])}"]
    if rule["truncated_evidence"]:
        lines += [
            "",
            (
                f"- Counts are a lower bound: {len(rule['truncated_evidence']):,} "
                f"saved {_plural(len(rule['truncated_evidence']), 'reply', 'replies')} "
                "hold fewer rows than the server reported."
            ),
        ]
    return [*lines, ""]


def _logs_markdown(result: dict[str, Any]) -> str:
    window, totals = result["window"], result["totals"]
    ranked = [rule for rule in result["rules"] if rule["rank"] < 9]
    quiet = [rule for rule in result["rules"] if rule["rank"] == 9]
    lines = [
        f"# {result['title']}",
        "",
        (
            f"**{_clock(window['start'])} to {_clock(window['end'])} UTC** · "
            f"{totals['outages']:,} outages on {totals['ports']:,} ports · "
            f"{totals['rows']:,} matched rows. Counts are per port, so one host event "
            f"can appear on two devices."
        ),
        "",
    ]
    lines += _logs_overview(ranked) if ranked else ["No log rule matched this window."]
    lines.append("")
    for band in _PRIORITIES:
        selected = [rule for rule in ranked if priority(rule["rank"]) == band]
        if not selected:
            continue
        lines += [f"## {band}", ""]
        for rule in selected:
            lines += _logs_rule(rule)
    coverage = result["coverage"]
    silent = [item for item in coverage["silent"] if item["verdict"] == "silent"]
    truncated = [item for item in coverage["evidence"] if item["truncated"]]
    lines += [
        "## Coverage",
        "",
        f"- {len(coverage['sources']):,} devices logged in the window.",
    ]
    if quiet:
        lines.append(
            f"- {len(quiet):,} of {len(result['rules']):,} log rules matched nothing: "
            f"{_prose(', '.join(rule['name'] for rule in quiet))}. A rule that never "
            "matches is a wording fault, not a clean result."
        )
    else:
        lines.append(f"- All {len(result['rules']):,} log rules matched rows.")
    if silent:
        names = ", ".join(sorted({item["name"] for item in silent}, key=_natural))
        lines.append(f"- Expected but silent: {_cell(names)}.")
    elif coverage["expected"]:
        lines.append(
            f"- All {coverage['expected']:,} expected devices logged in the window."
        )
    if truncated:
        lines.append(
            f"- {len(truncated):,} saved "
            f"{_plural(len(truncated), 'reply', 'replies')} are truncated, so every "
            "count drawn from them is a lower bound."
        )
    if totals["rows_outside_window"]:
        lines.append(
            f"- {totals['rows_outside_window']:,} saved rows fall outside the "
            "window and were not read."
        )
    if result["issues"]:
        lines.append(
            f"- {len(result['issues']):,} saved "
            f"{_plural(len(result['issues']), 'reply', 'replies')} could not be read; "
            "they are listed in the evidence."
        )
    return "\n".join([*lines, "", "[Every row, outage and query](result.json)", ""])


def _save_logs(result: dict[str, Any], directory: Path) -> None:
    _save_report(
        {"result.json": json.dumps(result) + "\n", "report.md": _logs_markdown(result)},
        directory,
    )


def register(app: typer.Typer) -> None:
    report = typer.Typer(help="Generate reports from saved evidence.")

    @report.command("optics-inventory")
    def optics_inventory(
        evidence: Annotated[
            list[Path],
            typer.Argument(help="Saved Networka JSONL, JSON or result directories."),
        ],
        *,
        metadata: Annotated[
            Path | None,
            typer.Option(
                help="YAML with aliases, exact part data and receiver limits."
            ),
        ] = None,
        save: Annotated[
            Path | None,
            typer.Option("--save", "-s", help="Save inventory.json to a directory."),
        ] = None,
        output_mode: Annotated[
            OutputMode | None, typer.Option("--output-mode", "-o")
        ] = None,
    ) -> None:
        """Build a versioned optics inventory from saved replies."""
        ctx = CommandContext(output_mode=output_mode)
        try:
            if save is None and ctx.mode != OutputMode.JSON:
                msg = "choose --save DIRECTORY or --output-mode json for the inventory"
                raise NetworkToolkitError(msg)
            inventory = build_optics_inventory(evidence, metadata_path=metadata)
            result = inventory.as_json_object()
            if save is not None:
                _save_report(
                    {"inventory.json": json.dumps(result) + "\n"}, save, private=True
                )
        except (NetworkToolkitError, OSError) as error:
            ctx.print_error(str(error))
            raise typer.Exit(2) from None
        if ctx.mode == OutputMode.JSON:
            ctx.output_manager.print_json(result)
        elif save is not None:
            ctx.print_info(f"Optics inventory: {save / 'inventory.json'}")

    @report.command()
    def optics(
        evidence: Annotated[
            list[Path],
            typer.Argument(
                help="One inventory.json or saved Networka replies. With --compare, pass two inventory files."
            ),
        ],
        *,
        compare: Annotated[
            bool,
            typer.Option(
                "--compare", help="Compare two saved inventories, earlier first."
            ),
        ] = False,
        metadata: Annotated[
            Path | None,
            typer.Option(
                help="YAML with peer endpoints, aliases and published part limits."
            ),
        ] = None,
        save: Annotated[
            Path | None,
            typer.Option(
                "--save",
                "-s",
                help="Save report.md, details.md and result.json to a directory.",
            ),
        ] = None,
        output_mode: Annotated[
            OutputMode | None, typer.Option("--output-mode", "-o")
        ] = None,
    ) -> None:
        """Rank optical links from saved replies or compare two inventories."""
        ctx = CommandContext(output_mode=output_mode)
        try:
            build = build_optics_comparison if compare else build_optics_report
            result = build(evidence, metadata_path=metadata)
            if save is not None:
                markdown, details = (
                    comparison_documents(
                        result["comparison"],
                        describe_finding=_describe_comparison_finding,
                        has_result_file=True,
                    )
                    if compare
                    else (_optics_markdown(result), _optics_details_markdown(result))
                )
                _save_report(
                    {
                        "result.json": json.dumps(result) + "\n",
                        "report.md": markdown,
                        "details.md": details,
                    },
                    save,
                    private=True,
                )
        except (NetworkToolkitError, OSError) as error:
            ctx.print_error(str(error))
            raise typer.Exit(2) from None
        if ctx.mode == OutputMode.JSON:
            ctx.output_manager.print_json(result)
            return
        if save is not None:
            ctx.print_info(f"Optics report: {save / 'report.md'}")
            return
        if compare:
            comparison = result["comparison"]
            if ctx.mode == OutputMode.RAW:
                typer.echo(comparison_raw(comparison), nl=False)
            else:
                markdown, _ = comparison_documents(
                    comparison,
                    describe_finding=_describe_comparison_finding,
                    has_result_file=False,
                )
                if ctx.console.is_terminal:
                    ctx.console.print(Markdown(markdown))
                else:
                    typer.echo(markdown, nl=False)
            return
        rows = Table("Priority", "Endpoint", "Finding", "Readings")
        for finding in result["findings"]:
            endpoint = _optics_endpoint(finding)
            label = _FINDINGS[finding["reason"]]
            measurements = " · ".join(_optics_readings(finding))
            if ctx.mode == OutputMode.RAW:
                typer.echo(
                    f"{finding['priority']}\t{endpoint}\t{label}\t{measurements}"
                )
            else:
                rows.add_row(
                    finding["priority"], Text(endpoint), label, Text(measurements)
                )
        if ctx.mode != OutputMode.RAW:
            if result["findings"]:
                ctx.console.print(rows)
            else:
                ctx.print_info("No ranked findings in the available readings.")
        for issue in result["issues"]:
            ctx.print_warning(f"{issue['source']}: {issue['error']}", issue["device"])

    @report.command()
    def logs(
        evidence: Annotated[
            list[Path],
            typer.Argument(help="Saved Log Analytics JSON, JSONL or directories."),
        ],
        *,
        metadata: Annotated[
            Path,
            typer.Option(help="YAML with the window, aliases and log rules."),
        ],
        save: Annotated[
            Path | None,
            typer.Option(
                "--save", "-s", help="Save report.md and result.json to a directory."
            ),
        ] = None,
        replay: Annotated[
            Path | None,
            typer.Option(help="Compare the rebuilt report with a saved one."),
        ] = None,
        output_mode: Annotated[
            OutputMode | None, typer.Option("--output-mode", "-o")
        ] = None,
    ) -> None:
        """Rank saved log rows by log rules, measured outages and coverage."""
        ctx = CommandContext(output_mode=output_mode)
        try:
            result = build_log_report(evidence, metadata_path=metadata)
            if save is not None:
                _save_logs(result, save)
            if replay is not None:
                rebuilt = {
                    "report.md": _logs_markdown(result),
                    "result.json": json.dumps(result) + "\n",
                }
                differing = sorted(
                    name
                    for name, text in rebuilt.items()
                    if (replay / name).read_text(encoding="utf-8") != text
                )
                if differing:
                    msg = f"replay differs from {replay}: {', '.join(differing)}"
                    raise NetworkToolkitError(msg)
        except (NetworkToolkitError, OSError) as error:
            ctx.print_error(str(error))
            raise typer.Exit(2) from None
        if ctx.mode == OutputMode.JSON:
            ctx.output_manager.print_json(result)
            return
        if replay is not None:
            ctx.print_info(f"Replay matches {replay}")
        if save is not None:
            ctx.print_info(f"Log report: {save / 'report.md'}")
            return
        rows = Table("Priority", "Rank", "Log rule", "Rows", "Outages", "Status")
        for rule in result["rules"]:
            outages = sum(port["outages"] for port in rule["ports"])
            values = (
                priority(rule["rank"]) if rule["rank"] < 9 else "—",
                str(rule["rank"]),
                rule["name"],
                f"{rule['count']:,}",
                f"{outages:,}",
                rule["status"],
            )
            if ctx.mode == OutputMode.RAW:
                typer.echo("\t".join(values))
            else:
                rows.add_row(*(Text(value) for value in values))
        if ctx.mode != OutputMode.RAW:
            ctx.console.print(rows)
        for issue in result["issues"]:
            ctx.print_warning(f"{issue['source']}: {issue['error']}")

    app.add_typer(report, name="report")
