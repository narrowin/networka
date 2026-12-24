# SPDX-License-Identifier: Apache-2.0
"""Socket worker executed by Networka inside a Linux network namespace."""

import errno
import json
import os
import select
import socket
import struct
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

HEADER = struct.Struct("!16sQ")
POLL_S = 0.05
POLL_NS = 50_000_000
# The host has no way to send: its interface is down or it has no route.
NO_PATH = (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN)


def udp_drops(sock: socket.socket) -> int:
    """Read the final kernel drop count even if no later datagram arrived."""
    inode = Path(f"/proc/self/fd/{sock.fileno()}").stat().st_ino
    with Path("/proc/net/udp").open() as sockets:
        next(sockets)
        for row in sockets:
            fields = row.split()
            if int(fields[9]) == inode:
                return int(fields[-1])
    msg = "UDP socket is missing from /proc/net/udp"
    raise OSError(msg)


def write_record(
    sock: socket.socket, data: bytes, stopped: Callable[[], bool], drain: float
) -> tuple[int | None, int]:
    """Queue one TCP record on the socket and time the wait for room.

    Gives when the socket had accepted the whole record, or None when the
    receive drain ended first, and the longest the worker itself ran late
    between two looks at the socket. A socket without room is backpressure
    from the path. A worker that looks late was starved by the lab machine.
    """
    pending = memoryview(data)
    deadline = None
    late = 0
    looked = time.monotonic_ns()
    while pending:
        if stopped() and deadline is None:
            deadline = time.monotonic() + drain
        if deadline is not None and time.monotonic() >= deadline:
            return None, late
        writable = select.select([], [sock], [], POLL_S)[1]
        now = time.monotonic_ns()
        late = max(late, now - looked - POLL_NS)
        looked = now
        if writable:
            try:
                count = sock.send(pending, socket.MSG_DONTWAIT)
            except BlockingIOError:
                continue
            if not count:
                msg = "TCP socket stopped accepting data"
                raise ConnectionError(msg)
            pending = pending[count:]
    return time.monotonic_ns(), late


def run(
    protocol: str,
    role: str,
    local: tuple[str, int],
    peer: tuple[str, int],
    interface: str,
    token: bytes,
    size: int,
    interval: float,
    stop: Path,
    start: Path,
    drain: float,
    max_run: float,
) -> None:
    output_lock = threading.Lock()
    errors: list[OSError] = []
    overflow = getattr(socket, "SO_RXQ_OVFL", 40)  # Linux
    padding = bytes(size - HEADER.size)
    event_number = 0

    def record(kind: str, now: int | None = None, **fields: object) -> None:
        nonlocal event_number
        with output_lock:
            print(
                json.dumps(
                    {
                        "event": kind,
                        "ordinal": event_number,
                        "mono_ns": time.monotonic_ns() if now is None else now,
                        **fields,
                    }
                ),
                flush=True,
            )
            event_number += 1

    parent = os.getppid()
    expires = time.monotonic() + max_run
    abandoned: list[str] = []

    def stopped() -> bool:
        return bool(abandoned) or stop.exists()

    def ended() -> bool:
        """Stop without the stop file once Networka is gone or the run is too long."""
        if stopped():
            return True
        if os.getppid() != parent:
            abandoned.append("Networka exited before it stopped the worker")
        elif time.monotonic() >= expires:
            abandoned.append(f"the worker ran longer than {max_run:g} s")
        else:
            return False
        record("worker_error", reason=abandoned[0])
        return True

    def exchange(sock: socket.socket) -> None:
        record(
            "opened",
            local=sock.getsockname(),
            peer=peer if protocol == "udp" else sock.getpeername(),
            time_namespace_inode=Path("/proc/self/ns/time").stat().st_ino,
        )

        def send() -> None:
            sequence = 0
            try:
                while not stopped():
                    data = HEADER.pack(token, sequence) + padding
                    timestamp = time.monotonic_ns()
                    if protocol == "tcp":
                        queued, late = write_record(sock, data, stopped, drain)
                        record(
                            "sent",
                            timestamp,
                            sequence=sequence,
                            queued_ns=queued,
                            late_ns=late,
                        )
                    else:
                        try:
                            sock.sendto(data, peer)
                            record("sent", timestamp, sequence=sequence)
                        except OSError as error:
                            if error.errno not in NO_PATH:
                                raise
                            # The datagram never left, which the judge counts as lost.
                            record(
                                "sent",
                                timestamp,
                                sequence=sequence,
                                refused=error.strerror,
                            )
                    sequence += 1
                    # The next record is due one interval after this one was queued.
                    time.sleep(interval)
                if protocol == "tcp":
                    sock.shutdown(socket.SHUT_WR)
            except OSError as error:
                errors.append(error)
                record(
                    "socket_error"
                    if isinstance(error, ConnectionError)
                    else "worker_error",
                    reason=str(error),
                )
            finally:
                record("sender_end", count=sequence)

        while not start.exists() and not ended():
            time.sleep(0.01)
        sock.setblocking(True)
        sender = threading.Thread(target=send, daemon=True)
        sender.start()
        buffer = bytearray()
        deadline: float | None = None
        try:
            while not errors:
                if ended() and deadline is None:
                    deadline = time.monotonic() + drain
                if deadline is not None and time.monotonic() >= deadline:
                    break
                if not select.select([sock], [], [], POLL_S)[0]:
                    continue
                if protocol == "tcp":
                    data = sock.recv(65536)
                    if not data:
                        if not stopped():
                            record("unexpected_eof")
                        break
                    buffer.extend(data)
                else:
                    data, ancillary, flags, remote = sock.recvmsg(
                        size, socket.CMSG_SPACE(4)
                    )
                    for level, kind, value in ancillary:
                        if (
                            level == socket.SOL_SOCKET
                            and kind == overflow
                            and struct.unpack("=I", value[:4])[0]
                        ):
                            record("worker_error", reason="UDP receive queue overflow")
                    if remote != peer:
                        continue
                    if flags & socket.MSG_TRUNC or len(data) != size:
                        record("invalid_record", reason="invalid UDP length")
                        continue
                    buffer = bytearray(data)
                timestamp = time.monotonic_ns()
                while len(buffer) >= size:
                    identity, sequence = HEADER.unpack_from(buffer)
                    if identity != token or buffer[HEADER.size : size] != padding:
                        record(
                            "invalid_record",
                            reason="stream identity or payload differs",
                        )
                    else:
                        record(
                            "received",
                            timestamp,
                            sequence=sequence,
                            identity=identity.hex(),
                        )
                    del buffer[:size]
        except OSError as error:
            record(
                "socket_error"
                if isinstance(error, ConnectionError)
                else "worker_error",
                reason=str(error),
            )
        finally:
            if protocol == "udp":
                try:
                    if udp_drops(sock):
                        record("worker_error", reason="UDP receive queue overflow")
                except OSError as error:
                    record("worker_error", reason=str(error))
            record("receiver_end", partial_bytes=len(buffer))
            if not stopped() and protocol == "tcp":
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass  # The peer may already have reset the socket.
            sender.join(timeout=6)
            if sender.is_alive():
                record("worker_error", reason="sender did not stop")
            record("finished")

    try:
        with socket.socket(
            type=socket.SOCK_STREAM if protocol == "tcp" else socket.SOCK_DGRAM
        ) as sock:
            sock.setsockopt(
                socket.SOL_SOCKET,
                getattr(socket, "SO_BINDTODEVICE", 25),
                interface.encode() + b"\0",
            )
            if protocol == "udp":
                sock.setsockopt(socket.SOL_SOCKET, overflow, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(local)
            sock.settimeout(8)
            if protocol == "tcp" and role == "to":
                sock.listen(1)
                record("ready")
                connection, address = sock.accept()
                sock.close()
                with connection:
                    if address != peer:
                        record("invalid_record", reason="unexpected TCP peer")
                        return
                    connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    exchange(connection)
            else:
                if protocol == "tcp":
                    sock.connect(peer)
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                exchange(sock)
    except OSError as error:
        record("worker_error", reason=str(error))


def main() -> None:
    cfg = json.loads(sys.argv[1])
    run(
        cfg["protocol"],
        cfg["role"],
        tuple(cfg["local"]),
        tuple(cfg["peer"]),
        cfg["interface"],
        bytes.fromhex(cfg["token"]),
        cfg["size"],
        cfg["interval"],
        Path(cfg["stop"]),
        Path(cfg["start"]),
        cfg["drain"],
        cfg["max_run"],
    )


if __name__ == "__main__":
    main()
