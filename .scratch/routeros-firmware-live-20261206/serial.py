"""Log in on the CHR serial console and run RouterOS commands.

Run inside the container network namespace (nsenter -n), as the console
listens on 127.0.0.1:5000 there. Usage: serial.py <command>...
"""

import socket
import sys
import time


def read(s: socket.socket, seconds: float) -> bytes:
    buf = b""
    end = time.time() + seconds
    while time.time() < end:
        try:
            d = s.recv(65536)
            if not d:
                break
            buf += d
        except TimeoutError:
            pass
    return buf


s = socket.create_connection(("127.0.0.1", 5000), timeout=5)
s.settimeout(1)
out = read(s, 1)
s.sendall(b"\r\n")
out += read(s, 2)
s.sendall(b"admin+ct\r\n")
out += read(s, 2)
s.sendall(b"admin\r\n")
out += read(s, 6)
for cmd in sys.argv[1:]:
    s.sendall(cmd.encode() + b"\r\n")
    out += read(s, 6)
s.sendall(b"/quit\r\n")
out += read(s, 2)
sys.stdout.write(out.decode(errors="replace"))
