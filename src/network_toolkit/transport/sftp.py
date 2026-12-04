"""OpenSSH authentication and routing for the existing SFTP client."""

from __future__ import annotations

import os
import select
import signal
import socket
import subprocess
import tempfile
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, cast

import paramiko

from network_toolkit.exceptions import FileTransferError
from network_toolkit.transport.openssh import ssh_command, ssh_launcher

if TYPE_CHECKING:
    from collections.abc import Iterator


class _SFTPChannel:
    """The binary stream used by Paramiko's SFTP packet reader and writer."""

    def __init__(self, stream: socket.socket) -> None:
        self.stream = stream

    def send(self, data: bytes) -> int:
        return self.stream.send(data)

    def recv(self, size: int) -> bytes:
        return self.stream.recv(size)

    def recv_ready(self) -> bool:
        """Pipelined writes of more than 100 requests poll for replies."""
        return bool(select.select([self.stream], [], [], 0)[0])

    def get_name(self) -> str:
        return "OpenSSH SFTP"

    def close(self) -> None:
        self.stream.close()


@contextmanager
def open_sftp(params: dict[str, Any]) -> Iterator[paramiko.SFTPClient]:
    """Open the SFTP subsystem without a remote terminal."""
    command = ssh_command(params, unattended=True, subsystem="sftp")
    timeout = params["timeout_socket"]
    command[1:1] = [
        "-o",
        f"ConnectTimeout={timeout}",
        "-o",
        "NumberOfPasswordPrompts=1",
    ]
    stream, child = socket.socketpair()
    with (
        stream,
        child,
        tempfile.TemporaryFile() as errors,
        ssh_launcher(command, params.get("auth_password")) as argv,
    ):
        stream.settimeout(timeout)
        with subprocess.Popen(
            argv,
            stdin=child.fileno(),
            stdout=child.fileno(),
            stderr=errors,
            start_new_session=True,
        ) as process:
            child.close()
            try:
                channel = cast("paramiko.Channel", _SFTPChannel(stream))
                with paramiko.SFTPClient(channel) as client:
                    yield client
            except (EOFError, paramiko.SSHException, OSError) as exc:
                errors.seek(max(0, errors.tell() - 4096))
                reason = errors.read(4096).decode(errors="replace").strip() or str(exc)
                if password := params.get("auth_password"):
                    reason = reason.replace(password, "***")
                msg = f"OpenSSH SFTP failed: {reason}"
                raise FileTransferError(msg) from exc
            finally:
                stream.close()
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        # The SSH process group already exited.
                        pass
                    process.wait()
