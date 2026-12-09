"""`nw diff` command implementation.

Provides smart diffing of device configuration and operational state:
 - Config diff: compares the RouterOS `/export compact` with a saved output file;
   refused for a device whose platform is not mikrotik_routeros
 - Command diff: compares a single command output with a saved output file
 - Sequence diff: compares a sequence's per-command outputs with files in a saved output directory
 - File diff: when TARGET and SUBJECT are both existing files, compares them locally
 - Structured diff: compares native JSON in two saved `nw run` results

Subject-based UX:
    nw diff <targets> <subject>
Where subject is one of:
    - "config" (RouterOS only: sends /export compact)
    - "/..." (a command)
    - a sequence name (resolved per-device)

Device-to-device: if exactly two devices are provided and no --saved-output is supplied,
the command compares outputs directly between the devices.

Exit codes:
 - 0: No differences
 - 1: Differences found or saved output missing/mismatched
 - 2: Usage / configuration error (bad inputs)
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from deepdiff.colored_view import ColoredView
from rich.markup import escape
from rich.syntax import Syntax
from rich.text import Text

from network_toolkit.api.diff import (
    DiffItemResult,
    DiffOptions,
    diff_files,
    diff_targets,
)
from network_toolkit.api.structured_diff import compare_saved_json
from network_toolkit.commands import CONFIG_HELP
from network_toolkit.common.command_helpers import CommandContext
from network_toolkit.common.defaults import DEFAULT_CONFIG_PATH
from network_toolkit.common.output import OutputMode
from network_toolkit.config import load_config
from network_toolkit.exceptions import NetworkToolkitError


def register(app: typer.Typer) -> None:
    @app.command(
        rich_help_panel="Remote Operations",
    )
    def diff(
        target: Annotated[
            str,
            typer.Argument(
                help=(
                    "Device/group name, comma-separated list, first file of a "
                    "file-to-file diff, or first saved JSON path with --structured."
                ),
            ),
        ],
        subject: Annotated[
            str,
            typer.Argument(
                help=(
                    "Subject to diff: 'config' for the RouterOS /export compact "
                    "(mikrotik_routeros only), a command starting with '/', a "
                    "configured sequence, the second file of a file-to-file diff, "
                    "or the second saved JSON path with --structured."
                ),
            ),
        ],
        *,
        saved_output: Annotated[
            Path | None,
            typer.Option(
                "--saved-output",
                "-b",
                help=(
                    "Saved output file (for config/command) or directory (for sequence)."
                ),
            ),
        ] = None,
        ignore: Annotated[
            list[str] | None,
            typer.Option(
                "--ignore",
                help=("Regex to ignore lines; repeat for multiple patterns."),
            ),
        ] = None,
        save_current: Annotated[
            Path | None,
            typer.Option(
                "--save-current",
                help=(
                    "Optional path to save the current fetched state "
                    "(file or directory)."
                ),
            ),
        ] = None,
        heuristic: Annotated[
            bool,
            typer.Option(
                "--heuristic",
                "-H",
                help="Use heuristic operational state diffing (ignores timestamps, counters, etc.).",
            ),
        ] = False,
        structured: Annotated[
            bool,
            typer.Option(
                "--structured", help="Compare native JSON in saved nw run results"
            ),
        ] = False,
        key: Annotated[
            str | None,
            typer.Option(
                "--key", help="Unique identity field of a top-level JSON table"
            ),
        ] = None,
        exclude_paths: Annotated[
            list[str] | None,
            typer.Option(
                "--exclude-path",
                help="Payload path excluded from structured comparison; repeatable",
            ),
        ] = None,
        config_file: Annotated[
            Path, typer.Option("--config", "-c", help=CONFIG_HELP)
        ] = DEFAULT_CONFIG_PATH,
        output_mode: Annotated[
            OutputMode | None,
            typer.Option(
                "--output-mode",
                "-o",
                help=(
                    "Output mode: default, light, dark, no-color, raw; "
                    "json with --structured"
                ),
                show_default=False,
            ),
        ] = None,
        verbose: Annotated[
            bool, typer.Option("--verbose", "-v", help="Enable verbose logging")
        ] = False,
    ) -> None:
        """Diff config, a command, a sequence, two files, or two saved JSON collections.

        'config' sends the RouterOS /export compact and is refused for a
        device whose platform is not mikrotik_routeros. When TARGET and
        SUBJECT are both existing files, nw diff compares them locally.

        Examples:
          - nw diff sw-acc1 config -b saved/export_compact.txt   # RouterOS only
          - nw diff sw-acc1 "/system/resource/print" -b saved/resource.txt
          - nw diff lab_devices system_info -b saved/
          - nw diff sw-acc1,sw-acc2 "/system/resource/print"   # device-to-device
          - nw diff sw-acc1,sw-acc2 config                      # device-to-device
          - nw diff saved/a.txt saved/b.txt                     # file-to-file
          - nw diff saved/run-001 saved/run-002 --structured --key name
        """
        # Create command context with proper styling
        ctx = CommandContext(
            output_mode=output_mode,
            verbose=verbose,
            config_file=config_file,
        )

        if structured:
            if heuristic or ignore or saved_output or save_current:
                ctx.print_error(
                    "--structured compares saved JSON only; use --exclude-path for exclusions"
                )
                raise typer.Exit(2)
            try:
                differences = compare_saved_json(
                    Path(target), Path(subject), key=key, exclude_paths=exclude_paths
                )
                for structured_item in differences:
                    if ctx.mode == OutputMode.JSON:
                        ctx.output_manager.print_json(
                            {
                                "device": structured_item.device,
                                "command": structured_item.command,
                                "changes": structured_item.changes,
                            }
                        )
                        continue
                    ctx.console.print(
                        f"{structured_item.device} / {structured_item.command}",
                        markup=False,
                    )
                    if structured_item.changes:
                        comparison = structured_item.comparison
                        if ctx.console.color_system is None or ctx.console.no_color:
                            ctx.console.print(comparison.pretty(), markup=False)
                        else:
                            compact = ColoredView(
                                t2=comparison.t2,
                                tree_result=comparison.tree,
                                compact=True,
                            )
                            ctx.console.print(
                                Text.from_ansi(str(compact)), soft_wrap=True
                            )
                    else:
                        ctx.console.print("  unchanged", markup=False)
                if exclude_paths and ctx.mode != OutputMode.JSON:
                    ctx.console.print(
                        f"Excluded paths: {', '.join(exclude_paths)}", markup=False
                    )
                changed = any(item.changes for item in differences)
                if ctx.mode == OutputMode.JSON:
                    ctx.output_manager.print_json(
                        {"changed": changed, "excluded_paths": exclude_paths or []}
                    )
                else:
                    ctx.console.print(
                        "Changes found" if changed else "No differences found.",
                        markup=False,
                    )
            except (NetworkToolkitError, OSError, ValueError, TypeError) as error:
                ctx.print_error(str(error))
                raise typer.Exit(2) from None
            raise typer.Exit(1 if changed else 0)
        if key is not None or exclude_paths:
            ctx.print_error("--key and --exclude-path require --structured")
            raise typer.Exit(2)

        # Check for local file diff first
        target_path = Path(target)
        subject_path = Path(subject)
        if (
            target_path.exists()
            and target_path.is_file()
            and subject_path.exists()
            and subject_path.is_file()
        ):
            outcome = diff_files(
                target_path, subject_path, heuristic=heuristic, ignore_patterns=ignore
            )
            if outcome.changed:
                print(outcome.output)
                raise typer.Exit(1)
            else:
                print("No differences found.")
                raise typer.Exit(0)

        try:
            config = load_config(config_file)
        except Exception as e:  # pragma: no cover - load errors covered elsewhere
            ctx.print_error(f"Failed to load config: {e}")
            raise typer.Exit(2) from None

        options = DiffOptions(
            targets=target,
            subject=subject,
            config=config,
            saved_output=saved_output,
            ignore_patterns=ignore,
            save_current=save_current,
            verbose=verbose,
            heuristic=heuristic,
        )

        try:
            result = diff_targets(options)
        except NetworkToolkitError as e:
            # A missing saved output or an unknown target is a usage error: exit 2.
            if "Saved output is required" in str(e) or "Target(s) not found" in str(e):
                ctx.print_error(f"Error: {e}")
                raise typer.Exit(2) from None
            ctx.print_error(f"Error: {e}")
            raise typer.Exit(1) from None

        # Display results
        if not result.results:
            ctx.print_warning("No results produced.")
            # If we expected results but got none (e.g. sequence empty), maybe exit 0 or 1?
            # Original code didn't handle this explicitly as "no results" usually meant error.
            return

        # Group results by device (or pair)
        grouped_results: dict[str, list[DiffItemResult]] = {}
        for item in result.results:
            if item.device not in grouped_results:
                grouped_results[item.device] = []
            grouped_results[item.device].append(item)

        has_errors = False
        for device, items in grouped_results.items():
            ctx.print_operation_header("Diff Report", device)

            for item in items:
                if item.error:
                    # print_error prints plain text, so the brackets need no escape
                    ctx.print_error(f"[{item.subject}] Error: {item.error}")
                    has_errors = True
                    continue

                if not item.outcome:
                    continue

                status = (
                    "[red]CHANGED[/red]"
                    if item.outcome.changed
                    else "[green]MATCH[/green]"
                )
                ctx.console.print(
                    f"  Subject: [bold]{escape(item.subject)}[/bold] -> {status}"
                )

                if item.outcome.changed:
                    # Print diff output
                    # Use Syntax highlighting for diff
                    syntax = Syntax(
                        item.outcome.output, "diff", theme="monokai", line_numbers=False
                    )
                    ctx.console.print(syntax)
                    ctx.print_blank_line()

        if result.total_changed > 0 or result.total_missing > 0 or has_errors:
            msg = []
            if result.total_changed > 0:
                msg.append(f"{result.total_changed} differences found")
            if result.total_missing > 0:
                msg.append(f"{result.total_missing} saved outputs missing")
            if has_errors:
                msg.append("errors occurred")

            if msg:
                ctx.print_warning(", ".join(msg))
            raise typer.Exit(1)
        else:
            ctx.print_success("No differences found.")
