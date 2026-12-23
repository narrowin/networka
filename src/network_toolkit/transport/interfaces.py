"""Transport interfaces for device command execution.

Keep it minimal: sync-only, small contract.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class CommandResult:
    """Result of a command execution."""

    result: str
    failed: bool = False


@runtime_checkable
class Transport(Protocol):
    """Minimal sync transport contract."""

    def open(self) -> None:  # pragma: no cover - thin adapter
        ...

    def close(self) -> None:  # pragma: no cover - thin adapter
        ...

    def send_command(self, command: str) -> CommandResult: ...

    def send_interactive(
        self,
        interact_events: list[tuple[str, str, bool]],
        timeout_ops: float,
        *,
        expect_disconnect: bool = False,
    ) -> str: ...

    def answers(self) -> bool:
        """Return whether the open session still answers."""
        ...
