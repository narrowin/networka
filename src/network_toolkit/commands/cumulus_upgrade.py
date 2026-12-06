# SPDX-License-Identifier: Apache-2.0
"""Cumulus image staging and ONIE handoff commands."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import typer

from network_toolkit import intent
from network_toolkit.api import cumulus_upgrade
from network_toolkit.client import NetworkaClient
from network_toolkit.common.defaults import DEFAULT_CONFIG_PATH

Config = Annotated[Path, typer.Option("--config", "-c", help="Inventory configuration")]
Directory = Annotated[
    Path, typer.Argument(help="Private directory for report.json and intent.yaml")
]


def _load[Model: cumulus_upgrade.Input](model: type[Model], path: Path) -> Model:
    return model.model_validate(intent.load_json(path.read_text()))


def _show(data: dict[str, Any]) -> None:
    typer.echo(json.dumps(data, indent=2))


def _error(error: Exception) -> typer.Exit:
    typer.echo(f"error: {error}", err=True)
    return typer.Exit(2)


def register(app: typer.Typer) -> None:
    group = typer.Typer(
        name="cumulus-upgrade",
        help="Stage Cumulus images and verify an approved ONIE console install",
        no_args_is_help=True,
    )

    @group.command("stage")
    def stage_cmd(
        directory: Directory,
        manifest: Annotated[
            Path, typer.Argument(help="JSON group and approved image and software")
        ],
        image: Annotated[Path, typer.Argument(help="Approved local image file")],
        *,
        intent_file: Annotated[
            Path | None,
            typer.Option("--intent", help="Configuration and forwarding intent file"),
        ] = None,
        config: Config = DEFAULT_CONFIG_PATH,
    ) -> None:
        """Copy and hash image bytes while preserving the running OS and boot."""
        try:
            stage = _load(cumulus_upgrade.Stage, manifest)
            if stage.method == "onie" and intent_file is None:
                msg = "--intent is required for ONIE staging"
                raise ValueError(msg)
            with (
                cumulus_upgrade.open_report(directory, create=True) as report,
                NetworkaClient(config) as client,
            ):
                verdict = cumulus_upgrade.stage_group(
                    client, report, stage, image, intent_file
                )
        except Exception as error:
            raise _error(error) from None
        _show({"verdict": verdict, "report": str(directory / "report.json")})
        raise typer.Exit(0 if verdict == "PASS" else 2)

    @group.command("plan")
    def plan_cmd(
        directory: Directory,
        dispatch: Annotated[
            Path,
            typer.Argument(help="JSON dispatch order, window and recovery evidence"),
        ],
    ) -> None:
        """Show the exact group and console handoff for explicit approval."""
        try:
            plan = _load(cumulus_upgrade.DispatchPlan, dispatch)
            with cumulus_upgrade.open_report(directory) as report:
                token, binding = cumulus_upgrade.activation_plan(report, dispatch, plan)
            _show({"approval_sha256": token, **binding})
        except Exception as error:
            raise _error(error) from None

    @group.command("apply")
    def apply_cmd(
        directory: Directory,
        dispatch: Annotated[
            Path, typer.Argument(help="The reviewed JSON dispatch plan")
        ],
        *,
        approve: Annotated[
            str, typer.Option(help="Exact approval SHA-256 printed by plan")
        ],
        config: Config = DEFAULT_CONFIG_PATH,
    ) -> None:
        """Recheck every staged device and grant a single ONIE console handoff."""
        try:
            plan = _load(cumulus_upgrade.DispatchPlan, dispatch)
            with (
                cumulus_upgrade.open_report(directory) as report,
                NetworkaClient(config) as client,
            ):
                cumulus_upgrade.approve(client, report, dispatch, plan, approve)
                _show(
                    {"activation": report.data["activation"], **report.data["approval"]}
                )
        except Exception as error:
            raise _error(error) from None

    @group.command("verify")
    def verify_cmd(
        directory: Directory,
        receipt: Annotated[
            Path,
            typer.Argument(help="JSON per-device dispatch evidence and console logs"),
        ],
        *,
        config: Config = DEFAULT_CONFIG_PATH,
    ) -> None:
        """Record console evidence and check management, software and forwarding."""
        try:
            evidence = _load(cumulus_upgrade.Receipt, receipt)
            with (
                cumulus_upgrade.open_report(directory) as report,
                NetworkaClient(config) as client,
            ):
                verdict = cumulus_upgrade.verify(client, report, receipt, evidence)
        except Exception as error:
            raise _error(error) from None
        _show({"verdict": verdict, "report": str(directory / "report.json")})
        raise typer.Exit({"PASS": 0, "FAIL": 1, "ERROR": 2}[verdict])

    @group.command("status")
    def status_cmd(directory: Directory) -> None:
        """Read the durable group and per-device report."""
        try:
            with cumulus_upgrade.open_report(directory) as report:
                _show(report.data)
        except Exception as error:
            raise _error(error) from None

    app.add_typer(group, rich_help_panel="Remote Operations")
