# SPDX-FileCopyrightText: 2025-present narrowin <info@narrowin.com>
#
# SPDX-License-Identifier: Apache-2.0
"""Command-line interface for Networka (modularized)."""

from __future__ import annotations

import json
import logging
from importlib import metadata
from pathlib import Path
from typing import Annotated, Any

import typer
from typer.main import get_command as _get_click_command

import network_toolkit.commands.sync_explorer  # noqa: F401  registers "nw sync explorer"
from network_toolkit import __version__
from network_toolkit.banner import show_banner

# Command registration: import command factories that attach to `app`
# Each module defines a `register(app)` function that adds its commands.
from network_toolkit.commands.backup import register as register_backup
from network_toolkit.commands.complete import register as register_complete
from network_toolkit.commands.config import register as register_config
from network_toolkit.commands.cumulus_upgrade import (
    register as register_cumulus_upgrade,
)
from network_toolkit.commands.diff import register as register_diff
from network_toolkit.commands.download import register as register_download
from network_toolkit.commands.firmware import register as register_firmware
from network_toolkit.commands.info import register as register_info
from network_toolkit.commands.intent import register as register_intent
from network_toolkit.commands.list import register as register_list
from network_toolkit.commands.platforms import register as register_platforms
from network_toolkit.commands.report import register as register_report
from network_toolkit.commands.run import register as register_run
from network_toolkit.commands.schema import register as register_schema
from network_toolkit.commands.ssh import register as register_ssh
from network_toolkit.commands.sync_ssh import register as register_sync
from network_toolkit.commands.test import register as register_test
from network_toolkit.commands.upload import register as register_upload
from network_toolkit.common.command_helpers import CommandContext
from network_toolkit.common.logging import setup_logging
from network_toolkit.common.output import get_output_manager
from network_toolkit.runtime import set_runtime_settings


class _DynamicConsoleProxy:
    """Proxy that forwards attribute access to the current OutputManager console.

    This avoids capturing a stale Console at import time so that changes to the
    output mode (e.g., via --output-mode or config) are reflected everywhere.
    """

    def __getattr__(self, name: str) -> Any:
        return getattr(get_output_manager().console, name)


# Dynamic console that always reflects the active OutputManager
console = _DynamicConsoleProxy()


# Typer application instance
help_text = (
    "\n    Networka (nw)\n\n"
    "    A powerful multi-vendor CLI tool for automating network devices based "
    "on ssh protocol.\n"
    "    Built with async/await support and type safety in mind.\n\n"
    "    QUICK START:\n"
    "      nw run sw-acc1 '/system/clock/print'  # Execute command\n"
    "      nw run office_switches system_info    # Run sequence on group\n\n"
    "    For detailed help on any command: nw <command> --help\n"
    "    Default config directory: system app config (use --config to override)\n    "
)
app = typer.Typer(
    name="nw",
    help=help_text,
    no_args_is_help=False,
    rich_markup_mode="rich",
    add_completion=False,
    context_settings={"help_option_names": ["-h", "--help"]},
    invoke_without_command=True,
)

# Click-compatible command is created after all subcommands are registered below


def _version_text() -> str:
    """Return the version line, with the Git commit for an install from Git.

    uv and pip record the commit of a Git install in ``direct_url.json``
    (PEP 610); other installs show the version alone.
    """
    text = f"Networka (nw) version {__version__}"
    try:
        direct_url = metadata.distribution("networka").read_text("direct_url.json")
        commit = json.loads(direct_url or "{}").get("vcs_info", {}).get("commit_id")
    except metadata.PackageNotFoundError, ValueError, AttributeError:
        commit = None
    if commit:
        text += f" (commit {commit[:12]})"
    return text


@app.callback()
def main(
    ctx: typer.Context,
    version: Annotated[
        bool, typer.Option("--version", help="Show version information")
    ] = False,
    inventory: Annotated[
        list[Path] | None,
        typer.Option(
            "--inventory",
            help=(
                "Additional inventory path(s) to load (Nornir SimpleInventory/Containerlab). "
                "Repeatable."
            ),
            show_default=False,
        ),
    ] = None,
    inventory_prefer: Annotated[
        str | None,
        typer.Option(
            "--inventory-prefer",
            help=(
                "Preferred inventory source when a device/group name is ambiguous. "
                "Use 'config', a filesystem path, or a discovered id like 'clab-s3n'."
            ),
            show_default=False,
        ),
    ] = None,
) -> None:
    """Configure global settings for Networka."""
    # The package silences library logging; the CLI keeps printing warnings to
    # stderr until a command configures logging.
    root_logger = logging.getLogger()
    if not root_logger.handlers and logging.lastResort is not None:
        root_logger.addHandler(logging.lastResort)
    set_runtime_settings(
        inventory_paths=list(inventory or []), inventory_prefer=inventory_prefer
    )

    if version:
        CommandContext().print_info(_version_text())
        raise typer.Exit()

    if ctx.invoked_subcommand is None:
        show_banner()
        typer.echo()
        typer.echo(ctx.get_help(), nl=False)
        raise typer.Exit()


# Register all commands with the Typer app
register_info(app)
register_list(app)
register_run(app)
register_config(app)
register_backup(app)
register_upload(app)
register_download(app)
register_firmware(app)
register_cumulus_upgrade(app)
register_complete(app)
register_diff(app)
register_report(app)
register_schema(app)
register_ssh(app)
register_sync(app)
register_platforms(app)
register_intent(app)
register_test(app)

# Expose a Click-compatible command for documentation tools (e.g., mkdocs-click)
# Create this after all subcommands have been registered
cli = _get_click_command(app)


__all__ = [
    "app",
    "cli",
    "console",
    "setup_logging",
]
