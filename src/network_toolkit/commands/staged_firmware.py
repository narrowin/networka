# SPDX-License-Identifier: Apache-2.0
"""Shared entry points for preparing and applying staged firmware."""

from __future__ import annotations

import json
from pathlib import Path
from subprocess import SubprocessError
from typing import Annotated

import typer

from network_toolkit import intent
from network_toolkit.api.cumulus_preload import MODE as SSH_ONIE
from network_toolkit.commands import CONFIG_HELP, cumulus_upgrade, routeros_upgrade
from network_toolkit.common.defaults import DEFAULT_CONFIG_PATH
from network_toolkit.exceptions import NetworkToolkitError

Config = Annotated[Path, typer.Option("--config", "-c", help=CONFIG_HELP)]
ROUTEROS_PANEL = "RouterOS"
CUMULUS_PANEL = "Cumulus"


def _cumulus_directory(record: Path) -> Path | None:
    if record.is_dir():
        return record
    if record.name == "report.json":
        data = intent.load_json(record.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            msg = "An upgrade record must be a JSON object"
            raise ValueError(msg)
        request = data.get("request", {})
        if isinstance(request, dict) and ("stage" in request or "preload" in request):
            return record.parent
    return None


def register(app: typer.Typer) -> None:
    @app.command("stage")
    def stage(
        target: Annotated[
            str,
            typer.Argument(
                help="Named inventory group; Cumulus ONIE SSH also takes a device"
            ),
        ],
        plan: Annotated[
            Path,
            typer.Argument(
                exists=True, dir_okay=False, help="Firmware plan JSON file to stage"
            ),
        ],
        record: Annotated[Path, typer.Argument(help="Upgrade record to write")],
        *,
        image: Annotated[
            Path | None,
            typer.Option(
                exists=True, dir_okay=False, help="Cumulus installer or VX disk image"
            ),
        ] = None,
        intent_file: Annotated[
            Path | None,
            typer.Option(
                "--intent",
                exists=True,
                dir_okay=False,
                help="Cumulus recovery intent file",
            ),
        ] = None,
        dispatch: Annotated[
            Path | None,
            typer.Option(
                exists=True, dir_okay=False, help="Cumulus ONIE dispatch plan to review"
            ),
        ] = None,
        config: Config = DEFAULT_CONFIG_PATH,
    ) -> None:
        """Upload and verify approved firmware while the devices are running."""
        try:
            manifest = intent.load_json(plan.read_text(encoding="utf-8"))
            if not isinstance(manifest, dict):
                msg = "A firmware plan must be a JSON object"
                raise ValueError(msg)
            if manifest.get("method") in ("onie", "vx", SSH_ONIE):
                cumulus_upgrade.stage(
                    target, plan, manifest, record, image, intent_file, dispatch, config
                )
                return
            if image is not None or intent_file is not None or dispatch is not None:
                msg = "Use --image, --intent and --dispatch with a Cumulus staging plan"
                raise ValueError(msg)
        except (
            NetworkToolkitError,
            OSError,
            SubprocessError,
            ValueError,
            KeyError,
            TypeError,
        ) as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(2) from error
        routeros_upgrade.stage(target, plan, record, config)

    @app.command("apply")
    def apply(
        record: Annotated[
            Path,
            typer.Argument(exists=True, help="Upgrade record that stage wrote"),
        ],
        *,
        lead: Annotated[
            int | None,
            typer.Option(
                min=35,
                help="Seconds allowed to register and confirm each reboot; required for RouterOS",
                rich_help_panel=ROUTEROS_PANEL,
            ),
        ] = None,
        max_clock_skew: Annotated[
            float | None,
            typer.Option(
                min=0.001,
                help="Maximum clock offset in seconds; required for RouterOS",
                rich_help_panel=ROUTEROS_PANEL,
            ),
        ] = None,
        recovery_deadline: Annotated[
            int | None,
            typer.Option(
                min=10,
                help="Seconds allowed per reboot recovery, intent window and RouterBOOT clock window; required for RouterOS",
                rich_help_panel=ROUTEROS_PANEL,
            ),
        ] = None,
        intent_file: Annotated[
            Path | None,
            typer.Option(
                "--intent",
                exists=True,
                dir_okay=False,
                help="RouterOS recovery intent file",
                rich_help_panel=ROUTEROS_PANEL,
            ),
        ] = None,
        exclude_port: Annotated[
            list[str] | None,
            typer.Option(
                metavar="DEVICE:PORT",
                help="Port that the RouterOS port comparison reads and saves but does not judge; repeatable",
                rich_help_panel=ROUTEROS_PANEL,
            ),
        ] = None,
        yes: Annotated[
            bool,
            typer.Option(
                "--yes",
                help="Approve the reboot of exactly the recorded RouterOS group",
                rich_help_panel=ROUTEROS_PANEL,
            ),
        ] = False,
        dispatch: Annotated[
            Path | None,
            typer.Option(
                exists=True,
                dir_okay=False,
                help="Cumulus ONIE dispatch plan to review or approve",
                rich_help_panel=CUMULUS_PANEL,
            ),
        ] = None,
        approve: Annotated[
            str | None,
            typer.Option(
                help="Reviewed Cumulus ONIE approval SHA-256",
                rich_help_panel=CUMULUS_PANEL,
            ),
        ] = None,
        device: Annotated[
            str | None,
            typer.Option(
                help="One device from the SSH ONIE dispatch plan",
                rich_help_panel=CUMULUS_PANEL,
            ),
        ] = None,
        receipt: Annotated[
            Path | None,
            typer.Option(
                exists=True,
                dir_okay=False,
                help="Cumulus console or validation receipt",
                rich_help_panel=CUMULUS_PANEL,
            ),
        ] = None,
        status: Annotated[
            bool, typer.Option("--status", help="Print the saved upgrade record")
        ] = False,
        config: Config = DEFAULT_CONFIG_PATH,
    ) -> None:
        """Apply staged firmware or resume verification from the upgrade record."""
        routeros_options = (
            any(
                value is not None
                for value in (
                    lead,
                    max_clock_skew,
                    recovery_deadline,
                    intent_file,
                    exclude_port,
                )
            )
            or yes
        )
        cumulus_options = any(
            value is not None for value in (dispatch, approve, device, receipt)
        )
        try:
            if status and (routeros_options or cumulus_options):
                msg = "--status reads the upgrade record without dispatch or recovery options"
                raise ValueError(msg)
            directory = _cumulus_directory(record)
            if directory is not None:
                if routeros_options:
                    msg = "Use RouterOS timing, intent, port exclusions and --yes with a RouterOS upgrade record"
                    raise ValueError(msg)
                cumulus_upgrade.apply(
                    directory,
                    config,
                    device=device,
                    approve=approve,
                    dispatch=dispatch,
                    receipt=receipt,
                    status=status,
                )
                return
            if cumulus_options:
                msg = "Use --dispatch, --approve, --device and --receipt with a Cumulus upgrade record"
                raise ValueError(msg)
            if status:
                typer.echo(
                    json.dumps(
                        intent.load_json(record.read_text(encoding="utf-8")), indent=2
                    )
                )
                return
            if lead is None or max_clock_skew is None or recovery_deadline is None:
                for option, value in (
                    ("--lead", lead),
                    ("--max-clock-skew", max_clock_skew),
                    ("--recovery-deadline", recovery_deadline),
                ):
                    if value is None:
                        msg = f"Missing option '{option}' for RouterOS apply"
                        raise ValueError(msg)
                msg = "Missing required RouterOS timing values"
                raise ValueError(msg)
        except (
            NetworkToolkitError,
            OSError,
            SubprocessError,
            ValueError,
            KeyError,
            TypeError,
        ) as error:
            typer.echo(f"{error}\nRecord: {record}", err=True)
            raise typer.Exit(2) from error
        routeros_upgrade.apply(
            record,
            lead,
            max_clock_skew,
            recovery_deadline,
            intent_file,
            exclude_port,
            config,
            yes=yes,
        )
