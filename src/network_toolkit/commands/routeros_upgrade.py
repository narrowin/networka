"""CLI for the staged RouterOS firmware workflow."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer

from network_toolkit.api import routeros_upgrade
from network_toolkit.client import NetworkaClient
from network_toolkit.common.defaults import DEFAULT_CONFIG_PATH
from network_toolkit.exceptions import NetworkToolkitError

ConfigOption = Annotated[
    Path, typer.Option("--config", "-c", help="Configuration path")
]


def _finish(record: dict, path: Path) -> None:
    decision = record["verdict"]
    typer.echo(f"{decision.upper()}  {path}")
    if decision != "pass":
        raise typer.Exit(1 if decision == "fail" else 2)


def register(app: typer.Typer) -> None:
    @app.command("stage")
    def stage(
        group: str,
        plan: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
        record: Path,
        config: ConfigOption = DEFAULT_CONFIG_PATH,
    ) -> None:
        """Upload and verify the approved RouterOS package set without scheduling a reboot."""
        try:
            with NetworkaClient(config) as client:
                result = routeros_upgrade.stage(client, group, plan, record)
        except (NetworkToolkitError, OSError, ValueError, KeyError, TypeError) as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(2) from exc
        _finish(result, record)

    @app.command("apply")
    def apply(
        record: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
        intent: Annotated[
            Path, typer.Option(exists=True, dir_okay=False, help="Recovery intent file")
        ],
        lead: Annotated[
            int,
            typer.Option(
                min=35, help="Seconds allowed to register and confirm each reboot"
            ),
        ],
        max_clock_skew: Annotated[
            float, typer.Option(min=0.001, help="Maximum clock offset in seconds")
        ],
        recovery_deadline: Annotated[
            int, typer.Option(min=10, help="Seconds from each reboot time to recovery")
        ],
        config: ConfigOption = DEFAULT_CONFIG_PATH,
        yes: Annotated[
            bool,
            typer.Option("--yes", help="Approve reboot of exactly the recorded group"),
        ] = False,
    ) -> None:
        """Apply staged RouterOS, then RouterBOOT where required, to the approved group."""
        import fcntl

        try:
            with record.with_name(f"{record.name}.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                staged = json.loads(record.read_text())
                typer.echo(f"Group {staged['group']}  RouterOS {staged['release']}")
                for name in staged["members"]:
                    typer.echo(f"  {name}")
                if not yes:
                    typer.confirm(
                        "Approve coordinated reboot of these devices, including needed RouterBOOT reboots?",
                        abort=True,
                    )
                with NetworkaClient(config) as client:
                    try:
                        result = routeros_upgrade.apply(
                            client,
                            record,
                            staged,
                            intent,
                            lead,
                            max_clock_skew,
                            recovery_deadline,
                        )
                    finally:
                        for phase, checks in staged.get("clock_checks", {}).items():
                            label = "RouterOS" if phase == "os" else "RouterBOOT"
                            for name, check in checks.items():
                                if check["verdict"] == "pass":
                                    message = f"clock offset {check['evidence']:+.3f} s"
                                else:
                                    message = check["error"]
                                typer.echo(f"{label}  {name}  {message}")
        except (NetworkToolkitError, OSError, ValueError, KeyError, TypeError) as exc:
            typer.echo(f"{exc}\nRecord: {record}", err=True)
            raise typer.Exit(2) from exc
        _finish(result, record)
