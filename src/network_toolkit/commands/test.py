# SPDX-License-Identifier: Apache-2.0
"""Run lab tests in a containerlab lab, or replay their saved evidence."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.table import Table

from network_toolkit import intent, lab, lab_schema, lab_summary, labtest
from network_toolkit.client import NetworkaClient
from network_toolkit.commands import CONFIG_HELP
from network_toolkit.commands.intent import (
    EXIT_CODES,
    _aborted,
    _check_exit,
    _error,
    _message,
)
from network_toolkit.common.command_helpers import CommandContext
from network_toolkit.common.credentials import prompt_for_credentials
from network_toolkit.common.defaults import DEFAULT_CONFIG_PATH


def _print_result(ctx: CommandContext, result: dict[str, Any]) -> None:
    ctx.console.print(f"Test: {result['name']}", markup=False)
    ctx.console.print(f"Purpose: {result['purpose']}", markup=False)
    for when in ("before", "after"):
        state = result["state"].get(when)
        if state is None:
            continue
        table = Table(title=f"State {when}", show_header=True, header_style="bold")
        table.add_column("State check", overflow="fold")
        table.add_column("Verdict", overflow="fold")
        for state_check in state["state_checks"]:
            notes = [
                f"{c['device']} {c['check']}: {c['verdict']}"
                + (f" ({c['reason']})" if c["reason"] else "")
                for c in state_check["checks"]
                if c["verdict"] != "pass"
            ]
            table.add_row(
                state_check["name"], "\n".join([state_check["verdict"], *notes])
            )
        ctx.console.print(table)
    for reboot in result.get("reboots", {}).values():
        ctx.console.print(
            f"Reboot of {reboot['switch']}: {reboot['verdict']}", markup=False
        )
        if "after_uptime_s" in reboot:
            ctx.console.print(
                f"Uptime {reboot['before_uptime_s']:g} s before, {reboot['after_uptime_s']:g} s after "
                f"{reboot['elapsed_s']:g} s elapsed.",
                markup=False,
            )
        if "recovered_s" in reboot:
            ctx.console.print(
                f"Lab state {reboot['state']} at {reboot['recovered_s']:g} s (limit {reboot['limit_s']:g} s).",
                markup=False,
            )
    if result["steps"]:
        for step in result["steps"]:
            ctx.console.print(
                f"Expected in step {step['name']}: {step['expected']}", markup=False
            )
        table = Table(title="Steps", show_header=True, header_style="bold")
        for column in ("Step", "Stream or log rule", "Measured", "Limit", "Verdict"):
            table.add_column(column, overflow="fold")
        for step in result["steps"]:
            for name, stream in step["streams"].items():
                table.add_row(
                    step["name"],
                    name,
                    stream["summary"],
                    f"{stream['limit_s']:g} s",
                    stream["verdict"] or "none"
                    if stream["verdict"] in ("pass", None)
                    else f"{stream['verdict']}: {stream['reason']}",
                )
            for rule in step["log"]:
                table.add_row(
                    step["name"],
                    f"{rule['switch']} {rule['kind']} {rule['text']!r}",
                    rule["reason"],
                    "",
                    rule["verdict"],
                )
        if table.row_count:
            ctx.console.print(table)
    for rule in result["log"]:
        ctx.console.print(
            f"Whole test: {rule['switch']} {rule['kind']} {rule['text']!r}: "
            f"{rule['verdict']} ({rule['reason']})",
            markup=False,
        )
    if closing := result.get("closing"):
        for name, stream in closing["streams"].items():
            ctx.console.print(
                f"After the steps, {name}: {stream['summary']}, {stream['duplicates']} duplicates.",
                markup=False,
            )
    for name, stream in result.get("transport", {}).items():
        protocol = stream["protocol"].upper()
        verdict = stream["verdict"]
        if reason := stream.get("reason"):
            ctx.console.print(f"{name} {protocol}: {verdict} ({reason})", markup=False)
        for direction, measured in stream.get("directions", {}).items():
            windows = list(measured["windows"].values())
            direction_verdict = labtest.rollup([row["verdict"] for row in windows])
            sent = sum(row["sent"] for row in windows)
            if protocol == "TCP":
                late = sum(row["late"] for row in windows)
                detail = f"original socket retained, {late}/{sent} records late"
            else:
                lost = sum(row["lost"] for row in windows)
                detail = f"{lost}/{sent} datagrams lost"
            if unobserved := sum(row.get("unobserved", 0) for row in windows):
                detail += f", {unobserved} unobserved"
            uppers = [row["upper_s"] for row in windows]
            lower = max(row["lower_s"] for row in windows)
            if None in uppers:
                detail += f", longest outage at least {lower:g} s"
            elif max(uppers):
                detail += f", longest outage {lower:g} to {max(uppers):g} s"
            ctx.console.print(
                f"{name} {protocol} {direction}: {direction_verdict} ({detail})",
                markup=False,
            )
    if result["switch_log"] and result["switch_log"].get("lines") is not None:
        counts = ", ".join(f"{s} {n}" for s, n in result["switch_log"]["lines"].items())
        ctx.console.print(f"Switch log lines: {counts or 'none'}", markup=False)
    for reason in result["reasons"]:
        ctx.console.print(reason, markup=False)
    ctx.console.print(f"Test verdict: {result['verdict']}", markup=False)


def register(app: typer.Typer) -> None:
    """Register the test command and its subcommands."""
    test_app = typer.Typer(
        name="test",
        help="Run lab tests in a containerlab lab and replay their saved evidence",
        no_args_is_help=True,
    )

    schema_app = typer.Typer(
        name="schema",
        help="Print editor schemas for lab and test files",
        no_args_is_help=True,
    )

    @schema_app.command("lab")
    def lab_schema_cmd() -> None:
        """Print JSON Schema for an expanded lab file."""
        typer.echo(json.dumps(lab_schema.lab_file_schema(), indent=2))

    @schema_app.command("test")
    def test_schema_cmd() -> None:
        """Print JSON Schema for an expanded test file."""
        typer.echo(json.dumps(lab_schema.test_file_schema(), indent=2))

    test_app.add_typer(schema_app)

    @test_app.command("run")
    def run_cmd(
        files: Annotated[list[Path], typer.Argument(help="Test files (YAML)")],
        *,
        lab_dir: Annotated[
            Path,
            typer.Option(
                "--lab", help="Lab directory that containerlab wrote (clab-<name>)"
            ),
        ],
        save: Annotated[
            Path,
            typer.Option(
                "--save", "-s", help="Directory for one evidence folder per test"
            ),
        ],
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
        """Run each test in the lab, save its evidence, and print the verdicts.

        Needs root on the lab host. Exit status: 0 pass, 1 fail, 2 error (not
        verified, an unusable file, or an aborted credential prompt).
        """
        verdicts = []
        try:
            ctx = CommandContext(config_file=config_file)
            tests = [labtest.load_test(file, validate_inputs=False) for file in files]
            run_options: dict[str, Any] = {}
            with NetworkaClient(config_file) as client:
                problems = dict.fromkeys(
                    problem
                    for test in tests
                    for problem in intent.intent_problems(client, test.all_items())
                )
                if problems:
                    raise labtest.LabTestError("\n".join(problems))
                if interactive_auth:
                    run_options["interactive_creds"] = prompt_for_credentials(
                        "Enter username for devices",
                        "Enter password for devices",
                        "admin",
                    )
                for test in tests:
                    result = labtest.run_test(
                        client, test, lab_dir, save, **run_options
                    )
                    _print_result(ctx, result)
                    ctx.print_info(f"Evidence saved in {save / test.path.stem}")
                    verdicts.append(result["verdict"])
        except lab.Stopped as stopped:
            typer.echo(
                f"error: the run stopped: {stopped}. Cleanup ran; the evidence and "
                f"report, with any change it could not undo, are in "
                f"{save / test.path.stem}.",
                err=True,
            )
            raise typer.Exit(128 + stopped.signum) from None
        except typer.Abort:
            raise _aborted() from None
        except Exception as error:  # no traceback for the operator: exit 2
            raise _error(error) from None
        raise typer.Exit(EXIT_CODES[labtest.rollup(verdicts)])

    @test_app.command("check")
    def check_cmd(
        files: Annotated[list[Path], typer.Argument(help="Test files (YAML)")],
        *,
        config_file: Annotated[
            Path,
            typer.Option("--config", "-c", help=CONFIG_HELP),
        ] = DEFAULT_CONFIG_PATH,
    ) -> None:
        """Check test files and their lab file without a lab or a device.

        Checks each test file and its lab file as 'nw test run' loads them, and
        that every check of every state check names a device in the inventory
        whose platform supports the check. It does not read the deployed lab, so
        nodes, cables and reboot or power loss targets are checked only by
        'nw test run'. Exit status: 0 valid, 1 one error line per problem.
        """
        problems: list[str] = []
        with NetworkaClient(config_file) as client:
            for file in files:
                try:
                    test = labtest.load_test(file, validate_inputs=False)
                    problems += intent.intent_problems(client, test.all_items())
                except Exception as error:  # no traceback for the operator
                    problems.append(_message(error))
        # Tests of one lab share its lab file: report each of its problems once.
        raise _check_exit(
            list(dict.fromkeys(problems)), f"{len(files)} test files valid"
        )

    @test_app.command("replay")
    def replay_cmd(
        directory: Annotated[
            Path, typer.Argument(help="Evidence folder written by 'nw test run'")
        ],
    ) -> None:
        """Judge saved lab evidence again and compare the result and report bytes.

        Writes nothing. Exit status: 0 pass, 1 fail, 2 error (not verified,
        unusable evidence, or a result.json or report.md that the replay
        does not reproduce).
        """
        try:
            ctx = CommandContext()
            result, differs = labtest.replay(directory)
            _print_result(ctx, result)
        except Exception as error:  # no traceback for the operator: exit 2
            raise _error(error) from None
        for name in differs:
            typer.echo(f"error: the replay differs from {directory / name}", err=True)
        if differs:
            raise typer.Exit(2)
        raise typer.Exit(EXIT_CODES[result["verdict"]])

    @test_app.command("summary")
    def summary_cmd(
        spec: Annotated[
            Path, typer.Argument(help="Summary file (YAML) naming the saved runs")
        ],
    ) -> None:
        """Write the results table and worst-outage chart from saved test runs.

        Rewrites the lines between the results markers in the Markdown file
        and writes the SVG chart that the summary file names. Exit status: 0
        written, 2 unusable summary file or a missing run or result.
        """
        try:
            ctx = CommandContext()
            for path in lab_summary.summarize(spec):
                ctx.print_info(f"Wrote {path}")
        except Exception as error:  # no traceback for the operator: exit 2
            raise _error(error) from None

    app.add_typer(test_app, rich_help_panel="Remote Operations")


__all__ = ["register"]
