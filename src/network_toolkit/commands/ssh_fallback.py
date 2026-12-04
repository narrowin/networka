"""Sequential SSH sessions for platforms without tmux."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

from network_toolkit.common.output import get_output_manager

if TYPE_CHECKING:
    from collections.abc import Callable


def open_sequential_ssh_sessions(
    devices: list[str], build_command: Callable[[str], list[str] | None]
) -> bool:
    """Run the same OpenSSH invocations in the current terminal."""
    output = get_output_manager()
    started = False
    success = True
    for device in devices:
        command = build_command(device)
        if command is None:
            continue
        started = True
        output.print_info(f"Connecting to {device}...")
        try:
            result = subprocess.run(command, check=False)
        except OSError as exc:
            output.print_error(f"Failed to open SSH for {device}: {exc}")
            success = False
            continue
        if result.returncode:
            output.print_error(
                f"SSH for {device} exited with status {result.returncode}"
            )
            success = False
    return started and success
