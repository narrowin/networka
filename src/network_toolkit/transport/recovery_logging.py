"""Report expected SSH failures through the active firmware recovery display."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from logging import Logger, LogRecord


retry_reporter: ContextVar[Callable[[str], None] | None] = ContextVar(
    "firmware_recovery_retry_reporter", default=None
)


def ssh_retry_reason(message: str) -> str | None:
    text = message.lower()
    for reason in (
        "no route to host",
        "connection refused",
        "network is unreachable",
        "connection reset by peer",
        "connection closed by remote host",
    ):
        if reason in text:
            return reason
    if "connection timed out" in text or "timed out during getstream" in text:
        return "connection timed out"
    if "operation timeout exceeded" in text:
        return "SSH handshake timed out"
    if "initsession: failed session handshake" in text:
        return "SSH handshake failed"
    return None


def report_ssh_retry(message: str) -> bool:
    report = retry_reporter.get()
    reason = ssh_retry_reason(message)
    if report is None or reason is None:
        return False
    report(reason)
    return True


@contextmanager
def report_recovery_retries(
    report: Callable[[str], None] | None,
) -> Iterator[None]:
    token = retry_reporter.set(report)
    try:
        yield
    finally:
        retry_reporter.reset(token)


@contextmanager
def report_native_retries(logger: Logger) -> Iterator[None]:
    # Native Scrapli callbacks can run on a different thread. Capture the
    # initiating worker's reporter in a filter on its own session logger.
    report = retry_reporter.get()
    if report is None:
        yield
        return

    def keep_log(record: LogRecord) -> bool:
        message = record.getMessage()
        if message.startswith(
            "socket: failed getting next address from lookup queue"
        ) and message.endswith("error: error.Closed"):
            # The following initSocket failure supplies the connection reason.
            return False
        if not any(
            phase in message.lower()
            for phase in ("authenticate:", "initsocket:", "initsession:")
        ):
            return True
        reason = ssh_retry_reason(message)
        if reason is None:
            return True
        report(reason)
        return False

    logger.addFilter(keep_log)
    try:
        yield
    finally:
        logger.removeFilter(keep_log)
