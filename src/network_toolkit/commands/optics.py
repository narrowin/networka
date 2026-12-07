# SPDX-License-Identifier: Apache-2.0
"""Render the saved optics evidence report."""

from pathlib import Path
from typing import Annotated

import typer
from rich.table import Table
from rich.text import Text

from network_toolkit.api.optics import build_optics_report
from network_toolkit.common.command_helpers import CommandContext
from network_toolkit.common.output import OutputMode
from network_toolkit.exceptions import NetworkToolkitError


def register(app: typer.Typer) -> None:
    optics = typer.Typer(help="Report on saved interface and transceiver replies.")

    @optics.command()
    def report(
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
        output_mode: Annotated[
            OutputMode | None, typer.Option("--output-mode", "-o")
        ] = None,
    ) -> None:
        """Rank links by carrier state, counter deltas and optical power."""
        ctx = CommandContext(output_mode=output_mode)
        try:
            result = build_optics_report(evidence, metadata_path=metadata)
        except NetworkToolkitError as error:
            ctx.print_error(str(error))
            raise typer.Exit(2) from None
        if ctx.mode == OutputMode.JSON:
            ctx.output_manager.print_json(result)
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

    app.add_typer(optics, name="optics")
