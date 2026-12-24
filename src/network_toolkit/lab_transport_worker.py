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
NS = 1_000_000_000
POLL_S = 0.05
POLL_NS = 50_000_000
# A worker that runs this much later than it asked to was kept from running.
STALL_NS = 50_000_000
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
    sock: socket.socket,
    data: bytes,
    stopped: Callable[[], bool],
    drain: float,
    awake: Callable[..., int],
    looked: int,
) -> None:
    """Write one TCP record, waiting for room in the socket until the drain ends.

    A socket without room is backpressure from the path and part of the
    outage. A worker that looks at the socket late, counted from the record's
    stamp `looked`, or whose send returns late, was kept from running by the
    lab machine, which `awake` records.
    """
    pending = memoryview(data)
    deadline = None
    while pending:
        if stopped() and deadline is None:
            deadline = time.monotonic() + drain
        if deadline is not None and time.monotonic() >= deadline:
            return
        writable = select.select([], [sock], [], POLL_S)[1]
        looked = awake(looked, POLL_NS)
        if writable:
            try:
                count = sock.send(pending, socket.MSG_DONTWAIT)
            except BlockingIOError:
                continue
            if not count:
                msg = "TCP socket stopped accepting data"
                raise ConnectionError(msg)
            pending = pending[count:]
            looked = awake(looked)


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

    def awake(since: int, asked: int = 0) -> int:
        """Now, with a record of the stretch if the worker ran later than it asked to.

        What happened to a record in such a stretch is the worker's doing, not
        the path's, so the judge counts it as unobserved.
        """
        now = time.monotonic_ns()
        if now - since - asked > STALL_NS:
            record("stalled", now, from_ns=since)
        return now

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
            step = round(interval * NS)
            due = time.monotonic_ns()
            try:
                while not stopped():
                    data = HEADER.pack(token, sequence) + padding
                    refused = {}
                    timestamp = time.monotonic_ns()
                    if protocol == "tcp":
                        write_record(sock, data, stopped, drain, awake, timestamp)
                    else:
                        try:
                            sock.sendto(data, peer)
                        except OSError as error:
                            if error.errno not in NO_PATH:
                                raise
                            # The datagram never left, which the judge counts as lost.
                            refused = {"refused": error.strerror}
                        awake(timestamp)
                    record("sent", timestamp, sequence=sequence, **refused)
                    sequence += 1
                    # Records leave on a fixed schedule, so the pace does not
                    # drift. A slot that has passed is skipped, not caught up.
                    now = time.monotonic_ns()
                    due += step * max(1, -((due - now) // step))
                    time.sleep((due - now) / NS)
                    awake(due)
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
        looked = time.monotonic_ns()
        try:
            while not errors:
                if ended() and deadline is None:
                    deadline = time.monotonic() + drain
                readable = select.select([sock], [], [], POLL_S)[0]
                looked = awake(looked, POLL_NS)
                # A worker that woke after the drain still reads what waits in
                # the socket, for one more drain at most.
                if deadline is not None and (
                    time.monotonic() >= deadline + (drain if readable else 0)
                ):
                    break
                if not readable:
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
            # The records end here, so a worker that got here late says so.
            awake(looked)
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
