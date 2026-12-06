"""Thread-safe session pool for device connections."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from network_toolkit.exceptions import OperationUnconfirmedError

if TYPE_CHECKING:
    from network_toolkit.device import DeviceSession

logger = logging.getLogger(__name__)


@runtime_checkable
class SessionPoolProtocol(Protocol):
    """Protocol for session pool implementations."""

    def get(self, device_name: str) -> DeviceSession | None:
        """Get a session from the pool."""
        ...

    def __setitem__(self, device_name: str, session: DeviceSession) -> None:
        """Store a session in the pool."""
        ...

    def remove(self, device_name: str) -> DeviceSession | None:
        """Remove a session from the pool."""
        ...

    def device_lock(self, device_name: str) -> threading.Lock:
        """Return the lock that serializes session setup for one device."""
        ...

    def session(
        self, device_name: str, create: Callable[[], DeviceSession]
    ) -> AbstractContextManager[DeviceSession]:
        """Yield the device's connected pooled session."""
        ...


class SessionPool:
    """
    A thread-safe pool for device sessions with stale connection handling.

    This pool manages SSH sessions to network devices, providing:
    - Thread-safe access via internal locking
    - One pooled session per device (ADR 0015), set up under a per-device lock
    - Replacement of a stale pooled session and eviction of a lost one

    Usage:
        pool = SessionPool()
        with pool.session("router1", lambda: DeviceSession("router1", config)) as s:
            s.execute_command("/system/identity/print")
    """

    def __init__(self) -> None:
        self._sessions: dict[str, DeviceSession] = {}
        self._device_locks: dict[str, threading.Lock] = {}
        self._lock = threading.Lock()

    def get(self, device_name: str) -> DeviceSession | None:
        """Get a session from the pool, or None if not present."""
        with self._lock:
            return self._sessions.get(device_name)

    def device_lock(self, device_name: str) -> threading.Lock:
        """Return the lock that serializes session setup for one device."""
        with self._lock:
            return self._device_locks.setdefault(device_name, threading.Lock())

    @contextmanager
    def session(
        self, device_name: str, create: Callable[[], DeviceSession]
    ) -> Iterator[DeviceSession]:
        """Yield the device's connected session, opening one when the pool has none.

        Setup holds the device's lock, so one device has at most one pooled
        session while other devices do not wait. A pooled session that fails
        to connect is replaced once; a session created here that fails is not
        retried, as ``DeviceSession.connect`` already applies
        ``connection_retries``. An operation that ends with
        ``OperationUnconfirmedError`` removes and closes the session, so the
        next use opens a new one. The operation itself is not repeated.
        """
        device_lock = self.device_lock(device_name)
        with device_lock:
            session = self.get(device_name)
            from_pool = session is not None
            if session is None:
                session = create()
                self[device_name] = session

            try:
                session.connect()
            except Exception as first_error:
                self.remove(device_name)
                try:
                    session.disconnect()
                except Exception:
                    pass
                if not from_pool:
                    raise
                logger.debug(
                    "Pooled session for %s failed, opening a new one: %s",
                    device_name,
                    first_error,
                )
                session = create()
                session.connect()
                self[device_name] = session
        try:
            yield session
        except OperationUnconfirmedError:
            with device_lock:
                # Another thread may already have stored a new session.
                if self.get(device_name) is session:
                    self.remove(device_name)
            session.disconnect()
            raise

    def __getitem__(self, device_name: str) -> DeviceSession:
        """Get a session, raising KeyError if not found."""
        with self._lock:
            return self._sessions[device_name]

    def __setitem__(self, device_name: str, session: DeviceSession) -> None:
        """Store a session in the pool."""
        with self._lock:
            self._sessions[device_name] = session

    def __contains__(self, device_name: str) -> bool:
        """Check if a session exists in the pool."""
        with self._lock:
            return device_name in self._sessions

    def remove(self, device_name: str) -> DeviceSession | None:
        """
        Remove and return a session from the pool.

        Returns None if the session was not in the pool.
        Use this to clear stale sessions before creating new ones.
        """
        with self._lock:
            return self._sessions.pop(device_name, None)

    def clear(self) -> None:
        """Remove all sessions from the pool."""
        with self._lock:
            self._sessions.clear()

    def close_all(self) -> None:
        """Disconnect and remove all sessions."""
        with self._lock:
            failed_devices: list[str] = []
            for device_name, session in self._sessions.items():
                try:
                    session.disconnect()
                except Exception as e:
                    logger.warning(
                        "Failed to disconnect session for %s: %s", device_name, e
                    )
                    failed_devices.append(device_name)
            self._sessions.clear()
            if failed_devices:
                logger.warning(
                    "Sessions failed to disconnect cleanly: %s",
                    ", ".join(failed_devices),
                )

    def __len__(self) -> int:
        """Return the number of sessions in the pool."""
        with self._lock:
            return len(self._sessions)

    def keys(self) -> list[str]:
        """Return a list of device names in the pool."""
        with self._lock:
            return list(self._sessions.keys())


@contextmanager
def device_session(
    device_name: str,
    create: Callable[[], DeviceSession],
    pool: SessionPoolProtocol | None = None,
) -> Iterator[DeviceSession]:
    """Yield a connected session from ``pool``, or one opened and closed here."""
    if pool is None:
        with create() as session:
            yield session
    else:
        with pool.session(device_name, create) as session:
            yield session
