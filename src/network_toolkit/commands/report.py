# SPDX-License-Identifier: Apache-2.0
"""Generate reports from saved Networka evidence."""

import json
import re
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any

import typer
from rich.table import Table
from rich.text import Text

from network_toolkit.api.logs import build_log_report, finding_label, priority
from network_toolkit.api.optics import build_optics_report
from network_toolkit.api.optics_inventory import build_optics_inventory
from network_toolkit.common.command_helpers import CommandContext
from network_toolkit.common.output import OutputMode
from network_toolkit.exceptions import NetworkToolkitError

_PRIORITIES = ("High", "Medium", "Low")
_SIGNATURES = 5
_NUMBERS = re.compile(r"(\d+)")

_FINDINGS = {
    "carrier-down": "Carrier down",
    "rx-fcs-or-crc-increased": "Receive frame errors increased",
    "interface-errors-increased": "Interface errors increased",
    "optical-signal-fault": "Optical signal fault",
    "optical-limit-crossed": "Optical limit crossed",
    "optical-warning-crossed": "Optical warning threshold crossed",
    "counter-interval-missing-or-unusable": "No usable counter interval",
}
_ERROR_COUNTERS = {
    "rx-fcs-error": "RX FCS",
    "rx-crc-errors": "RX CRC",
    "rx-error-events": "RX error events",
    "rx-align-error": "RX alignment errors",
    "rx-length-error": "RX length errors",
    "rx-jabber": "RX jabber",
    "rx-fragment": "RX fragments",
    "tx-fcs-error": "TX FCS",
    "effective-errors": "PHY effective errors",
    "symbol-errors": "PHY symbol errors",
    "rx-errors": "RX errors",
    "rx-frame-errors": "RX frame errors",
    "rx-length-errors": "RX length errors",
    "tx-errors": "TX errors",
    "rs-fec-uncorrected": "Uncorrected RS-FEC",
    "fc-fec-uncorrected": "Uncorrected FC-FEC",
}


def _measurements(endpoint: dict[str, Any]) -> str:
    observations = []
    for interval in endpoint["intervals"][:1] + endpoint.get("phy_intervals", [])[:1]:
        for name, label in _ERROR_COUNTERS.items():
            count = interval["deltas"].get(name, 0)
            increased = any(count) if isinstance(count, tuple) else count > 0
            if increased:
                value = str(list(count)) if isinstance(count, tuple) else f"{count:,}"
                observations.append(f"{label} +{value} in {interval['seconds']:g} s")
    powers = endpoint.get("power", [])
    selected = [power for power in powers if power["crossings"]]
    if not selected and "optical-signal-fault" in endpoint["findings"]:
        selected = [power for power in powers if power["direction"] == "rx"]
    for power in selected:
        lane = f" {power['lane']}" if power["lane"] else ""
        reading = f"{power['direction'].upper()}{lane} {power['dbm']:g} dBm"
        if power["crossings"]:
            limit = next(
                (name for name in power["crossings"] if name.endswith("alarm")),
                power["crossings"][0],
            )
            reading += (
                f" ({limit.replace('-', ' ')} {power['limits_dbm'][limit]:g} dBm)"
            )
        observations.append(reading)
    return " · ".join(observations)


def _cell(text: str) -> str:
    return escape(" ".join(text.splitlines())).replace("|", "\\|")


def _optics_markdown(result: dict[str, Any]) -> str:
    links = result["links"]
    endpoints = [endpoint for link in links for endpoint in link["endpoints"]]
    interfaces = [
        endpoint for endpoint in endpoints if endpoint["scope"] == "interface"
    ]
    devices = {
        endpoint["device"] for endpoint in endpoints if endpoint["scope"] != "missing"
    }
    findings = [link for link in links if link["rank"] < 8]
    paired = sum(len(link["endpoints"]) == 2 for link in links)
    comparable = sum(
        bool(port["intervals"] and port["intervals"][0]["status"] == "comparable")
        for port in interfaces
    )
    rx_readings = [
        power
        for endpoint in endpoints
        for power in endpoint.get("power", [])
        if power["direction"] == "rx"
    ]
    rx_with_limits = sum(bool(power["limits_dbm"]) for power in rx_readings)
    lines = [
        "# Optics audit",
        "",
        f"{len(devices):,} devices · {len(interfaces):,} interfaces · {len(findings):,} ranked findings",
        "",
        "## Ranked findings",
        "",
    ]
    if findings:
        lines += [
            "| Priority | Interface | Finding | Measurement |",
            "| --- | --- | --- | --- |",
        ]
        for link in findings:
            for endpoint in link["endpoints"]:
                name = _cell(f"{endpoint['device']}/{endpoint['port']}")
                reasons = " · ".join(
                    _FINDINGS[reason] for reason in endpoint["findings"]
                )
                measurement = _cell(_measurements(endpoint)) or "—"
                lines.append(
                    f"| {link['rank']} | {name} | {reasons or '—'} | {measurement} |"
                )
    else:
        lines.append("No ranked findings in the available readings.")
    lines += [
        "",
        "## Coverage",
        "",
        f"- {paired:,} mapped two-ended links.",
        f"- {comparable:,} of {len(interfaces):,} interfaces have a usable latest counter interval.",
        f"- {rx_with_limits:,} of {len(rx_readings):,} receive-power readings have a threshold or published limit.",
    ]
    no_replies = {issue["device"] for issue in result["issues"]} - devices
    if no_replies:
        lines.append(
            f"- No supported replies were collected from {_cell(', '.join(sorted(no_replies)))}."
        )
    if result["issues"]:
        lines.append(
            f"- {len(result['issues']):,} collection or parsing issues are recorded in the evidence."
        )
    lines += [
        "",
        "[Full measurements, thresholds, and source references](result.json)",
        "",
    ]
    return "\n".join(lines)


def _save_report(files: dict[str, str], directory: Path) -> None:
    directory.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".report-", dir=directory.parent) as temp:
        staging = Path(temp) / "report"
        staging.mkdir()
        for name, content in files.items():
            (staging / name).write_text(content, encoding="utf-8")
        staging.rename(directory)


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
            result = inventory.model_dump(mode="json", exclude_none=True)
            result["target_count"] = inventory.target_count
            if save is not None:
                _save_report({"inventory.json": json.dumps(result) + "\n"}, save)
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
            typer.Argument(help="Saved Networka JSONL, JSON or result directories."),
        ],
        *,
        metadata: Annotated[
            Path | None,
            typer.Option(
                help="YAML with peer endpoints, aliases and published part limits."
            ),
        ] = None,
        save: Annotated[
            Path | None,
            typer.Option(
                "--save", "-s", help="Save report.md and result.json to a directory."
            ),
        ] = None,
        output_mode: Annotated[
            OutputMode | None, typer.Option("--output-mode", "-o")
        ] = None,
    ) -> None:
        """Rank links by carrier state, counter deltas and optical power."""
        ctx = CommandContext(output_mode=output_mode)
        try:
            result = build_optics_report(evidence, metadata_path=metadata)
            if save is not None:
                _save_report(
                    {
                        "result.json": json.dumps(result) + "\n",
                        "report.md": _optics_markdown(result),
                    },
                    save,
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
        rows = Table("Rank", "Link endpoints", "Findings")
        for link in result["links"]:
            endpoints = link["endpoints"]
            names = " ↔ ".join(f"{item['device']}/{item['port']}" for item in endpoints)
            findings = " · ".join(
                sorted({reason for item in endpoints for reason in item["findings"]})
            )
            if ctx.mode == OutputMode.RAW:
                typer.echo(f"{link['rank']}\t{names}\t{findings}")
            else:
                rows.add_row(str(link["rank"]), Text(names), Text(findings))
        if ctx.mode != OutputMode.RAW:
            ctx.console.print(rows)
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
