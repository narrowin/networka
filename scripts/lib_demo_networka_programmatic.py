"""
Example: Automated Compliance & Health Report

This script demonstrates how to use the Networka library to build a custom
automation workflow. Unlike the CLI, this script defines its own business
logic, runs multiple checks, parses the output programmatically, and
generates a consolidated report.

Usage:
    uv run --locked python scripts/lib_demo_networka_programmatic.py TARGET
        [--platform PLATFORM] [--no-strict-host-key-checking]

TARGET is an inventory device name or an IP address. An inventory device uses
its inventory credentials. An IP address uses --platform (default: linux) and
the credentials from NW_USER_DEFAULT and NW_PASSWORD_DEFAULT or an SSH key.
"""

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass

from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from network_toolkit import NetworkaClient

# --- Configuration / Business Logic ---


@dataclass
class ComplianceCheck:
    name: str
    command: str
    # A simple validator function that takes the output string and returns bool
    validator: Callable[[str], bool]


CHECKS = [
    ComplianceCheck(
        name="Kernel Version Check",
        command="uname -r",
        validator=lambda out: (
            "6." in out or "5." in out
        ),  # Example: Require kernel 5.x or 6.x
    ),
    ComplianceCheck(
        name="Root Filesystem",
        command="df -h /",
        validator=lambda out: "100%" not in out,  # Fail if root is 100% full
    ),
    ComplianceCheck(
        name="System Uptime",
        command="uptime",
        validator=lambda out: "load average" in out,
    ),
    ComplianceCheck(
        name="Critical Service (SSH)",
        command="systemctl is-active ssh",
        validator=lambda out: out.strip() == "active",
    ),
]

# --------------------------------------


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("target", help="Inventory device name or IP address")
    parser.add_argument(
        "--platform",
        default="linux",
        help="Platform of an IP address target (default: linux)",
    )
    parser.add_argument(
        "--no-strict-host-key-checking",
        action="store_true",
        help="Skip the known-hosts check, for lab devices whose keys change",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    console = Console()
    console.print(
        Panel.fit(
            "[bold blue]Networka Library Demo[/bold blue]\n"
            "Automated Compliance Reporting Tool",
            border_style="blue",
        )
    )

    # 1. Initialize Networka Client
    # This automatically loads configuration from default locations
    try:
        client = NetworkaClient()
    except Exception as e:
        console.print(f"[red]Failed to initialize client: {e}[/red]")
        return

    # 2. Determine the target: an inventory device keeps its own platform and
    # credentials; an IP address needs the platform from --platform.
    target = args.target
    in_inventory = bool(client.devices) and target in client.devices
    if in_inventory:
        console.print(f"[green]Using inventory device '{target}'.[/green]")
    else:
        console.print(
            f"[yellow]'{target}' is not in the inventory. "
            f"Connecting to it as a {args.platform} address.[/yellow]"
        )

    results_table = Table(title=f"Compliance Report: {target}", show_lines=True)
    results_table.add_column("Check Name", style="cyan")
    results_table.add_column("Command", style="dim")
    results_table.add_column("Status", justify="center")
    results_table.add_column("Details")

    success_count = 0

    # 3. Run the checks; the client reuses one pooled session per device
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        task_id = progress.add_task("Connecting...", total=len(CHECKS))

        try:
            # Use the client as a context manager for automatic session reuse
            with client:
                progress.update(task_id, description="Running checks...")

                for check in CHECKS:
                    progress.update(task_id, description=f"Checking: {check.name}")

                    try:
                        # The client opens the session on the first command
                        # and reuses it for the next ones.
                        result = client.run(
                            target,
                            check.command,
                            device_type=None if in_inventory else args.platform,
                            no_strict_host_key_checking=args.no_strict_host_key_checking,
                        )

                        # Extract output from RunResult
                        if not result.command_results:
                            msg = "No results returned"
                            raise Exception(msg)

                        cmd_result = result.command_results[0]
                        if cmd_result.error:
                            msg = f"Command failed: {cmd_result.error}"
                            raise Exception(msg)

                        output_text = cmd_result.output or ""

                        # Validate
                        is_compliant = check.validator(output_text)

                        if is_compliant:
                            status_str = "[green]PASS[/green]"
                            details = output_text.strip().split("\n")[0]
                            success_count += 1
                        else:
                            status_str = "[bold red]FAIL[/bold red]"
                            details = (
                                f"Validation failed. Output:\n{output_text.strip()}"
                            )

                    except Exception as e:
                        status_str = "[red]EXCEPTION[/red]"
                        details = str(e)

                    results_table.add_row(
                        check.name, check.command, status_str, details
                    )
                    progress.advance(task_id)

        except Exception as e:
            console.print(f"[bold red]Session Error:[/bold red] {e}")
            return

    # 4. Final Report
    console.print()
    console.print(results_table)

    score = (success_count / len(CHECKS)) * 100
    color = "green" if score == 100 else "yellow" if score > 50 else "red"
    console.print(f"Compliance Score: [bold {color}]{score:.1f}%[/bold {color}]")


if __name__ == "__main__":
    sys.exit(main())
