# SPDX-License-Identifier: Apache-2.0
"""Measure UDP flow distribution from the packet captures of a lab test."""

from __future__ import annotations

import json
import secrets
import select
import signal
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from network_toolkit import lab, traffic

PORT = 47000
ROUNDS = 8
UDP_PAYLOAD_BYTES = 11
FIELDS = ("from", "to", "member_groups", "ports", "min_percent")
OPTIONAL = ("companion", "continue_companion")
MEMBER_GROUP_SIZE = 2
MAX_FLOWS = 256
MAX_MIN_PERCENT = 50

SEND = """
import json
import socket
import sys
import time
from contextlib import ExitStack

destination, port, marker, addresses, ports, rounds = sys.argv[1:]
with ExitStack() as stack:
    sockets = []
    for address in json.loads(addresses):
        for offset in range(int(ports)):
            sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            sock.bind((address, int(port) + 1 + offset))
            sockets.append(sock)
    for sequence in range(int(rounds)):
        for flow, sock in enumerate(sockets):
            payload = bytes.fromhex(marker) + flow.to_bytes(2, "big") + bytes([sequence])
            sock.sendto(payload, (destination, int(port)))
            time.sleep(0.01)
"""

RECEIVE = """
import select
import socket
import sys

with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
    sock.bind((sys.argv[1], int(sys.argv[2])))
    print("ready", flush=True)
    while True:
        ready, _, _ = select.select([sock, sys.stdin], [], [])
        if sys.stdin in ready:
            break
        if sock in ready:
            sock.recv(65535)
"""


@dataclass(frozen=True)
class Distribution:
    sources: tuple[str, ...]
    destination: str
    groups: tuple[tuple[str, ...], ...]
    ports: int
    min_percent: int | None
    companion: str | None = None
    continue_companion: bool = False

    def points(self) -> set[str]:
        return {
            *self.sources,
            *((self.companion,) if self.companion else ()),
            self.destination,
            *(p for group in self.groups for p in group),
        }


def parse(raw: Any) -> Distribution:
    if (
        not isinstance(raw, dict)
        or not set(FIELDS).issubset(raw)
        or set(raw).difference(FIELDS, OPTIONAL)
    ):
        msg = f"distribution needs {', '.join(sorted(FIELDS))}"
        raise ValueError(msg)

    def point(value: Any) -> str:
        if not isinstance(value, str):
            msg = "a distribution point must be written node:interface"
            raise ValueError(msg)
        return str(lab.point(value))

    def points(values: Any) -> tuple[str, ...]:
        if not isinstance(values, list) or not values:
            msg = "distribution points must be a nonempty list"
            raise ValueError(msg)
        return tuple(map(point, values))

    sources = points(raw["from"])
    destination = point(raw["to"])
    sender = lab.point(sources[0]).node
    if (
        any(lab.point(p).node != sender for p in sources)
        or lab.point(destination).node == sender
    ):
        msg = "distribution needs sources on one node and a destination on another"
        raise ValueError(msg)
    raw_groups = raw["member_groups"]
    if not isinstance(raw_groups, list) or not raw_groups:
        msg = "distribution needs at least one member group"
        raise ValueError(msg)
    groups = tuple(map(points, raw_groups))
    if any(len(group) != MEMBER_GROUP_SIZE for group in groups):
        msg = "each distribution member group needs two capture points"
        raise ValueError(msg)
    endpoints = (*sources, destination, *(p for group in groups for p in group))
    if len(set(endpoints)) != len(endpoints):
        msg = "distribution capture points must be distinct"
        raise ValueError(msg)
    ports, minimum = raw["ports"], raw["min_percent"]
    if type(ports) is not int or ports < 1 or ports * len(sources) > MAX_FLOWS:
        msg = "distribution needs between 1 and 256 flows"
        raise ValueError(msg)
    if minimum is not None and (
        type(minimum) is not int or not 1 <= minimum <= MAX_MIN_PERCENT
    ):
        msg = "min_percent must be null or an integer from 1 to 50"
        raise ValueError(msg)
    companion = point(raw["companion"]) if "companion" in raw else None
    if companion and (
        lab.point(companion).node in (sender, lab.point(destination).node)
        or companion in endpoints
    ):
        msg = "companion needs a separate Linux host and point"
        raise ValueError(msg)
    keep = raw.get("continue_companion", False)
    if "continue_companion" in raw and (not companion or not isinstance(keep, bool)):
        msg = "continue_companion needs a boolean and a companion"
        raise ValueError(msg)
    return Distribution(sources, destination, groups, ports, minimum, companion, keep)


@contextmanager
def _companion(
    session: lab.Session, source: str, address: str, number: int
) -> Iterator[None]:
    """Keep control traffic on a separate Linux host while the UDP sender runs."""
    start = lab.point(source)
    if session.lab.node(start.node).kind != "linux":
        msg = "distribution companion needs a Linux host"
        raise lab.LabError(msg)
    command = session.lab.ns(
        start.node, "ping", "-n", "-i", "0.1", "-I", start.interface, address
    )
    log = session.directory / "streams" / f"distribution-{number}-companion.log"
    with (
        log.open("wb") as file,
        subprocess.Popen(
            command, stdout=file, stderr=subprocess.STDOUT, start_new_session=True
        ) as child,
    ):
        try:
            session.mark(
                "companion_started", number=number, source=source, address=address
            )
            yield
            if child.poll() is not None:
                msg = f"distribution companion at {source} exited early"
                raise lab.LabError(msg)
        finally:
            if child.poll() is None:
                child.send_signal(signal.SIGINT)
                try:
                    child.wait(timeout=lab.LOCAL_TIMEOUT_S)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
                    msg = f"distribution companion at {source} did not stop"
                    raise lab.LabError(msg) from None
            session.mark("companion_stopped", number=number, source=source)


def run(
    session: lab.Session, spec: Distribution, number: int, remaining: ExitStack
) -> None:
    topology = session.lab
    sources = tuple(map(lab.point, spec.sources))
    destination = lab.point(spec.destination)
    if any(topology.node(p.node).kind != "linux" for p in (*sources, destination)):
        msg = "distribution UDP endpoints must be Linux lab nodes"
        raise lab.LabError(msg)
    addresses = [topology.ipv4(p) for p in sources]
    if len(set(addresses)) != len(addresses):
        msg = "distribution sources must have distinct IPv4 addresses"
        raise lab.LabError(msg)
    address = topology.ipv4(destination)
    marker = secrets.token_hex(8)
    receiver = topology.ns(
        destination.node, sys.executable, "-c", RECEIVE, address, str(PORT)
    )
    sender = topology.ns(
        sources[0].node,
        sys.executable,
        "-c",
        SEND,
        address,
        str(PORT),
        marker,
        json.dumps(addresses),
        str(spec.ports),
        str(ROUNDS),
    )
    with subprocess.Popen(
        receiver,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as child:
        assert child.stdin is not None and child.stdout is not None
        try:
            ready, _, _ = select.select([child.stdout], [], [], lab.LOCAL_TIMEOUT_S)
            if not ready or child.stdout.readline().strip() != "ready":
                msg = f"UDP receiver at {destination} did not start"
                raise lab.LabError(msg)
            with ExitStack() as burst:
                if spec.companion:
                    lifetime = remaining if spec.continue_companion else burst
                    lifetime.enter_context(
                        _companion(session, spec.companion, address, number)
                    )
                lab.run(sender, timeout=40)
        finally:
            child.stdin.close()
            try:
                child.wait(timeout=lab.LOCAL_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
    if child.returncode:
        msg = f"UDP receiver at {destination} exited with {child.returncode}"
        raise lab.LabError(msg)
    session.mark("distribution_sent", number=number, marker=marker)


def _packets(pcap: Path, marker: str) -> Counter[tuple[int, int]]:
    args = ["-Y", f"udp.dstport == {PORT}", "-T", "fields", "-e", "udp.payload"]
    try:
        output = traffic.tshark(pcap, args, timeout=30)
    except (OSError, subprocess.SubprocessError) as error:
        msg = f"TShark cannot read {pcap}: {traffic.tshark_failure(error)}"
        raise lab.LabError(msg) from error
    packets: Counter[tuple[int, int]] = Counter()
    for line in output.splitlines():
        payload = line.replace(":", "")
        if payload.startswith(marker) and len(payload) == UDP_PAYLOAD_BYTES * 2:
            flow = int(payload[-6:-2], 16)
            sequence = int(payload[-2:], 16)
            packets[flow, sequence] += 1
    return packets


def proof(
    spec: Distribution,
    folder: Path,
    events: Sequence[Mapping[str, Any]],
    number: int,
) -> dict[str, Any]:
    sent = [
        e for e in events if e["name"] == "distribution_sent" and e["number"] == number
    ]
    if len(sent) != 1:
        return {
            "verdict": "error",
            "reason": "The UDP send record is missing or ambiguous.",
        }
    if spec.companion:
        records = [
            e
            for e in events
            if e["name"] in ("companion_started", "companion_stopped")
            and e.get("number") == number
            and e.get("source") == spec.companion
        ]
        if (
            len(records) != 2
            or records[0]["name"] != "companion_started"
            or records[1]["name"] != "companion_stopped"
            or not records[0]["mono_ns"] < records[1]["mono_ns"]
            or (records[1]["mono_ns"] > sent[0]["mono_ns"]) != spec.continue_companion
        ):
            return {
                "verdict": "error",
                "reason": "Missing or inconsistent companion sender events.",
            }
    pcaps = {
        e["point"]: folder / e["pcap"] for e in events if e["name"] == "capture_started"
    }
    stopped = next((e for e in events if e["name"] == "stopped"), {})
    readings = {}
    try:
        for point in sorted(spec.points()):
            pcap = pcaps.get(point)
            if (
                pcap is None
                or not stopped
                or point in stopped.get("early_exits", [])
                or not traffic.check_capture(pcap, pcap.with_suffix(".log"))["valid"]
            ):
                return {
                    "verdict": "error",
                    "reason": f"Invalid UDP capture at {point}.",
                }
            readings[point] = _packets(pcap, sent[0]["marker"])
    except (lab.LabError, OSError, ValueError) as error:
        return {"verdict": "error", "reason": str(error)}

    expected: Counter[tuple[int, int]] = Counter()
    incomplete = []
    for index, point in enumerate(spec.sources):
        first = index * spec.ports
        packets = Counter(
            (flow, seq)
            for flow in range(first, first + spec.ports)
            for seq in range(ROUNDS)
        )
        if readings[point] != packets:
            incomplete.append(point)
        expected.update(packets)
    if incomplete:
        return {
            "verdict": "error",
            "reason": f"Source captures do not prove every UDP packet was sent once at {', '.join(incomplete)}.",
        }
    delivered = readings[spec.destination]
    members = sum((readings[p] for group in spec.groups for p in group), Counter())
    result: dict[str, Any] = {
        "verdict": "pass",
        "lost": sum((expected - delivered).values()),
        "duplicates": sum((delivered - expected).values()),
        "groups": [],
    }
    problems = []
    if delivered != expected:
        problems.append("The receiver did not capture every packet exactly once.")
    if members != expected:
        problems.append("The selected paths did not capture every packet exactly once.")

    used_flows: set[int] = set()
    for group in spec.groups:
        captures = [readings[p] for p in group]
        counts = [sum(packets.values()) for packets in captures]
        flows = [{flow for flow, _ in packets} for packets in captures]
        for point, seen in zip(group, flows, strict=True):
            if used_flows & seen:
                problems.append(f"A flow used multiple members, including {point}.")
            used_flows.update(seen)
        total = sum(counts)
        result["groups"].append(
            {
                "members": [
                    {
                        "point": point,
                        "flows": len(seen),
                        "packets": count,
                        "payload_bytes": count * UDP_PAYLOAD_BYTES,
                        "share_percent": round(100 * count / total, 2)
                        if total
                        else None,
                    }
                    for point, seen, count in zip(group, flows, counts, strict=True)
                ],
            }
        )
        if not total:
            continue
        if (
            spec.min_percent is not None
            and 100 * min(counts) < spec.min_percent * total
        ):
            problems.append(
                f"A member of {', '.join(group)} carried less than {spec.min_percent}%."
            )
    if (
        spec.min_percent is None
        and sum(bool(readings[p]) for group in spec.groups for p in group) > 1
    ):
        problems.append(
            "The control used more than one member across the selected paths."
        )
    if problems:
        result.update(verdict="fail", reason=" ".join(problems))
    return result
