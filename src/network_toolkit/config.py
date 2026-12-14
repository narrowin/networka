# SPDX-FileCopyrightText: 2025-present narrowin <info@narrowin.com>
#
# SPDX-License-Identifier: Apache-2.0
"""Configuration management for Networka."""

from __future__ import annotations

import csv
import logging
import os
from pathlib import Path
from typing import Any, cast

import yaml
from dotenv import load_dotenv
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationError,
    field_validator,
    model_validator,
)

from network_toolkit.common.defaults import (
    DEFAULT_CONFIG_PATH,
    SSH_PORT_MAX,
    SSH_PORT_MIN,
)
from network_toolkit.common.paths import default_output_root
from network_toolkit.common.versions import version_key

# from network_toolkit.common.paths import default_modular_config_dir
from network_toolkit.credentials import (
    ConnectionParameterBuilder,
    EnvironmentCredentialManager,
)
from network_toolkit.exceptions import (
    ConfigurationError,
    MissingCredentialError,
    NetworkToolkitError,
)
from network_toolkit.introspection import ConfigHistory, FieldHistory, LoaderType
from network_toolkit.inventory.catalog import InventoryCatalog, set_inventory_catalog
from network_toolkit.inventory.nornir_simple import compile_nornir_simple_inventory
from network_toolkit.runtime import get_runtime_settings

logger = logging.getLogger(__name__)


class ConfigHistoryMixin:
    """Mixin providing config history tracking methods.

    This mixin provides a consistent interface for recording and querying
    field history across GeneralConfig, DeviceConfig, and DeviceGroup classes.
    Classes using this mixin must define a _history: ConfigHistory attribute.
    """

    _history: ConfigHistory

    def record_field(
        self,
        field_name: str,
        value: Any,
        loader: LoaderType,
        identifier: str | None = None,
        line_number: int | None = None,
    ) -> None:
        """Record a field value in history."""
        self._history.record_field(field_name, value, loader, identifier, line_number)

    def get_field_history(self, field_name: str) -> list[FieldHistory]:
        """Get the history for a specific field."""
        return self._history.get_history(field_name)

    def get_field_source(self, field_name: str) -> FieldHistory | None:
        """Get the current source for a specific field."""
        return self._history.get_current(field_name)


def _resolve_fallback_config_path(original_hint: Path | None = None) -> Path | None:
    """Best-effort fallback discovery for a modular config directory.

    Order:
    1) NW_CONFIG_DIR environment variable, if it exists
    2) Search upwards from current working directory for a folder named 'config'
    3) If an original hint is provided, search upwards from that location as well

    Returns a Path to a directory if found, otherwise None.
    """
    # 1) Explicit environment override
    env_dir = os.environ.get("NW_CONFIG_DIR")
    if env_dir:
        p = Path(env_dir)
        if p.exists() and p.is_dir():
            return p

    def search_up(start: Path) -> Path | None:
        cur = start
        seen = 0
        while True:
            candidate = cur / "config"
            if candidate.exists() and candidate.is_dir():
                return candidate
            if cur.parent == cur or seen > 12:  # avoid deep walks
                return None
            cur = cur.parent
            seen += 1

    # 2) From CWD
    cwd_found = search_up(Path.cwd())
    if cwd_found is not None:
        return cwd_found

    # 3) From original hint
    if original_hint is not None:
        try:
            hint_found = search_up(original_hint.resolve())
        except Exception:
            hint_found = None
        if hint_found is not None:
            return hint_found

    return None


def load_dotenv_files(config_path: Path | None = None) -> None:
    """
    Load environment variables from .env files.

    Precedence order (highest to lowest):
    1. Environment variables already set (highest priority)
    2. .env in config directory (if config_path provided)
    3. .env in current working directory (lowest priority)

    Parameters
    ----------
    config_path : Path | None
        Path to the configuration file (used to locate adjacent .env file)
    """
    # Store any existing NW_* environment variables to preserve their precedence
    # These are the "real" environment variables that should have highest priority
    original_nw_vars = {k: v for k, v in os.environ.items() if k.startswith("NW_")}

    # Load .env from current working directory first (lowest priority)
    try:
        cwd_env = Path.cwd() / ".env"
        if cwd_env.exists():
            logger.debug(f"Loading .env from current directory: {cwd_env.resolve()}")
            load_dotenv(cwd_env, override=False)

        # Load .env from config directory (if config_path provided)
        if config_path:
            config_dir = config_path.parent if config_path.is_file() else config_path
            config_env = config_dir / ".env"
            if config_env.exists():
                logger.debug(
                    f"Loading .env from config directory: {config_env.resolve()}"
                )
                # This will override any values loaded from cwd .env
                load_dotenv(config_env, override=True)
    except OSError as exc:
        msg = f"Cannot read .env file: {exc}"
        raise ConfigurationError(msg) from exc

    # Finally, restore any environment variables that existed BEFORE we started loading .env files
    # This ensures that environment variables set by the user have the highest precedence
    for key, value in original_nw_vars.items():
        os.environ[key] = value


def _omit_openssh_schema_default(schema: dict[str, Any]) -> None:
    """These model defaults apply only to callers that require a concrete value."""
    schema.pop("default", None)


class GeneralConfig(ConfigHistoryMixin, BaseModel):
    """General configuration settings."""

    # Keep passwords out of validation errors.
    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")

    # Private: configuration history for introspection
    _history: ConfigHistory = PrivateAttr(default_factory=ConfigHistory)

    # Directory paths
    backup_dir: str = Field(
        default_factory=lambda: str(default_output_root() / "backups")
    )
    results_dir: str = Field(
        default_factory=lambda: str(default_output_root() / "results")
    )

    # Default connection settings (credentials now come from environment variables)
    transport: str = "system"
    port: int = Field(
        default=22,
        ge=SSH_PORT_MIN,
        le=SSH_PORT_MAX,
        description="Default port for devices. When omitted, OpenSSH chooses its port.",
        json_schema_extra=_omit_openssh_schema_default,
    )
    timeout: int = 30
    ssh_config_file: bool = True
    ssh_strict_host_key_checking: bool = Field(
        default=False,
        description="Require a trusted host key when true. When omitted, OpenSSH chooses its policy.",
        json_schema_extra=_omit_openssh_schema_default,
    )
    ssh_known_hosts_file: str | None = None  # Unset uses the SSH client's default

    # Connection retry settings
    connection_retries: int = 3
    retry_delay: int = 5

    # File transfer settings
    verify_checksums: bool = True

    # Command execution settings
    command_timeout: int = 60
    enable_logging: bool = True
    log_level: str = "WARNING"

    # Results storage configuration
    store_results: bool = False
    results_format: str = "txt"
    results_include_timestamp: bool = True
    results_include_command: bool = True

    # Output formatting configuration
    output_mode: str = "default"

    @property
    def default_user(self) -> str:
        """Get default username from environment variable."""
        user = EnvironmentCredentialManager.get_default("user")
        if not user:
            msg = "Default username not found in environment. Please set NW_USER_DEFAULT environment variable."
            raise MissingCredentialError(msg)
        return user

    @property
    def default_password(self) -> str:
        """Get default password from environment variable."""
        password = EnvironmentCredentialManager.get_default("password")
        if not password:
            msg = "Default password not found in environment. Please set NW_PASSWORD_DEFAULT environment variable."
            raise MissingCredentialError(msg)
        return password

    @field_validator("results_format")
    @classmethod
    def validate_results_format(cls, v: str) -> str:
        """Validate results format is supported."""
        if v.lower() not in ["txt", "json", "yaml"]:
            msg = "results_format must be one of: txt, json, yaml"
            raise ValueError(msg)
        return v.lower()

    @field_validator("transport")
    @classmethod
    def validate_transport(cls, v: str) -> str:
        """Validate transport is supported."""
        valid_transports = [
            "system",
            "paramiko",
            "ssh2",
            "telnet",
            "asyncssh",
            "asynctelnet",
        ]
        if v.lower() not in valid_transports:
            msg = f"transport must be one of: {', '.join(valid_transports)}"
            raise ValueError(msg)
        return v.lower()

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        """Validate log level is supported."""
        if v.upper() not in ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]:
            msg = "log_level must be one of: DEBUG, INFO, WARNING, ERROR, CRITICAL"
            raise ValueError(msg)
        return v.upper()

    @field_validator("output_mode")
    @classmethod
    def validate_output_mode(cls, v: str) -> str:
        """Validate output mode is supported."""
        if v.lower() not in ["default", "light", "dark", "no-color", "raw", "json"]:
            msg = (
                "output_mode must be one of: default, light, dark, no-color, raw, json"
            )
            raise ValueError(msg)
        return v.lower()

    @field_validator("ssh_strict_host_key_checking")
    @classmethod
    def validate_ssh_strict_host_key_checking(cls, v: Any) -> bool:
        """Validate SSH strict host key checking setting."""
        if not isinstance(v, bool):
            msg = "ssh_strict_host_key_checking must be a boolean"
            raise ValueError(msg)
        return v


class DeviceOverrides(BaseModel):
    """Device-specific configuration overrides."""

    # Keep passwords out of validation errors.
    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")

    user: str | None = None
    password: str | None = None
    port: int | None = Field(default=None, ge=SSH_PORT_MIN, le=SSH_PORT_MAX)
    timeout: int | None = None
    transport: str | None = None
    command_timeout: int | None = None


# Device type is intentionally a free-form string at config load time.
# Validation of supported values occurs at runtime where appropriate.
SupportedDeviceType = str


class DeviceConfig(ConfigHistoryMixin, BaseModel):
    """Configuration for a single network device.

    Attributes
    ----------
    device_type : SupportedDeviceType
        Network driver type for connection establishment and command execution.
        Determines which Scrapli platform definition to use for network operations.
        Examples: 'mikrotik_routeros', 'cisco_iosxe', 'juniper_junos'

    platform : str | None
        Optional free-form label, such as the hardware architecture
        ('x86_64', 'arm', 'mipsbe'). `nw info` shows it, falling back to
        device_type; no operation reads it.
    """

    # Keep passwords out of validation errors.
    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")

    # Private: configuration history for introspection
    _history: ConfigHistory = PrivateAttr(default_factory=ConfigHistory)

    # Empty until a lab test fills it from the containerlab lab.
    host: str = ""
    # The device's entry in the user's SSH config. OpenSSH resolves its
    # address, key and route, jump host included, so `nw` hands this name to
    # `ssh` instead of `host` whenever that config states the entry.
    ssh_config_host: str | None = Field(
        default=None,
        description=(
            "Entry name in ~/.ssh/config. OpenSSH resolves the device's "
            "address, key and route, a jump host included, from that entry. "
            "Used where the user's SSH config states the name; the host "
            "address is dialled everywhere else."
        ),
    )
    description: str | None = None
    device_type: SupportedDeviceType = (
        "mikrotik_routeros"  # Default to most common type
    )
    model: str | None = None
    platform: str | None = None
    location: str | None = None
    user: str | None = None
    password: str | None = None
    port: int | None = Field(default=None, ge=SSH_PORT_MIN, le=SSH_PORT_MAX)
    tags: list[str] | None = None
    overrides: DeviceOverrides | None = None
    command_sequences: dict[str, list[str]] | None = None

    # Private: where this device was loaded from
    _source_path: Path | None = PrivateAttr(default=None)
    _inventory_source_id: str | None = PrivateAttr(default=None)

    @field_validator("ssh_config_host")
    @classmethod
    def validate_ssh_config_host(cls, v: str | None) -> str | None:
        """Refuse a name OpenSSH cannot take as a destination."""
        if v is None:
            return v
        if not v or v.split() != [v]:
            msg = "ssh_config_host must be one SSH config entry name"
            raise ValueError(msg)
        return v

    def set_source_path(self, path: Path) -> None:
        """Set the source path where this device was defined."""
        self._source_path = path

    def set_inventory_source_id(self, source_id: str) -> None:
        """Set the inventory source id for this device."""
        self._inventory_source_id = source_id


class GroupCredentials(BaseModel):
    """Group-level credential configuration."""

    # Keep passwords out of validation errors.
    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")

    user: str | None = None
    password: str | None = None


class DeviceGroup(ConfigHistoryMixin, BaseModel):
    """Configuration for a device group."""

    # Keep passwords out of validation errors.
    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")

    # Private: configuration history for introspection
    _history: ConfigHistory = PrivateAttr(default_factory=ConfigHistory)

    description: str = ""
    members: list[str] | None = None
    match_tags: list[str] | None = None
    credentials: GroupCredentials | None = None

    # Private: where this group was loaded from
    _source_path: Path | None = PrivateAttr(default=None)
    _inventory_source_id: str | None = PrivateAttr(default=None)

    def set_source_path(self, path: Path) -> None:
        """Set the source path where this group was defined."""
        self._source_path = path

    def set_inventory_source_id(self, source_id: str) -> None:
        """Set the inventory source id for this group."""
        self._inventory_source_id = source_id


class VendorPlatformConfig(BaseModel):
    """Configuration for vendor platform support."""

    model_config = ConfigDict(extra="forbid")

    description: str
    sequence_path: str
    default_files: list[str] = ["common.yml"]


class VendorSequence(BaseModel):
    """Vendor-specific command sequence definition."""

    model_config = ConfigDict(extra="forbid")

    description: str
    category: str | None = None
    timeout: int | None = None
    device_types: list[str] | None = None
    commands: list[str]
    commands_by_version: dict[str, list[str]] = Field(default_factory=dict)

    # Private: where this vendor sequence was loaded from
    _source_path: Path | None = PrivateAttr(default=None)

    @model_validator(mode="after")
    def validate_commands_by_version(self) -> VendorSequence:
        if not self.commands_by_version:
            return self
        if not self.commands or any(
            not commands for commands in self.commands_by_version.values()
        ):
            msg = (
                "Versioned sequences need nonempty default and versioned command lists"
            )
            raise ValueError(msg)
        versions = {version_key(version) for version in self.commands_by_version}
        if len(versions) != len(self.commands_by_version):
            msg = "Minimum software versions must be distinct"
            raise ValueError(msg)
        return self

    def set_source_path(self, path: Path) -> None:
        """Set the source path where this vendor sequence was defined."""
        self._source_path = path


class CommandSequenceGroup(BaseModel):
    """Command sequence group definition."""

    description: str
    match_tags: list[str]


class NetworkConfig(BaseModel):
    """Complete Networka configuration."""

    # Keep passwords out of validation errors.
    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")

    general: GeneralConfig = Field(default_factory=GeneralConfig)
    devices: dict[str, DeviceConfig] | None = None
    device_groups: dict[str, DeviceGroup] | None = None
    command_sequence_groups: dict[str, CommandSequenceGroup] | None = None

    # Multi-vendor support
    vendor_platforms: dict[str, VendorPlatformConfig] | None = None
    vendor_sequences: dict[str, dict[str, VendorSequence]] | None = None
    global_command_sequences: dict[str, VendorSequence] | None = None

    # Private: track where this config was loaded from (for sequence resolution)
    _config_source_dir: Path | None = PrivateAttr(default=None)
    _inventory_catalog: InventoryCatalog | None = PrivateAttr(default=None)

    # Helper: device source path accessor (non-schema, uses PrivateAttr on DeviceConfig)
    def get_device_source_path(self, device_name: str) -> Path | None:
        dev = self.devices.get(device_name) if self.devices else None
        if dev is None:
            return None
        return getattr(dev, "_source_path", None)

    def get_device_sequence_source_path(self, device_name: str) -> Path | None:
        """Return the source of the device's command_sequences field."""
        device = (self.devices or {}).get(device_name)
        if device is None:
            return None
        source = device.get_field_source("command_sequences")
        if source and source.identifier:
            return Path(source.identifier)
        return device._source_path

    def get_device_inventory_source_id(self, device_name: str) -> str | None:
        dev = self.devices.get(device_name) if self.devices else None
        if dev is None:
            return None
        return getattr(dev, "_inventory_source_id", None)

    # Helper: group source path accessor (non-schema, uses PrivateAttr on DeviceGroup)
    def get_group_source_path(self, group_name: str) -> Path | None:
        grp = self.device_groups.get(group_name) if self.device_groups else None
        if grp is None:
            return None
        return getattr(grp, "_source_path", None)

    def get_group_inventory_source_id(self, group_name: str) -> str | None:
        grp = self.device_groups.get(group_name) if self.device_groups else None
        if grp is None:
            return None
        return getattr(grp, "_inventory_source_id", None)

    # Helper: global sequence source path accessor (non-schema, uses PrivateAttr on CommandSequence)

    def get_device_connection_params(
        self,
        device_name: str,
        username_override: str | None = None,
        password_override: str | None = None,
        *,
        ssh_auth: str | None = None,
    ) -> dict[str, Any]:
        """
        Get connection parameters for a device using the builder pattern.

        Parameters
        ----------
        device_name : str
            Name of the device to get parameters for
        username_override : str | None
            Override username (takes precedence over all other sources)
        password_override : str | None
            Override password (takes precedence over all other sources)
        ssh_auth : str | None
            OpenSSH authentication mode, or "auto" to use the selected backend

        Returns
        -------
        dict[str, Any]
            Connection parameters dictionary

        Raises
        ------
        ValueError
            If device is not found in configuration
        """
        builder = ConnectionParameterBuilder(self)
        return builder.build_parameters(
            device_name, username_override, password_override, ssh_auth=ssh_auth
        )

    def get_group_members(self, group_name: str) -> list[str]:
        """Get list of device names in a group."""
        if not self.device_groups or group_name not in self.device_groups:
            msg = f"Device group '{group_name}' not found in configuration"
            raise NetworkToolkitError(msg, details={"group": group_name})

        group = self.device_groups[group_name]
        members: list[str] = []

        # Direct members
        if group.members:
            members.extend(
                [m for m in group.members if self.devices and m in self.devices]
            )

        # Tag-based members
        if group.match_tags and self.devices:
            for device_name, device in self.devices.items():
                if device.tags and all(tag in device.tags for tag in group.match_tags):
                    if device_name not in members:
                        members.append(device_name)

        return members

    def resolve_sequence_commands(
        self, sequence_name: str, device_name: str
    ) -> list[str] | None:
        """
        Resolve sequence commands for a specific device.

        This method delegates to SequenceManager for actual resolution logic,
        which considers device-specific, vendor-specific, and global sequences.

        Parameters
        ----------
        sequence_name : str
            Name of the sequence to resolve
        device_name : str
            Name of the device for vendor-specific resolution

        Returns
        -------
        list[str] | None
            List of commands if sequence found, None otherwise
        """
        from network_toolkit.sequence_manager import SequenceManager

        sm = SequenceManager(self)
        return sm.resolve(sequence_name, device_name)

    def get_device_groups(self, device_name: str) -> list[str]:
        """
        Get all groups that a device belongs to.

        Parameters
        ----------
        device_name : str
            Name of the device

        Returns
        -------
        list[str]
            List of group names the device belongs to
        """
        device_groups: list[str] = []
        if not self.device_groups or not self.devices:
            return device_groups

        device = self.devices.get(device_name) if self.devices else None
        if not device:
            return device_groups

        for group_name, group_config in (self.device_groups or {}).items():
            # Check explicit membership
            if group_config.members and device_name in group_config.members:
                device_groups.append(group_name)
                continue

            # Check tag-based membership
            if (
                group_config.match_tags
                and device.tags
                and all(tag in device.tags for tag in group_config.match_tags)
            ):
                device_groups.append(group_name)

        return device_groups

    def get_group_credentials(self, device_name: str) -> tuple[str | None, str | None]:
        """
        Get group-level credentials for a device using the environment manager.

        Checks all groups the device belongs to and returns the first
        group credentials found, prioritizing by group order.

        Parameters
        ----------
        device_name : str
            Name of the device

        Returns
        -------
        tuple[str | None, str | None]
            Tuple of (username, password) from group credentials, or (None, None)
        """
        device_groups = self.get_device_groups(device_name)

        for group_name in device_groups:
            group = self.device_groups.get(group_name) if self.device_groups else None
            if group and group.credentials:
                # Check for explicit credentials in group config
                if group.credentials.user or group.credentials.password:
                    return (group.credentials.user, group.credentials.password)

                # Check for environment variables for this group
                group_user = EnvironmentCredentialManager.get_group_specific(
                    group_name, "user"
                )
                group_password = EnvironmentCredentialManager.get_group_specific(
                    group_name, "password"
                )
                if group_user or group_password:
                    return (group_user, group_password)

        return (None, None)


# CSV/Discovery/Merge helpers


def _load_csv_devices(
    csv_path: Path, device_defaults: dict[str, Any] | None = None
) -> dict[str, DeviceConfig]:
    """
    Load device configurations from CSV file.

    Expected CSV headers: name,host,device_type,description,platform,model,location,tags
    Tags should be semicolon-separated in a single column.
    """
    devices: dict[str, DeviceConfig] = {}
    defaults = device_defaults or {}

    try:
        with csv_path.open("r", encoding="utf-8") as f:
            reader = csv.DictReader(f)

            for row in reader:
                name = row.get("name", "").strip()
                if not name:
                    continue

                # Parse tags from semicolon-separated string
                tags_str = row.get("tags", "").strip()
                tags = (
                    [tag.strip() for tag in tags_str.split(";") if tag.strip()]
                    if tags_str
                    else None
                )

                device_type = (row.get("device_type") or "").strip()

                device_config = DeviceConfig(
                    host=row.get("host", "").strip(),
                    device_type=device_type or defaults.get("device_type", "linux"),
                    description=row.get("description", "").strip() or None,
                    platform=row.get("platform", "").strip() or None,
                    model=row.get("model", "").strip() or None,
                    location=row.get("location", "").strip() or None,
                    tags=tags,
                )
                if not device_type and "device_type" not in defaults:
                    # Preserve the CSV fallback and distinguish it from a declared platform.
                    device_config.model_fields_set.discard("device_type")

                devices[name] = device_config

        logger.debug(f"Loaded {len(devices)} devices from CSV: {csv_path}")
        return devices

    except Exception as e:  # pragma: no cover - robustness
        logger.warning(f"Failed to load devices from CSV {csv_path}: {e}")
        return {}


def _load_csv_groups(csv_path: Path) -> dict[str, DeviceGroup]:
    """
    Load device group configurations from CSV file.

    Expected CSV headers: name,description,members,match_tags
    Members and match_tags should be semicolon-separated.
    """
    groups: dict[str, DeviceGroup] = {}

    try:
        with csv_path.open("r", encoding="utf-8") as f:
            reader = csv.DictReader(f)

            for row in reader:
                name = row.get("name", "").strip()
                if not name:
                    continue

                # Parse members from semicolon-separated string
                members_str = row.get("members", "").strip()
                members = (
                    [m.strip() for m in members_str.split(";") if m.strip()]
                    if members_str
                    else None
                )

                # Parse match_tags from semicolon-separated string
                tags_str = row.get("match_tags", "").strip()
                match_tags = (
                    [tag.strip() for tag in tags_str.split(";") if tag.strip()]
                    if tags_str
                    else None
                )

                group_config = DeviceGroup(
                    description=row.get("description", "").strip(),
                    members=members,
                    match_tags=match_tags,
                )

                groups[name] = group_config

        logger.debug(f"Loaded {len(groups)} groups from CSV: {csv_path}")
        return groups

    except Exception as e:  # pragma: no cover - robustness
        logger.warning(f"Failed to load groups from CSV {csv_path}: {e}")
        return {}


def _load_csv_sequences(csv_path: Path) -> dict[str, VendorSequence]:
    """
    Load command sequence configurations from CSV file.

    Expected CSV headers: name,description,commands,category,device_types
    Commands and device_types should be semicolon-separated.
    """
    sequences: dict[str, VendorSequence] = {}

    try:
        with csv_path.open("r", encoding="utf-8") as f:
            reader = csv.DictReader(f)

            for row in reader:
                name = row.get("name", "").strip()
                if not name:
                    continue

                # Parse commands from semicolon-separated string
                commands_str = row.get("commands", "").strip()
                if not commands_str:
                    continue  # Skip sequences without commands

                commands = [
                    cmd.strip() for cmd in commands_str.split(";") if cmd.strip()
                ]

                # Parse device_types from semicolon-separated string
                device_types_str = row.get("device_types", "").strip()
                device_types = (
                    [dt.strip() for dt in device_types_str.split(";") if dt.strip()]
                    if device_types_str
                    else None
                )

                sequence_config = VendorSequence(
                    description=row.get("description", "").strip(),
                    commands=commands,
                    category=row.get("category", "").strip() or None,
                    device_types=device_types,
                )

                sequences[name] = sequence_config

        logger.debug(f"Loaded {len(sequences)} sequences from CSV: {csv_path}")
        return sequences

    except Exception as e:  # pragma: no cover - robustness
        logger.warning(f"Failed to load sequences from CSV {csv_path}: {e}")
        return {}


def _discover_config_files(config_dir: Path, config_type: str) -> list[Path]:
    """
    Discover configuration files of a specific type in config directory and subdirectories.

    Looks for both YAML and CSV files in:
    - config_dir/{config_type}.yml
    - config_dir/{config_type}.csv
    - config_dir/{config_type}/{config_type}.yml
    - config_dir/{config_type}/{config_type}.csv
    - config_dir/{config_type}/*.yml
    - config_dir/{config_type}/*.csv
    """
    files: list[Path] = []

    # Main config file in root
    for ext in [".yml", ".yaml", ".csv"]:
        main_file = config_dir / f"{config_type}{ext}"
        if main_file.exists():
            files.append(main_file)

    # Subdirectory files
    subdir = config_dir / config_type
    if subdir.exists() and subdir.is_dir():
        # Main file in subdirectory
        for ext in [".yml", ".yaml", ".csv"]:
            sub_main_file = subdir / f"{config_type}{ext}"
            if sub_main_file.exists():
                files.append(sub_main_file)

        # All yaml/csv files in subdirectory
        for pattern in ["*.yml", "*.yaml", "*.csv"]:
            matches = subdir.glob(pattern)
            files.extend(sorted(matches) if config_type == "sequences" else matches)

    # Remove duplicates while preserving order
    seen: set[Path] = set()
    unique_files: list[Path] = []
    for f in files:
        if f not in seen:
            seen.add(f)
            unique_files.append(f)

    return unique_files


def _merge_configs(
    base_config: dict[str, Any], override_config: dict[str, Any]
) -> dict[str, Any]:
    """
    Merge two configuration dictionaries with override precedence.

    More specific configs (from subdirectories or later files) override general ones.
    """
    merged = base_config.copy()

    for key, value in override_config.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(value, dict):
            # Recursively merge nested dictionaries
            merged[key] = _merge_configs(merged[key], value)
        else:
            # Override with new value
            merged[key] = value

    return merged


def load_config(
    config_path: str | Path, *, discover_default: bool = True
) -> NetworkConfig:
    """
    Load and validate configuration.

    Supported mode:
    - Modular directory: a directory containing config.yml and optional
      devices/, groups/, sequences/ subdirs and/or companion YAML/CSV files.
      If a directory is supplied, it must contain config.yml. Missing
      config.yml raises ConfigurationError("Main config file not found").

    Additionally, passing a direct path to a config.yml file is supported and
    will be treated as the parent directory in modular mode.

    Legacy single-file YAML mode is not supported.

    When no --config is provided elsewhere, callers should pass DEFAULT_CONFIG_PATH.
    With that default, a set NW_CONFIG_DIR is used and must name a directory;
    otherwise a local 'config' directory relative to the current working
    directory (or its ancestors) is preferred over the default path.
    """

    # Normalize input
    config_path = Path(config_path)

    # If caller passed the default sentinel path, honor NW_CONFIG_DIR explicitly
    # so tests and callers can force a specific config/ directory regardless of
    # whether a user-level DEFAULT_CONFIG_PATH exists.
    if discover_default and config_path == DEFAULT_CONFIG_PATH:
        env_dir = os.environ.get("NW_CONFIG_DIR")
        if env_dir:
            env_path = Path(env_dir)
            if not env_path.is_dir():
                msg = f"NW_CONFIG_DIR must name a configuration directory: {env_path}"
                raise ConfigurationError(msg)
            # Load .env using the discovered directory and proceed as modular config
            load_dotenv_files(env_path)
            config = load_modular_config(env_path)
            return config

        # Prefer a repo-local ./config when running in a project/tests
        discovered = _resolve_fallback_config_path(config_path)
        if discovered is not None:
            load_dotenv_files(discovered)
            config = load_modular_config(discovered)
            return config

    # Load .env files to make environment variables available for credential resolution
    # using the original hint path. This happens after the NW_CONFIG_DIR fast path above.
    load_dotenv_files(config_path)

    # When path doesn't exist, provide file vs dir specific messaging
    if not config_path.exists():
        # Explicit file path provided
        if config_path.suffix.lower() in {".yml", ".yaml"}:
            msg = f"Configuration file not found: {config_path}"
            raise ConfigurationError(msg)
        # Default path missing — surface clearly but without probing CWD
        if discover_default and config_path == DEFAULT_CONFIG_PATH:
            # Attempt best-effort fallback discovery for local development/tests
            fallback = _resolve_fallback_config_path(config_path)
            if fallback is not None:
                # Reload .env with the discovered config directory to ensure correct precedence
                load_dotenv_files(fallback)
                config = load_modular_config(fallback)
                return config
            msg = f"Configuration directory not found: {config_path}"
            raise ConfigurationError(msg)
        msg = f"Configuration path not found: {config_path}"
        raise ConfigurationError(msg)

    # Direct file path: treat any *.yml/*.yaml as the main modular config file
    if config_path.is_file():
        if config_path.suffix.lower() in {".yml", ".yaml"}:
            config_dir = config_path.parent
            config = load_modular_config(config_dir, main_config_path=config_path)
            return config
        msg = "Unsupported configuration file; expected a YAML file (*.yml/*.yaml)."
        raise ConfigurationError(msg)

    # Modular directory mode — must contain config.yml
    direct_config_file = config_path / "config.yml"
    if not direct_config_file.exists():
        msg = f"Main config file not found: {direct_config_file}"
        raise ConfigurationError(msg)

    config = load_modular_config(config_path)
    return config


def resolve_config_dir(config: Path | None = None) -> Path:
    """Return the configuration directory a command reads.

    ``--config`` wins (a YAML file means its directory), then NW_CONFIG_DIR,
    then the nearest ``config/`` directory upwards, then the OS default.
    """
    if config is not None:
        path = config.expanduser()
        return path.parent if path.suffix.lower() in {".yml", ".yaml"} else path
    if env_dir := os.environ.get("NW_CONFIG_DIR"):
        env_path = Path(env_dir).expanduser()
        if not env_path.is_dir():
            msg = f"NW_CONFIG_DIR must name a configuration directory: {env_path}"
            raise ConfigurationError(msg)
        return env_path
    return _resolve_fallback_config_path(DEFAULT_CONFIG_PATH) or DEFAULT_CONFIG_PATH


def load_inspection_config(config_file: Path | None) -> NetworkConfig:
    """Load a selected config, or allow packaged inspection without a default."""
    if config_file is not None:
        return load_config(config_file, discover_default=False)
    if env_dir := os.environ.get("NW_CONFIG_DIR"):
        env_path = Path(env_dir)
        if not env_path.is_dir():
            msg = f"NW_CONFIG_DIR must name a configuration directory: {env_path}"
            raise ConfigurationError(msg)
        return load_config(env_path, discover_default=False)
    discovered = _resolve_fallback_config_path(DEFAULT_CONFIG_PATH)
    if selected := discovered or (
        DEFAULT_CONFIG_PATH if DEFAULT_CONFIG_PATH.exists() else None
    ):
        return load_config(selected, discover_default=False)
    return NetworkConfig()


def create_minimal_config() -> NetworkConfig:
    """
    Create a minimal NetworkConfig without requiring config files.

    ``nw run`` uses it for an address with ``--platform`` when
    ``--interactive-auth`` is given or no configuration directory exists.

    Returns
    -------
    NetworkConfig
        A minimal configuration with default settings
    """
    return NetworkConfig(
        general=GeneralConfig(),
        devices=None,
        device_groups=None,
        command_sequence_groups=None,
        vendor_platforms=None,
        vendor_sequences=None,
        global_command_sequences=None,
    )


def _load_device_defaults(config_dir: Path) -> dict[str, Any]:
    """Load device defaults from _defaults.yml if it exists."""
    devices_dir = config_dir / "devices"
    if not devices_dir.exists():
        return {}

    defaults_file = devices_dir / "_defaults.yml"
    if not defaults_file.exists():
        return {}

    try:
        with defaults_file.open("r", encoding="utf-8") as df:
            defaults_config = _reject_unknown_keys(
                yaml.safe_load(df) or {}, _DEVICE_DEFAULTS_FILE_KEYS, defaults_file
            )
            return defaults_config.get("defaults") or {}
    except yaml.YAMLError as e:
        logger.warning(f"Invalid YAML in defaults file {defaults_file}: {e}")
        return {}


def _reject_duplicate_device(
    name: str, device_file: Path, device_sources: dict[str, Path]
) -> None:
    """Fail when a device name is already defined in another devices file."""
    first_file = device_sources.get(name)
    if first_file is not None and first_file != device_file:
        msg = f"Device '{name}' is defined in both {first_file} and {device_file}"
        raise ConfigurationError(
            msg, details={"device": name, "files": [str(first_file), str(device_file)]}
        )


def _load_devices(
    config_dir: Path,
    device_files: list[Path],
    device_defaults: dict[str, Any],
    main_file: Path,
) -> tuple[dict[str, Any], dict[str, Path], set[str]]:
    """Load devices from YAML and CSV files.

    Track devices whose command sequences were inherited from shared defaults.
    The main config file can itself be named devices.yml; its keys are
    checked as a main config file.
    """
    all_devices: dict[str, Any] = {}
    device_sources: dict[str, Path] = {}
    sequence_defaults: set[str] = set()

    for device_file in device_files:
        if device_file.name == "_defaults.yml":
            continue

        if device_file.suffix.lower() == ".csv":
            file_devices = _load_csv_devices(device_file, device_defaults)
            for _device_name, device_config in file_devices.items():
                _reject_duplicate_device(_device_name, device_file, device_sources)
                for key, default_value in device_defaults.items():
                    if getattr(device_config, key, None) is None:
                        setattr(device_config, key, default_value)
                        if key == "command_sequences":
                            sequence_defaults.add(_device_name)
                device_sources[_device_name] = device_file
            all_devices.update(file_devices)
        else:
            try:
                with device_file.open("r", encoding="utf-8") as df:
                    device_yaml_config = _reject_unknown_keys(
                        yaml.safe_load(df) or {},
                        _file_keys(device_file, main_file, _DEVICES_FILE_KEYS),
                        device_file,
                    )
                    file_devices_node = cast(
                        dict[str, dict[str, Any]],
                        device_yaml_config.get("devices", {}) or {},
                    )
                    typed_file_devices: dict[str, dict[str, Any]] = {}
                    for _device_name, device_dict in file_devices_node.items():
                        _reject_duplicate_device(
                            _device_name, device_file, device_sources
                        )
                        for key, default_value in device_defaults.items():
                            if key not in device_dict:
                                device_dict[key] = default_value
                                if key == "command_sequences":
                                    sequence_defaults.add(_device_name)
                        device_sources[_device_name] = device_file
                        typed_file_devices[_device_name] = device_dict
                    all_devices.update(typed_file_devices)
            except yaml.YAMLError as e:
                logger.warning(f"Invalid YAML in {device_file}: {e}")

    return all_devices, device_sources, sequence_defaults


def _load_groups(
    config_dir: Path,
    group_files: list[Path],
    main_file: Path,
) -> tuple[dict[str, Any], dict[str, Path]]:
    """Load groups from YAML and CSV files.

    The main config file can itself be named groups.yml; its keys are
    checked as a main config file.

    Returns:
        Tuple of (groups dict, group_sources mapping)
    """
    all_groups: dict[str, Any] = {}
    group_sources: dict[str, Path] = {}

    for group_file in group_files:
        if group_file.suffix.lower() == ".csv":
            file_groups = _load_csv_groups(group_file)
            for _group_name in file_groups.keys():
                group_sources[_group_name] = group_file
            all_groups.update(file_groups)
        else:
            try:
                with group_file.open("r", encoding="utf-8") as gf:
                    group_yaml_config = _reject_unknown_keys(
                        yaml.safe_load(gf) or {},
                        _file_keys(group_file, main_file, _GROUPS_FILE_KEYS),
                        group_file,
                    )
                    file_groups_node = cast(
                        dict[str, dict[str, Any]],
                        group_yaml_config.get("groups", {}) or {},
                    )
                    for _group_name in file_groups_node.keys():
                        group_sources[_group_name] = group_file
                    all_groups.update(file_groups_node)
            except yaml.YAMLError as e:
                logger.warning(f"Invalid YAML in {group_file}: {e}")

    return all_groups, group_sources


def _load_sequences(
    config_dir: Path,
    main_config: dict[str, Any],
    config_file: Path,
) -> tuple[
    dict[str, Any],
    dict[str, VendorSequence],
    dict[str, dict[str, VendorSequence]],
    dict[str, Path],
]:
    """Load vendor-specific and global command sequences.

    Returns:
        Tuple of (sequences_config, global_command_sequences, vendor_sequences, global_sequence_sources)
    """
    sequence_files = _discover_config_files(config_dir, "sequences")
    sequences_config: dict[str, Any] = {
        "vendor_platforms": main_config.get("vendor_platforms") or {},
    }
    global_sequences_raw = dict(main_config.get("global_command_sequences") or {})
    global_sequence_sources = dict.fromkeys(global_sequences_raw, config_file)

    for seq_file in sequence_files:
        if seq_file.suffix.lower() != ".csv":
            try:
                with seq_file.open("r", encoding="utf-8") as sf:
                    seq_yaml_config = _reject_unknown_keys(
                        yaml.safe_load(sf) or {},
                        _file_keys(seq_file, config_file, _SEQUENCES_FILE_KEYS),
                        seq_file,
                    )
                    # Track source paths for sequences
                    file_sequences = seq_yaml_config.pop("sequences", None) or {}
                    if not isinstance(file_sequences, dict):
                        msg = f"Expected a sequences mapping in {seq_file}"
                        raise ValueError(msg)
                    global_sequences_raw.update(file_sequences)
                    for seq_name in file_sequences:
                        global_sequence_sources[seq_name] = seq_file
                    sequences_config = _merge_configs(sequences_config, seq_yaml_config)
            except yaml.YAMLError as error:
                msg = f"Invalid sequence YAML in {seq_file}"
                raise ValueError(msg) from error

    vendor_sequences = _load_vendor_sequences(config_dir, sequences_config)

    global_command_sequences: dict[str, VendorSequence] = {}
    if global_sequences_raw:
        for seq_name, seq_data in global_sequences_raw.items():
            try:
                if isinstance(seq_data, dict):
                    global_command_sequences[seq_name] = VendorSequence.model_validate(
                        seq_data
                    )
                elif isinstance(seq_data, list):
                    global_command_sequences[seq_name] = VendorSequence(
                        description=f"Global sequence: {seq_name}",
                        commands=seq_data,
                    )
            except ValidationError as error:
                source = global_sequence_sources.get(seq_name, config_file)
                msg = (
                    f"Invalid sequence '{seq_name}' in {source}: "
                    f"{_validation_problems(error)}"
                )
                raise ConfigurationError(
                    msg, details={"sequence": seq_name, "path": str(source)}
                ) from None

    return (
        sequences_config,
        global_command_sequences,
        vendor_sequences,
        global_sequence_sources,
    )


def _is_containerlab_inventory_path(path: Path) -> bool:
    """Check if a path is a containerlab inventory (nornir-simple-inventory file)."""
    try:
        if path.is_file():
            return path.name.startswith(
                "nornir-simple-inventory."
            ) and path.suffix.lower() in {
                ".yml",
                ".yaml",
            }
        if path.is_dir():
            if (path / "nornir-simple-inventory.yml").exists():
                return True
            if (path / "nornir-simple-inventory.yaml").exists():
                return True
    except Exception:
        return False
    return False


def _containerlab_prefix_for_path(path: Path) -> str | None:
    """Extract containerlab prefix (clab-*) from path if present."""
    try:
        if path.is_dir() and path.name.startswith("clab-") and len(path.name) > 5:
            return path.name
        if path.is_file():
            parent = path.parent
            if (
                parent.name.startswith("clab-")
                and len(parent.name) > 5
                and parent.is_dir()
            ):
                return parent.name
    except Exception:
        return None
    return None


def _resolve_inventory_root(base: Path, raw: Path) -> Path:
    """Resolve an inventory path relative to a base directory."""
    p = raw
    if not p.is_absolute():
        p = base / p
    return p.resolve()


def _unique_source_id(base_id: str, used: set[str]) -> str:
    """Generate a unique source ID by appending a suffix if needed."""
    candidate = base_id
    idx = 2
    while candidate in used:
        candidate = f"{base_id}_{idx}"
        idx += 1
    used.add(candidate)
    return candidate


def _source_id_for_path(path: Path) -> str:
    """Derive a source ID from an inventory path."""
    try:
        if path.is_dir():
            return path.name or "inventory"
        if path.is_file() and path.name.startswith("nornir-simple-inventory."):
            return path.parent.name or path.stem or "inventory"
        return path.stem or path.name or "inventory"
    except Exception:
        return "inventory"


def _discover_local_inventories() -> list[Path]:
    """Discover containerlab inventories in current directory and clab-* subdirs."""
    local_inventory_paths: list[Path] = []
    cwd = Path.cwd()
    local_candidates: list[Path] = []

    try:
        local_candidates.append(cwd)
        for child in cwd.iterdir():
            if child.is_dir() and child.name.startswith("clab-"):
                local_candidates.append(child)
    except Exception:
        return []

    for cand in local_candidates:
        if _is_containerlab_inventory_path(cand):
            local_inventory_paths.append(cand)
            logger.info(
                "Auto-discovered local inventory: %s (use --inventory to override)",
                cand,
            )

    return local_inventory_paths


def _populate_device_field_history(
    device: DeviceConfig,
    source_path: Path | None,
    device_defaults: dict[str, Any],
    sequence_source: Path | None,
) -> None:
    """Populate field history for a DeviceConfig instance.

    Tracks which fields came from the config file, defaults, or defaults file.
    """
    source_str = str(source_path) if source_path else None

    # Get Pydantic model fields and their defaults
    model_fields = DeviceConfig.model_fields

    # Track each field's source
    for field_name, field_info in model_fields.items():
        value = getattr(device, field_name, None)
        if value is None:
            continue

        # Determine the loader type based on where the value came from
        if field_name == "command_sequences":
            device.record_field(
                field_name,
                value,
                LoaderType.CONFIG_FILE,
                identifier=str(sequence_source) if sequence_source else source_str,
            )
        elif field_name in device_defaults and value == device_defaults.get(field_name):
            # Value came from _defaults.yml - construct path properly using Path operations
            defaults_path = (
                source_path.parent / "_defaults.yml" if source_path else None
            )
            device.record_field(
                field_name,
                value,
                LoaderType.CONFIG_FILE,
                identifier=str(defaults_path) if defaults_path else "_defaults.yml",
            )
        elif field_info.default is not None and value == field_info.default:
            # Value is Pydantic's default
            device.record_field(
                field_name, value, LoaderType.PYDANTIC_DEFAULT, identifier=None
            )
        elif (
            hasattr(field_info, "default_factory")
            and field_info.default_factory is not None
        ):
            # Skip fields with default factories (like lists)
            device.record_field(
                field_name, value, LoaderType.CONFIG_FILE, identifier=source_str
            )
        else:
            # Value came from the config file
            device.record_field(
                field_name, value, LoaderType.CONFIG_FILE, identifier=source_str
            )


def _populate_group_field_history(
    group: DeviceGroup,
    source_path: Path | None,
) -> None:
    """Populate field history for a DeviceGroup instance.

    Tracks which fields came from the config file or have defaults.
    """
    source_str = str(source_path) if source_path else None

    # Get Pydantic model fields and their defaults
    model_fields = DeviceGroup.model_fields

    # Track each field's source
    for field_name, field_info in model_fields.items():
        value = getattr(group, field_name, None)
        if value is None:
            continue

        # Determine the loader type based on where the value came from
        if field_info.default is not None and value == field_info.default:
            # Value is Pydantic's default
            group.record_field(
                field_name, value, LoaderType.PYDANTIC_DEFAULT, identifier=None
            )
        else:
            # Value came from the config file
            group.record_field(
                field_name, value, LoaderType.CONFIG_FILE, identifier=source_str
            )


# The top-level keys each config file may hold; the loaders read nothing else.
_MAIN_CONFIG_KEYS = frozenset(
    {
        "general",
        "devices",
        "device_groups",
        "groups",
        "inventory",
        "vendor_platforms",
        "global_command_sequences",
    }
)
# `nw sync ssh-config` lists the devices it manages beside `devices:`.
SSH_CONFIG_DEVICES_KEY = "ssh_config_devices"
_DEVICES_FILE_KEYS = frozenset({"devices", SSH_CONFIG_DEVICES_KEY})
_DEVICE_DEFAULTS_FILE_KEYS = frozenset({"defaults"})
_GROUPS_FILE_KEYS = frozenset({"groups"})
_SEQUENCES_FILE_KEYS = frozenset({"sequences", "vendor_platforms"})
_VENDOR_SEQUENCES_FILE_KEYS = frozenset({"sequences"})


def _reject_unknown_keys(
    data: Any, allowed: frozenset[str], path: Path
) -> dict[str, Any]:
    """Return a config file's mapping; fail on another shape or an unknown key."""
    if not isinstance(data, dict):
        msg = f"{path} must contain a YAML mapping, got {type(data).__name__}"
        raise ConfigurationError(msg, details={"path": str(path)})
    unknown = sorted(str(key) for key in data if key not in allowed)
    if unknown:
        msg = (
            f"Unknown top-level key in {path}: {', '.join(unknown)}. "
            f"Allowed keys: {', '.join(sorted(allowed))}"
        )
        raise ConfigurationError(msg, details={"path": str(path), "keys": unknown})
    return data


def _file_keys(path: Path, main_file: Path, allowed: frozenset[str]) -> frozenset[str]:
    """Return the keys a discovered file may hold.

    A file passed as the main config, such as a lab's devices.yml holding
    general, devices and groups, is also found as a devices, groups or
    sequences file; it may hold every main config key.
    """
    return _MAIN_CONFIG_KEYS if path == main_file else allowed


def _validation_problems(error: ValidationError) -> str:
    """Name each failing field of a validation error, without its input value."""
    return "; ".join(
        f"{'.'.join(str(part) for part in item['loc']) or 'value'}: {item['msg']}"
        for item in error.errors()
    )


def load_modular_config(
    config_dir: Path, *, main_config_path: Path | None = None
) -> NetworkConfig:
    """Load configuration from modular config directory structure with enhanced discovery.

    Parameters
    ----------
    config_dir : Path
        The directory that contains the modular configuration files.
    main_config_path : Path | None
        Optional explicit path to the main config YAML file. When provided,
        this file will be used instead of "config.yml". This enables callers
        to pass a direct YAML file path and still leverage modular discovery
        for devices/, groups/, and sequences/ under the parent directory.
    """
    try:
        # Load main config (either explicit file or default config.yml)
        config_file = main_config_path or (config_dir / "config.yml")
        if not config_file.exists():
            msg = f"Main config file not found: {config_file}"
            raise ConfigurationError(msg)

        try:
            with config_file.open("r", encoding="utf-8") as f:
                main_config: dict[str, Any] = yaml.safe_load(f) or {}
        except yaml.YAMLError as e:  # surface clear error for top-level file
            msg = "Invalid YAML in configuration file"
            raise ValueError(msg) from e
        _reject_unknown_keys(main_config, _MAIN_CONFIG_KEYS, config_file)

        # Load devices, groups, and sequences using helper functions
        device_defaults = _load_device_defaults(config_dir)
        device_files = _discover_config_files(config_dir, "devices")
        all_devices, device_sources, sequence_defaults = _load_devices(
            config_dir, device_files, device_defaults, config_file
        )

        group_files = _discover_config_files(config_dir, "groups")
        all_groups, group_sources = _load_groups(config_dir, group_files, config_file)

        (
            sequences_config,
            global_command_sequences,
            vendor_sequences,
            global_sequence_sources,
        ) = _load_sequences(config_dir, main_config, config_file)

        # Merge inline devices/groups from main config with discovered files
        # Inline definitions from main config file
        inline_devices = main_config.get("devices", {})
        inline_groups = main_config.get("device_groups", {}) or main_config.get(
            "groups", {}
        )

        # Track source paths for inline devices/groups
        for device_name in inline_devices:
            if device_name not in device_sources:
                device_sources[device_name] = config_file

        for group_name in inline_groups:
            if group_name not in group_sources:
                group_sources[group_name] = config_file

        # Merge: discovered files take precedence over inline (override behavior)
        final_devices = {**inline_devices, **all_devices}
        final_groups = {**inline_groups, **all_groups}

        # Optional: additive inventory sources (Nornir SimpleInventory + Containerlab)
        inventory_cfg = cast(dict[str, Any], main_config.get("inventory", {}) or {})
        device_inventory_ids: dict[str, str] = dict.fromkeys(final_devices, "config")
        group_inventory_ids: dict[str, str] = dict.fromkeys(final_groups, "config")

        def _get_str_opt(key: str) -> str | None:
            val = inventory_cfg.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
            return None

        def _get_bool_opt(key: str, *, default: bool) -> bool:
            val = inventory_cfg.get(key)
            if val is None:
                return default
            if isinstance(val, bool):
                return val
            if isinstance(val, str):
                return val.strip().lower() in {"1", "true", "yes", "y", "on"}
            return bool(val)

        discover_local = _get_bool_opt("discover_local", default=True)

        inv_dirs_raw: list[str] = []
        inv_single = _get_str_opt("nornir_inventory_dir")
        if inv_single:
            inv_dirs_raw.append(inv_single)

        inv_list = inventory_cfg.get("nornir_inventory_dirs")
        if isinstance(inv_list, list):
            for item in inv_list:
                if isinstance(item, str) and item.strip():
                    inv_dirs_raw.append(item.strip())

        runtime = get_runtime_settings()
        cli_inventory_paths = list(runtime.inventory_paths or [])

        local_inventory_paths: list[Path] = (
            _discover_local_inventories() if discover_local else []
        )

        inventory_source = str(inventory_cfg.get("source", "")).strip().lower()
        if inventory_source == "nornir_simple" and not (
            inv_dirs_raw or cli_inventory_paths or local_inventory_paths
        ):
            msg = (
                "No Nornir inventory sources found; set inventory.nornir_inventory_dir(s), "
                "pass --inventory, or ensure a local containerlab inventory exists"
            )
            raise ConfigurationError(msg, details={"inventory": inventory_cfg})

        # Compile all inventory sources; merge non-conflicting entries into the config view.
        # Conflicts are handled at execution time via ambiguity checks.
        compiled_sources: list[dict[str, Any]] = []
        used_source_ids: set[str] = {"config"}

        def _compile_one(
            *,
            kind: str,
            raw_path: Path,
            base_dir: Path,
        ) -> None:
            resolved_root = _resolve_inventory_root(base_dir, raw_path)
            is_containerlab = _is_containerlab_inventory_path(resolved_root)
            containerlab_prefix = (
                _containerlab_prefix_for_path(resolved_root)
                if is_containerlab
                else None
            )

            credentials_mode = (
                _get_str_opt("credentials_mode")
                or ("inventory" if is_containerlab else "env")
            ).lower()
            group_membership = (_get_str_opt("group_membership") or "extended").lower()
            platform_mapping = (
                _get_str_opt("platform_mapping")
                or ("netmiko_to_networka" if is_containerlab else "none")
            ).lower()
            connect_host = (
                _get_str_opt("connect_host")
                or (
                    "containerlab_longname"
                    if (is_containerlab and containerlab_prefix)
                    else "inventory_hostname"
                )
            ).lower()

            source_id = _unique_source_id(
                _source_id_for_path(resolved_root), used_source_ids
            )
            compiled = compile_nornir_simple_inventory(
                config_dir=base_dir,
                inventory_path=resolved_root,
                credentials_mode=credentials_mode,
                group_membership=group_membership,
                platform_mapping=platform_mapping,
                connect_host=connect_host,
            )

            compiled_sources.append(
                {
                    "source_id": source_id,
                    "kind": kind,
                    "root": resolved_root,
                    "devices": compiled.devices,
                    "device_groups": compiled.device_groups,
                    "device_sources": compiled.device_sources,
                    "group_sources": compiled.group_sources,
                }
            )

            prefer = runtime.inventory_prefer
            for dev_name, dev_cfg in compiled.devices.items():
                if dev_name in final_devices:
                    if prefer is None:
                        existing_source = device_inventory_ids.get(dev_name, "config")
                        msg = (
                            f"Device '{dev_name}' exists in multiple inventory sources: "
                            f"'{existing_source}' and '{source_id}'. "
                            "Use --inventory-prefer to specify which source to use."
                        )
                        raise ConfigurationError(
                            msg,
                            details={
                                "device": dev_name,
                                "sources": [existing_source, source_id],
                            },
                        )
                    continue
                final_devices[dev_name] = dev_cfg
                device_sources[dev_name] = compiled.device_sources.get(
                    dev_name, resolved_root
                )
                device_inventory_ids[dev_name] = source_id

            for grp_name, grp_cfg in compiled.device_groups.items():
                if grp_name in final_groups:
                    if prefer is None:
                        existing_source = group_inventory_ids.get(grp_name, "config")
                        msg = (
                            f"Group '{grp_name}' exists in multiple inventory sources: "
                            f"'{existing_source}' and '{source_id}'. "
                            "Use --inventory-prefer to specify which source to use."
                        )
                        raise ConfigurationError(
                            msg,
                            details={
                                "group": grp_name,
                                "sources": [existing_source, source_id],
                            },
                        )
                    continue
                final_groups[grp_name] = grp_cfg
                group_sources[grp_name] = compiled.group_sources.get(
                    grp_name, resolved_root
                )
                group_inventory_ids[grp_name] = source_id

        for raw in inv_dirs_raw:
            _compile_one(
                kind="config_inventory", raw_path=Path(raw), base_dir=config_dir
            )

        for raw_path in cli_inventory_paths:
            _compile_one(kind="cli", raw_path=raw_path, base_dir=Path.cwd())

        for raw_path in local_inventory_paths:
            _compile_one(kind="discovered", raw_path=raw_path, base_dir=Path.cwd())

        # Merge all configs into the expected format
        merged_config: dict[str, Any] = {
            "general": main_config.get("general", {}),
            "devices": final_devices,
            "device_groups": final_groups,
            "vendor_platforms": sequences_config.get("vendor_platforms", {}),
            "vendor_sequences": vendor_sequences,
            "global_command_sequences": (
                global_command_sequences if global_command_sequences else None
            ),
        }

        logger.debug(f"Loaded modular configuration from {config_dir.resolve()}")
        logger.debug(f"  - Devices: {len(all_devices)}")
        logger.debug(f"  - Groups: {len(all_groups)}")

        # Build the model and then assign private source paths
        model = NetworkConfig(**merged_config)

        # Store the config source directory for sequence resolution
        model._config_source_dir = config_dir

        if model.devices:
            # Persist source on each device instance (private attr via setter)
            # and populate field history for introspection
            for _name, _dev in model.devices.items():
                if _name in all_devices and "device_type" not in _dev.model_fields_set:
                    # Keep the devices-file fallback without marking it as declared.
                    _dev.device_type = "linux"
                    _dev.model_fields_set.discard("device_type")
                src = device_sources.get(_name)
                if src is not None:
                    _dev.set_source_path(src)
                _dev.set_inventory_source_id(device_inventory_ids.get(_name, "config"))
                # Populate field history for each field
                sequence_source = (
                    config_dir / "devices" / "_defaults.yml"
                    if _name in sequence_defaults
                    else src
                )
                _populate_device_field_history(
                    _dev, src, device_defaults, sequence_source
                )

        if model.device_groups:
            for _name, _grp in model.device_groups.items():
                src = group_sources.get(_name)
                if src is not None:
                    _grp.set_source_path(src)
                _grp.set_inventory_source_id(group_inventory_ids.get(_name, "config"))
                # Populate field history for each field
                _populate_group_field_history(_grp, src)

        # Attach full inventory catalog for ambiguity detection and source-aware listing.
        catalog = InventoryCatalog()
        cfg_devices = model.devices or {}
        cfg_groups = model.device_groups or {}
        catalog.add_source(
            source_id="config",
            kind="config",
            root=config_dir.resolve(),
            inventory_file=config_file.resolve(),
            devices={
                k: v
                for k, v in cfg_devices.items()
                if device_inventory_ids.get(k) == "config"
            },
            groups={
                k: v
                for k, v in cfg_groups.items()
                if group_inventory_ids.get(k) == "config"
            },
        )

        for inv_src in compiled_sources:
            src_id = cast(str, inv_src["source_id"])
            root = cast(Path, inv_src["root"])
            devices_raw = cast(dict[str, Any], inv_src["devices"])
            groups_raw = cast(dict[str, Any], inv_src["device_groups"])
            device_srcs = cast(dict[str, Path], inv_src["device_sources"])
            group_srcs = cast(dict[str, Path], inv_src["group_sources"])
            inv_file = next(iter(device_srcs.values()), None)

            src_devices: dict[str, DeviceConfig] = {}
            for name, dev_dict in devices_raw.items():
                dev_obj = DeviceConfig(**dev_dict)
                dev_obj.set_source_path(device_srcs.get(name, root))
                dev_obj.set_inventory_source_id(src_id)
                src_devices[name] = dev_obj

            src_groups: dict[str, DeviceGroup] = {}
            for name, grp_dict in groups_raw.items():
                grp_obj = DeviceGroup(**grp_dict)
                grp_obj.set_source_path(group_srcs.get(name, root))
                grp_obj.set_inventory_source_id(src_id)
                src_groups[name] = grp_obj

            catalog.add_source(
                source_id=src_id,
                kind=cast(str, inv_src["kind"]),
                root=root,
                inventory_file=inv_file,
                devices=src_devices,
                groups=src_groups,
            )

        set_inventory_catalog(model, catalog)

        if model.global_command_sequences:
            for _name, _seq in model.global_command_sequences.items():
                src = global_sequence_sources.get(_name)
                if src is not None:
                    _seq.set_source_path(src)

        return model

    except yaml.YAMLError as e:
        msg = f"Invalid YAML in modular configuration: {config_dir}"
        raise ConfigurationError(msg) from e
    except NetworkToolkitError:
        # Preserve domain-specific configuration/validation errors.
        raise
    except Exception as e:  # pragma: no cover - safety
        msg = f"Failed to load modular configuration from {config_dir}: {e}"
        raise ConfigurationError(msg) from e


def _load_vendor_sequences(
    config_dir: Path, sequences_config: dict[str, Any]
) -> dict[str, dict[str, VendorSequence]]:
    """Load project files, then apply explicit per-platform file selections."""
    vendor_sequences: dict[str, dict[str, VendorSequence]] = {}
    sequences_dir = config_dir / "sequences"

    if sequences_dir.is_dir():
        for vendor_dir in sorted(sequences_dir.iterdir()):
            if (
                not vendor_dir.is_dir()
                or vendor_dir.name.startswith(".")
                or vendor_dir.name == "custom"
            ):
                continue
            records: dict[str, VendorSequence] = {}
            for path in sorted([*vendor_dir.glob("*.yml"), *vendor_dir.glob("*.yaml")]):
                records.update(load_vendor_sequence_file(path))
            if records:
                vendor_sequences[vendor_dir.name] = records

    for platform_name, platform_config in sequences_config.get(
        "vendor_platforms", {}
    ).items():
        selected = _load_vendor_platform_sequences(config_dir, platform_config)
        if selected:
            vendor_sequences.setdefault(platform_name, {}).update(selected)

    return vendor_sequences


def _load_vendor_platform_sequences(
    config_dir: Path, platform_config: dict[str, Any]
) -> dict[str, VendorSequence]:
    """Load sequences for a specific vendor platform using explicit configuration."""
    platform_sequences: dict[str, VendorSequence] = {}

    # Build path to vendor sequences
    sequence_path = config_dir / platform_config.get("sequence_path", "")

    if not sequence_path.exists():
        logger.warning(f"Vendor sequence path not found: {sequence_path}")
        return platform_sequences

    # Load default sequence files for this vendor
    default_files = platform_config.get("default_files", ["common.yml"])

    for sequence_file in default_files:
        vendor_file_path = sequence_path / sequence_file

        if not vendor_file_path.exists():
            logger.warning(f"Vendor sequence file not found: {vendor_file_path}")
            continue

        platform_sequences.update(load_vendor_sequence_file(vendor_file_path))

    return platform_sequences


def load_vendor_sequence_file(path: Path) -> dict[str, VendorSequence]:
    """Read one vendor YAML file and retain the actual source on each definition."""
    try:
        with path.open("r", encoding="utf-8") as stream:
            loaded = yaml.safe_load(stream) or {}
    except (OSError, yaml.YAMLError) as error:
        logger.warning("Cannot load sequences from %s: %s", path, error)
        return {}

    data = _reject_unknown_keys(loaded, _VENDOR_SEQUENCES_FILE_KEYS, path)
    definitions = data.get("sequences") or {}
    if not isinstance(definitions, dict):
        msg = f"Expected a sequences mapping in {path}"
        raise ConfigurationError(msg, details={"path": str(path)})

    sequences: dict[str, VendorSequence] = {}
    for name, body in definitions.items():
        if not isinstance(name, str):
            logger.warning("Expected a sequence name in %s: %r", path, name)
            continue
        try:
            payload = {"description": "", **body} if isinstance(body, dict) else body
            sequence = VendorSequence.model_validate(payload)
        except ValidationError as error:
            msg = f"Invalid sequence '{name}' in {path}: {_validation_problems(error)}"
            raise ConfigurationError(
                msg, details={"sequence": name, "path": str(path)}
            ) from None
        sequence.set_source_path(path)
        sequences[name] = sequence
    return sequences


def generate_json_schema() -> dict[str, Any]:
    """
    Generate JSON schema for the NetworkConfig model.

    This can be used by YAML editors to provide validation and auto-completion.

    Returns
    -------
    dict[str, Any]
        JSON schema for NetworkConfig

    Examples
    --------
    Save schema to file for VS Code YAML extension:

    >>> import json
    >>> from pathlib import Path
    >>> schema = generate_json_schema()
    >>> Path("config-schema.json").write_text(json.dumps(schema, indent=2))
    """
    return NetworkConfig.model_json_schema()


def write_json_schemas(schema_dir: Path) -> None:
    """Write the three editor schemas, generated from the installed models.

    Writes ``network-config.schema.json`` (``config.yml``),
    ``device-config.schema.json`` (device files) and
    ``groups-config.schema.json`` (group files) into ``schema_dir``.
    """
    import json

    full_schema = generate_json_schema()
    # Device and group files hold a "devices" or "groups" mapping of entries.
    collections = {
        "device-config.schema.json": (
            "Device Collection Configuration",
            "devices",
            "DeviceConfig",
            "Dictionary of device configurations keyed by device name",
        ),
        "groups-config.schema.json": (
            "Groups Collection Configuration",
            "groups",
            "DeviceGroup",
            "Dictionary of device group configurations keyed by group name",
        ),
    }
    schemas: dict[str, dict[str, Any]] = {"network-config.schema.json": full_schema}
    for file_name, (title, key, definition, description) in collections.items():
        schemas[file_name] = {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "title": title,
            "description": f"Schema for {key[:-1]} files ({key}/*.yml)",
            "type": "object",
            "properties": {
                key: {
                    "type": "object",
                    "additionalProperties": {"$ref": f"#/$defs/{definition}"},
                    "description": description,
                }
            },
            "required": [key],
            "$defs": full_schema["$defs"],
        }

    schema_dir.mkdir(parents=True, exist_ok=True)
    for file_name, schema in schemas.items():
        (schema_dir / file_name).write_text(
            json.dumps(schema, indent=2) + "\n", encoding="utf-8"
        )


def install_editor_schemas(config_dir: Path) -> None:
    """Write the editor schemas and VS Code settings into a config directory.

    The schemas go to ``config_dir/schemas/``. ``config_dir/.vscode/settings.json``
    maps them to ``config.yml``, ``devices/`` and ``groups/`` in that directory;
    its other keys are kept.
    """
    import json

    write_json_schemas(config_dir / "schemas")

    settings_path = config_dir / ".vscode" / "settings.json"
    settings: dict[str, Any] = {}
    if settings_path.exists():
        try:
            loaded = json.loads(settings_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            loaded = None
        if isinstance(loaded, dict):
            settings = cast(dict[str, Any], loaded)
    settings["yaml.schemas"] = {
        "./schemas/network-config.schema.json": ["config.yml"],
        "./schemas/device-config.schema.json": ["devices.yml", "devices/*.yml"],
        "./schemas/groups-config.schema.json": ["groups.yml", "groups/*.yml"],
    }
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")


def get_supported_device_types() -> set[str]:
    """
    Get the set of supported device types for validation.

    Returns
    -------
    set[str]
        Set of supported device type strings
    """
    from network_toolkit.platforms import (
        get_supported_device_types as registry_get_types,
    )

    return registry_get_types()
