"""One-off live check of DeviceSession.reboot through a SessionPool (DEV-2).

Run inside the debian-clab VM against the Small MLAG lab's switch1.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from datetime import datetime

from network_toolkit.config import (
    DeviceConfig,
    DeviceGroup,
    GeneralConfig,
    GroupCredentials,
    NetworkConfig,
)
from network_toolkit.device import DeviceSession
from network_toolkit.platforms.mikrotik_routeros.confirmation_patterns import (
    MIKROTIK_REBOOT,
)
from network_toolkit.session_pool import SessionPool

NAME = "switch1"


def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S.%f')[:-3]}] {msg}", flush=True)


def mgmt_ip() -> str:
    out = subprocess.run(
        [
            "docker",
            "inspect",
            "-f",
            "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}",
            "clab-small-mlag-switch1",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return out


def ssh_procs(ip: str) -> list[str]:
    r = subprocess.run(["pgrep", "-af", ip], capture_output=True, text=True)
    return [line for line in r.stdout.splitlines() if "pgrep" not in line and line]


def wait_ssh(ip: str, limit: float = 300.0) -> float:
    start = time.monotonic()
    while time.monotonic() - start < limit:
        try:
            with socket.create_connection((ip, 22), timeout=3) as s:
                s.settimeout(5)
                banner = s.recv(64)
                if banner.startswith(b"SSH-"):
                    return time.monotonic() - start
        except OSError:
            pass
        time.sleep(3)
    raise TimeoutError(f"{ip}:22 gave no SSH banner within {limit} s")


def main() -> int:
    ip = mgmt_ip()
    log(f"switch1 management IPv4 from docker inspect: {ip}")
    config = NetworkConfig(
        general=GeneralConfig(ssh_strict_host_key_checking=False),
        devices={NAME: DeviceConfig(host=ip, device_type="mikrotik_routeros")},
        device_groups={
            "switches": DeviceGroup(
                description="lab switches",
                members=[NAME],
                credentials=GroupCredentials(user="admin", password="admin"),
            )
        },
    )

    def create() -> DeviceSession:
        log("create() called: new DeviceSession")
        return DeviceSession(NAME, config)

    pool = SessionPool()
    result: dict[str, object] = {"ip": ip}

    # b. open through the pool, identity
    with pool.session(NAME, create) as session:
        first = session
        log(f"session: {session!r}")
        out = session.execute_command("/system identity print")
        log(f"/system identity print ->\n{out}")

        # c. ssh processes before
        before = ssh_procs(ip)
        result["ssh_before"] = before
        log(f"ssh processes to {ip} before reboot ({len(before)}):")
        for p in before:
            log(f"  {p}")

        # d. reboot
        t0 = time.monotonic()
        try:
            rv = session.reboot(
                "/system/reboot", MIKROTIK_REBOOT, description="live check reboot"
            )
            result["reboot_return"] = rv
            log(f"reboot() returned after {time.monotonic() - t0:.2f} s: {rv!r}")
        except Exception as exc:  # noqa: BLE001 - record whatever happens
            result["reboot_exception"] = f"{type(exc).__name__}: {exc}"
            log(
                f"reboot() raised after {time.monotonic() - t0:.2f} s: "
                f"{type(exc).__name__}: {exc}"
            )
        result["is_connected_after_reboot"] = session.is_connected
        log(f"session.is_connected after reboot: {session.is_connected}")
        log(f"session repr after reboot: {session!r}")
    log(f"pool still holds the same object: {pool.get(NAME) is first}")

    time.sleep(1)
    after = ssh_procs(ip)
    result["ssh_after"] = after
    log(f"ssh processes to {ip} after reboot ({len(after)}):")
    for p in after:
        log(f"  {p}")
    gone = [p for p in before if p not in after]
    result["old_ssh_gone"] = len(gone) == len(before) and len(before) > 0
    log(f"old ssh process(es) gone: {result['old_ssh_gone']}")

    # e. wait for SSH, reconnect via same pool
    # Give the CHR time to actually go down before polling the banner.
    time.sleep(10)
    waited = wait_ssh(ip)
    log(f"SSH banner back after {waited + 10:.0f} s (incl. 10 s initial pause)")
    # sshd may answer before login works; retry the pool a few times.
    for attempt in range(1, 13):
        try:
            with pool.session(NAME, create) as session:
                log(
                    f"reconnect attempt {attempt}: session is first object: "
                    f"{session is first}; {session!r}"
                )
                ident = session.execute_command("/system identity print")
                log(f"/system identity print ->\n{ident}")
                res = session.execute_command("/system resource print")
                log(f"/system resource print ->\n{res}")
                for line in res.splitlines():
                    if "uptime" in line:
                        result["uptime_after_reconnect"] = line.strip()
                procs = ssh_procs(ip)
                result["ssh_after_reconnect"] = procs
                log(f"ssh processes to {ip} after reconnect ({len(procs)}):")
                for p in procs:
                    log(f"  {p}")
            break
        except Exception as exc:  # noqa: BLE001
            log(f"reconnect attempt {attempt} failed: {type(exc).__name__}: {exc}")
            time.sleep(10)
    else:
        log("reconnect failed after 12 attempts")
        pool.close_all()
        print(json.dumps(result, indent=2))
        return 1

    pool.close_all()
    log(f"after pool.close_all, ssh processes to {ip}: {ssh_procs(ip)}")
    print("RESULT " + json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
