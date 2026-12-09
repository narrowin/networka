"""SSH config inventory parser.

List the hosts of an OpenSSH configuration and resolve each one with the
OpenSSH client, so `Include`, `Match` and every other directive hold.
"""

from __future__ import annotations

import fnmatch
import glob
import os
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from network_toolkit.common.defaults import SSH_PORT_MAX, SSH_PORT_MIN
from network_toolkit.exceptions import ConfigurationError, NetworkToolkitError
from network_toolkit.transport.openssh import effective_ssh_config

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

# Pattern validation constants
MAX_PATTERN_LENGTH = 200
MAX_PATTERN_WILDCARDS = 20

# OpenSSH stops at this include depth, and so do we.
MAX_INCLUDE_DEPTH = 16

# Seconds for one `ssh -G` resolution.
RESOLVE_TIMEOUT_S = 10.0

# Resolved without any configuration file, this name gives OpenSSH's own
# defaults. A user equal to that default is the local account, which no SSH
# config stated.
BASELINE_HOST = "nw-ssh-config-baseline"

# Valid hostname pattern (letters, numbers, dots, hyphens, underscores)
VALID_HOSTNAME_PATTERN = re.compile(r"^[a-zA-Z0-9._-]+$")


@dataclass
class SSHConfigOptions:
    """Configuration for SSH config parsing."""

    path: Path = field(default_factory=lambda: Path("~/.ssh/config"))
    default_device_type: str = "generic"
    include_patterns: Sequence[str] | None = None
    exclude_patterns: Sequence[str] | None = None


@dataclass
class SSHHost:
    """One host of the SSH config, with the values OpenSSH resolves for it.

    `name` is the name the SSH config states and the name to hand to `ssh`.
    `hostname` and `port` are what OpenSSH resolves for that name. `user` is
    None when no SSH config stated one, so that the local account of the
    machine that ran the sync stays out of the inventory.
    """

    name: str
    hostname: str
    user: str | None
    port: int | None


def _read_lines(path: Path) -> list[str]:
    """Read one configuration file.

    Raises:
        ConfigurationError: If the file cannot be read or decoded.
    """
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError as e:
        msg = f"SSH config file not found: {path}"
        raise ConfigurationError(msg, details={"path": str(path)}) from e
    except PermissionError as e:
        msg = f"Permission denied reading SSH config: {path}"
        raise ConfigurationError(msg, details={"path": str(path)}) from e
    except UnicodeDecodeError as e:
        msg = f"SSH config file contains invalid encoding: {path}"
        raise ConfigurationError(
            msg, details={"path": str(path), "error": str(e)}
        ) from e
    except OSError as e:
        msg = f"Failed to read SSH config: {path}"
        raise ConfigurationError(
            msg, details={"path": str(path), "error": str(e)}
        ) from e


def _include_paths(spec: str) -> list[Path]:
    """Expand one Include specification into the files it names.

    OpenSSH reads a path without a leading slash from `~/.ssh` for a user
    configuration, whatever directory the including file sits in, and skips a
    pattern that matches no file. This follows both.
    """
    paths: list[Path] = []
    for raw in shlex.split(spec):
        pattern = Path(raw).expanduser()
        search = (
            str(pattern)
            if pattern.is_absolute()
            else str(Path.home() / ".ssh" / pattern)
        )
        paths.extend(Path(match) for match in sorted(glob.glob(search)))
    return [path for path in paths if path.is_file()]


@dataclass
class _Parse:
    """How far one read of a configuration and its includes has come."""

    # Files already read, so a circular include ends.
    seen: set[Path] = field(default_factory=set)
    # Still before the first Host or Match block of the whole read.
    outside_blocks: bool = True


def _config_lines(path: Path, depth: int, parse: _Parse) -> Iterator[str]:
    """Yield the lines of a configuration file with its includes in place.

    Only an include that stands before the first Host or Match block is
    followed. OpenSSH reads one inside a block for that condition alone, so
    its hosts are no hosts of their own.

    Raises:
        ConfigurationError: If a file cannot be read or the includes nest
            deeper than OpenSSH allows.
    """
    resolved = path.resolve() if path.exists() else path
    if resolved in parse.seen:
        return
    parse.seen.add(resolved)
    if depth > MAX_INCLUDE_DEPTH:
        msg = f"SSH config includes nest deeper than {MAX_INCLUDE_DEPTH} files: {path}"
        raise ConfigurationError(msg, details={"path": str(path), "depth": depth})

    for line in _read_lines(path):
        if re.match(r"^\s*(Host|Match)\s", line, re.IGNORECASE):
            parse.outside_blocks = False
        if match := re.match(r"^\s*Include\s+(.+)", line, re.IGNORECASE):
            if parse.outside_blocks:
                for included in _include_paths(match.group(1).strip()):
                    yield from _config_lines(included, depth + 1, parse)
            continue
        yield line


def enumerate_ssh_hosts(config_path: Path) -> list[str]:
    """Extract concrete Host entries (no wildcards), includes followed.

    Args:
        config_path: Path to SSH config file.

    Returns:
        List of concrete host names (no wildcards), in the order read.

    Raises:
        ConfigurationError: If a file cannot be read.
    """
    hosts: list[str] = []
    for line in _config_lines(config_path.expanduser(), 0, _Parse()):
        if match := re.match(r"^\s*Host\s+(.+)", line, re.IGNORECASE):
            for pattern in match.group(1).split():
                # Skip wildcard and negated patterns: they name no single host.
                if any(char in pattern for char in "*?!"):
                    continue
                if VALID_HOSTNAME_PATTERN.match(pattern) and pattern not in hosts:
                    hosts.append(pattern)
    return hosts


def _validate_pattern(pattern: str) -> None:
    """Validate user-provided fnmatch pattern to prevent ReDoS.

    Args:
        pattern: The fnmatch pattern to validate.

    Raises:
        ConfigurationError: If the pattern is too long or too complex.
    """
    if len(pattern) > MAX_PATTERN_LENGTH:
        msg = f"Pattern too long (max {MAX_PATTERN_LENGTH} characters): {pattern}"
        raise ConfigurationError(
            msg,
            details={"pattern": pattern, "length": len(pattern)},
        )

    wildcard_count = pattern.count("*") + pattern.count("?") + pattern.count("[")
    if wildcard_count > MAX_PATTERN_WILDCARDS:
        msg = f"Pattern too complex (max {MAX_PATTERN_WILDCARDS} wildcards): {pattern}"
        raise ConfigurationError(
            msg,
            details={"pattern": pattern, "wildcard_count": wildcard_count},
        )


def _safe_port(port_value: Any, host_name: str) -> int | None:
    """Safely parse and validate a port value.

    Args:
        port_value: The port value to parse (may be string, int, or None).
        host_name: The host name for error messages.

    Returns:
        The validated port as an integer, or None if no port was specified.

    Raises:
        ConfigurationError: If the port value is invalid or out of range.
    """
    if port_value is None:
        return None
    try:
        port = int(port_value)
        if not SSH_PORT_MIN <= port <= SSH_PORT_MAX:
            msg = (
                f"Port out of range for host '{host_name}': {port} "
                f"(must be {SSH_PORT_MIN}-{SSH_PORT_MAX})"
            )
            raise ConfigurationError(
                msg,
                details={"host": host_name, "port": port},
            )
        return port
    except (ValueError, TypeError) as e:
        msg = f"Invalid port value for host '{host_name}': {port_value}"
        raise ConfigurationError(
            msg,
            details={"host": host_name, "port": port_value},
        ) from e


def _resolve(path: Path, name: str) -> dict[str, str]:
    """Ask the OpenSSH client what it resolves for one name.

    Raises:
        ConfigurationError: If OpenSSH cannot resolve the name.
    """
    try:
        return effective_ssh_config(
            ["ssh", "-F", str(path), "--", name], RESOLVE_TIMEOUT_S
        )
    except subprocess.TimeoutExpired as e:
        msg = f"OpenSSH did not resolve host '{name}' within {RESOLVE_TIMEOUT_S}s"
        raise ConfigurationError(msg, details={"host": name, "path": str(path)}) from e
    except FileNotFoundError as e:
        msg = "The OpenSSH client 'ssh' is required to read an SSH config"
        raise ConfigurationError(msg, details={"path": str(path)}) from e
    except NetworkToolkitError as e:
        msg = f"Could not resolve host '{name}' from {path}: {e.message}"
        raise ConfigurationError(msg, details={"host": name, "path": str(path)}) from e


def parse_ssh_config(options: SSHConfigOptions) -> dict[str, SSHHost]:
    """Parse SSH config into SSHHost objects.

    Args:
        options: Parsing configuration options.

    Returns:
        Dictionary mapping host names to SSHHost objects.

    Raises:
        ConfigurationError: If the file cannot be read, contains invalid data,
            or if include/exclude patterns are invalid.
    """
    # Validate patterns before using them
    if options.include_patterns:
        for pattern in options.include_patterns:
            _validate_pattern(pattern)
    if options.exclude_patterns:
        for pattern in options.exclude_patterns:
            _validate_pattern(pattern)

    path = options.path.expanduser()
    names = [
        name
        for name in enumerate_ssh_hosts(path)
        if not (
            options.include_patterns
            and not any(fnmatch.fnmatch(name, p) for p in options.include_patterns)
        )
        and not (
            options.exclude_patterns
            and any(fnmatch.fnmatch(name, p) for p in options.exclude_patterns)
        )
    ]
    if not names:
        return {}

    # OpenSSH's own defaults, so a resolved user equal to this one is the local
    # account that no SSH config stated.
    default_user = _resolve(Path(os.devnull), BASELINE_HOST).get("user")
    hosts: dict[str, SSHHost] = {}
    for name in names:
        resolved = _resolve(path, name)
        user = resolved.get("user")
        hosts[name] = SSHHost(
            name=name,
            hostname=resolved.get("hostname", name),
            user=user if user != default_user else None,
            port=_safe_port(resolved.get("port"), name),
        )

    return hosts
