# SPDX-License-Identifier: Apache-2.0
"""Prove where the payload of each direction of a transport stream crossed."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from ipaddress import IPv4Address
from pathlib import Path
from typing import Any

from network_toolkit import lab, lab_transport, traffic
from network_toolkit.lab_transport_worker import HEADER

DIRECTIONS = ("forward", "reverse")
TCP_SEQUENCE_SPACE = 2**32
FIELDS = (
    "frame.time_epoch",
    "ip.src",
    "ip.dst",
    "tcp.srcport",
    "tcp.dstport",
    "tcp.seq_raw",
    "tcp.len",
    "udp.srcport",
    "udp.dstport",
    "udp.payload",
)

type Socket = tuple[str, int]
type Flow = tuple[str, Socket, Socket]
type Span = tuple[int, int]


@dataclass(frozen=True)
class TransportPath:
    stream: str
    forward: tuple[str, ...]
    reverse: tuple[str, ...]


@dataclass(frozen=True)
class _Payload:
    stamp: int
    span: Span
    identity: bytes = b""


type Capture = dict[Flow, list[_Payload]]


def parse(raw: Any, streams: Sequence[str]) -> tuple[TransportPath, ...]:
    """Read the points required in both directions of each named stream."""
    if not isinstance(raw, dict) or not raw:
        msg = "transport_path needs a mapping of transport stream names"
        raise ValueError(msg)
    paths = []
    for name, entry in raw.items():
        if name not in streams:
            msg = f"transport_path names no transport stream of the lab: {name!r}"
            raise ValueError(msg)
        if not isinstance(entry, dict) or entry.keys() != set(DIRECTIONS):
            msg = f"the transport path of {name} needs forward and reverse"
            raise ValueError(msg)
        directions = []
        for direction in DIRECTIONS:
            values = entry[direction]
            if not isinstance(values, list) or not values:
                msg = f"the {direction} transport path of {name} needs a nonempty list"
                raise ValueError(msg)
            if not all(isinstance(value, str) for value in values):
                msg = "a transport path point must be written node:interface"
                raise ValueError(msg)
            checked = tuple(str(lab.point(value)) for value in values)
            if len(set(checked)) != len(checked):
                msg = f"the {direction} transport path of {name} repeats a point"
                raise ValueError(msg)
            directions.append(checked)
        paths.append(TransportPath(name, *directions))
    return tuple(paths)


def points(
    paths: Sequence[TransportPath], streams: Mapping[str, lab_transport.Spec]
) -> set[str]:
    """Capture at the named points and both ends of each checked stream."""
    return {
        point
        for path in paths
        for point in (
            streams[path.stream].source,
            streams[path.stream].destination,
            *path.forward,
            *path.reverse,
        )
    }


def decode(pcap: Path) -> Capture:
    """Read IPv4 payload, omitting TCP acknowledgements and handshake frames."""
    args = [
        "-Y",
        "ip and ((tcp.len > 0 and tcp.flags.syn == 0) or udp.length > 8)",
        "-T",
        "fields",
        "-E",
        "occurrence=f",
    ]
    for field in FIELDS:
        args.extend(("-e", field))
    capture: Capture = defaultdict(list)
    for line in traffic.tshark(pcap, args).splitlines():
        stamp, src, dst, ts, td, seq, length, us, ud, payload = line.split("\t")
        time_ns = int(Decimal(stamp) * traffic.NS)
        if ts and td and seq and length:
            start = int(seq)
            end = start + int(length)
            samples = capture["tcp", (src, int(ts)), (dst, int(td))]
            samples.append(_Payload(time_ns, (start, min(end, TCP_SEQUENCE_SPACE))))
            if end > TCP_SEQUENCE_SPACE:
                samples.append(_Payload(time_ns, (0, end - TCP_SEQUENCE_SPACE)))
        elif us and ud and payload:
            data = bytes.fromhex(payload.replace(":", ""))
            if len(data) >= HEADER.size:
                identity, number = HEADER.unpack_from(data)
                capture["udp", (src, int(us)), (dst, int(ud))].append(
                    _Payload(time_ns, (number, number + 1), identity)
                )
    return capture


def _spans(
    capture: Capture, flow: Flow, window: traffic.Window, identity: bytes
) -> list[Span]:
    """Distinct TCP payload ranges or UDP datagram numbers in the step."""
    spans: list[Span] = []
    for begin, end in sorted(
        sample.span
        for sample in capture.get(flow, ())
        if window.start_ns <= sample.stamp < window.end_ns
        and (flow[0] == "tcp" or sample.identity == identity)
    ):
        if spans and begin <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(end, spans[-1][1]))
        else:
            spans.append((begin, end))
    return spans


def _overlap(left: list[Span], right: list[Span]) -> list[Span]:
    """Intersect two sorted sets of disjoint ranges."""
    result = []
    i = j = 0
    while i < len(left) and j < len(right):
        first, second = left[i], right[j]
        begin, end = max(first[0], second[0]), min(first[1], second[1])
        if begin < end:
            result.append((begin, end))
        if first[1] <= second[1]:
            i += 1
        else:
            j += 1
    return result


def proof(
    paths: Sequence[TransportPath],
    streams: Mapping[str, lab_transport.Spec],
    manifests: Mapping[str, Any],
    captures: Mapping[str, Capture],
    window: traffic.Window,
    invalid: Mapping[str, str],
) -> dict[str, Any]:
    """Require every checked point to show the payload seen at both stream ends."""
    results: dict[str, Any] = {}
    failures: list[str] = []
    errors: list[str] = []
    for path in paths:
        spec = streams[path.stream]
        directions: dict[str, Any] = {}
        results[spec.name] = {"protocol": spec.protocol, "directions": directions}
        try:
            manifest = manifests[spec.name]
            (src, sport), (dst, dport) = manifest["sockets"]
            source = (str(IPv4Address(src)), spec.source_port)
            destination = (str(IPv4Address(dst)), spec.destination_port)
            identity = bytes.fromhex(manifest["identity"])
            if (sport, dport) != (source[1], destination[1]) or len(identity) != 16:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            errors.append(f"{spec.name} has no usable record of its sockets")
            continue
        unit = "TCP payload bytes" if spec.protocol == "tcp" else "UDP datagrams"
        for direction, local, peer, where in (
            ("forward", source, destination, path.forward),
            ("reverse", destination, source, path.reverse),
        ):
            flow = (spec.protocol, local, peer)
            payload = {
                point: _spans(captures[point], flow, window, identity)
                for point in dict.fromkeys((spec.source, spec.destination, *where))
                if point not in invalid
            }
            reference = None
            if spec.source in payload and spec.destination in payload:
                reference = _overlap(payload[spec.source], payload[spec.destination])
            matched = None if reference is None else sum(b - a for a, b in reference)
            label = f"{spec.name} {direction}"
            if matched == 0:
                errors.append(f"{label} has no {unit} seen at both ends in the step")
            rows = []
            for point in where:
                seen = None
                if reference and point in payload:
                    seen = sum(b - a for a, b in _overlap(reference, payload[point]))
                    if seen != matched:
                        failures.append(
                            f"{label}: {seen} of {matched} {unit} at {point}"
                        )
                rows.append({"point": point, "seen": seen})
            for point in dict.fromkeys((spec.source, spec.destination, *where)):
                if point in invalid:
                    errors.append(f"{label} at {point}: {invalid[point]}")
            directions[direction] = {
                "from": list(local),
                "to": list(peer),
                "unit": unit,
                "matched": matched,
                "points": rows,
            }
    result: dict[str, Any] = {"verdict": "pass", "streams": results}
    if failures or errors:
        result.update(
            verdict="fail" if failures else "error",
            reason="; ".join([*failures, *errors]) + ".",
        )
    return result
