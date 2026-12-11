"""OpenSSH options shared by command sessions and file transfers."""

from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
from contextlib import contextmanager
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any

from network_toolkit.exceptions import NetworkToolkitError

if TYPE_CHECKING:
    from collections.abc import Iterator


class AuthMode(str, Enum):
    KEY_FIRST = "key-first"
    KEY = "key"
    PASSWORD = "password"  # pragma: allowlist secret
    INTERACTIVE = "interactive"


def ssh_command(
    params: dict[str, Any],
    *,
    auth: AuthMode | None = None,
    unattended: bool = False,
    subsystem: str | None = None,
) -> list[str]:
    """Build an argv while letting OpenSSH evaluate the original destination."""
    password = params.get("auth_password")
    key_only = auth == AuthMode.KEY or (
        auth in (None, AuthMode.KEY_FIRST) and not password
    )
    strict = params.get("auth_strict_key")
    known_hosts = params.get("ssh_known_hosts_file")
    command = ["ssh"]
    if not params.get("ssh_config_file", True):
        command.extend(["-F", os.devnull])
    if (port := params.get("ssh_port", params.get("port"))) is not None:
        command.extend(["-p", str(port)])
    if strict is not None:
        command.extend(["-o", f"StrictHostKeyChecking={'yes' if strict else 'no'}"])
    if strict is False:
        # OpenSSH 10 rejects every key when the known-hosts files are "none".
        command.extend(
            [
                "-o",
                f"UserKnownHostsFile={os.devnull}",
                "-o",
                f"GlobalKnownHostsFile={os.devnull}",
            ]
        )
    elif known_hosts:
        path = (
            str(Path(known_hosts).expanduser())
            .replace("\\", "\\\\")
            .replace('"', '\\"')
        )
        command.extend(["-o", f'UserKnownHostsFile="{path}"'])

    if key_only:
        command.extend(
            [
                "-o",
                "PreferredAuthentications=publickey",
                "-o",
                "PasswordAuthentication=no",
                "-o",
                "KbdInteractiveAuthentication=no",
            ]
        )
        if auth == AuthMode.KEY:
            command.extend(["-o", "PubkeyAuthentication=yes"])
        if unattended:
            command.extend(["-o", "BatchMode=yes"])
    elif auth == AuthMode.PASSWORD:
        command.extend(
            [
                "-o",
                "PreferredAuthentications=password",
                "-o",
                "PasswordAuthentication=yes",
                "-o",
                "PubkeyAuthentication=no",
                "-o",
                "KbdInteractiveAuthentication=no",
            ]
        )
    elif auth == AuthMode.KEY_FIRST:
        command.extend(["-o", "PreferredAuthentications=publickey,password"])
    elif auth is None and password:
        # A device that caps login attempts (IOS allows 3, sshd 6) closes the
        # session while OpenSSH still offers agent keys, so the configured
        # password goes first; keys remain the fallback.
        command.extend(
            [
                "-o",
                "PreferredAuthentications=password,keyboard-interactive,publickey",
            ]
        )

    if key_only or auth == AuthMode.PASSWORD or strict is True or subsystem:
        command.extend(["-S", "none"])
    if subsystem:
        command.extend(
            ["-T", "-s", "-o", "ClearAllForwardings=yes", "-o", "PermitLocalCommand=no"]
        )
    username = params.get("auth_username")
    # The SSH config host resolves route, address, user, port and key through
    # OpenSSH; the inventory host stays the address every other caller dials.
    destination = params.get("ssh_destination") or params["host"]
    command.extend(["--", f"{username}@{destination}" if username else destination])
    if subsystem:
        command.append(subsystem)
    return command


def effective_ssh_config(command: list[str], timeout: float) -> dict[str, str]:
    """Ask OpenSSH for the effective options under this invocation."""
    result = subprocess.run(
        [command[0], "-G", "-T", *command[1:]],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if result.returncode:
        msg = f"Could not resolve OpenSSH settings: {result.stderr.strip()}"
        raise NetworkToolkitError(msg)
    return dict(
        line.split(" ", 1) for line in result.stdout.splitlines() if " " in line
    )


# A jump process inherits SSH_ASKPASS but cannot read the destination's password
# through this helper. The FIFO holds one reply and stores no password on disk.
_ASKPASS = r"""#!/bin/sh
dir=${0%/*}
IFS= read -r ssh_pid < "$dir/pid" || exit 1
[ "$PPID" = "$ssh_pid" ] || exit 1
[ -z "${SSH_ASKPASS_PROMPT-}" ] || exit 1
case "$1" in
    *[Pp]assword:*) ;;
    *) exit 1 ;;
esac
mkdir "$dir/used" || exit 1
IFS= read -r secret < "$dir/password" || exit 1
printf '%s\n' "$secret"
"""


@contextmanager
def ssh_launcher(
    command: list[str],
    password: str | None,
    *,
    native: bool = False,
) -> Iterator[list[str]]:
    """Protect password replies and preserve argv through Scrapli's space splitter."""
    if not password and not (native and any(" " in arg for arg in command)):
        yield command
        return
    with tempfile.TemporaryDirectory(
        prefix="nw-ssh-", dir="/tmp" if native else None
    ) as directory:
        path = Path(directory)
        launch = path / "ssh"
        setup = ""
        fd = None
        try:
            if password:
                if "\n" in password or "\r" in password:
                    msg = "OpenSSH password automation requires a single-line password"
                    raise NetworkToolkitError(msg)
                askpass = path / "askpass"
                askpass.write_text(_ASKPASS, encoding="utf-8")
                askpass.chmod(0o700)
                fifo = path / "password"
                os.mkfifo(fifo, 0o600)
                fd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
                secret = (password + "\n").encode()
                if os.write(fd, secret) != len(secret):
                    msg = "SSH password exceeded the private pipe capacity"
                    raise NetworkToolkitError(msg)
                setup = r"""dir=${0%/*}
printf '%s\n' "$$" > "$dir/pid" || exit 1
export SSH_ASKPASS="$dir/askpass" SSH_ASKPASS_REQUIRE=force
unset SSH_ASKPASS_PROMPT
"""
            launch.write_text(
                f"#!/bin/sh\n{setup}exec {shlex.join(command)}\n", encoding="utf-8"
            )
            launch.chmod(0o700)
            yield [str(launch)]
        finally:
            if fd is not None:
                os.close(fd)
