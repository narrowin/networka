"""A RouterOS reboot and the saved evidence that proves its recovery."""

from __future__ import annotations

import json
import selectors
import signal
import socket
import time
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from network_toolkit import intent, lab
from network_toolkit.inventory.resolve import resolve_named_targets
from network_toolkit.platforms.mikrotik_routeros import intent as routeros
from network_toolkit.traffic import NS

if TYPE_CHECKING:
    from network_toolkit.client import NetworkaClient

# RouterOS accepted password logins spaced five seconds apart on the Small lab.
POLL_S = 5
GUEST_PLATFORMS = {"mikrotik_chr": "mikrotik_routeros", "nvidia_cumulusvx": "linux"}
LINUX_UPTIME = "cat /proc/uptime"
# A running CHR sends its SSH greeting within milliseconds; one second without it
# means the switch stopped answering. Tries start every 0.2 s, well below a fast
# LACP interval. On the way back, one 5 s try at a time showed the greeting on a
# 5.2 s grid, which fit a greeting about 1.2 s after the try began, and one-second
# tries saw it late too; those runs saved no greeting time. The wait back
# therefore opens a connection every 0.2 s, holds each up to 5 s and takes the
# first greeting. With it, four 7.26rc1 lab runs measured the greeting 8.3 to
# 10.5 ms after its connection was made and the cables up 56 to 70 ms after the
# greeting. In two of them that connection had been opened 1.01 s and 4.13 s
# before it was made; whether the switch had not yet answered or the host delayed
# the SYN (for example by ARP) was not checked, so the runs do not show when
# RouterOS could first have answered (docs/lab-tests.md).
ANSWER_TIMEOUT_S = 1.0
ANSWER_POLL_S = 0.2
GREETING_HOLD_S = 5.0


def validate_target(
    client: NetworkaClient,
    topology: lab.Lab,
    switch: str,
    operation: str = "Reboot",
    *,
    power: bool = False,
) -> None:
    node = topology.node(switch)
    targets = resolve_named_targets(client.config, switch)
    if (
        targets.resolved_devices != [switch]
        or targets.unknown_targets
        or switch in client.groups
        or switch not in client.devices
    ):
        msg = f"{operation} target {switch!r} must identify one lab device."
        raise lab.LabError(msg)
    device = client.devices[switch]
    container = lab.containers(topology.name).get(switch)
    platform = (
        GUEST_PLATFORMS.get(node.kind)
        if power
        else ("mikrotik_routeros" if node.kind == "mikrotik_chr" else None)
    )
    if (
        platform is None
        or device.device_type != platform
        or device.host != node.address
        or container is None
        or container.address != node.address
    ):
        msg = f"{operation} target {switch!r} must be a supported switch at its topology management address."
        raise lab.LabError(msg)


class _Deadline(BaseException):
    """Escape even an in-progress transport call that catches ordinary exceptions."""


@contextmanager
def _deadline(
    seconds: float, operation: str = "Switch recovery", since_ns: int | None = None
) -> Iterator[None]:
    # Local live runs execute on the Linux lab host. A blocked SSH read must also
    # respect the recovery deadline, including during a full set of state checks.
    # since_ns starts the deadline at the dispatch mark that the proof measures from.
    def expired(_number: int, _frame: object) -> None:
        raise _Deadline

    left = seconds
    if since_ns is not None:
        left -= (time.monotonic_ns() - since_ns) / NS
    previous = signal.signal(signal.SIGALRM, expired)
    # A zero timer would disable the alarm instead of expiring at once.
    timer = signal.setitimer(signal.ITIMER_REAL, max(0.000001, left))
    start = time.monotonic()
    try:
        yield
    except _Deadline:
        msg = f"{operation} exceeded {seconds:g} s."
        raise lab.LabError(msg) from None
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        if timer[0]:
            signal.setitimer(
                signal.ITIMER_REAL,
                max(0.000001, timer[0] - (time.monotonic() - start)),
                timer[1],
            )


def ssh_ready(host: str, port: int, timeout: float = POLL_S) -> bool:
    # Read the SSH greeting without a login while the switch is booting.
    try:
        with socket.create_connection((host, port), timeout=timeout) as connection:
            with connection.makefile("rb") as stream:
                return stream.readline(256).startswith(b"SSH-")
    except OSError:
        return False


def _restarted(before: int, after: int, elapsed_ns: int) -> bool:
    return 0 <= after < before and after <= elapsed_ns


def cable_ends(topology: lab.Lab, switch: str) -> tuple[lab.Point, ...]:
    """The switch's own end of each of its data cables, in topology order."""
    return tuple(
        end
        for left, right in topology.links
        for end in (left, right)
        if end.node == switch
    )


def _wait_silent(host: str, port: int) -> int:
    """Try the SSH greeting every ANSWER_POLL_S until a try gets none; return its start."""
    while True:
        tried = time.monotonic_ns()
        if not ssh_ready(host, port, ANSWER_TIMEOUT_S):
            return tried
        time.sleep(max(0.0, ANSWER_POLL_S - (time.monotonic_ns() - tried) / NS))


@dataclass
class _Try:
    connection: socket.socket
    opened_ns: int
    connected_ns: int = 0
    received: bytes = b""


@dataclass(frozen=True)
class Greeting:
    """When the connection that got the first greeting opened, connected and got it."""

    opened_ns: int
    connected_ns: int
    greeting_ns: int


def _first_greeting(host: str, port: int) -> Greeting:
    """Open a connection every ANSWER_POLL_S, hold each up to GREETING_HOLD_S, take the first greeting."""
    family, kind, protocol, _, address = socket.getaddrinfo(
        host, port, type=socket.SOCK_STREAM
    )[0]
    poll_ns, hold_ns = int(ANSWER_POLL_S * NS), int(GREETING_HOLD_S * NS)
    tries: list[_Try] = []
    with selectors.DefaultSelector() as selector:

        def drop(attempt: _Try) -> None:
            selector.unregister(attempt.connection)
            attempt.connection.close()
            tries.remove(attempt)

        try:
            next_ns = time.monotonic_ns()
            while True:
                now = time.monotonic_ns()
                if now >= next_ns:
                    connection = socket.socket(family, kind, protocol)
                    connection.setblocking(False)
                    connection.connect_ex(address)
                    attempt = _Try(connection, now)
                    tries.append(attempt)
                    selector.register(connection, selectors.EVENT_WRITE, attempt)
                    next_ns = now + poll_ns
                for attempt in [t for t in tries if now - t.opened_ns >= hold_ns]:
                    drop(attempt)
                wait_s = max(0.0, (next_ns - time.monotonic_ns()) / NS)
                for key, _ in selector.select(wait_s):
                    attempt = key.data
                    seen = time.monotonic_ns()
                    if not attempt.connected_ns:
                        failed = attempt.connection.getsockopt(
                            socket.SOL_SOCKET, socket.SO_ERROR
                        )
                        if failed:
                            drop(attempt)
                        else:
                            attempt.connected_ns = seen
                            selector.modify(
                                attempt.connection, selectors.EVENT_READ, attempt
                            )
                        continue
                    try:
                        data = attempt.connection.recv(256)
                    except OSError:
                        drop(attempt)
                        continue
                    attempt.received += data
                    if attempt.received.startswith(b"SSH-"):
                        return Greeting(attempt.opened_ns, attempt.connected_ns, seen)
                    if not data or len(attempt.received) >= len(b"SSH-"):
                        drop(attempt)
        finally:
            for attempt in tries:
                attempt.connection.close()


def _set_cables(session: lab.Session, ends: Sequence[lab.Point], state: str) -> None:
    """Set every cable at once, as a switch's ports go down or come up together."""
    with ThreadPoolExecutor(max_workers=len(ends)) as jobs:
        futures = [jobs.submit(session.set_link, str(end), state) for end in ends]
        errors = [error for job in futures if (error := job.exception())]
    if errors:
        raise lab.LabError("; ".join(str(error) for error in errors))


def _cables_down_during_reboot(
    client: NetworkaClient, session: lab.Session, switch: str, number: int
) -> None:
    """Take the switch's cables down once it stops answering and back up when it answers.

    A switch that reboots on hardware loses carrier on its ports while it
    reboots. A CHR keeps carrier through its reboot, so Networka sets every
    cable of the switch down and up as a cable step does. The greeting stands
    in for the ports: it stops early in the shutdown, and the cables hold the
    ports down until it returns (docs/lab-tests.md).
    """
    ends = cable_ends(session.lab, switch)
    if not ends:
        msg = f"{switch} has no data cables in the lab"
        raise lab.LabError(msg)
    port = client.devices[switch].port or client.config.general.port
    host = session.lab.node(switch).address
    tried = _wait_silent(host, port)
    session.mark(
        "reboot_silent",
        switch=switch,
        number=number,
        tried_mono_ns=tried,
        cables=[str(end) for end in ends],
    )
    _set_cables(session, ends, "down")
    greeting = _first_greeting(host, port)
    session.mark(
        "reboot_answering",
        switch=switch,
        number=number,
        tried_mono_ns=greeting.opened_ns,
        connected_mono_ns=greeting.connected_ns,
        greeting_mono_ns=greeting.greeting_ns,
    )
    _set_cables(session, ends, "up")


def run(
    client: NetworkaClient,
    session: lab.Session,
    switch: str,
    number: int,
    recovery_deadline_s: float,
    items: list[intent.IntentItem],
    options: Mapping[str, Any],
    *,
    cables_down: bool = False,
) -> None:
    validate_target(client, session.lab, switch)
    before = routeros.read_uptime(client, switch, **options)
    before_ns = routeros.uptime_ns(before)
    if before_ns <= 0:
        msg = f"Cannot prove a lower uptime after reboot of {switch}."
        raise lab.LabError(msg)
    dispatch = session.mark("reboot_start", switch=switch, number=number, uptime=before)
    with _deadline(recovery_deadline_s, since_ns=dispatch["mono_ns"]):
        command = routeros.reboot(client, switch, **options)
        session.mark("reboot_command", switch=switch, number=number, reply=command)
        if cables_down:
            _cables_down_during_reboot(client, session, switch, number)
        wait_uptime(
            client, session, {switch: before_ns}, number, dispatch, options, "reboot"
        )
        wait_recovered(client, session, switch, number, items, options, "reboot")


def read_uptime(
    client: NetworkaClient, switch: str, kind: str, options: Mapping[str, Any]
) -> dict[str, Any]:
    if kind == "nvidia_cumulusvx":
        return {LINUX_UPTIME: intent.read(client, switch, LINUX_UPTIME, options)}
    return routeros.read_uptime(client, switch, **options)


def uptime_ns(reading: Mapping[str, Any], kind: str) -> int:
    if kind == "nvidia_cumulusvx":
        text = intent.reply_output(reading, LINUX_UPTIME)
        uptime = text.split()[0] if text.split() else ""
        seconds, sep, fraction = uptime.partition(".")
        if (
            not sep
            or not seconds.isascii()
            or not seconds.isdecimal()
            or not (len(fraction) == 2 and fraction.isascii() and fraction.isdecimal())
        ):
            msg = "Invalid Linux uptime reply"
            raise ValueError(msg)
        return int(seconds) * 1_000_000_000 + int(fraction) * 10_000_000
    return routeros.uptime_ns(reading)


def wait_uptime(
    client: NetworkaClient,
    session: lab.Session,
    before: Mapping[str, int],
    number: int,
    dispatch: Mapping[str, Any],
    options: Mapping[str, Any],
    operation: str,
) -> None:
    """Poll every switch until each shows an uptime lower than `before` since dispatch."""
    pending = dict(before)
    while pending:
        time.sleep(POLL_S)
        for switch, before_ns in list(pending.items()):
            port = client.devices[switch].port or client.config.general.port
            if not ssh_ready(session.lab.node(switch).address, port):
                continue
            kind = session.lab.node(switch).kind
            reading = read_uptime(client, switch, kind, options)
            observed = session.mark(
                f"{operation}_uptime", switch=switch, number=number, uptime=reading
            )
            try:
                after_ns = uptime_ns(reading, kind)
            except ValueError:
                continue
            if _restarted(
                before_ns, after_ns, observed["mono_ns"] - dispatch["mono_ns"]
            ):
                del pending[switch]


def wait_recovered(
    client: NetworkaClient,
    session: lab.Session,
    target: str,
    number: int,
    items: list[intent.IntentItem],
    options: Mapping[str, Any],
    operation: str,
    *,
    poll_s: float = POLL_S,
) -> None:
    try_number = 0
    while True:
        try_number += 1
        directory = session.directory / "recovery" / str(number) / str(try_number)
        # The start and fault checks read every device, so first logins overlap.
        checked = intent.run_intent(
            client,
            items,
            directory,
            parallel=operation in {"start", "fault"},
            **options,
        )
        session.mark(
            f"{operation}_state_checked",
            switch=target,
            number=number,
            try_number=try_number,
            verdict=checked.verdict,
        )
        if checked.verdict == "pass":
            return
        time.sleep(poll_s)


def uptime_proof(
    events: Sequence[Mapping[str, Any]],
    before: int,
    start: Mapping[str, Any],
    switch: str,
    number: int,
    operation: str,
    kind: str = "mikrotik_chr",
) -> tuple[int, int]:
    for event in events:
        if (
            event["name"] != f"{operation}_uptime"
            or event.get("number") != number
            or event.get("switch") != switch
        ):
            continue
        try:
            after = uptime_ns(event["uptime"], kind)
        except ValueError:
            continue
        elapsed = event["mono_ns"] - start["mono_ns"]
        if _restarted(before, after, elapsed):
            return after, elapsed
    msg = "The recorded uptime does not prove a new boot."
    raise ValueError(msg)


def recovery_proof(
    folder: Path,
    events: Sequence[Mapping[str, Any]],
    target: str,
    number: int,
    items: list[intent.IntentItem],
    operation: str,
) -> Mapping[str, Any]:
    checks = [
        e
        for e in events
        if e["name"] == f"{operation}_state_checked"
        and e.get("number") == number
        and e.get("switch") == target
    ]
    if not checks:
        msg = "No full recovery state check completed before the run stopped."
        raise ValueError(msg)
    checked = checks[-1]
    try_number = int(checked["try_number"])
    path = folder / "recovery" / str(number) / str(try_number) / intent.EVIDENCE_FILE
    recovered = intent.replay_intent(items, intent.load_json(path.read_text()))
    return {**checked, "verdict": recovered.verdict}


def _set_link_reply(reply: Mapping[str, Any], *, up: bool) -> bool:
    request = reply["request"]
    return (
        request["execute"] == "set_link"
        and set(request["arguments"]) == {"name", "up"}
        and isinstance(request["arguments"]["name"], str)
        and request["arguments"]["up"] is up
        and reply["reply"].get("id") == request.get("id") == 2
        and "return" in reply["reply"]
    )


def _cable_change(
    events: Sequence[Mapping[str, Any]],
    topology: lab.Lab,
    end: lab.Point,
    state: str,
    window: tuple[int, int],
) -> int:
    """Prove one cable change of the switch's end inside `window`; return when it was seen."""
    low, high = window
    peer = topology.peer(end)
    found = {
        name: [
            e
            for e in events
            if e["name"] == name
            and e.get("point") == str(end)
            and e.get("state") == state
            and low <= e["mono_ns"] <= high
        ]
        for name in ("cable_applied", "cable_observed")
    }
    if any(len(changes) != 1 for changes in found.values()):
        msg = f"Expected one {state} change of {end} in its reboot window."
        raise ValueError(msg)
    [applied], [observed] = found["cable_applied"], found["cable_observed"]
    guests = set(applied["qmp"])
    needed = {str(end)} | (
        {str(peer)} if topology.node(peer.node).kind == "mikrotik_chr" else set()
    )
    if (
        applied["errors"]
        or not needed <= guests <= {str(end), str(peer)}
        or not all(
            _set_link_reply(reply, up=state == "up")
            for reply in applied["qmp"].values()
        )
        or observed["confirmed"] is not True
        or observed["far"] != ([] if str(peer) in guests else [str(peer)])
        or observed["mono_ns"] < applied["mono_ns"]
    ):
        msg = f"The saved {state} change of {end} does not show both ends {state}."
        raise ValueError(msg)
    return int(observed["mono_ns"])


def cables_proof(
    folder: Path,
    events: Sequence[Mapping[str, Any]],
    switch: str,
    number: int,
    start: Mapping[str, Any],
    booted_ns: int,
) -> dict[str, Any]:
    """Prove every cable of the switch went down after it stopped answering and up after it answered."""
    own = [e for e in events if e.get("number") == number and e.get("switch") == switch]
    [command] = [e for e in own if e["name"] == "reboot_command"]
    [silent] = [e for e in own if e["name"] == "reboot_silent"]
    [answering] = [e for e in own if e["name"] == "reboot_answering"]
    topology = lab.parse_topology(json.loads((folder / lab.TOPOLOGY_DATA).read_text()))
    ends = cable_ends(topology, switch)
    if not ends or silent["cables"] != [str(end) for end in ends]:
        msg = "The saved cables do not match the switch's cables in the lab."
        raise ValueError(msg)
    # Earlier runs saved only the start of the try that got the greeting.
    returned = [
        answering[key]
        for key in ("tried_mono_ns", "connected_mono_ns", "greeting_mono_ns")
        if key in answering
    ]
    if not (
        command["mono_ns"] <= silent["tried_mono_ns"] <= silent["mono_ns"]
        and silent["mono_ns"] <= returned[0]
        and returned == sorted(returned)
        and returned[-1] <= answering["mono_ns"]
    ):
        msg = "The saved answer checks are out of order."
        raise ValueError(msg)
    down = [
        _cable_change(
            events, topology, end, "down", (silent["mono_ns"], answering["mono_ns"])
        )
        for end in ends
    ]
    up = [
        _cable_change(events, topology, end, "up", (answering["mono_ns"], booted_ns))
        for end in ends
    ]
    origin = start["mono_ns"]
    result: dict[str, Any] = {
        "cables": [str(end) for end in ends],
        "silent_s": (silent["mono_ns"] - origin) / NS,
        "down_s": (max(down) - origin) / NS,
        "answering_s": (answering["mono_ns"] - origin) / NS,
        "up_s": (max(up) - origin) / NS,
    }
    if "greeting_mono_ns" in answering:
        result.update(
            opened_s=(answering["tried_mono_ns"] - origin) / NS,
            connected_s=(answering["connected_mono_ns"] - origin) / NS,
            greeting_s=(answering["greeting_mono_ns"] - origin) / NS,
        )
    return result


def proof(
    folder: Path,
    events: Sequence[Mapping[str, Any]],
    switch: str,
    number: int,
    recovery_deadline_s: float,
    items: list[intent.IntentItem],
    *,
    cables_down: bool = False,
) -> dict[str, Any]:
    """Recheck the raw switch readings and complete lab state against the deadline."""
    result: dict[str, Any] = {
        "switch": switch,
        "verdict": "error",
        "limit_s": recovery_deadline_s,
    }
    own = [e for e in events if e.get("number") == number and e.get("switch") == switch]
    try:
        [start] = [e for e in own if e["name"] == "reboot_start"]
        [command] = [e for e in own if e["name"] == "reboot_command"]
        if command["reply"]["command"] != routeros.REBOOT:
            msg = "The recorded command is not the fixed RouterOS reboot."
            raise ValueError(msg)
        before = routeros.uptime_ns(start["uptime"])
        result["before_uptime_s"] = before / NS
        after, elapsed_ns = uptime_proof(own, before, start, switch, number, "reboot")
        result.update(after_uptime_s=after / NS, elapsed_s=elapsed_ns / NS)
        if cables_down:
            result.update(
                cables_proof(
                    folder, events, switch, number, start, start["mono_ns"] + elapsed_ns
                )
            )
        elif any(e["name"] in ("reboot_silent", "reboot_answering") for e in own):
            msg = "The saved run changed cables in a reboot that keeps them up."
            raise ValueError(msg)
        checked = recovery_proof(folder, own, switch, number, items, "reboot")
        elapsed = (checked["mono_ns"] - start["mono_ns"]) / NS
        result.update(recovered_s=elapsed, state=checked["verdict"])
        if (
            not result["elapsed_s"] <= elapsed <= recovery_deadline_s
            or checked["verdict"] != "pass"
        ):
            msg = "The full lab state did not recover within the deadline."
            raise ValueError(msg)
        if command["reply"].get("error"):
            msg = f"RouterOS did not confirm the reboot command: {command['reply']['error']}"
            raise ValueError(msg)
    except (
        OSError,
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        lab.LabError,
        intent.IntentError,
    ) as error:
        result["reason"] = str(error)
        return result
    result["verdict"] = "pass"
    return result
