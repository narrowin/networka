# SPDX-License-Identifier: Apache-2.0
"""Generate reports from saved Networka evidence."""

import json
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any

import typer
from rich.table import Table
from rich.text import Text

from network_toolkit.api.optics import build_optics_report
from network_toolkit.common.command_helpers import CommandContext
from network_toolkit.common.output import OutputMode
from network_toolkit.exceptions import NetworkToolkitError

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
    "rx-errors": "RX errors",
    "rx-frame-errors": "RX frame errors",
    "rx-length-errors": "RX length errors",
    "tx-errors": "TX errors",
    "rs-fec-uncorrected": "Uncorrected RS-FEC",
    "fc-fec-uncorrected": "Uncorrected FC-FEC",
}


def _measurements(endpoint: dict[str, Any]) -> str:
    observations = []
    if endpoint["intervals"]:
        interval = endpoint["intervals"][0]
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


def _save_optics(result: dict[str, Any], directory: Path) -> None:
    directory.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".optics-", dir=directory.parent) as temp:
        staging = Path(temp) / "report"
        staging.mkdir()
        (staging / "result.json").write_text(
            json.dumps(result) + "\n", encoding="utf-8"
        )
        (staging / "report.md").write_text(_optics_markdown(result), encoding="utf-8")
        staging.rename(directory)


def register(app: typer.Typer) -> None:
    report = typer.Typer(help="Generate reports from saved evidence.")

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
                _save_optics(result, save)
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

    app.add_typer(report, name="report")
