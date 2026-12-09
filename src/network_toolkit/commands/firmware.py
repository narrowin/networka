"""Unified firmware command module."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from network_toolkit.commands import CONFIG_HELP
from network_toolkit.common.command_helpers import CommandContext
from network_toolkit.common.defaults import DEFAULT_CONFIG_PATH
from network_toolkit.common.logging import setup_logging
from network_toolkit.common.styles import StyleName
from network_toolkit.config import load_config
from network_toolkit.exceptions import NetworkToolkitError
from network_toolkit.inventory.resolve import resolve_named_targets, select_named_target
from network_toolkit.platforms import get_platform_file_extensions
from network_toolkit.platforms.mikrotik_routeros.operations import (
    MikroTikRouterOSOperations,
)
from network_toolkit.sequence_manager import SequenceManager

ROUTEROS = "mikrotik_routeros"

# Create the firmware subapp
firmware_app = typer.Typer(
    name="firmware",
    help="Staged firmware upgrades, RouterOS downgrade and RouterBOOT upgrade",
    no_args_is_help=True,
)


@firmware_app.command("downgrade")
def downgrade(
    target_name: Annotated[str, typer.Argument(help="Device or group name")],
    firmware_file: Annotated[Path, typer.Argument(help="RouterOS .npk package file")],
    precheck_sequence: Annotated[
        str,
        typer.Option(
            "--precheck-sequence", help="Sequence to run before the firmware change"
        ),
    ] = "pre_maintenance",
    skip_precheck: Annotated[
        bool,
        typer.Option(
            "--skip-precheck", help="Skip the sequence run before the firmware change"
        ),
    ] = False,
    config_file: Annotated[
        Path, typer.Option("--config", "-c", help=CONFIG_HELP)
    ] = DEFAULT_CONFIG_PATH,
    verbose: Annotated[
        bool, typer.Option("--verbose", "-v", help="Enable verbose output")
    ] = False,
) -> None:
    """Downgrade RouterOS to an older package.

    Uploads one RouterOS .npk package to each device, runs the downgrade,
    and confirms the device runs that package version after the reboot.
    RouterOS only.
    """
    setup_logging("DEBUG" if verbose else "WARNING")
    ctx = CommandContext(config_file=config_file, verbose=verbose, output_mode=None)
    style_manager = ctx.style_manager

    try:
        if not firmware_file.exists() or not firmware_file.is_file():
            ctx.output_manager.print_text(
                style_manager.format_message(
                    f"Error: Firmware file not found: {firmware_file}",
                    StyleName.ERROR,
                )
            )
            raise typer.Exit(1)

        config = load_config(config_file)
        from network_toolkit.device import DeviceSession

        device_session = DeviceSession

        target_kind = select_named_target(config, target_name)
        if target_kind not in {"device", "group"}:
            ctx.output_manager.print_text(
                style_manager.format_message(
                    f"Error: '{target_name}' not found as device or group in configuration",
                    StyleName.ERROR,
                )
            )
            raise typer.Exit(1)

        def process_device(dev: str) -> bool:
            try:
                devices = config.devices or {}
                if dev not in devices:
                    ctx.output_manager.print_text(
                        style_manager.format_message(
                            f"Error: Device '{dev}' not found in configuration",
                            StyleName.ERROR,
                        )
                    )
                    return False

                device_config = devices[dev]
                device_type = device_config.device_type

                if device_type != ROUTEROS:
                    ctx.output_manager.print_text(
                        style_manager.format_message(
                            f"Error on {dev}: nw firmware downgrade supports "
                            f"{ROUTEROS} only; {dev} is {device_type}",
                            StyleName.ERROR,
                        )
                    )
                    return False

                supported_exts = get_platform_file_extensions(device_type)
                if firmware_file.suffix.lower() not in supported_exts:
                    ext_list = ", ".join(supported_exts)
                    ctx.output_manager.print_text(
                        style_manager.format_message(
                            f"Error: Invalid firmware file for RouterOS. "
                            f"Expected {ext_list}, got {firmware_file.suffix}",
                            StyleName.ERROR,
                        )
                    )
                    return False

                # Connect to device and perform downgrade
                with device_session(dev, config) as session:
                    platform_ops = MikroTikRouterOSOperations(session)

                    if precheck_sequence and not skip_precheck:
                        ctx.output_manager.print_text(
                            style_manager.format_message(
                                f"Running sequence '{precheck_sequence}' on {dev} before the firmware change...",
                                StyleName.INFO,
                            )
                        )
                        seq_cmds = SequenceManager(config).require(
                            precheck_sequence, dev
                        )
                        for cmd in seq_cmds:
                            session.execute_command(cmd)

                    ctx.output_manager.print_text(
                        style_manager.format_message(
                            f"Downgrading firmware on {dev} and rebooting...",
                            StyleName.WARNING,
                        )
                    )

                    ok = platform_ops.firmware_downgrade(
                        local_firmware_path=firmware_file
                    )
                    if ok:
                        ctx.output_manager.print_text(
                            style_manager.format_message(
                                f"OK Firmware downgrade confirmed after reboot: {dev}",
                                StyleName.SUCCESS,
                            )
                        )
                        return True

                    ctx.output_manager.print_text(
                        style_manager.format_message(
                            f"FAIL Firmware downgrade failed to start on {dev}",
                            StyleName.ERROR,
                        )
                    )
                    return False
            except NetworkToolkitError as e:
                ctx.output_manager.print_text(
                    style_manager.format_message(
                        f"Error on {dev}: {e.message}", StyleName.ERROR
                    )
                )
                if verbose and e.details:
                    ctx.output_manager.print_text(
                        style_manager.format_message(
                            f"Details: {e.details}", StyleName.ERROR
                        )
                    )
                return False
            except Exception as e:  # pragma: no cover
                ctx.output_manager.print_text(
                    style_manager.format_message(
                        f"Unexpected error on {dev}: {e}", StyleName.ERROR
                    )
                )
                return False

        if target_kind == "device":
            ok = process_device(target_name)
            if not ok:
                raise typer.Exit(1)
            return

        # Handle group
        members = resolve_named_targets(config, target_name).resolved_devices

        if not members:
            ctx.output_manager.print_text(
                style_manager.format_message(
                    f"Error: No devices found in group '{target_name}'",
                    StyleName.ERROR,
                )
            )
            raise typer.Exit(1)

        ctx.output_manager.print_text(
            style_manager.format_message(
                f"Starting firmware downgrade for group '{target_name}' ({len(members)} devices)",
                StyleName.INFO,
            )
        )
        failures = 0
        for dev in members:
            ok = process_device(dev)
            failures += 0 if ok else 1

        total = len(members)
        ctx.output_manager.print_text(
            style_manager.format_message("Completed:", StyleName.BOLD)
            + f" {total - failures}/{total} succeeded"
        )
        if failures:
            raise typer.Exit(1)

    except NetworkToolkitError as e:
        ctx.output_manager.print_text(
            style_manager.format_message(f"Error: {e.message}", StyleName.ERROR)
        )
        if verbose and e.details:
            ctx.output_manager.print_text(
                style_manager.format_message(f"Details: {e.details}", StyleName.ERROR)
            )
        raise typer.Exit(1) from None
    except typer.Exit:
        raise
    except Exception as e:  # pragma: no cover
        ctx.output_manager.print_text(
            style_manager.format_message(f"Unexpected error: {e}", StyleName.ERROR)
        )
        raise typer.Exit(1) from None


@firmware_app.command("bios")
def bios(
    target_name: Annotated[str, typer.Argument(help="Device or group name")],
    precheck_sequence: Annotated[
        str,
        typer.Option(
            "--precheck-sequence", help="Sequence to run before the firmware change"
        ),
    ] = "pre_maintenance",
    skip_precheck: Annotated[
        bool,
        typer.Option(
            "--skip-precheck", help="Skip the sequence run before the firmware change"
        ),
    ] = False,
    config_file: Annotated[
        Path, typer.Option("--config", "-c", help=CONFIG_HELP)
    ] = DEFAULT_CONFIG_PATH,
    verbose: Annotated[
        bool, typer.Option("--verbose", "-v", help="Enable verbose output")
    ] = False,
) -> None:
    """Upgrade RouterBOOT on RouterBOARD devices.

    Runs the RouterBOOT upgrade, reboots, and confirms the new RouterBOOT
    runs. RouterOS only.
    """
    setup_logging("DEBUG" if verbose else "WARNING")
    ctx = CommandContext(config_file=config_file, verbose=verbose, output_mode=None)
    style_manager = ctx.style_manager

    try:
        config = load_config(config_file)
        from network_toolkit.device import DeviceSession

        device_session = DeviceSession

        target_kind = select_named_target(config, target_name)
        if target_kind not in {"device", "group"}:
            ctx.output_manager.print_text(
                style_manager.format_message(
                    f"Error: '{target_name}' not found as device or group in configuration",
                    StyleName.ERROR,
                )
            )
            raise typer.Exit(1)

        def process_device(dev: str) -> bool:
            try:
                devices = config.devices or {}
                if dev not in devices:
                    ctx.output_manager.print_text(
                        style_manager.format_message(
                            f"Error: Device '{dev}' not found in configuration",
                            StyleName.ERROR,
                        )
                    )
                    return False

                device_config = devices[dev]
                device_type = device_config.device_type

                if device_type != ROUTEROS:
                    ctx.output_manager.print_text(
                        style_manager.format_message(
                            f"Error on {dev}: nw firmware bios supports "
                            f"{ROUTEROS} only; {dev} is {device_type}",
                            StyleName.ERROR,
                        )
                    )
                    return False

                # Connect to device and perform RouterBOOT upgrade
                with device_session(dev, config) as session:
                    platform_ops = MikroTikRouterOSOperations(session)

                    if precheck_sequence and not skip_precheck:
                        ctx.output_manager.print_text(
                            style_manager.format_message(
                                f"Running sequence '{precheck_sequence}' on {dev} before the firmware change...",
                                StyleName.INFO,
                            )
                        )
                        seq_cmds = SequenceManager(config).require(
                            precheck_sequence, dev
                        )
                        for cmd in seq_cmds:
                            session.execute_command(cmd)

                    ctx.output_manager.print_text(
                        style_manager.format_message(
                            f"Upgrading RouterBOOT on {dev} and rebooting...",
                            StyleName.WARNING,
                        )
                    )

                    ok = platform_ops.bios_upgrade()
                    if ok:
                        ctx.output_manager.print_text(
                            style_manager.format_message(
                                f"OK RouterBOOT upgrade confirmed after reboot: {dev}",
                                StyleName.SUCCESS,
                            )
                        )
                        return True

                    ctx.output_manager.print_text(
                        style_manager.format_message(
                            f"FAIL RouterBOOT upgrade failed to start on {dev}",
                            StyleName.ERROR,
                        )
                    )
                    return False
            except NetworkToolkitError as e:
                ctx.output_manager.print_text(
                    style_manager.format_message(
                        f"Error on {dev}: {e.message}", StyleName.ERROR
                    )
                )
                if verbose and e.details:
                    ctx.output_manager.print_text(
                        style_manager.format_message(
                            f"Details: {e.details}", StyleName.ERROR
                        )
                    )
                return False
            except Exception as e:  # pragma: no cover
                ctx.output_manager.print_text(
                    style_manager.format_message(
                        f"Unexpected error on {dev}: {e}", StyleName.ERROR
                    )
                )
                return False

        if target_kind == "device":
            ok = process_device(target_name)
            if not ok:
                raise typer.Exit(1)
            return

        # Handle group
        members = resolve_named_targets(config, target_name).resolved_devices

        if not members:
            ctx.output_manager.print_text(
                style_manager.format_message(
                    f"Error: No devices found in group '{target_name}'",
                    StyleName.ERROR,
                )
            )
            raise typer.Exit(1)

        ctx.output_manager.print_text(
            style_manager.format_message(
                f"Starting RouterBOOT upgrade for group '{target_name}' ({len(members)} devices)",
                StyleName.INFO,
            )
        )
        failures = 0
        for dev in members:
            ok = process_device(dev)
            failures += 0 if ok else 1

        total = len(members)
        ctx.output_manager.print_text(
            style_manager.format_message("Completed:", StyleName.BOLD)
            + f" {total - failures}/{total} succeeded"
        )
        if failures:
            raise typer.Exit(1)

    except NetworkToolkitError as e:
        ctx.output_manager.print_text(
            style_manager.format_message(f"Error: {e.message}", StyleName.ERROR)
        )
        if verbose and e.details:
            ctx.output_manager.print_text(
                style_manager.format_message(f"Details: {e.details}", StyleName.ERROR)
            )
        raise typer.Exit(1) from None
    except typer.Exit:
        raise
    except Exception as e:  # pragma: no cover
        ctx.output_manager.print_text(
            style_manager.format_message(f"Unexpected error: {e}", StyleName.ERROR)
        )
        raise typer.Exit(1) from None


def register(app: typer.Typer) -> None:
    """Register the unified firmware command with the main CLI app."""
    from network_toolkit.commands.staged_firmware import register as register_staged

    register_staged(firmware_app)
    app.add_typer(firmware_app, rich_help_panel="Remote Operations")
