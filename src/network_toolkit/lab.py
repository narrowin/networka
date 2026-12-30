"""Access to a deployed containerlab lab from the lab host.

The module reads the lab directory that containerlab writes, runs commands in a
node's network namespace, starts packet captures and ping streams, and sets a
cable down or up. It needs root on the lab host, next to
containerlab. It knows nothing about the devices in the lab.

A capture point is written `node:interface`. `node` is the containerlab node
name and `interface` is the interface name inside the node's network
namespace, for example `client1:bond0` or `switch1:tap2`.

Every action is written to `events.jsonl` with its epoch and monotonic time.
"""

from __future__ import annotations

import itertools
import json
import os
import queue
import re
import shutil
import signal
import socket
import subprocess
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, NamedTuple

from network_toolkit import traffic
from network_toolkit.exceptions import NetworkToolkitError

TOPOLOGY_DATA = "topology-data.json"
# Local namespace commands, tcpdump startup, and child shutdown normally take milliseconds.
LOCAL_TIMEOUT_S = 5.0
# Containerlab reads every lab's containers from the runtime in about 0.1 s on the lab VM.
INSPECT_TIMEOUT_S = 30.0
# A veth changes carrier within milliseconds, so 1 s is ample to see the far end follow.
CONFIRM_TIMEOUT_S = 1.0
# Read carrier several times per 100 ms ping interval while it settles.
CARRIER_POLL_S = 0.03
# The QEMU monitor answers on the loopback within milliseconds, so 3 s only catches a hung one.
QMP_TIMEOUT_S = 3.0
CLOCK_LIMIT_NS = 50_000_000


class LabError(NetworkToolkitError):
    """The lab cannot be reached, or an action on it failed."""


class Stopped(BaseException):
    """SIGTERM or SIGHUP stopped a run; it unwinds like Ctrl-C so cleanup runs."""

    def __init__(self, signum: int) -> None:
        self.signum = signum
        super().__init__(f"{signal.Signals(signum).name} received")


STOP_SIGNALS = (signal.SIGTERM, signal.SIGHUP)


@dataclass
class _StopState:
    received: int | None = None
    raised: bool = False
    holding: int = 0


_stop = _StopState()


def _on_stop_signal(signum: int, _frame: object) -> None:
    """Raise Stopped for the first signal unless cleanup holds it; ignore later ones."""
    if _stop.received is not None:
        return
    _stop.received = signum
    if not _stop.holding:
        _stop.raised = True
        raise Stopped(signum)


@contextmanager
def stop_on_signals() -> Iterator[None]:
    """Turn the first SIGTERM or SIGHUP into Stopped while a run changes the lab.

    A signal that is ignored on entry, as under nohup, stays ignored. Later
    signals are ignored so they cannot cut the cleanup short; Ctrl-C still
    interrupts it. Handlers can only be set in the main thread, so a run in
    another thread keeps the default handling. An SDK caller's own handler is
    replaced for the duration and restored afterwards.
    """
    _stop.received = None
    _stop.raised = False
    _stop.holding = 0
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = {
        number: signal.signal(number, _on_stop_signal)
        for number in STOP_SIGNALS
        if signal.getsignal(number) != signal.SIG_IGN
    }
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, signal.SIG_DFL if handler is None else handler)


def hold_stop_signal() -> None:
    """Record a stop signal without raising until the matching release."""
    _stop.holding += 1


def release_stop_signal(*, raise_held: bool) -> None:
    """End a hold. With `raise_held`, the outermost release raises a held signal."""
    _stop.holding -= 1
    if raise_held and not _stop.holding and _stop.received and not _stop.raised:
        _stop.raised = True
        raise Stopped(_stop.received)


@contextmanager
def holding_stop_signal(*, raise_held: bool) -> Iterator[None]:
    """Hold a stop signal while lab changes are undone.

    With `raise_held`, a signal that arrived during the hold is raised once
    the cleanup has finished, unless an error is already propagating.
    """
    hold_stop_signal()
    try:
        yield
    except BaseException:
        release_stop_signal(raise_held=False)
        raise
    release_stop_signal(raise_held=raise_held)


def stop_signal() -> int | None:
    """The SIGTERM or SIGHUP received since `stop_on_signals` began, if any."""
    return _stop.received


class Point(NamedTuple):
    """A capture point or cable end: a node and an interface in its namespace."""

    node: str
    interface: str

    def __str__(self) -> str:
        return f"{self.node}:{self.interface}"


@dataclass(frozen=True)
class Node:
    """One containerlab node: its name, kind, container name and management address."""

    name: str
    kind: str
    container: str
    address: str


@dataclass(frozen=True)
class Container:
    """The container of one node as containerlab reports it."""

    name: str
    id: str
    running: bool
    pid: int
    address: str


@dataclass(frozen=True)
class Qemu:
    """The QEMU NIC behind one container interface of a node that runs in QEMU."""

    pid: int
    nic: str
    tap: str
    qmp_host: str
    qmp_port: int


def point(text: str) -> Point:
    """Parse `node:interface`."""
    node, _, interface = text.partition(":")
    if not node or not interface:
        msg = f"a capture point is written node:interface, not {text!r}"
        raise LabError(msg)
    return Point(node, interface)


def run(command: list[str], timeout: float = LOCAL_TIMEOUT_S) -> str:
    """Run one command and return its output; a failure raises LabError."""
    try:
        # Its own session keeps a signal sent to Networka's process group, as on a
        # terminal hangup or a systemd stop, from killing a cleanup command.
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=True,
            start_new_session=True,
        )
    except subprocess.CalledProcessError as error:
        msg = f"{' '.join(command)} failed: {error.stderr.strip() or error.returncode}"
        raise LabError(msg) from error
    except (OSError, subprocess.TimeoutExpired) as error:
        msg = f"{' '.join(command)} failed: {error}"
        raise LabError(msg) from error
    return done.stdout


def poll[T](
    read: Callable[[], T],
    done: Callable[[T], bool],
    what: str,
    timeout: float = CONFIRM_TIMEOUT_S,
) -> T:
    """Read until `done` holds and return that reading; past `timeout` raise LabError."""
    deadline = time.monotonic() + timeout
    while True:
        reading = read()
        if done(reading):
            return reading
        if time.monotonic() >= deadline:
            msg = f"{what} after {timeout:g} s: {reading}"
            raise LabError(msg)
        time.sleep(CARRIER_POLL_S)


def containers(lab_name: str) -> dict[str, Container]:
    """The containers of a lab by node name, running or stopped.

    `inspect --all` reads the container runtime only; `inspect --name` would
    parse the topology file again and fail on any missing bind path.
    """
    output = run(
        ["containerlab", "inspect", "--all", "--details"], timeout=INSPECT_TIMEOUT_S
    )
    try:
        rows = json.loads(output).get(lab_name, [])
        return {
            str(row["Labels"]["clab-node-name"]): Container(
                str(row["Names"][0]).lstrip("/"),
                str(row["ID"]),
                row["State"] == "running",
                int(row["Pid"]),
                str((row.get("NetworkSettings") or {}).get("IPv4addr") or ""),
            )
            for row in rows
        }
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
        msg = f"containerlab inspect gave no usable details for lab {lab_name}: {error}"
        raise LabError(msg) from error


@dataclass(frozen=True)
class Lab:
    """A containerlab lab: its nodes, its links and, once loaded, the container PIDs."""

    name: str
    nodes: Mapping[str, Node]
    links: tuple[tuple[Point, Point], ...]
    pids: Mapping[str, int] = field(default_factory=dict)

    def node(self, name: str) -> Node:
        if name not in self.nodes:
            msg = f"lab {self.name} has no node {name!r}"
            raise LabError(msg)
        return self.nodes[name]

    def peer(self, end: Point) -> Point:
        """The other end of the cable that has `end` as one end."""
        for a, z in self.links:
            if end == a:
                return z
            if end == z:
                return a
        msg = f"{end} is not a cable end in lab {self.name}"
        raise LabError(msg)

    def ns(self, node: str, *command: str) -> list[str]:
        """`command` prefixed to run in the network namespace of `node`."""
        self.node(node)
        return ["nsenter", "-t", str(self.pids[node]), "-n", *command]

    def run(self, node: str, *command: str) -> str:
        return run(self.ns(node, *command))

    def link_state(self, end: Point) -> dict[str, Any]:
        """`ip -j -d link show` of one interface in its node's namespace."""
        return json.loads(
            self.run(end.node, "ip", "-j", "-d", "link", "show", "dev", end.interface)
        )[0]

    def ipv4(self, end: Point) -> str:
        """The first IPv4 address of one interface in its node's namespace."""
        found = json.loads(
            self.run(end.node, "ip", "-j", "-4", "addr", "show", "dev", end.interface)
        )
        for entry in found:
            for address in entry.get("addr_info", []):
                if address.get("family") == "inet":
                    return str(address["local"])
        msg = f"{end} has no IPv4 address"
        raise LabError(msg)

    def follows_carrier(self, end: Point) -> bool:
        """Does the deployed CHR launcher copy this veth's carrier to QEMU?"""
        if self.node(end.node).kind != "mikrotik_chr":
            return False
        match = re.fullmatch(r"eth([1-9]\d*)", end.interface)
        if not match or self.link_state(end).get("master") != f"br{match[1]}":
            return False
        # The installed containerlab can change without redeploying this node.
        # Inspect the launcher mounted when this container was created.
        launcher = Path(f"/proc/{self.pids[end.node]}/root/chr-launch.sh")
        try:
            with launcher.open() as script:
                return any(line.strip() == "follow_carrier" for line in script)
        except FileNotFoundError:
            return False

    def qemu(self, end: Point) -> Qemu | None:
        """The QEMU NIC behind `end`, or None when the node runs no QEMU.

        The interface and TAP must share a bridge or have reciprocal tc
        redirects. The TAP must be the netdev of exactly one QEMU NIC.
        Anything else raises LabError, so a QEMU monitor action never hits the
        wrong cable.
        """
        pid = qemu_process(self.pids[end.node])
        if pid is None:
            return None
        args = Path(f"/proc/{pid}/cmdline").read_bytes().decode().split("\0")
        netdevs, devices, qmp = qemu_layout(args)
        master = self.link_state(end).get("master")
        members = []
        if master:
            listed = json.loads(
                self.run(end.node, "ip", "-j", "link", "show", "master", master)
            )
            members = [m["ifname"] for m in listed if m["ifname"] in netdevs.values()]
        else:
            targets = tc_redirects(
                json.loads(
                    self.run(
                        end.node,
                        "tc",
                        "-j",
                        "filter",
                        "show",
                        "dev",
                        end.interface,
                        "ingress",
                    )
                )
            )
            if len(targets) == 1:
                tap = next(iter(targets))
                if tap in netdevs.values():
                    reverse = tc_redirects(
                        json.loads(
                            self.run(
                                end.node,
                                "tc",
                                "-j",
                                "filter",
                                "show",
                                "dev",
                                tap,
                                "ingress",
                            )
                        )
                    )
                    if reverse == {end.interface}:
                        members = [tap]
        nics = [
            devices[i] for i, tap in netdevs.items() if tap in members and i in devices
        ]
        if len(members) != 1 or len(nics) != 1 or qmp is None:
            msg = (
                f"cannot tell which QEMU NIC is behind {end}: bridge {master!r} "
                f"or reciprocal tc redirects identify TAPs {members}, "
                f"NICs {nics}, QEMU monitor {qmp}"
            )
            raise LabError(msg)
        return Qemu(pid, nics[0], members[0], *qmp)


def tc_redirects(filters: list[dict[str, Any]]) -> set[str]:
    """Unconditional ingress redirects; mirrors and conditional filters do not qualify."""
    targets = set()
    for entry in filters:
        options = entry.get("options", {})
        if (
            entry.get("kind") not in {"flower", "matchall"}
            or entry.get("protocol") != "all"
            or options.get("keys")
        ):
            continue
        actions = options.get("actions", [])
        if len(actions) != 1:
            continue
        action = actions[0]
        if (
            action.get("kind") == "mirred"
            and action.get("mirred_action") == "redirect"
            and action.get("direction") == "egress"
            and isinstance(action.get("to_dev"), str)
        ):
            targets.add(action["to_dev"])
    return targets


def parse_topology(data: Mapping[str, Any]) -> Lab:
    """The nodes and links of a containerlab `topology-data.json`."""
    try:
        nodes = {
            name: Node(
                name,
                str(node["kind"]),
                str(node["longname"]),
                str(node.get("mgmt-ipv4-address", "")),
            )
            for name, node in data["nodes"].items()
        }
        links = []
        for link in data.get("links", []):
            endpoints = link["endpoints"]
            a = endpoints["a"]
            start = Point(a["node"], a["interface"])
            if "z" not in endpoints and a.get("peer") == "dummy":
                continue
            z = endpoints["z"]
            links.append((start, Point(z["node"], z["interface"])))
        return Lab(str(data["name"]), nodes, tuple(links))
    except (KeyError, TypeError, AttributeError) as error:
        msg = f"{TOPOLOGY_DATA} lacks the expected field {error}"
        raise LabError(msg) from error


def load_lab(directory: Path) -> Lab:
    """Load a deployed lab from its lab directory, the `clab-<name>/` folder.

    The process must be root, and every node's container must run.
    """
    if os.geteuid() != 0:
        msg = "lab tests need root on the lab host to enter node namespaces and capture"
        raise LabError(msg)
    data = Path(directory) / TOPOLOGY_DATA
    if not data.is_file():
        msg = f"no deployed containerlab lab in {directory}: {TOPOLOGY_DATA} is missing"
        raise LabError(msg)
    lab = parse_topology(json.loads(data.read_text()))
    if shutil.which("containerlab") is None:
        msg = "lab tests need containerlab on root's PATH"
        raise LabError(msg)
    try:
        found = containers(lab.name)
    except LabError as error:
        msg = f"lab {lab.name} is not deployed: {error.message}"
        raise LabError(msg) from error
    pids = {}
    for node in lab.nodes.values():
        container = found.get(node.name)
        if (
            container is None
            or container.name != node.container
            or not container.running
        ):
            msg = f"lab {lab.name} is not deployed: container {node.container} is not running in it"
            raise LabError(msg)
        pids[node.name] = container.pid
    return replace(lab, pids=pids)


def qemu_process(container_pid: int) -> int | None:
    """The PID of the one QEMU process in the network namespace of a container."""
    netns = os.readlink(f"/proc/{container_pid}/ns/net")
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if os.readlink(entry / "ns" / "net") != netns:
                continue
            program = (entry / "cmdline").read_bytes().split(b"\0")[0]
        except OSError:
            continue
        if Path(program.decode()).name.startswith("qemu-system-"):
            found.append(int(entry.name))
    if len(found) > 1:
        msg = f"container PID {container_pid} runs {len(found)} QEMU processes"
        raise LabError(msg)
    return found[0] if found else None


def qemu_layout(
    args: list[str],
) -> tuple[dict[str, str], dict[str, str], tuple[str, int] | None]:
    """TAP per netdev id, NIC id per netdev id, and the first TCP QEMU monitor."""
    netdevs, devices, qmp = {}, {}, None
    for flag, value in itertools.pairwise(args):
        options = dict(part.split("=", 1) for part in value.split(",") if "=" in part)
        if flag == "-netdev" and value.startswith("tap,") and "ifname" in options:
            netdevs[options["id"]] = options["ifname"]
        elif flag == "-device" and "netdev" in options and "id" in options:
            devices[options["netdev"]] = options["id"]
        elif flag == "-qmp" and qmp is None and value.startswith("tcp:"):
            host, port = value.split(",")[0].removeprefix("tcp:").rsplit(":", 1)
            qmp = (host, int(port))
    return netdevs, devices, qmp


def enter_namespace(pid: int) -> None:
    """Move the calling thread into the network namespace of a process."""
    with open(f"/proc/{pid}/ns/net") as netns:
        os.setns(netns.fileno(), os.CLONE_NEWNET)  # type: ignore[attr-defined]


def qmp_command(
    qemu: Qemu, command: str, arguments: Mapping[str, Any]
) -> dict[str, Any]:
    """Send one command to the QEMU monitor inside the node's network namespace.

    A new thread enters the namespace, so the caller's namespace stays the same.
    """
    reply: Future[dict[str, Any]] = Future()

    def exchange() -> None:
        if not reply.set_running_or_notify_cancel():
            return
        try:
            enter_namespace(qemu.pid)
            result = qmp_exchange(qemu.qmp_host, qemu.qmp_port, command, arguments)
        except BaseException as error:
            reply.set_exception(error)
        else:
            reply.set_result(result)

    worker = threading.Thread(target=exchange)
    try:
        worker.start()
        return reply.result()
    except BaseException as error:
        if not reply.cancel():
            # A deadline or Ctrl-C interrupts the caller, not the QMP worker.
            # Drain the command before cleanup can send an inverse operation.
            while not reply.done():
                with suppress(BaseException):
                    reply.exception()
        if isinstance(error, Exception):
            msg = f"QEMU monitor {command} on NIC {qemu.nic} failed: {error}"
            raise LabError(msg) from error
        raise


def qmp_exchange(
    host: str, port: int, command: str, arguments: Mapping[str, Any]
) -> dict[str, Any]:
    with (
        socket.create_connection((host, port), timeout=QMP_TIMEOUT_S) as conn,
        conn.makefile("rwb") as stream,
    ):
        if "QMP" not in json.loads(stream.readline()):
            msg = "invalid QEMU monitor greeting"
            raise LabError(msg)
        action = {"execute": command, "arguments": dict(arguments), "id": 2}
        for request in ({"execute": "qmp_capabilities", "id": 1}, action):
            started = time.time_ns()
            stream.write((json.dumps(request) + "\n").encode())
            stream.flush()
            while True:
                reply = json.loads(stream.readline())
                if reply.get("id") == request["id"]:
                    break
            if "return" not in reply:
                msg = f"QEMU rejected {request['execute']}: {reply}"
                raise LabError(msg)
    return {
        "started_ns": started,
        "done_ns": time.time_ns(),
        "request": action,
        "reply": reply,
    }


class Monitor:
    """One held connection to a node's QEMU monitor, for its events and commands.

    A QEMU monitor socket serves one client at a time, so while a `Session`
    holds this connection, every command for that QEMU goes through it. A
    reader thread enters the node's network namespace, connects and reads every
    line: a reply goes to the command that waits for it, an event to `event`.
    The caller's thread only waits on a queue, so a deadline or a stop signal
    interrupts it.
    """

    def __init__(self, qemu: Qemu) -> None:
        self.pid, self.address = qemu.pid, (qemu.qmp_host, qemu.qmp_port)
        self.events: queue.SimpleQueue[dict[str, Any] | Exception] = queue.SimpleQueue()
        self.replies: dict[int, Future[dict[str, Any]]] = {}
        self.ids = itertools.count(1)
        self.sending = threading.Lock()
        self.opened: Future[socket.socket] = Future()
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self.connection = self.opened.result()
            self.command("qmp_capabilities", {})
        except BaseException:
            self.close()
            raise

    def serves(self, qemu: Qemu) -> bool:
        return (qemu.pid, (qemu.qmp_host, qemu.qmp_port)) == (self.pid, self.address)

    def _read(self) -> None:
        try:
            enter_namespace(self.pid)
            connection = socket.create_connection(self.address, timeout=QMP_TIMEOUT_S)
            connection.settimeout(None)
        except Exception as error:
            msg = f"QEMU monitor at {self.address[0]}:{self.address[1]} cannot be held: {error}"
            self.opened.set_exception(LabError(msg))
            return
        self.opened.set_result(connection)
        lost: Exception = LabError("the QEMU monitor closed the connection")
        try:
            with connection.makefile("rb") as stream:
                for line in stream:
                    message = json.loads(line)
                    if "event" in message:
                        self.events.put(message)
                    elif reply := self.replies.pop(message.get("id"), None):
                        reply.set_result(message)
        except (OSError, ValueError) as error:
            lost = error
        for reply in list(self.replies.values()):
            if not reply.done():
                reply.set_exception(lost)
        self.events.put(lost)

    def command(self, command: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
        """Send one command and wait for its reply; any thread may call this."""
        reply: Future[dict[str, Any]] = Future()
        with self.sending:
            ident = next(self.ids)
            request = {"execute": command, "arguments": dict(arguments), "id": ident}
            self.replies[ident] = reply
            started = time.time_ns()
            try:
                self.connection.sendall((json.dumps(request) + "\n").encode())
                answer = reply.result(QMP_TIMEOUT_S)
            except TimeoutError:
                msg = f"QEMU monitor {command} got no reply in {QMP_TIMEOUT_S:g} s"
                raise LabError(msg) from None
            except Exception as error:
                msg = f"QEMU monitor {command} failed: {error}"
                raise LabError(msg) from error
            finally:
                self.replies.pop(ident, None)
        if "return" not in answer:
            msg = f"QEMU rejected {command}: {answer}"
            raise LabError(msg)
        return {
            "started_ns": started,
            "done_ns": time.time_ns(),
            "request": request,
            "reply": answer,
        }

    def event(self) -> dict[str, Any]:
        """The next event QEMU sent; blocks until one arrives or the connection is lost."""
        found = self.events.get()
        if isinstance(found, Exception):
            self.events.put(found)
            msg = f"QEMU monitor events stopped: {found}"
            raise LabError(msg) from found
        return found

    def close(self) -> None:
        """Free the monitor for its next client, also when the connection is made only later."""

        def shut(opened: Future[socket.socket]) -> None:
            if opened.exception() is None:
                with suppress(OSError):
                    opened.result().shutdown(socket.SHUT_RDWR)
                opened.result().close()

        self.opened.add_done_callback(shut)


def file_name(end: Point) -> str:
    return f"{end.node}-{end.interface}"


def directional_capture_name(where: str, direction: str) -> str:
    return f"{where} ({direction})"


def ingress_capture_name(where: str) -> str:
    return f"{where} (ingress)"


@dataclass
class Process:
    kind: str
    name: str
    child: subprocess.Popen[bytes]
    log: Path


class Session:
    """Captures, streams and cable changes of one test run, saved in one directory.

    The directory gets `captures/` with one pcap and tcpdump log per capture
    point, `streams/` with one ping log per stream, and `events.jsonl`. Use it
    as a context manager: on leaving, also after an error or Ctrl-C, every
    process is stopped and every cable it set down is set up again.
    """

    def __init__(self, lab: Lab, directory: Path) -> None:
        self.lab = lab
        self.directory = Path(directory)
        for sub in ("captures", "streams"):
            (self.directory / sub).mkdir(parents=True, exist_ok=True)
        self.processes: list[Process] = []
        self.down: set[Point] = set()
        self.repairs: dict[Point, int] = {}
        self.restore_errors: list[str] = []
        self.stopped: dict[str, Any] | None = None
        # Set by stop_streams: the processes that ended before it, and when the senders ended.
        self.early: list[str] | None = None
        self.senders_ended: float | None = None
        self.monitor: Monitor | None = None
        # Cables of a rebooting switch change at once, each marking from its own thread.
        self.marking = threading.Lock()
        self.start_clock = (time.time_ns(), time.monotonic_ns())

    def __enter__(self) -> Session:
        return self

    def __exit__(
        self, _kind: object, original: BaseException | None, _traceback: object
    ) -> None:
        with holding_stop_signal(raise_held=original is None):
            try:
                self.stop()
            except Exception as error:
                self.record_restore_errors([f"stopping lab session: {error}"], original)

    def record_restore_errors(
        self, errors: list[str], original: BaseException | None
    ) -> None:
        """Retain cleanup failures while allowing the first action error to propagate."""
        self.restore_errors.extend(errors)
        if errors and original is None:
            raise LabError("; ".join(errors))

    def mark(self, name: str, **data: Any) -> dict[str, Any]:
        """Append one event with its epoch and monotonic time to events.jsonl."""
        with self.marking, (self.directory / "events.jsonl").open("a") as file:
            event = {
                "name": name,
                "epoch_ns": time.time_ns(),
                "mono_ns": time.monotonic_ns(),
                **data,
            }
            file.write(json.dumps(event) + "\n")
        return event

    @contextmanager
    def hold_monitor(self, qemu: Qemu) -> Iterator[Monitor]:
        """Hold the QEMU monitor of one node to wait for its events.

        Until the block ends, the session's own commands for that QEMU, such as
        a cable change, go through the held connection.
        """
        monitor = Monitor(qemu)
        self.monitor = monitor
        try:
            yield monitor
        finally:
            self.monitor = None
            monitor.close()

    def qmp(
        self, qemu: Qemu, command: str, arguments: Mapping[str, Any]
    ) -> dict[str, Any]:
        """Send one command to a node's QEMU monitor, over the held connection if it serves that QEMU."""
        held = self.monitor
        if held is not None and held.serves(qemu):
            return held.command(command, arguments)
        return qmp_command(qemu, command, arguments)

    def launch(self, kind: str, name: str, command: list[str], log: Path) -> Process:
        with log.open("wb") as output:
            child = subprocess.Popen(
                command,
                stdout=output,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                # Capture start and kernel drop counts use tcpdump's English output.
                env={**os.environ, "LC_ALL": "C"},
            )
        process = Process(kind, name, child, log)
        self.processes.append(process)
        return process

    def start_captures(
        self,
        points: list[str],
        *,
        directional: Mapping[str, str] | None = None,
        burst_points: set[str] | None = None,
        ingress: Mapping[str, str] | None = None,
    ) -> dict[str, Path]:
        """Start tcpdump at every capture point, then wait once until all listen.

        `-U --immediate-mode` writes each packet when it arrives, so a stop
        loses no buffered tail and a pcap can be read while it is written.
        `ingress` maps capture points to BPF filters for full inbound frames.
        Returns the pcap path per bidirectional capture point.
        """
        started: dict[str, tuple[Process, Path, str, dict[str, str]]] = {}
        captures: list[tuple[str, str | None, str | None]] = [
            (where, None, None) for where in points
        ]
        captures.extend(
            (where, direction, None) for where, direction in (directional or {}).items()
        )
        captures.extend((where, None, bpf) for where, bpf in (ingress or {}).items())
        for where, direction, bpf in captures:
            end = point(where)
            kind, name, suffix = "capture", where, ""
            flags: tuple[str, ...] = ()
            evidence: dict[str, str] = {}
            if bpf is not None:
                kind = "ingress_capture"
                name = ingress_capture_name(where)
                suffix = ".ingress"
                flags = (
                    "-Q",
                    "in",
                    "-s",
                    "0",
                    "-B",
                    "65536",
                    "--time-stamp-precision=nano",
                    bpf,
                )
                evidence["bpf"] = bpf
            elif direction:
                kind = "directional_capture"
                name = directional_capture_name(where, direction)
                suffix = f".{direction}"
                flags = ("-Q", direction, "icmp or (vlan and icmp)")
                evidence["direction"] = direction
            elif burst_points and where in burst_points:
                # Immediate mode can exhaust the default capture buffer during a burst.
                flags = ("-B", "65536")
            pcap = self.directory / "captures" / f"{file_name(end)}{suffix}.pcap"
            command = self.lab.ns(
                end.node,
                "tcpdump",
                "-U",
                "--immediate-mode",
                "-i",
                end.interface,
                "-w",
                str(pcap),
                *flags,
            )
            log = pcap.with_suffix(".log")
            started[name] = (
                self.launch(kind, name, command, log),
                pcap,
                where,
                evidence,
            )
        deadline = time.monotonic() + LOCAL_TIMEOUT_S
        waiting = dict(started)
        while waiting:
            for name, (process, pcap, where, evidence) in list(waiting.items()):
                if "listening on" in process.log.read_text(errors="replace"):
                    del waiting[name]
                    self.mark(
                        f"{process.kind}_started",
                        point=where,
                        pcap=str(pcap.relative_to(self.directory)),
                        **evidence,
                    )
                elif process.child.poll() is not None or time.monotonic() > deadline:
                    text = process.log.read_text(errors="replace").strip()
                    msg = f"capture at {name} did not start: {text}"
                    raise LabError(msg)
            # Poll twice per ping interval so a ready capture starts measuring promptly.
            time.sleep(traffic.INTERVAL_NS / (2 * traffic.NS))
        return {
            where: pcap
            for process, pcap, where, _ in started.values()
            if process.kind == "capture"
        }

    def start_stream(
        self,
        ident: int,
        name: str,
        source: str,
        destination: str,
        interval_s: float,
        *,
        address: str | None = None,
        broadcast: bool = False,
    ) -> Path:
        """Start a ping from `source` to the IPv4 address of `destination`; return its log.

        `ident` is the ICMP identifier that tells the pings of this stream apart.
        """
        start = point(source)
        target = address or self.lab.ipv4(point(destination))
        log = self.directory / "streams" / f"{name}.log"
        command = self.lab.ns(
            start.node,
            "ping",
            "-n",
            "-D",
            "-O",
            *(("-b",) if broadcast else ()),
            "-i",
            str(interval_s),
            "-e",
            str(ident),
            "-I",
            start.interface,
            target,
        )
        self.launch("stream", name, command, log)
        self.mark(
            "stream_started",
            stream=name,
            ident=ident,
            source=str(start),
            destination=destination,
            address=target,
            log=str(log.relative_to(self.directory)),
        )
        return log

    def set_link(self, where: str, state: str) -> dict[str, Any]:
        """Set the cable with end `where` down or up.

        Change the container interfaces and let a carrier-aware CHR launcher
        update its guest. Other QEMU guests need an explicit monitor command.
        Return the `cable_observed` event after confirming carrier.
        """
        if state not in ("down", "up"):
            msg = f"a cable state is down or up, not {state!r}"
            raise LabError(msg)
        up = state == "up"
        first = point(where)
        ends = (first, self.lab.peer(first))
        qemu = {end: nic for end in ends if (nic := self.lab.qemu(end)) is not None}
        changed = [end for end in ends if end in qemu] or list(ends)
        far = [end for end in ends if end not in changed]
        # A reboot with cables down holds the monitor across reset and port
        # startup. Its separate proof needs the replies on that connection.
        native = [
            end
            for end in qemu
            if self.monitor is None and self.lab.follows_carrier(end)
        ]
        if not up:
            self.down.add(first)
        self.mark(
            "cable_start", point=str(first), state=state, ends=[str(e) for e in ends]
        )
        with ThreadPoolExecutor(max_workers=len(changed) + len(qemu)) as jobs:
            linux = [
                jobs.submit(
                    self.lab.run,
                    end.node,
                    "ip",
                    "link",
                    "set",
                    "dev",
                    end.interface,
                    state,
                )
                for end in changed
            ]
            guest = {
                end: jobs.submit(self.qmp, nic, "set_link", {"name": nic.nic, "up": up})
                for end, nic in qemu.items()
                if end not in native
            }
            every: list[Future[Any]] = [*linux, *guest.values()]
            errors = [job.exception() for job in every if job.exception()]
            replies = {
                str(end): job.result()
                for end, job in guest.items()
                if not job.exception()
            }
        applied = self.mark(
            "cable_applied",
            point=str(first),
            state=state,
            ip_link=[str(e) for e in changed],
            launcher=[str(e) for e in native],
            qmp=replies,
            errors=[str(e) for e in errors],
        )
        if errors:
            raise LabError(str(errors[0])) from errors[0]
        flags: dict[str, list[str]] = {}

        def read() -> dict[str, list[str]]:
            flags.update(
                {str(end): self.lab.link_state(end)["flags"] for end in (*far, *native)}
            )
            return flags

        try:
            poll(
                read,
                lambda found: all(("LOWER_UP" in f) == up for f in found.values()),
                f"carrier of {first} is not {state}",
            )
            confirmed, seen_ns = True, time.monotonic_ns()
        except LabError:
            confirmed, seen_ns = False, 0
        observed = self.mark(
            "cable_observed",
            point=str(first),
            state=state,
            far=[str(e) for e in far],
            flags=flags,
            latency_s=(seen_ns - applied["mono_ns"]) / 1e9 if confirmed else None,
            confirmed=confirmed,
        )
        if not confirmed:
            msg = f"carrier of {first} is not {state} after {CONFIRM_TIMEOUT_S:g} s: {flags}"
            raise LabError(msg)
        if up:
            self.down.discard(first)
        return observed

    def _end(self, kind: str) -> None:
        """Interrupt the processes of one kind that still run and reap them."""
        group = [p for p in self.processes if p.kind == kind]
        for process in group:
            if process.child.poll() is None:
                process.child.send_signal(signal.SIGINT)
        for process in group:
            try:
                process.child.wait(timeout=LOCAL_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                process.child.kill()
                process.child.wait()

    def stop_streams(self) -> None:
        """Mark the sender cutoff and stop the ping senders.

        `stop` does this after it set the cables up again. A run with transport
        streams calls it before the transport workers drain, so that the closing
        window of the pings ends before the workers stop and not after; the
        cables then come up after the drain, which leaves an outage that a
        stopped run was still in without an upper bound. A second call does
        nothing.
        """
        if self.early is not None:
            return
        early = [
            p.name
            for p in self.processes
            if p.kind != "transport" and p.child.poll() is not None
        ]
        if any(p.kind == "stream" for p in self.processes):
            self.mark("stream_cutoff")
        self.early = early
        self._end("stream")
        self.senders_ended = time.monotonic()

    def stop(self) -> dict[str, Any]:
        """Stop every process and record any cable that could not be set up again.

        A second call returns the first result.
        """
        if self.stopped is not None:
            return self.stopped
        for end in sorted(self.down):
            try:
                started = self.mark("repair_start", point=str(end))
                self.set_link(str(end), "up")
                self.repairs[end] = started["epoch_ns"]
            except Exception as error:
                self.restore_errors.append(f"{end}: {error}")
        self.stop_streams()
        early = self.early or []
        for kind in ("transport", "stream", "capture"):
            if kind == "capture" and any(p.kind == "stream" for p in self.processes):
                # Capture replies for the final requests through their delivery deadline.
                ended = self.senders_ended or time.monotonic()
                allowance = traffic.LATE_REPLY_NS / traffic.NS
                time.sleep(max(0.0, allowance - (time.monotonic() - ended)))
            if kind == "capture":
                for extra_kind in ("directional_capture", "ingress_capture"):
                    extra = [p for p in self.processes if p.kind == extra_kind]
                    if not extra:
                        continue
                    early.extend(
                        p.name
                        for p in extra
                        if p.name not in early and p.child.poll() is not None
                    )
                    self.mark(f"{extra_kind}s_end")
                    self._end(extra_kind)
            self._end(kind)
        epoch, mono = self.start_clock
        self.stopped = self.mark(
            "stopped",
            early_exits=early,
            restore_errors=list(self.restore_errors),
            clock_delta_ns=(time.time_ns() - epoch) - (time.monotonic_ns() - mono),
        )
        return self.stopped
