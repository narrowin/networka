"""Sync SSH config to YAML inventory."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer
import yaml
from pydantic import ValidationError

from network_toolkit.common.logging import setup_logging
from network_toolkit.config import (
    SSH_CONFIG_DEVICES_KEY,
    GeneralConfig,
    resolve_config_dir,
)
from network_toolkit.exceptions import ConfigurationError, NetworkToolkitError
from network_toolkit.inventory.ssh_config import (
    DEFAULT_USER_CONFIG,
    SSHConfigOptions,
    SSHHost,
    enumerate_ssh_hosts,
    parse_ssh_config,
)

# The devices this command manages are listed under SSH_CONFIG_DEVICES_KEY
# beside `devices:`, so every device entry holds only device keys.
HEADER = (
    "# Written by 'nw sync ssh-config'. Each run sets host, ssh_config_host, user\n"
    f"# and port of the devices in {SSH_CONFIG_DEVICES_KEY} from the SSH config and\n"
    "# keeps every other field. OpenSSH reaches a device through its\n"
    "# ssh_config_host, so its route and key come from the SSH config; host is the\n"
    "# address every other caller dials.\n"
)

# Default paths
DEFAULT_SSH_CONFIG = Path("~/.ssh/config")
DEFAULT_OUTPUT_FILE = "devices/ssh-hosts.yml"

# Create a sub-app for sync commands
sync_app = typer.Typer(
    name="sync",
    help="Sync inventory from external sources",
    no_args_is_help=True,
)


def _load_existing_inventory(path: Path) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """Return the devices of an earlier sync and the names it manages.

    Raises:
        ConfigurationError: If the file cannot be read, is not valid YAML, or
            holds anything other than a devices mapping and the managed names.
    """
    if not path.exists():
        return {}, set()

    try:
        content = path.read_text(encoding="utf-8")
    except PermissionError as e:
        msg = f"Permission denied reading inventory file: {path}"
        raise ConfigurationError(
            msg,
            details={"path": str(path)},
        ) from e
    except OSError as e:
        msg = f"Failed to read inventory file: {path}"
        raise ConfigurationError(
            msg,
            details={"path": str(path), "error": str(e)},
        ) from e

    try:
        data = yaml.safe_load(content)
    except yaml.YAMLError as e:
        msg = f"Invalid YAML in inventory file: {path}"
        raise ConfigurationError(
            msg,
            details={"path": str(path), "error": str(e)},
        ) from e

    if data is None:
        return {}, set()
    if not isinstance(data, dict):
        msg = f"Inventory file must contain a YAML mapping, got {type(data).__name__}"
        raise ConfigurationError(
            msg,
            details={"path": str(path)},
        )

    unknown = sorted(
        str(key) for key in data if key not in {"devices", SSH_CONFIG_DEVICES_KEY}
    )
    if unknown:
        msg = (
            f"{path} has keys other than devices and {SSH_CONFIG_DEVICES_KEY}: "
            f"{', '.join(unknown)}. Move the file away or choose another --output."
        )
        raise ConfigurationError(msg, details={"path": str(path), "keys": unknown})

    devices = data.get("devices") or {}
    if not isinstance(devices, dict) or not all(
        isinstance(entry, dict) for entry in devices.values()
    ):
        msg = f"devices in {path} must map each device name to its settings"
        raise ConfigurationError(msg, details={"path": str(path)})

    synced = data.get(SSH_CONFIG_DEVICES_KEY) or []
    if not isinstance(synced, list) or not all(isinstance(n, str) for n in synced):
        msg = f"{SSH_CONFIG_DEVICES_KEY} in {path} must be a list of device names"
        raise ConfigurationError(msg, details={"path": str(path)})

    return devices, set(synced)


def _write_inventory(
    path: Path, devices: dict[str, dict[str, Any]], synced: set[str]
) -> None:
    """Write the devices and, beside them, the names this command manages."""
    content = {
        "devices": devices,
        SSH_CONFIG_DEVICES_KEY: [name for name in devices if name in synced],
    }
    body = yaml.safe_dump(
        content, default_flow_style=False, sort_keys=False, allow_unicode=True
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HEADER + body, encoding="utf-8")


def _apply_ssh_fields(
    entry: dict[str, Any], ssh_host: SSHHost, *, write_ssh_config_host: bool
) -> list[str]:
    """Set the fields this command owns and return what changed."""
    changes: list[str] = []
    for key, value in (
        ("host", ssh_host.hostname),
        ("ssh_config_host", ssh_host.name if write_ssh_config_host else None),
        ("user", ssh_host.user),
        ("port", ssh_host.port),
    ):
        if value is None:
            if key in entry:
                del entry[key]
                changes.append(f"{key} (removed)")
        elif entry.get(key) != value:
            entry[key] = value
            changes.append(key)
    return changes


def _names_openssh_reads() -> set[str]:
    """The entry names a later connection can resolve.

    A connection passes no file to `ssh`, so OpenSSH reads the user's own
    configuration and the files it includes. A name stated anywhere else, a
    standalone file this command was pointed at, resolves to nothing at connect
    time, and such a device carries its address alone.
    """
    try:
        return set(enumerate_ssh_hosts(DEFAULT_USER_CONFIG.expanduser()))
    except ConfigurationError:
        return set()


def _reads_ssh_config(config_dir: Path) -> bool:
    """Whether the configuration in this directory lets OpenSSH read the SSH config.

    Without a readable `config.yml`, the default of the model holds.
    """
    path = config_dir / "config.yml"
    if not path.is_file():
        return GeneralConfig().ssh_config_file
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        general = data.get("general") or {} if isinstance(data, dict) else {}
        return GeneralConfig.model_validate(general).ssh_config_file
    except OSError, yaml.YAMLError, ValidationError:
        # A configuration Networka cannot read is reported by every other
        # command; this one only decides whether to write the name.
        return GeneralConfig().ssh_config_file


@sync_app.command("ssh-config")
def sync_ssh_config(
    ssh_config_path: Annotated[
        Path | None,
        typer.Argument(
            help="Path to SSH config file (default: ~/.ssh/config)",
        ),
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            help="Output YAML inventory file (default: <config>/devices/ssh-hosts.yml)",
        ),
    ] = None,
    config: Annotated[
        Path | None,
        typer.Option(
            "--config",
            "-c",
            help=(
                "Configuration directory whose config.yml applies and whose "
                "devices/ holds the default output (default: NW_CONFIG_DIR, "
                "then config/, then the OS default)"
            ),
        ),
    ] = None,
    default_device_type: Annotated[
        str,
        typer.Option(
            "--default-device-type",
            help="Default device_type for new hosts",
        ),
    ] = "generic",
    include: Annotated[
        list[str] | None,
        typer.Option(
            "--include",
            help="Include hosts matching pattern (can repeat)",
        ),
    ] = None,
    exclude: Annotated[
        list[str] | None,
        typer.Option(
            "--exclude",
            help="Exclude hosts matching pattern (can repeat)",
        ),
    ] = None,
    prune: Annotated[
        bool,
        typer.Option(
            "--prune",
            help="Remove hosts no longer in SSH config",
        ),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Show changes without writing",
        ),
    ] = False,
    verbose: Annotated[
        bool,
        typer.Option(
            "--verbose",
            "-v",
            help="Enable verbose output",
        ),
    ] = False,
) -> None:
    """Sync devices from SSH config to YAML inventory.

    First run creates the file. Subsequent runs:

    - Add new hosts from SSH config

    - Update host, ssh_config_host, user and port if changed in SSH config

    - Preserve manual edits (device_type, tags, description, etc.)

    - Optionally prune hosts removed from SSH config (--prune)

    Examples:

        nw sync ssh-config                    # Use defaults

        nw sync ssh-config --dry-run          # Preview changes

        nw sync ssh-config ~/.ssh/config.d/routers --output routers.yml
    """
    setup_logging("DEBUG" if verbose else "WARNING")

    # Apply defaults
    resolved_ssh_config = (
        ssh_config_path.expanduser()
        if ssh_config_path
        else DEFAULT_SSH_CONFIG.expanduser()
    )
    try:
        # Without --config, an output file in a devices/ folder belongs to the
        # configuration directory that holds the folder.
        if config is None and output is not None and output.parent.name == "devices":
            config_dir = output.expanduser().parent.parent
        else:
            config_dir = resolve_config_dir(config)
    except NetworkToolkitError as exc:
        typer.echo(f"Error: {exc.message}", err=True)
        raise typer.Exit(1) from None
    resolved_output = (
        output.expanduser() if output else config_dir / DEFAULT_OUTPUT_FILE
    )

    # Validate SSH config exists
    if not resolved_ssh_config.exists():
        msg = f"SSH config file not found: {resolved_ssh_config}"
        raise typer.BadParameter(msg)

    options = SSHConfigOptions(
        path=resolved_ssh_config,
        default_device_type=default_device_type,
        include_patterns=include,
        exclude_patterns=exclude,
    )

    try:
        ssh_hosts = parse_ssh_config(options)
        devices, synced = _load_existing_inventory(resolved_output)
    except NetworkToolkitError as exc:
        typer.echo(f"Error: {exc.message}", err=True)
        raise typer.Exit(1) from None

    # Track changes
    added: list[str] = []
    updated: list[tuple[str, list[str]]] = []
    removed: list[str] = []
    unchanged: list[str] = []

    # Without the SSH config OpenSSH cannot resolve an entry name, so the
    # devices carry the address alone.
    writes_ssh_config_host = _reads_ssh_config(config_dir)
    if not writes_ssh_config_host:
        typer.echo(
            "Warning: general.ssh_config_file is false, so OpenSSH ignores the SSH "
            "config. Writing addresses without ssh_config_host, which leaves every "
            "route of the SSH config, jump hosts included, unused.",
            err=True,
        )
    readable = _names_openssh_reads() if writes_ssh_config_host else set()
    if writes_ssh_config_host and (unreadable := ssh_hosts.keys() - readable):
        typer.echo(
            f"Warning: {DEFAULT_USER_CONFIG} does not read "
            f"{len(unreadable)} of {len(ssh_hosts)} entries, so `ssh` resolves "
            "none of those names. Those devices carry the address alone, which "
            "leaves the route of the SSH config, a jump host included, unused.",
            err=True,
        )

    for name, ssh_host in ssh_hosts.items():
        writes_name = writes_ssh_config_host and name in readable
        current = devices.get(name)
        if current is None:
            new_entry: dict[str, Any] = {
                "host": ssh_host.hostname,
                "device_type": default_device_type,
            }
            _apply_ssh_fields(new_entry, ssh_host, write_ssh_config_host=writes_name)
            devices[name] = new_entry
            synced.add(name)
            added.append(name)
        elif name not in synced:
            # Written by hand: never touch it.
            unchanged.append(name)
        elif changes := _apply_ssh_fields(
            current, ssh_host, write_ssh_config_host=writes_name
        ):
            # Every other field, such as device_type or tags, stays as edited.
            updated.append((name, changes))
        else:
            unchanged.append(name)

    if prune:
        for name in [n for n in devices if n in synced and n not in ssh_hosts]:
            del devices[name]
            removed.append(name)

    # Report changes
    prefix = "[DRY RUN] " if dry_run else ""
    if added:
        suffix = "..." if len(added) > 5 else ""
        typer.echo(f"{prefix}Added {len(added)} hosts: {', '.join(added[:5])}{suffix}")
    if updated:
        names = [n for n, _ in updated[:5]]
        typer.echo(f"{prefix}Updated {len(updated)} hosts: {', '.join(names)}")
    if removed:
        suffix = "..." if len(removed) > 5 else ""
        typer.echo(
            f"{prefix}Removed {len(removed)} hosts: {', '.join(removed[:5])}{suffix}"
        )
    if not added and not updated and not removed:
        typer.echo(f"{prefix}No changes ({len(unchanged)} hosts unchanged)")

    if dry_run:
        typer.echo("[DRY RUN] No changes written")
        return
    try:
        _write_inventory(resolved_output, devices, synced)
    except OSError as exc:
        typer.echo(f"Error: Cannot write {resolved_output}: {exc}", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"Wrote {len(devices)} devices to {resolved_output}")


# Register function to be called by cli.py
def register(app: typer.Typer) -> None:
    app.add_typer(sync_app, rich_help_panel="Info & Configuration")
