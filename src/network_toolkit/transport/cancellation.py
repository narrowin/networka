"""Cooperative cancellation shared by the reads of one parallel operation."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Event
from time import monotonic

from scrapli.ffi_types import Cancel


class OperationCancellation:
    """Cancel native reads and wake connection retry delays together."""

    def __init__(self, deadline: float | None = None) -> None:
        self.native = Cancel()
        self.deadline = deadline
        self._event = Event()

    @property
    def cancelled(self) -> bool:
        return self.native.cancelled

    def cancel(self) -> None:
        self.native.cancel()
        self._event.set()

    def wait(self, seconds: float) -> bool:
        return self._event.wait(seconds)

    def remaining_timeout(self, timeout: float) -> float:
        if self.deadline is None:
            return timeout
        return max(0, min(timeout, self.deadline - monotonic()))


_cancel: ContextVar[OperationCancellation | None] = ContextVar(
    "networka_operation_cancel", default=None
)


def current_cancel() -> OperationCancellation | None:
    """The native cancellation token, if this operation has a cancellation scope."""
    return _cancel.get()


@contextmanager
def cancellable_operation(
    *, deadline: float | None = None
) -> Iterator[OperationCancellation]:
    """Let copied worker contexts share a token without affecting other operations."""
    cancel = OperationCancellation(deadline)
    token = _cancel.set(cancel)
    try:
        yield cancel
    finally:
        _cancel.reset(token)
