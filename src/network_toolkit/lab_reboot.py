"""A RouterOS reboot and the saved evidence that proves its recovery."""

from __future__ import annotations

import json
import re
import signal
import socket
import time
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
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
GUEST_PLATFORMS = {
    "mikrotik_chr": frozenset({"mikrotik_routeros"}),
    "nvidia_cumulusvx": intent.CUMULUS,
    # Power loss only: a reboot supports RouterOS only.
    "cisco_iol": frozenset({"cisco_iosxe"}),
}
LINUX_UPTIME = "cat /proc/uptime"
IOS_UPTIME = "show version"
MINUTE_NS = 60 * 1_000_000_000
# IOS gives its uptime in whole minutes, cut down (ADR 0011).
UPTIME_RESOLUTION_NS = {"cisco_iol": MINUTE_NS}
# The parts of an IOS uptime, in the order IOS gives them. A reply with years
# gives an error: no lab switch runs a year, and the length of an IOS year
# was not measured.
_IOS_MINUTES = {"week": 7 * 24 * 60, "day": 24 * 60, "hour": 60, "minute": 1}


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
    # A reboot supports RouterOS only; a power operation every guest kind.
    platforms = (
        GUEST_PLATFORMS.get(node.kind) if power or node.kind == "mikrotik_chr" else None
    )
    if device.ssh_config_host:
        # The checks below prove the target by its topology address, which an
        # SSH config entry could route away from.
        msg = (
            f"{operation} target {switch!r} must carry no ssh_config_host: a lab "
            "switch is reached at its topology management address."
        )
        raise lab.LabError(msg)
    if (
        platforms is None
        or device.device_type not in platforms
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


def _restarted(
    before: int, after: int, elapsed_ns: int, resolution_ns: int = 0
) -> bool:
    """A lower uptime whose highest value the reading allows fits since dispatch."""
    return 0 <= after < before and after + resolution_ns <= elapsed_ns


def cable_ends(topology: lab.Lab, switch: str) -> tuple[lab.Point, ...]:
    """The switch's own end of each of its data cables, in topology order."""
    return tuple(
        end
        for left, right in topology.links
        for end in (left, right)
        if end.node == switch
    )


def _guest_nics(topology: lab.Lab, switch: str) -> dict[lab.Point, lab.Qemu]:
    """The QEMU NIC behind the switch's own end of each of its data cables."""
    nics = {end: topology.qemu(end) for end in cable_ends(topology, switch)}
    found = {end: nic for end, nic in nics.items() if nic is not None}
    if not found or len(found) != len(nics):
        msg = f"{switch} has no data cables on a QEMU guest in the lab"
        raise lab.LabError(msg)
    return found


def _set_cables(session: lab.Session, ends: Sequence[lab.Point], state: str) -> None:
    """Set every cable at once, as a switch's ports go down together."""
    with ThreadPoolExecutor(max_workers=len(ends)) as jobs:
        futures = [jobs.submit(session.set_link, str(end), state) for end in ends]
        errors = [error for job in futures if (error := job.exception())]
    if errors:
        raise lab.LabError("; ".join(str(error) for error in errors))


def _cables_follow_guest(
    session: lab.Session,
    monitor: lab.Monitor,
    switch: str,
    number: int,
    nics: Mapping[lab.Point, lab.Qemu],
    *,
    change_cables: bool = True,
) -> None:
    """Take the switch's cables down when its guest resets and each back up when the guest starts that port.

    A switch on hardware keeps its ports up while it shuts down, loses carrier
    when it restarts and gets it back when the booted system starts its ports.
    A CHR keeps carrier throughout, so Networka reads both moments from the
    QEMU monitor and sets the cables as a cable step does. QEMU's RESET event
    is the guest's restart after RouterOS ran its shutdown. A guest sets the
    receive filter of a NIC when it starts that port, and QEMU reports the
    change as NIC_RX_FILTER_CHANGED, once per NIC until it is asked for the
    filter. RouterOS's shutdown uses that one report up, so each NIC is asked
    right after the reset (docs/lab-tests.md).
    """
    missing = f"no reset of {switch}"
    try:
        while (reset := monitor.event())["event"] != "RESET":
            pass
        session.mark(
            "reboot_reset" if change_cables else "reboot_guest_reset",
            switch=switch,
            number=number,
            cables=[str(end) for end in nics],
            qemu=reset,
            **(
                {"nics": {str(end): nic.nic for end, nic in nics.items()}}
                if not change_cables
                else {}
            ),
        )
        missing = f"no port start behind {', '.join(map(str, nics))}"
        asked = {
            str(end): monitor.command("query-rx-filter", {"name": nic.nic})
            for end, nic in nics.items()
        }
        # Each reply lists up to 4096 VLAN IDs, which no check reads.
        for reply in asked.values():
            for nic_filter in reply["reply"]["return"]:
                nic_filter.pop("vlan-table", None)
        if change_cables:
            session.mark(
                "reboot_ports_watched", switch=switch, number=number, qmp=asked
            )
            _set_cables(session, list(nics), "down")
        waiting = {nic.nic: end for end, nic in nics.items()}
        with ThreadPoolExecutor(max_workers=len(nics)) as jobs:
            up = []
            while waiting:
                missing = (
                    f"no port start behind {', '.join(map(str, waiting.values()))}"
                )
                event = monitor.event()
                if event["event"] != "NIC_RX_FILTER_CHANGED":
                    continue
                end = waiting.pop(event.get("data", {}).get("name"), None)
                if end is None:
                    continue
                session.mark(
                    "reboot_port_started"
                    if change_cables
                    else "reboot_guest_port_started",
                    switch=switch,
                    number=number,
                    point=str(end),
                    qemu=event,
                )
                # The ports start within a fraction of a second of each other, so
                # no cable waits for the one before it.
                if change_cables:
                    up.append(jobs.submit(session.set_link, str(end), "up"))
            errors = [error for job in up if (error := job.exception())]
    except _Deadline:
        msg = f"QEMU reported {missing} before the recovery deadline."
        raise lab.LabError(msg) from None
    if errors:
        raise lab.LabError("; ".join(str(error) for error in errors))


@contextmanager
def _observe_guest(session: lab.Session, switch: str, number: int) -> Iterator[None]:
    """Observe the reboot while carrier stays up and management checks proceed."""
    try:
        nics = _guest_nics(session.lab, switch)
        monitor = lab.Monitor(next(iter(nics.values())))
    except (OSError, ValueError, lab.LabError) as error:
        session.mark(
            "reboot_guest_error", switch=switch, number=number, reason=str(error)
        )
        yield
        return
    with ThreadPoolExecutor(max_workers=1) as jobs:
        observed = jobs.submit(
            _cables_follow_guest,
            session,
            monitor,
            switch,
            number,
            nics,
            change_cables=False,
        )
        try:
            yield
        finally:
            monitor.close()
            try:
                observed.result()
            except (OSError, KeyError, TypeError, ValueError, lab.LabError) as error:
                session.mark(
                    "reboot_guest_error",
                    switch=switch,
                    number=number,
                    reason=str(error),
                )


def guest_timing(
    events: Sequence[Mapping[str, Any]],
    switch: str,
    number: int,
    start_ns: int,
    end_ns: int,
    zero: int,
    *,
    cables_down: bool,
) -> dict[str, Any]:
    """Use QEMU's event times and independently record carrier confirmation."""
    own = [e for e in events if e.get("switch") == switch and e.get("number") == number]
    reset_name = "reboot_reset" if cables_down else "reboot_guest_reset"
    port_name = "reboot_port_started" if cables_down else "reboot_guest_port_started"
    result: dict[str, Any] = {"reset_s": None, "ports": {}}

    def qemu_time(row: Mapping[str, Any], kind: str) -> int:
        event = row["qemu"]
        stamp = event["timestamp"]
        epoch = stamp["seconds"] * NS + stamp["microseconds"] * 1000
        if event["event"] != kind or not start_ns <= epoch <= min(
            row["epoch_ns"], end_ns
        ):
            msg = f"The QEMU {kind} time is outside its recorded window."
            raise ValueError(msg)
        return int(epoch)

    try:
        resets = [e for e in own if e["name"] == reset_name]
        if len(resets) != 1:
            msg = next(
                (str(e["reason"]) for e in own if e["name"] == "reboot_guest_error"),
                "No QEMU reset was recorded for this reboot.",
            )
            raise ValueError(msg)
        [reset] = resets
        reset_ns = qemu_time(reset, "RESET")
        result["reset_s"] = (reset_ns - zero) / NS
        watched: Mapping[str, Any] = next(
            (e["qmp"] for e in own if e["name"] == "reboot_ports_watched"), {}
        )
        for point in reset["cables"]:
            ports = [e for e in own if e["name"] == port_name and e["point"] == point]
            row: dict[str, Any] = {"guest_start_s": None, "carrier_up_s": None}
            result["ports"][point] = row
            if not ports:
                row["reason"] = "No QEMU port start was recorded."
                continue
            [port] = ports
            started = qemu_time(port, "NIC_RX_FILTER_CHANGED")
            nic = (
                watched[point]["request"]["arguments"]["name"]
                if cables_down
                else reset["nics"][point]
            )
            if started < reset_ns or port["qemu"]["data"]["name"] != nic:
                msg = f"The QEMU port start at {point} does not match the recorded reboot."
                raise ValueError(msg)
            row["guest_start_s"] = (started - zero) / NS
            if cables_down:
                changes = [
                    e["epoch_ns"]
                    for e in events
                    if e["name"] == "cable_observed"
                    and e["point"] == point
                    and e["state"] == "up"
                    and e["confirmed"]
                    and port["epoch_ns"] <= e["epoch_ns"] < end_ns
                ]
                if len(changes) == 1:
                    row["carrier_up_s"] = (changes[0] - zero) / NS
                else:
                    row["reason"] = "Carrier return was not confirmed."
    except (KeyError, TypeError, ValueError) as error:
        result["reason"] = str(error)
    return result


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
    measure_delivery: bool = False,
) -> None:
    validate_target(client, session.lab, switch)
    nics = _guest_nics(session.lab, switch) if cables_down else {}
    before = routeros.read_uptime(client, switch, **options)
    before_ns = routeros.uptime_ns(before)
    if before_ns <= 0:
        msg = f"Cannot prove a lower uptime after reboot of {switch}."
        raise lab.LabError(msg)
    dispatch = session.mark("reboot_start", switch=switch, number=number, uptime=before)

    def send() -> None:
        command = routeros.reboot(client, switch, **options)
        session.mark("reboot_command", switch=switch, number=number, reply=command)

    with (
        _deadline(recovery_deadline_s, since_ns=dispatch["mono_ns"]),
        _observe_guest(session, switch, number)
        if measure_delivery and not cables_down
        else nullcontext(),
    ):
        if cables_down:
            # Held before the command is sent, so the reset cannot be missed.
            with session.hold_monitor(next(iter(nics.values()))) as monitor:
                send()
                _cables_follow_guest(session, monitor, switch, number, nics)
        else:
            send()
        wait_uptime(
            client, session, {switch: before_ns}, number, dispatch, options, "reboot"
        )
        wait_recovered(client, session, switch, number, items, options, "reboot")


def read_uptime(
    client: NetworkaClient, switch: str, kind: str, options: Mapping[str, Any]
) -> dict[str, Any]:
    if kind == "nvidia_cumulusvx":
        return {LINUX_UPTIME: intent.read(client, switch, LINUX_UPTIME, options)}
    if kind == "cisco_iol":
        return {IOS_UPTIME: intent.read(client, switch, IOS_UPTIME, options)}
    return routeros.read_uptime(client, switch, **options)


def ios_uptime_ns(text: str) -> int:
    """The uptime of an IOS `show version` reply, which counts whole minutes.

    The reply has one line such as `sw1 uptime is 3 hours, 49 minutes`; IOL
    gives `0 minutes` in its first minute.
    """
    invalid = ValueError("Invalid IOS uptime reply")
    lines = re.findall(r"^\S+ uptime is (.+)$", text, re.MULTILINE)
    if len(lines) != 1:
        raise invalid
    units = list(_IOS_MINUTES)
    minutes = after = 0
    for part in lines[0].rstrip().split(", "):
        match = re.fullmatch(r"(\d+) (week|day|hour|minute)s?", part)
        if not match or units.index(match[2]) < after:
            raise invalid
        after = units.index(match[2]) + 1
        minutes += int(match[1]) * _IOS_MINUTES[match[2]]
    return minutes * MINUTE_NS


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
    if kind == "cisco_iol":
        return ios_uptime_ns(intent.reply_output(reading, IOS_UPTIME))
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
                before_ns,
                after_ns,
                observed["mono_ns"] - dispatch["mono_ns"],
                UPTIME_RESOLUTION_NS.get(kind, 0),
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
        if _restarted(before, after, elapsed, UPTIME_RESOLUTION_NS.get(kind, 0)):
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
    try:
        recovered = intent.replay_intent(items, intent.load_json(path.read_text()))
    except intent.IntentError as error:
        msg = f"{path}: {error.message}"
        raise intent.IntentError(msg) from None
    return {**checked, "verdict": recovered.verdict}


def _qmp_reply(reply: Mapping[str, Any], command: str, arguments: set[str]) -> bool:
    request = reply["request"]
    return (
        request["execute"] == command
        and set(request["arguments"]) == arguments
        and isinstance(request["arguments"]["name"], str)
        and request.get("id") is not None
        and reply["reply"].get("id") == request["id"]
        and "return" in reply["reply"]
    )


def _cable_change(
    events: Sequence[Mapping[str, Any]],
    topology: lab.Lab,
    end: lab.Point,
    state: str,
    window: tuple[int, int],
) -> tuple[Mapping[str, Any], str]:
    """Prove one cable change of the switch's end inside `window`; return when it was seen and its guest NIC."""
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
            _qmp_reply(reply, "set_link", {"name", "up"})
            and reply["request"]["arguments"]["up"] is (state == "up")
            for reply in applied["qmp"].values()
        )
        or observed["confirmed"] is not True
        or observed["far"] != ([] if str(peer) in guests else [str(peer)])
        or observed["mono_ns"] < applied["mono_ns"]
    ):
        msg = f"The saved {state} change of {end} does not show both ends {state}."
        raise ValueError(msg)
    nic = applied["qmp"][str(end)]["request"]["arguments"]["name"]
    return observed, str(nic)


def _saved_cables(
    folder: Path, switch: str, saved: Sequence[str]
) -> tuple[lab.Lab, tuple[lab.Point, ...]]:
    topology = lab.parse_topology(json.loads((folder / lab.TOPOLOGY_DATA).read_text()))
    ends = cable_ends(topology, switch)
    if not ends or list(saved) != [str(end) for end in ends]:
        msg = "The saved cables do not match the switch's cables in the lab."
        raise ValueError(msg)
    return topology, ends


def cables_proof(
    folder: Path,
    events: Sequence[Mapping[str, Any]],
    switch: str,
    number: int,
    start: Mapping[str, Any],
    booted_ns: int,
    *,
    rejoin_timing: bool = False,
) -> dict[str, Any]:
    """Prove every cable of the switch went down at its guest's reset and up when the guest started that port."""
    own = [e for e in events if e.get("number") == number and e.get("switch") == switch]
    [command] = [e for e in own if e["name"] == "reboot_command"]
    [reset] = [e for e in own if e["name"] == "reboot_reset"]
    [watched] = [e for e in own if e["name"] == "reboot_ports_watched"]
    topology, ends = _saved_cables(folder, switch, reset["cables"])
    started = [e for e in own if e["name"] == "reboot_port_started"]
    if sorted(e["point"] for e in started) != sorted(str(end) for end in ends):
        msg = "The saved port starts do not match the switch's cables in the lab."
        raise ValueError(msg)
    if not (
        reset["qemu"]["event"] == "RESET"
        and command["mono_ns"] <= reset["mono_ns"] <= watched["mono_ns"]
        and all(watched["mono_ns"] <= e["mono_ns"] for e in started)
    ):
        msg = "The saved reset and port starts are out of order."
        raise ValueError(msg)
    origin = start["mono_ns"]
    ports = []
    up_times = []
    for end in ends:
        [port] = [e for e in started if e["point"] == str(end)]
        down, nic = _cable_change(
            events, topology, end, "down", (watched["mono_ns"], port["mono_ns"])
        )
        up, up_nic = _cable_change(
            events, topology, end, "up", (port["mono_ns"], booted_ns)
        )
        asked = watched["qmp"][str(end)]
        if not (
            _qmp_reply(asked, "query-rx-filter", {"name"})
            and asked["request"]["arguments"]["name"] == nic
            and port["qemu"]["event"] == "NIC_RX_FILTER_CHANGED"
            and port["qemu"]["data"]["name"] == nic
        ):
            msg = f"The saved port start of {end} is not that of its guest NIC {nic}."
            raise ValueError(msg)
        if rejoin_timing:
            elapsed = up["mono_ns"] - origin
            if (
                up_nic != nic
                or type(stamp := up.get("epoch_ns")) is not int
                or type(dispatch := start.get("epoch_ns")) is not int
                or not dispatch < stamp
                or abs(stamp - dispatch - elapsed) >= lab.CLOCK_LIMIT_NS
            ):
                msg = f"The saved carrier up time of {end} cannot be matched to reboot dispatch."
                raise ValueError(msg)
            up_times.append(stamp)
        ports.append(
            {
                "cable": str(end),
                "nic": nic,
                "down_s": (down["mono_ns"] - origin) / NS,
                "started_s": (port["mono_ns"] - origin) / NS,
                "up_s": (up["mono_ns"] - origin) / NS,
            }
        )
    result = {
        "cables": [str(end) for end in ends],
        "reset_s": (reset["mono_ns"] - origin) / NS,
        "down_s": max(port["down_s"] for port in ports),
        "up_s": max(port["up_s"] for port in ports),
        "ports": ports,
    }
    if up_times:
        result.update(dispatch_ns=start["epoch_ns"], cables_up_ns=max(up_times))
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
    rejoin_timing: bool = False,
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
                    folder,
                    events,
                    switch,
                    number,
                    start,
                    start["mono_ns"] + elapsed_ns,
                    rejoin_timing=rejoin_timing,
                )
            )
        elif any(e["name"] == "reboot_reset" for e in own):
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
