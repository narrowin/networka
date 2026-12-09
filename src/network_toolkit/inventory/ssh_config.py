"""SSH config inventory parser.

List the hosts of an OpenSSH configuration and resolve each one with the
OpenSSH client, so `Include`, `Match` and every other directive hold.
"""

from __future__ import annotations

import fnmatch
import functools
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
# defaults, which no configuration stated.
DEFAULTS_HOST = "nw-ssh-config-defaults"

# The configuration file the OpenSSH client reads without being told to.
DEFAULT_USER_CONFIG = Path("~/.ssh/config")

# Stands in for the place an included file returns to: OpenSSH reads the lines
# after an Include under the including file's own block, which is the file's
# global part, since only an Include before the first block is followed.
AFTER_INCLUDE = "Match all"

# The directives the inventory records for a device, and so has to tell apart
# from a value OpenSSH resolved out of its own defaults.
RECORDED_KEYWORDS = ("user", "port")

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
    `hostname` is what OpenSSH resolves for that name. `user` and `port` are
    None unless the configuration states them, so that the local account of the
    machine that ran the sync, and OpenSSH's own port, stay out of the
    inventory instead of overriding what `nw` is configured with.
    """

    name: str
    hostname: str
    user: str | None
    port: int | None


def _matches(name: str, patterns: Sequence[str]) -> bool:
    """Whether OpenSSH applies a block with these patterns to this name."""
    if any(fnmatch.fnmatchcase(name, p[1:]) for p in patterns if p.startswith("!")):
        return False
    return any(fnmatch.fnmatchcase(name, p) for p in patterns if not p.startswith("!"))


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


def _include_paths(spec: str, where: Path) -> list[Path]:
    """Expand one Include specification into the files it names.

    OpenSSH reads a path without a leading slash from `~/.ssh` for a user
    configuration, whatever directory the including file sits in, expands
    environment variables and `~`, and skips a pattern that matches no file.
    This follows all of it.

    Raises:
        ConfigurationError: If the specification cannot be split into paths.
    """
    try:
        raw_paths = shlex.split(_without_comment(spec))
    except ValueError as e:
        msg = f"Could not read the Include paths of {where}: {spec.strip()}"
        raise ConfigurationError(
            msg, details={"path": str(where), "include": spec.strip()}
        ) from e
    paths: list[Path] = []
    for raw in raw_paths:
        pattern = Path(os.path.expandvars(raw)).expanduser()
        search = (
            str(pattern)
            if pattern.is_absolute()
            else str(Path.home() / ".ssh" / pattern)
        )
        paths.extend(Path(match) for match in sorted(glob.glob(search)))
    return [path for path in paths if path.is_file()]


def _without_comment(text: str) -> str:
    """Drop a trailing comment, which OpenSSH ignores."""
    return text.split("#", 1)[0]


def _directive(line: str, keyword: str) -> str | None:
    """Return the argument of one directive, which OpenSSH also writes with `=`."""
    match = re.match(rf"^\s*{keyword}(?:\s+|\s*=\s*)(.+)", line, re.IGNORECASE)
    return match.group(1).strip() if match else None


def _config_lines(path: Path, depth: int, seen: set[Path]) -> Iterator[str]:
    """Yield the lines of a configuration file with its includes in place.

    Only an include that stands before the first Host or Match block of its own
    file is followed. OpenSSH reads one inside a block for that condition
    alone, so its hosts are no hosts of their own, and it restores the
    including file's own place when an included file ends.

    Raises:
        ConfigurationError: If a file cannot be read, an Include cannot be
            split into paths, or the includes nest deeper than OpenSSH allows.
    """
    resolved = path.resolve() if path.exists() else path
    if resolved in seen:
        return
    seen.add(resolved)
    if depth > MAX_INCLUDE_DEPTH:
        msg = f"SSH config includes nest deeper than {MAX_INCLUDE_DEPTH} files: {path}"
        raise ConfigurationError(msg, details={"path": str(path), "depth": depth})

    before_first_block = True
    for line in _read_lines(path):
        if re.match(r"^\s*(Host|Match)(\s|=)", line, re.IGNORECASE):
            before_first_block = False
        if (spec := _directive(line, "Include")) is not None:
            if before_first_block:
                for included in _include_paths(spec, path):
                    yield from _config_lines(included, depth + 1, seen)
                yield AFTER_INCLUDE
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
    for line in _config_lines(config_path.expanduser(), 0, set()):
        if (patterns := _directive(line, "Host")) is not None:
            for pattern in _without_comment(patterns).split():
                # Skip wildcard and negated patterns: they name no single host.
                if any(char in pattern for char in "*?!"):
                    continue
                if VALID_HOSTNAME_PATTERN.match(pattern) and pattern not in hosts:
                    hosts.append(pattern)
    return hosts


def _stated_keywords(
    config_path: Path, names: Sequence[str], keywords: Sequence[str]
) -> dict[str, set[str]]:
    """Which of these keywords a Host block of the configuration states.

    This answers the one question `ssh -G` cannot: whether a value it resolved
    is a value a file states, or the client's own default. A `Match` block is
    left out, since what it matches is known at connect time only; a value such
    a block sets differs from the default and is kept for that reason instead.

    Raises:
        ConfigurationError: If a file cannot be read or an Include cannot be
            split into paths.
    """
    stated: dict[str, set[str]] = {name: set() for name in names}
    # A file's lines before its first block hold for every name.
    block = list(names)
    for line in _config_lines(config_path, 0, set()):
        if line == AFTER_INCLUDE:
            block = list(names)
            continue
        if (patterns := _directive(line, "Host")) is not None:
            block = [
                name
                for name in names
                if _matches(name, _without_comment(patterns).split())
            ]
            continue
        if _directive(line, "Match") is not None:
            block = []
            continue
        for keyword in keywords:
            if _directive(line, keyword) is not None:
                for name in block:
                    stated[name].add(keyword)
    return stated


def _stated_value(
    keyword: str, value: str | None, default: str | None, stated: set[str]
) -> str | None:
    """The value to record for one directive, None for OpenSSH's own default.

    OpenSSH resolves a value whether a file states one or not, so a resolved
    value equal to the client's default - the local account, port 22 - is worth
    recording only where a block states it. Recording the default otherwise
    would pin a device to the account of the machine that ran the sync and
    override the port `nw` is configured with.
    """
    if value is None:
        return None
    return value if value != default or keyword in stated else None


@functools.cache
def _host_patterns(config: str, stamp: int) -> tuple[tuple[str, ...], ...]:
    """The Host patterns of one configuration, its includes followed.

    Every connection asks about its own device, so this is read once for a run
    of `nw` and again when the file itself changes. An included file edited
    without it counts from the next run.
    """
    try:
        return tuple(
            tuple(_without_comment(patterns).split())
            for line in _config_lines(Path(config), 0, set())
            if (patterns := _directive(line, "Host")) is not None
        )
    except ConfigurationError:
        return ()


def ssh_config_states(name: str) -> bool:
    """Whether the user's SSH config on this machine states this host.

    A machine without that file, a container or another operator's checkout,
    has nothing to resolve the name with, and a file stating no such host would
    send the name to DNS; the caller keeps the inventory address in both cases.
    Included files count, since `nw sync ssh-config` reads those too. The
    system file does not, as a shared inventory cannot rely on one machine's.
    """
    path = DEFAULT_USER_CONFIG.expanduser()
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return False
    # `Host *` holds defaults for every name and states no host itself.
    return any(
        _matches(name, [p for p in patterns if p != "*"])
        for patterns in _host_patterns(str(path), stamp)
    )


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


def _resolve(path: Path | None, name: str) -> dict[str, str]:
    """Ask the OpenSSH client what it resolves for one name.

    Without a path the client reads its own configuration, user file and
    system file both, which is what every `nw` command then follows. With one,
    only that file counts, as `-F` makes OpenSSH ignore the system file.

    Raises:
        ConfigurationError: If OpenSSH cannot resolve the name.
    """
    try:
        return effective_ssh_config(
            ["ssh", *(["-F", str(path)] if path is not None else []), "--", name],
            RESOLVE_TIMEOUT_S,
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
    names: list[str] = []
    for name in enumerate_ssh_hosts(path):
        # Include is applied first, then exclude filters the result.
        if options.include_patterns and not any(
            fnmatch.fnmatch(name, p) for p in options.include_patterns
        ):
            continue
        if options.exclude_patterns and any(
            fnmatch.fnmatch(name, p) for p in options.exclude_patterns
        ):
            continue
        names.append(name)
    if not names:
        return {}

    # OpenSSH's own defaults, resolved without any configuration file.
    defaults = _resolve(Path(os.devnull), DEFAULTS_HOST)
    stated = _stated_keywords(path, names, RECORDED_KEYWORDS)
    # The client reads its own files for the file it keeps itself, so a value
    # of the system configuration counts for the hosts of the user's own file.
    source = None if path == DEFAULT_USER_CONFIG.expanduser() else path
    hosts: dict[str, SSHHost] = {}
    for name in names:
        resolved = _resolve(source, name)
        port = _stated_value(
            "port", resolved.get("port"), defaults.get("port"), stated[name]
        )
        hosts[name] = SSHHost(
            name=name,
            hostname=resolved.get("hostname", name),
            user=_stated_value(
                "user", resolved.get("user"), defaults.get("user"), stated[name]
            ),
            port=_safe_port(port, name),
        )

    return hosts
