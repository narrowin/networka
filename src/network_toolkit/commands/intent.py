# SPDX-License-Identifier: Apache-2.0
"""Discover checks, run intent files, and replay saved intent evidence."""

from __future__ import annotations

import json
from pathlib import Path
from shlex import quote
from typing import Annotated, Any

import typer
import yaml
from rich.table import Table

from network_toolkit import intent, intent_compare, intent_wait
from network_toolkit.client import NetworkaClient
from network_toolkit.commands import CONFIG_HELP
from network_toolkit.common.command_helpers import CommandContext
from network_toolkit.common.credentials import prompt_for_credentials
from network_toolkit.common.defaults import DEFAULT_CONFIG_PATH
from network_toolkit.common.output import get_output_manager
from network_toolkit.exceptions import NetworkToolkitError
from network_toolkit.intent_discovery import (
    CheckDetail,
    CheckDiscovery,
    describe_value,
    discover_checks,
    schema_alternatives,
)
from network_toolkit.intent_inputs import schema_node
from network_toolkit.intent_schema import intent_file_schema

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
    if report.results:
        ctx.console.print(table)
    if wait := report.wait:
        ctx.console.print(
            f"Wait: {wait['reason']} ({wait['consecutive']}/{wait['required']} consecutive, "
            f"{wait['tries']} tries in {wait['elapsed_s']:.3f} s)",
            markup=False,
        )
        for failure in wait.get("last_failures", []):
            ctx.console.print(
                f"Failed on try {wait['last_failed_try']}: {failure['device']} "
                f"{failure['name'] or failure['check']}, expected {_show(failure['expected'])}, "
                f"observed {_show(failure['observed'])}",
                markup=False,
            )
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


def _show_fields(
    fields: dict[str, Any], names: list[str], definitions: dict[str, Any]
) -> None:
    if not names:
        typer.echo("  none")
    for name in names:
        field = schema_node(fields[name], definitions)
        notes = f". {field['description']}" if field.get("description") else ""
        typer.echo(f"  {name} ({describe_value(field, definitions)}){notes}")


def _print_expected(expected: dict[str, Any], definitions: dict[str, Any]) -> None:
    alternatives = schema_alternatives(expected, definitions)
    if len(alternatives) > 1 or "properties" not in alternatives[0]:
        typer.echo(f"Expected value\n  {describe_value(expected, definitions)}")
    for alternative in alternatives:
        if "properties" in alternative:
            typer.echo("Expected fields")
            if minimum := alternative.get("minProperties"):
                typer.echo(f"  Choose at least {minimum}.")
            fields = alternative["properties"]
            _show_fields(fields, list(fields), definitions)


def _print_check(detail: CheckDetail) -> None:
    schema = detail["schema"]
    definitions = schema.get("$defs", {})
    props = schema["properties"]
    params = schema_node(props["params"], definitions)
    param_fields = params.get("properties", {})
    required = params.get("required", [])
    typer.echo(f"{detail['name']}  {detail['description']}\n")
    typer.echo("Required params")
    _show_fields(param_fields, required, definitions)
    typer.echo("Optional params")
    _show_fields(
        param_fields,
        [name for name in param_fields if name not in required],
        definitions,
    )
    _print_expected(props["expected"], definitions)
    if "watch" in props:
        typer.echo("Optional watch (duration_s, interval_s, max_interval_s)")
    if "compare" in props:
        fields = props["compare"]["properties"]["unchanged"]["items"]["enum"]
        typer.echo(
            f"Compare unchanged fields with a saved run or test_start in a test: {', '.join(fields)}"
        )
        typer.echo("Supply expected, compare, or both on distinct fields.")
    typer.echo("Optional item fields")
    item_keys = {*schema["required"], "params", "expected", "compare", "watch"}
    _show_fields(props, [name for name in props if name not in item_keys], definitions)
    if detail["conditions"]:
        typer.echo("Conditions")
        for condition in detail["conditions"]:
            typer.echo(f"  {condition}")
    typer.echo("\nExample item\n")
    typer.echo(yaml.safe_dump([detail["example"]], sort_keys=False), nl=False)


def _print_discovery(result: CheckDiscovery) -> None:
    if "platforms" in result:
        typer.echo("Platforms with intent checks")
        for platform in result["platforms"]:
            typer.echo(f"  {platform}")
        typer.echo("\nUse 'nw intent checks --platform PLATFORM' to list checks.")
        typer.echo("Use 'nw intent checks --device DEVICE' to select from inventory.")
        return

    platform = result["platform"]
    if "device" in result:
        typer.echo(f"{result['device']} → {platform} (inventory)")
    else:
        typer.echo(platform)
    if "check" in result:
        _print_check(result["check"])
        return

    table = Table.grid(padding=(0, 2))
    table.add_column()
    table.add_column()
    for check in result["checks"]:
        table.add_row(check["name"], check["description"])
    get_output_manager().console.print(table)
    typer.echo(f"\nUse 'nw intent checks CHECK --platform {platform}' for details.")


def _discovery_error(message: str, command: str = "nw intent checks") -> typer.Exit:
    return _error(intent.IntentError(f"{message.rstrip('.')}.\nRun {command}"))


def _print_comparison(result: dict[str, Any]) -> int:
    typer.echo(
        f"Source verdicts: before {result['before']['verdict']}, after {result['after']['verdict']}"
    )
    for table in result["tables"]:
        typer.echo(f"{table['device']} {table['menu']}: {table['verdict']}")
        if "before" in table:
            typer.echo(f"  Rows: {table['before']} before, {table['after']} after")
            for change in ("added", "removed"):
                for row in table[change]:
                    typer.echo(f"  {change}: {_show(row)}")
        for message in table["failures"] + table["errors"]:
            typer.echo(f"  {message}")
    typer.echo(f"Comparison verdict: {result['verdict']}")
    return EXIT_CODES[result["verdict"]]


def register(app: typer.Typer) -> None:
    """Register the intent command and its subcommands."""
    intent_app = typer.Typer(
        name="intent",
        help="Discover intent checks, check device state, and replay saved evidence",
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
        until_pass: Annotated[
            float | None,
            typer.Option(
                "--until-pass",
                help="Wait up to this many seconds for the whole file to pass.",
            ),
        ] = None,
        interval: Annotated[
            float | None,
            typer.Option(
                "--interval",
                help="Seconds between starts with --until-pass (default 1).",
            ),
        ] = None,
        consecutive: Annotated[
            int | None,
            typer.Option(
                "--consecutive",
                help="Successive passes required with --until-pass (default 1).",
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
            items = intent.load_intent(file, validate_inputs=False)
            run_options: dict[str, Any] = {}
            if until_pass is None:
                if interval is not None or consecutive is not None:
                    msg = "--interval and --consecutive require --until-pass"
                    raise intent.IntentError(msg)
            else:
                policy = intent_wait.WaitPolicy(
                    until_pass,
                    1 if interval is None else interval,
                    1 if consecutive is None else consecutive,
                )
                policy.validate(items)
                run_options["wait"] = policy
            with NetworkaClient(config_file) as client:
                if interactive_auth:
                    intent.resolve_intent(client, items)
                    run_options["interactive_creds"] = prompt_for_credentials(
                        "Enter username for devices",
                        "Enter password for devices",
                        "admin",
                    )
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
            items = intent.load_intent(file, validate_inputs=False)
            with NetworkaClient(config_file) as client:
                problems = intent.intent_problems(client, items)
        except Exception as error:  # no traceback for the operator
            problems = [_message(error)]
            items = []
        raise _check_exit(problems, f"{file}: valid, {len(items)} items")

    @intent_app.command("checks")
    def checks_cmd(
        check: Annotated[str | None, typer.Argument(help="Check name")] = None,
        *,
        platform: Annotated[
            str | None, typer.Option(help="Installed intent platform")
        ] = None,
        device: Annotated[
            str | None, typer.Option(help="Device name in the inventory")
        ] = None,
        config_file: Annotated[
            Path, typer.Option("--config", "-c", help=CONFIG_HELP)
        ] = DEFAULT_CONFIG_PATH,
        json_output: Annotated[
            bool, typer.Option("--json", help="Print discovery as JSON")
        ] = False,
    ) -> None:
        """List platforms or checks, or describe one check without a device reading."""
        if platform is not None and device is not None:
            msg = "Choose one of --platform and --device"
            raise _discovery_error(msg)
        if check is not None and platform is None and device is None:
            msg = "A check name requires --platform or --device"
            raise _discovery_error(msg)
        if device is not None:
            try:
                with NetworkaClient(config_file) as client:
                    platform = intent.device_platform(client, device)
            except NetworkToolkitError as error:
                raise _discovery_error(
                    error.message, f"nw list devices --config {quote(str(config_file))}"
                ) from None
        try:
            result = discover_checks(platform, check, device=device)
        except intent.IntentError as error:
            command = "nw intent checks"
            if platform in intent.PLATFORMS and check is not None:
                command = f"nw intent checks --platform {platform}"
            raise _discovery_error(error.message, command) from None
        if json_output:
            typer.echo(json.dumps(result, indent=2))
        else:
            _print_discovery(result)

    @intent_app.command("schema")
    def schema_cmd(
        *,
        platform: Annotated[
            str | None, typer.Option(help="Restrict items to this platform")
        ] = None,
    ) -> None:
        """Print a JSON Schema for a whole intent file."""
        try:
            schema = intent_file_schema(platform)
        except intent.IntentError as error:
            raise _discovery_error(error.message) from None
        typer.echo(json.dumps(schema, indent=2))

    @intent_app.command("compare")
    def compare_cmd(
        before: Annotated[Path, typer.Argument(help="Earlier saved intent directory")],
        after: Annotated[Path, typer.Argument(help="Later saved intent directory")],
        *,
        plan: Annotated[
            Path, typer.Option("--plan", help="YAML file of required row changes")
        ],
        save: Annotated[
            Path | None,
            typer.Option("--save", help="New comparison directory for replay"),
        ] = None,
        as_json: Annotated[
            bool, typer.Option("--json", help="Print comparison results as JSON")
        ] = False,
    ) -> None:
        """Compare RouterOS table membership and selected fields in two saved runs.

        Reads no devices. Exit status: 0 pass, 1 fail, 2 error.
        """
        try:
            result = intent_compare.compare(before, after, plan, save)
        except Exception as error:
            raise _error(error) from None
        if as_json:
            typer.echo(json.dumps(result, indent=2, sort_keys=True))
            raise typer.Exit(EXIT_CODES[result["verdict"]])
        raise typer.Exit(_print_comparison(result))

    @intent_app.command("replay")
    def replay_cmd(
        directory: Annotated[
            Path,
            typer.Argument(
                help="Directory saved by 'nw intent run' or 'nw intent compare'"
            ),
        ],
    ) -> None:
        """Judge saved evidence again without devices and compare results.json.

        Writes nothing. Exit status: 0 pass, 1 fail, 2 error (not verified,
        unusable evidence, or a results.json that the replay does not reproduce).
        """
        if (directory / intent_compare.FILE).is_file():
            try:
                result = intent_compare.replay(directory)
            except Exception as error:
                raise _error(error) from None
            raise typer.Exit(_print_comparison(result))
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
