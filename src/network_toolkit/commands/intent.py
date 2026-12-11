# SPDX-License-Identifier: Apache-2.0
"""Run an intent file against devices, or replay saved intent evidence."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.table import Table

from network_toolkit import intent
from network_toolkit.client import NetworkaClient
from network_toolkit.commands import CONFIG_HELP
from network_toolkit.common.command_helpers import CommandContext
from network_toolkit.common.credentials import prompt_for_credentials
from network_toolkit.common.defaults import DEFAULT_CONFIG_PATH
from network_toolkit.exceptions import NetworkToolkitError

# Exit status per overall verdict. An unusable file or evidence also exits 2.
EXIT_CODES = {"pass": 0, "fail": 1, "error": 2}


def _show(value: Any) -> str:
    return "-" if value is None else json.dumps(value, sort_keys=True)


def _print_report(ctx: CommandContext, report: intent.IntentReport) -> None:
    table = Table(show_header=True, header_style="bold")
    columns = ("Item", "Source", "Device", "Check", "Expected", "Observed", "Verdict")
    for column in columns:
        table.add_column(column, overflow="fold")
    for number, (item, result) in enumerate(report.results, 1):
        verdict = result.verdict + (f": {result.reason}" if result.reason else "")
        table.add_row(
            item.name or str(number),
            item.source or "-",
            item.device,
            item.check,
            _show(result.expected),
            _show(result.observed),
            verdict,
        )
    ctx.console.print(table)
    ctx.console.print(f"Intent verdict: {report.verdict}", markup=False)


def _message(error: Exception) -> str:
    message = error.message if isinstance(error, NetworkToolkitError) else str(error)
    return message or type(error).__name__


def _error(error: Exception) -> typer.Exit:
    """Print an error without a traceback and return the exit for status 2."""
    typer.echo(f"error: {_message(error)}", err=True)
    return typer.Exit(2)


def _aborted() -> typer.Exit:
    """Print that a credential prompt was aborted; return the exit for status 2.

    Ctrl-C or end of input at the username or password prompt is not a verdict.
    """
    typer.echo("Aborted.", err=True)
    return typer.Exit(2)


def _check_exit(problems: list[str], valid: str) -> typer.Exit:
    """Print each problem on its own line, or `valid`; return exit 1 or 0."""
    for problem in problems:
        typer.echo(f"error: {problem}", err=True)
    if not problems:
        typer.echo(valid)
    return typer.Exit(1 if problems else 0)


def register(app: typer.Typer) -> None:
    """Register the intent command and its subcommands."""
    intent_app = typer.Typer(
        name="intent",
        help="Check device state against an intent file and replay saved evidence",
        no_args_is_help=True,
    )

    @intent_app.command("run")
    def run_cmd(
        file: Annotated[Path, typer.Argument(help="Intent file (YAML list of items)")],
        *,
        save: Annotated[
            Path | None,
            typer.Option(
                "--save",
                "-s",
                help="Directory for intent.yaml, evidence.json and results.json",
            ),
        ] = None,
        config_file: Annotated[
            Path,
            typer.Option("--config", "-c", help=CONFIG_HELP),
        ] = DEFAULT_CONFIG_PATH,
        interactive_auth: Annotated[
            bool,
            typer.Option(
                "--interactive-auth",
                "-i",
                help="Prompt for username and password interactively",
            ),
        ] = False,
    ) -> None:
        """Read every item from its device, check it, and print the verdicts.

        Exit status: 0 pass, 1 fail, 2 error (not verified, an unusable file,
        or an aborted credential prompt).
        """
        try:
            ctx = CommandContext(config_file=config_file)
            items = intent.load_intent(file)
            run_options: dict[str, Any] = {}
            if interactive_auth:
                run_options["interactive_creds"] = prompt_for_credentials(
                    "Enter username for devices", "Enter password for devices", "admin"
                )
            with NetworkaClient(config_file) as client:
                report = intent.run_intent(client, items, save, **run_options)
            _print_report(ctx, report)
            if save is not None:
                ctx.print_info(f"Evidence saved in {save}")
        except typer.Abort:
            raise _aborted() from None
        except Exception as error:  # no traceback for the operator: exit 2
            raise _error(error) from None
        raise typer.Exit(EXIT_CODES[report.verdict])

    @intent_app.command("check")
    def check_cmd(
        file: Annotated[Path, typer.Argument(help="Intent file (YAML list of items)")],
        *,
        config_file: Annotated[
            Path,
            typer.Option("--config", "-c", help=CONFIG_HELP),
        ] = DEFAULT_CONFIG_PATH,
    ) -> None:
        """Check an intent file against the inventory without contacting a device.

        Checks what 'nw intent run' checks before it reads a device: the file,
        each item, its device in the inventory and that the device's platform
        supports the check. Exit status: 0 valid, 1 one error line per problem.
        """
        try:
            items = intent.load_intent(file)
            with NetworkaClient(config_file) as client:
                problems = intent.intent_problems(client, items)
        except Exception as error:  # no traceback for the operator
            problems = [_message(error)]
            items = []
        raise _check_exit(problems, f"{file}: valid, {len(items)} items")

    @intent_app.command("replay")
    def replay_cmd(
        directory: Annotated[
            Path, typer.Argument(help="Directory written by 'nw intent run --save'")
        ],
    ) -> None:
        """Judge saved evidence again without devices and compare results.json.

        Writes nothing. Exit status: 0 pass, 1 fail, 2 error (not verified,
        unusable evidence, or a results.json that the replay does not reproduce).
        """
        try:
            ctx = CommandContext()
            report, differs = intent.replay_directory(directory)
            _print_report(ctx, report)
        except Exception as error:  # no traceback for the operator: exit 2
            raise _error(error) from None
        for name in differs:
            typer.echo(f"error: the replay differs from {directory / name}", err=True)
        if differs:
            raise typer.Exit(2)
        raise typer.Exit(EXIT_CODES[report.verdict])

    app.add_typer(intent_app, rich_help_panel="Remote Operations")


__all__ = ["register"]
