# SPDX-License-Identifier: Apache-2.0
"""The MTU check: how a path treats packets larger than its MTU, from the captures.

A step's MTU check sends pings of a stated IP packet size with or without
"don't fragment" and opens TCP connections. Each ping must be delivered whole,
delivered in fragments, or refused with ICMP fragmentation needed carrying the
stated next-hop MTU. The SYN of each connection must arrive with an MSS no
higher than a limit, while its sender offered more, which proves the path
clamps the MSS. Everything is judged from the captures at both ends, so replay
judges it again.
"""

from __future__ import annotations

import ipaddress
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from network_toolkit import lab, traffic

if TYPE_CHECKING:
    from pathlib import Path

FIELDS = ("pings", "mss")
PING_FIELDS = (("from", "to", "size", "df", "outcome"), ("next_hop_mtu", "router"))
MSS_FIELDS = (("from", "to", "max"), ("port",))
OUTCOMES = ("delivered", "fragmented", "fragmentation_needed")
# Far above the stream identifiers, which count up from 1 in file order.
FIRST_IDENT = 61441
MIN_SIZE, MAX_SIZE = 64, 65535
IP_ICMP_HEADERS = 28
# The discard port: a host without a listener refuses the connection, and only the SYN counts.
DEFAULT_PORT = 9
# Three pings 200 ms apart; a lab path answers each within milliseconds.
PING_COUNT, PING_GAP_S = 3, 0.2
# Send echo requests from one interface through a raw socket. The Linux path MTU
# discovery mode sets DF and ignores a learnt path MTU (IP_PMTUDISC_PROBE, 3) or
# clears DF (IP_PMTUDISC_DONT, 0), so every ping leaves at its full size.
SEND = """\
import socket, struct, sys, time
iface, address, size, df, ident, count, gap = sys.argv[1:8]
IP_MTU_DISCOVER, IP_PMTUDISC_DONT, IP_PMTUDISC_PROBE = 10, 0, 3
s = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_ICMP)
s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, iface.encode())
mode = IP_PMTUDISC_PROBE if df == "1" else IP_PMTUDISC_DONT
s.setsockopt(socket.IPPROTO_IP, IP_MTU_DISCOVER, mode)
payload = bytes(int(size) - 28)
for seq in range(1, int(count) + 1):
    header = struct.pack("!BBHHH", 8, 0, 0, int(ident), seq)
    words = sum(struct.unpack(f"!{len(header + payload) // 2}H", header + payload))
    while words >> 16:
        words = (words & 0xFFFF) + (words >> 16)
    packet = struct.pack("!BBHHH", 8, 0, ~words & 0xFFFF, int(ident), seq) + payload
    try:
        s.sendto(packet, (address, 0))
        print(f"sent {seq}")
    except OSError as error:
        print(f"not sent {seq}: {error}")
    time.sleep(float(gap))
"""
CONNECT_TIMEOUT_S = 1.0
# Connect once from one interface; a refused or unanswered connection still sent its SYN.
CONNECT = """\
import socket, sys
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, sys.argv[1].encode())
s.settimeout(float(sys.argv[4]))
try:
    s.connect((sys.argv[2], int(sys.argv[3])))
    print("connected")
except OSError as error:
    print(error)
"""
DECODED = (
    "frame.time_epoch",
    "ip.src",
    "ip.dst",
    "ip.len",
    "ip.flags.df",
    "ip.fragment.count",
    "icmp.type",
    "icmp.code",
    "icmp.ident",
    "icmp.seq",
    "icmp.mtu",
    "tcp.flags.syn",
    "tcp.flags.ack",
    "tcp.srcport",
    "tcp.dstport",
    "tcp.options.mss_val",
)
ECHO_REQUEST, ECHO_REPLY, UNREACHABLE, FRAGMENTATION_NEEDED = 8, 0, 3, 4


@dataclass(frozen=True)
class Ping:
    source: str
    destination: str
    size: int
    df: bool
    outcome: str
    ident: int
    next_hop_mtu: int | None = None
    router: str | None = None


@dataclass(frozen=True)
class Mss:
    source: str
    destination: str
    max: int
    port: int = DEFAULT_PORT


@dataclass(frozen=True)
class MtuCheck:
    pings: tuple[Ping, ...]
    mss: tuple[Mss, ...]


@dataclass(frozen=True)
class Packet:
    """One captured IPv4 packet; a tunnelled or quoted packet adds a second value."""

    time_ns: int
    src: tuple[str, ...]
    length: int | None
    df: bool
    fragments: int
    icmp: tuple[int, ...]
    code: int | None
    ident: int | None
    seq: int | None
    mtu: int | None
    syn: bool
    ack: bool
    sport: int | None
    dport: int | None
    mss: int | None
    dst: tuple[str, ...]


def _require(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _fields(raw: Any, fields: tuple[tuple[str, ...], tuple[str, ...]], at: str) -> dict:
    required, optional = fields
    _require(isinstance(raw, dict), f"{at} must be a mapping")
    missing = [key for key in required if key not in raw]
    unknown = sorted(set(raw) - {*required, *optional})
    _require(not missing, f"{at} needs {', '.join(missing)}")
    _require(not unknown, f"{at} has unknown keys: {', '.join(unknown)}")
    return raw


def _whole(value: Any, low: int, high: int, what: str) -> int:
    _require(
        type(value) is int and low <= value <= high,
        f"{what} must be a whole number of bytes from {low} to {high}",
    )
    return int(value)


def _ping(raw: Any, at: str, ident: int) -> Ping:
    entry = _fields(raw, PING_FIELDS, at)
    _require(isinstance(entry["df"], bool), f"{at}: df must be true or false")
    df, outcome = entry["df"], entry["outcome"]
    _require(outcome in OUTCOMES, f"{at}: outcome must be one of {', '.join(OUTCOMES)}")
    needed = outcome == "fragmentation_needed"
    if outcome == "fragmented":
        _require(not df, f"{at}: outcome fragmented needs df: false")
    if needed:
        _require(df, f"{at}: outcome fragmentation_needed needs df: true")
        _require(
            "next_hop_mtu" in entry, f"{at}: fragmentation_needed needs next_hop_mtu"
        )
    else:
        for key in ("next_hop_mtu", "router"):
            _require(
                key not in entry, f"{at}: {key} belongs to outcome fragmentation_needed"
            )
    router = entry.get("router")
    return Ping(
        str(lab.point(entry["from"])),
        str(lab.point(entry["to"])),
        _whole(entry["size"], MIN_SIZE, MAX_SIZE, f"{at}: size"),
        df,
        outcome,
        ident,
        _whole(entry["next_hop_mtu"], 68, MAX_SIZE, f"{at}: next_hop_mtu")
        if needed
        else None,
        None if router is None else str(ipaddress.IPv4Address(router)),
    )


def _mss(raw: Any, at: str) -> Mss:
    entry = _fields(raw, MSS_FIELDS, at)
    port = entry.get("port", DEFAULT_PORT)
    _require(type(port) is int and 1 <= port <= 65535, f"{at}: port must be 1 to 65535")
    return Mss(
        str(lab.point(entry["from"])),
        str(lab.point(entry["to"])),
        _whole(entry["max"], 1, MAX_SIZE, f"{at}: max"),
        port,
    )


def parse(raw: Any, first_ident: int) -> MtuCheck:
    """Read a step's `mtu`; its pings take identifiers from `first_ident` up."""
    _require(
        isinstance(raw, dict) and raw and not set(raw) - set(FIELDS),
        "mtu needs pings, mss or both",
    )
    lists = {key: raw.get(key, []) for key in FIELDS}
    for key, values in lists.items():
        _require(
            isinstance(values, list) and (key not in raw or values),
            f"mtu {key} must be a nonempty list",
        )
    return MtuCheck(
        tuple(
            _ping(entry, f"mtu ping {n}", first_ident + n - 1)
            for n, entry in enumerate(lists["pings"], 1)
        ),
        tuple(_mss(entry, f"mtu mss {n}") for n, entry in enumerate(lists["mss"], 1)),
    )


def points(check: MtuCheck | None) -> set[str]:
    """The points to capture: both ends of every entry."""
    if check is None:
        return set()
    ends: list[Ping | Mss] = [*check.pings, *check.mss]
    return {p for entry in ends for p in (entry.source, entry.destination)}


def _flush(session: lab.Session, source: lab.Point) -> None:
    """Forget learnt path MTUs, so the sender neither fragments nor offers a lower MSS."""
    session.lab.run(source.node, "ip", "-4", "route", "flush", "cache")


def run(session: lab.Session, check: MtuCheck, step: str) -> None:
    """Send every ping and open every connection of one step, one after another."""
    for ping in check.pings:
        source = lab.point(ping.source)
        address = session.lab.ipv4(lab.point(ping.destination))
        _flush(session, source)
        reply = session.lab.run(
            source.node,
            sys.executable,
            "-c",
            SEND,
            source.interface,
            address,
            str(ping.size),
            "1" if ping.df else "0",
            str(ping.ident),
            str(PING_COUNT),
            str(PING_GAP_S),
        )
        session.mark(
            "mtu_ping",
            step=step,
            ident=ping.ident,
            source=ping.source,
            destination=ping.destination,
            address=address,
            size=ping.size,
            df=ping.df,
            reply=reply.splitlines(),
        )
    for entry in check.mss:
        source = lab.point(entry.source)
        source_address = session.lab.ipv4(source)
        address = session.lab.ipv4(lab.point(entry.destination))
        _flush(session, source)
        reply = session.lab.run(
            source.node,
            sys.executable,
            "-c",
            CONNECT,
            source.interface,
            address,
            str(entry.port),
            str(CONNECT_TIMEOUT_S),
        )
        session.mark(
            "mss_connect",
            step=step,
            source=entry.source,
            destination=entry.destination,
            source_address=source_address,
            address=address,
            port=entry.port,
            reply=reply.strip(),
        )


def _numbers(value: str) -> tuple[int, ...]:
    return tuple(int(v) for v in value.split(",") if v)


def _first(value: str) -> int | None:
    numbers = _numbers(value)
    return numbers[0] if numbers else None


def _flag(value: str) -> bool:
    return value.split(",", maxsplit=1)[0] in ("1", "True")


def decode(pcap: Path) -> list[Packet]:
    """Every ICMP packet and TCP SYN in one capture, with IP fragments reassembled.

    A reassembled packet carries its fragment count. An ICMP error quotes the
    packet it answers, so its second ICMP type and its identifier are the quoted
    ping's.
    """
    args = [
        "-Y",
        "icmp || tcp.flags.syn == 1",
        "-T",
        "fields",
        "-E",
        "occurrence=a",
        "-E",
        "aggregator=,",
    ]
    for name in DECODED:
        args.extend(("-e", name))
    packets = []
    for line in traffic.tshark(pcap, args, partial=True).splitlines():
        (
            stamp,
            src,
            dst,
            length,
            df,
            fragments,
            icmp,
            code,
            ident,
            seq,
            mtu,
            syn,
            ack,
            sport,
            dport,
            mss,
        ) = line.split("\t")
        packets.append(
            Packet(
                int(Decimal(stamp) * traffic.NS),
                tuple(src.split(",")),
                _first(length),
                _flag(df),
                _first(fragments) or 0,
                _numbers(icmp),
                _first(code),
                _first(ident),
                _first(seq),
                _first(mtu),
                _flag(syn),
                _flag(ack),
                _first(sport),
                _first(dport),
                _first(mss),
                tuple(dst.split(",")),
            )
        )
    return packets


def _count(n: int, of: int, what: str) -> str:
    return f"{n} of {of} {what}"


def _judge_ping(
    ping: Ping,
    sent: Sequence[Packet],
    received: Sequence[Packet],
) -> dict[str, Any]:
    def echo(packets: Sequence[Packet], kind: int) -> dict[int, Packet]:
        return {
            p.seq: p
            for p in packets
            if p.icmp[:1] == (kind,) and p.ident == ping.ident and p.seq is not None
        }

    requests = echo(sent, ECHO_REQUEST)
    replies = set(echo(sent, ECHO_REPLY))
    arrived = echo(received, ECHO_REQUEST)
    refusals = [
        p
        for p in sent
        if p.icmp[:2] == (UNREACHABLE, ECHO_REQUEST)
        and p.code == FRAGMENTATION_NEEDED
        and p.ident == ping.ident
    ]
    pings = len(requests)
    row: dict[str, Any] = {
        "from": ping.source,
        "to": ping.destination,
        "size": ping.size,
        "df": ping.df,
        "outcome": ping.outcome,
        "ident": ping.ident,
        "sent": pings,
        "replies": len(replies & set(requests)),
        "arrived_whole": sum(not p.fragments for p in arrived.values()),
        "arrived_fragmented": sum(p.fragments > 1 for p in arrived.values()),
        "fragmentation_needed": [
            {"router": router, "mtu": mtu}
            for router, mtu in sorted({(p.src[0], p.mtu or 0) for p in refusals})
        ],
    }
    split = sum(p.fragments > 0 for p in requests.values())
    other = sorted(
        {
            (p.length, p.df)
            for p in requests.values()
            if not p.fragments and (p.length, p.df) != (ping.size, ping.df)
        }
    )
    if not pings:
        error = f"{ping.source} sent no ping"
    elif split:
        error = f"{ping.source} fragmented {_count(split, pings, 'pings')} itself"
    elif other:
        length, df = other[0]
        error = (
            f"{ping.source} sent {length} bytes with DF {'set' if df else 'clear'}, "
            f"not {ping.size} bytes with DF {'set' if ping.df else 'clear'}"
        )
    else:
        error = None
    if error:
        return {**row, "verdict": "error", "reason": error}
    problems = []
    unanswered = pings - row["replies"]
    whole, fragmented = row["arrived_whole"], row["arrived_fragmented"]
    if ping.outcome == "fragmentation_needed":
        if row["replies"]:
            problems.append(f"{_count(row['replies'], pings, 'pings')} were answered")
        if arrived:
            problems.append(
                f"{_count(len(arrived), pings, 'pings')} arrived at {ping.destination}"
            )
        seen = row["fragmentation_needed"]
        wrong = [
            r
            for r in seen
            if r["mtu"] != ping.next_hop_mtu
            or (ping.router is not None and r["router"] != ping.router)
        ]
        if not seen:
            problems.append(f"no ICMP fragmentation needed reached {ping.source}")
        elif wrong:
            found = ", ".join(f"MTU {r['mtu']} from {r['router']}" for r in wrong)
            wanted = f"MTU {ping.next_hop_mtu}" + (
                f" from {ping.router}" if ping.router else ""
            )
            problems.append(f"ICMP fragmentation needed gave {found}, not {wanted}")
    else:
        if unanswered:
            problems.append(f"{_count(unanswered, pings, 'pings')} got no reply")
        if missing := pings - len(arrived):
            problems.append(
                f"{_count(missing, pings, 'pings')} did not arrive at {ping.destination}"
            )
        if ping.outcome == "delivered" and fragmented:
            problems.append(
                f"{_count(fragmented, pings, 'pings')} arrived at {ping.destination} in fragments"
            )
        if ping.outcome == "fragmented" and whole:
            problems.append(
                f"{_count(whole, pings, 'pings')} arrived at {ping.destination} whole"
            )
        if refusals:
            problems.append(f"ICMP fragmentation needed reached {ping.source}")
    if problems:
        return {**row, "verdict": "fail", "reason": "; ".join(problems)}
    return {**row, "verdict": "pass"}


def _judge_mss(
    entry: Mss,
    event: Mapping[str, Any],
    sent: Sequence[Packet],
    received: Sequence[Packet],
) -> dict[str, Any]:
    def syns(packets: Sequence[Packet], ports: set[int] | None) -> list[Packet]:
        return [
            p
            for p in packets
            if p.syn
            and not p.ack
            and p.src[:1] == (event["source_address"],)
            and p.dst[:1] == (event["address"],)
            and p.dport == event["port"]
            and (ports is None or p.sport in ports)
        ]

    left = syns(sent, None)
    came = syns(received, {p.sport for p in left if p.sport is not None})
    offered = sorted({p.mss for p in left if p.mss is not None})
    arrived = sorted({p.mss for p in came if p.mss is not None})
    row: dict[str, Any] = {
        "from": entry.source,
        "to": entry.destination,
        "port": entry.port,
        "max": entry.max,
        "offered": offered,
        "arrived": arrived,
        "syns_sent": len(left),
        "syns_arrived": len(came),
    }
    if not left:
        return {**row, "verdict": "error", "reason": f"{entry.source} sent no SYN"}
    if not offered or max(offered) <= entry.max:
        shown = ", ".join(map(str, offered)) or "none"
        return {
            **row,
            "verdict": "error",
            "reason": (
                f"{entry.source} offered MSS {shown}, within the limit of {entry.max}, "
                "so the check cannot show clamping"
            ),
        }
    if not came:
        reason = f"no SYN arrived at {entry.destination}"
    elif any(p.mss is None for p in came):
        reason = f"a SYN arrived at {entry.destination} without an MSS"
    elif max(arrived) > entry.max:
        reason = (
            f"a SYN arrived at {entry.destination} with MSS {max(arrived)}, "
            f"above {entry.max}"
        )
    else:
        return {**row, "verdict": "pass"}
    return {**row, "verdict": "fail", "reason": reason}


def proof(
    check: MtuCheck,
    events: Sequence[Mapping[str, Any]],
    frames: Mapping[str, Sequence[Packet]],
    window: traffic.Window,
    invalid: Mapping[str, str],
) -> dict[str, Any]:
    """Judge one step's MTU check from the packets its points captured in the step.

    `invalid` gives the points whose capture cannot be used, with the reason.
    """
    own = [e for e in events if e.get("step") == window.name]

    def inside(point: str) -> list[Packet]:
        return [
            p
            for p in frames.get(point, ())
            if window.start_ns <= p.time_ns < window.end_ns
        ]

    def unusable(*where: str) -> str | None:
        reasons = [f"{p}: {invalid[p]}" for p in where if p in invalid]
        return "; ".join(reasons) or None

    pings = []
    for ping in check.pings:
        sent = [e for e in own if e["name"] == "mtu_ping" and e["ident"] == ping.ident]
        if reason := unusable(ping.source, ping.destination):
            row = {"from": ping.source, "to": ping.destination, "verdict": "error"}
            pings.append({**row, "reason": reason})
        elif not sent:
            row = {"from": ping.source, "to": ping.destination, "verdict": "error"}
            pings.append({**row, "reason": f"ping {ping.ident} was not sent"})
        else:
            pings.append(
                _judge_ping(ping, inside(ping.source), inside(ping.destination))
            )
    mss = []
    connects = [e for e in own if e["name"] == "mss_connect"]
    for n, entry in enumerate(check.mss):
        row = {"from": entry.source, "to": entry.destination, "verdict": "error"}
        if reason := unusable(entry.source, entry.destination):
            mss.append({**row, "reason": reason})
        elif n >= len(connects):
            mss.append({**row, "reason": "the connection was not opened"})
        else:
            mss.append(
                _judge_mss(
                    entry, connects[n], inside(entry.source), inside(entry.destination)
                )
            )
    rows = [*pings, *mss]
    verdicts = {row["verdict"] for row in rows}
    verdict = (
        "fail" if "fail" in verdicts else "error" if "error" in verdicts else "pass"
    )
    result: dict[str, Any] = {"verdict": verdict, "pings": pings, "mss": mss}
    if verdict != "pass":
        result["reason"] = "; ".join(
            f"{row['from']} → {row['to']}: {row['reason']}"
            for row in rows
            if row["verdict"] == verdict
        )
    return result
