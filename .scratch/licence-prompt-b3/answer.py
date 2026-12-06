"""Answer the RouterOS first-login licence prompt once over an interactive SSH PTY."""
import os, pty, select, sys, time
host, known = sys.argv[1], sys.argv[2]
pid, fd = pty.fork()
if pid == 0:
    os.execvp("sshpass", ["sshpass", "-p", "admin", "ssh", "-tt", "-o", f"UserKnownHostsFile={known}", f"admin@{host}"])
buf, answered, end = b"", False, time.time() + 25
while time.time() < end:
    r, _, _ = select.select([fd], [], [], 0.5)
    if not r:
        continue
    try:
        data = os.read(fd, 4096)
    except OSError:
        break
    buf += data
    if b"\x1b[6n" in data:
        os.write(fd, b"\x1b[24;80R")
    if not answered and b"software license? [Y/n]" in buf:
        os.write(fd, b"n\r"); answered = True
    if answered and buf.rstrip().endswith(b">"):
        os.write(fd, b"/quit\r"); time.sleep(1); break
sys.stdout.write(buf.decode(errors="replace")[-400:])
