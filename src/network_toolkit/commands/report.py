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
from network_toolkit.common.output_storage import trusted_output_root
from network_toolkit.exceptions import NetworkToolkitError

_PRIORITIES = ("High", "Medium", "Low")
_SIGNATURES = 5
_NUMBERS = re.compile(r"(\d+)")

_FINDINGS = {
    "carrier-down": "Expected-up interface has no carrier",
    "rx-fcs-or-crc-increased": "Receive FCS or CRC errors increased",
    "frame-errors-increased": "Frame errors increased",
    "uncorrectable-errors-increased": "Uncorrectable errors increased",
    "interface-errors-increased": "Interface errors increased",
    "repeated-ingress-discards": "Ingress discards increased in separate intervals",
    "optical-signal-fault": "Optical signal fault",
    "optical-limit-crossed": "Optical alarm or receiver limit crossed",
    "optical-warning-crossed": "Optical warning threshold crossed",
}


def _cell(text: str) -> str:
    return escape(" ".join(text.splitlines())).replace("|", "\\|")


def _count_text(value: int | list[int], *, signed: bool = False) -> str:
    fmt = "+," if signed else ","
    if isinstance(value, list):
        return "[" + ", ".join(format(item, fmt) for item in value) + "]"
    return format(value, fmt)


def _optics_measurements(finding: dict[str, Any]) -> str:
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
            f"{limit['value']:+g} dBm · {power['margin']:+g} dB margin"
        )
        if part := limit.get("part"):
            facts.append(f"{limit['maker']} {part}")
        if limit.get("test_conditions"):
            facts.append(limit["test_conditions"])
    if finding["context"].get("frame_errors_flat"):
        facts.append("frame-error counters stayed flat")
    if finding["context"].get("cause") == "unresolved":
        facts.append("cause and service impact are unknown")
    return " · ".join(facts)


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


def _inventory_row(
    cage: dict[str, Any], occupancy: dict[str, Any] | None = None
) -> str:
    module = occupancy if occupancy is not None else cage
    identity = module.get("identity") or {}
    classification = module.get("classification") or {}
    presence = {"present": "Fitted", "absent": "Empty", "unknown": "Unknown"}[
        cage["presence"]
    ]
    if occupancy is None:
        interfaces = ", ".join(
            f"{port['name']} ({port['speed_bps'] / 10**9:g} Gb/s)"
            if port.get("speed_bps")
            else port["name"]
            for port in cage["interfaces"]
        )
    else:
        presence = "Earlier occupancy"
        interfaces = ", ".join(
            sorted(
                {
                    port["name"]
                    for port in cage["interface_samples"]
                    if port.get("occupancy") == occupancy["id"]
                }
            )
        )
    name = f"{cage['device']}/{cage['cage']}"
    if cage["mapping"] == "as-reported":
        name += " (reported)"
    parts = [identity.get("part_number"), identity.get("revision")]
    media = [
        identity.get("form_factor") or identity.get("identifier_raw"),
        classification.get("standard"),
        identity.get("connector_reported"),
    ]
    if (assembly := classification.get("assembly_type")) not in (None, "unknown"):
        media.append(assembly.replace("_", " "))
    if (wavelength := identity.get("wavelength_nm")) is not None:
        media.append(f"{wavelength:g} nm")
    if classification.get("status") == "conflicting":
        media.append("Conflicting classification")
    fields = (
        name,
        interfaces,
        presence,
        identity.get("vendor_name"),
        " · ".join(part for part in parts if part),
        identity.get("serial_number"),
        " · ".join(item for item in media if item),
    )
    return "| " + " | ".join(_cell(value) if value else "—" for value in fields) + " |"


def _optics_inventory_markdown(inventory: dict[str, Any]) -> list[str]:
    cages = sorted(inventory["cages"], key=lambda cage: (cage["device"], cage["cage"]))
    present = sum(cage["presence"] == "present" for cage in cages)
    absent = sum(cage["presence"] == "absent" for cage in cages)
    unknown = len(cages) - present - absent
    lines = [
        "## Fleet inventory",
        "",
        f"{present:,} fitted · {absent:,} empty · {unknown:,} with unknown occupancy",
        "",
        "[Full inventory, readings and source references](result.json)",
        "",
    ]
    if cages:
        lines += [
            "| Device / cage | Interfaces and speed | Presence | Reported vendor | Part / revision | Serial | Form factor and media |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for cage in cages:
            lines.append(_inventory_row(cage))
            for occupancy in cage["occupancies"]:
                if occupancy["id"] != cage.get("active_occupancy"):
                    lines.append(_inventory_row(cage, occupancy))
    else:
        lines.append("No cages were identified in the available replies.")
    return lines


def _optics_markdown(result: dict[str, Any]) -> str:
    coverage = result["coverage"]
    devices = coverage["devices"]
    findings = result["findings"]
    lines = [
        "# Optics audit",
        "",
        "[Fleet inventory](#fleet-inventory)",
        "",
        "## Ranked findings",
        "",
    ]
    if findings:
        lines += [
            "| Priority | Endpoint and module | Finding and readings | Evidence | Next check |",
            "| --- | --- | --- | --- | --- |",
        ]
        for finding in findings:
            name = _FINDINGS[finding["reason"]]
            measurements = _optics_measurements(finding)
            detail = f"{name} · {measurements}" if measurements else name
            endpoint = _cell(_optics_endpoint(finding))
            if module := _optics_module(finding):
                endpoint += f"<br>{_cell(module)}"
            sources = finding["evidence"]
            identity_source = (finding["module_identity"] or {}).get("evidence")
            if identity_source and identity_source not in sources:
                sources = [*sources, identity_source]
            evidence = " · ".join(
                f"{item['source']} ({_clock(item['at'])} UTC)"
                if item.get("at")
                else item["source"]
                for item in sources
            )
            lines.append(
                f"| {finding['priority']} | {endpoint} | "
                f"{_cell(detail)} | {_cell(evidence)} | {_cell(finding['next_check'])} |"
            )
    else:
        lines.append("No ranked findings in the available readings.")
    counters = coverage["counter_intervals"]
    device_count = (
        f"{devices['measured']:,} of {devices['targets']:,} targets supplied usable readings"
        if devices["targets"] is not None
        else f"{devices['measured']:,} devices supplied usable readings. Target count is unknown"
    )
    lines += [
        "",
        "## Coverage",
        "",
        (
            f"- {device_count}. {devices['failed']:,} failed and {devices['partial']:,} "
            f"supplied readings with issues. {devices['unmeasured']:,} have no supported readings."
        ),
        (
            f"- {coverage['cages']:,} cages, {coverage['mapped_links']:,} mapped links "
            f"and {coverage['unpaired_endpoints']:,} unpaired endpoints."
        ),
        (
            f"- {counters['latest_comparable_interfaces']:,} of {counters['eligible_interfaces']:,} "
            "interfaces have a usable latest interface counter interval."
        ),
    ]
    if unknown_occupancy := counters["latest_status_counts"].get(
        "occupancy-unconfirmed"
    ):
        lines.append(
            f"- Module occupancy is unconfirmed for {unknown_occupancy:,} counter intervals."
        )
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
        "[Finding evidence, counter status and directional link readings](result.json)",
        "",
        *_optics_inventory_markdown(result["inventory"]),
        "",
    ]
    return "\n".join(lines)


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
                help="One inventory.json or saved Networka JSONL, JSON or result directories."
            ),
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
        """Rank optical links from an inventory or saved device replies."""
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
        rows = Table("Priority", "Endpoint", "Finding", "Readings")
        for finding in result["findings"]:
            endpoint = _optics_endpoint(finding)
            label = _FINDINGS[finding["reason"]]
            measurements = _optics_measurements(finding)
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
