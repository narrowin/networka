# SPDX-License-Identifier: Apache-2.0
"""The MTU check: how a path treats packets larger than its MTU, from the captures.

A step's MTU check names paths, each with the MTU it must have. For each path
Networka sends three sets of packets: DF packets of the MTU, which must arrive
whole; DF packets one byte larger, which must be refused with ICMP
fragmentation needed carrying the MTU; and packets one byte larger without DF,
which must arrive in fragments. It sends them as ICMP echo requests and, when
asked, as UDP datagrams. With an MSS limit, it opens one TCP connection each
way, and each SYN must arrive with an MSS no higher than the limit while its
sender offered more, which proves the path clamps the MSS. Everything is judged
from the captures at both ends, so replay judges it again.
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
    from pathlib import Path as FilePath

FIELDS = (("from", "to", "mtu"), ("router", "mss", "udp", "port"))
# (what must happen, bytes above the MTU, DF): the three sets of packets of a path.
SETS = (
    ("delivered", 0, True),
    ("fragmentation_needed", 1, True),
    ("fragmented", 1, False),
)
EXPECTED = {
    "delivered": "arrive whole",
    "fragmentation_needed": "get fragmentation needed",
    "fragmented": "arrive in fragments",
}
# Far above the stream identifiers, which count up from 1 in file order.
FIRST_IDENT = 61441
# One identifier per set of packets; the UDP datagrams use it as their source port.
IDENTS_PER_PATH = len(SETS)
MAX_IDENT = 65535
# IPv4's minimum MTU, and one byte less than the largest IP packet.
MIN_MTU, MAX_MTU = 68, 65534
# ICMP and UDP headers are both 8 bytes behind the 20-byte IP header.
HEADERS = 28
# The discard port: a host without a listener refuses the connection, and only the SYN counts.
DEFAULT_PORT = 9
# Three packets 200 ms apart; a lab path answers each within milliseconds.
COUNT, GAP_S = 3, 0.2
CONNECT_TIMEOUT_S = 1.0
# Send echo requests through a raw socket, or UDP datagrams from the source
# port `ident`, bound to one interface. The Linux path MTU discovery mode sets
# DF and ignores a learnt path MTU (IP_PMTUDISC_PROBE, 3) or clears DF
# (IP_PMTUDISC_DONT, 0), so every packet leaves at its full size.
SEND = f"""\
import socket, struct, sys, time
iface, address, protocol, size, df, ident, port, count, gap = sys.argv[1:10]
IP_MTU_DISCOVER, IP_PMTUDISC_DONT, IP_PMTUDISC_PROBE = 10, 0, 3
udp = protocol == "udp"
s = socket.socket(
    socket.AF_INET,
    socket.SOCK_DGRAM if udp else socket.SOCK_RAW,
    socket.IPPROTO_UDP if udp else socket.IPPROTO_ICMP,
)
s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, iface.encode())
mode = IP_PMTUDISC_PROBE if df == "1" else IP_PMTUDISC_DONT
s.setsockopt(socket.IPPROTO_IP, IP_MTU_DISCOVER, mode)
try:
    if udp:
        s.bind(("", int(ident)))
except OSError as error:
    print(f"not sent: {{error}}")
    sys.exit()
payload = bytes(int(size) - {HEADERS})
for seq in range(1, int(count) + 1):
    if udp:
        packet, target = payload, (address, int(port))
    else:
        header = struct.pack("!BBHHH", 8, 0, 0, int(ident), seq)
        data = header + payload + bytes(len(payload) % 2)
        words = sum(struct.unpack(f"!{{len(data) // 2}}H", data))
        while words >> 16:
            words = (words & 0xFFFF) + (words >> 16)
        checksum = ~words & 0xFFFF
        packet = struct.pack("!BBHHH", 8, 0, checksum, int(ident), seq) + payload
        target = (address, 0)
    try:
        s.sendto(packet, target)
        print(f"sent {{seq}}")
    except OSError as error:
        print(f"not sent {{seq}}: {{error}}")
    time.sleep(float(gap))
"""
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
    "udp.srcport",
    "udp.dstport",
    "tcp.flags.syn",
    "tcp.flags.ack",
    "tcp.srcport",
    "tcp.dstport",
    "tcp.options.mss_val",
)
ECHO_REQUEST, ECHO_REPLY, UNREACHABLE, FRAGMENTATION_NEEDED = 8, 0, 3, 4


@dataclass(frozen=True)
class Path:
    """A path whose MTU the check proves, with the identifiers of its packets."""

    source: str
    destination: str
    mtu: int
    ident: int
    router: str | None = None
    mss: int | None = None
    udp: bool = False
    port: int = DEFAULT_PORT


@dataclass(frozen=True)
class PacketSet:
    """One set of packets of a path and what must happen to them."""

    protocol: str
    size: int
    df: bool
    expect: str
    ident: int


@dataclass(frozen=True)
class Packet:
    """One captured IPv4 packet; an ICMP error adds the values of the packet it quotes."""

    time_ns: int
    src: tuple[str, ...]
    dst: tuple[str, ...]
    length: int | None
    df: bool
    fragments: int
    icmp: tuple[int, ...]
    code: int | None
    ident: int | None
    seq: int | None
    mtu: int | None
    udp_sport: int | None
    udp_dport: int | None
    syn: bool
    ack: bool
    tcp_sport: int | None
    tcp_dport: int | None
    mss: int | None


def packet_sets(path: Path) -> list[PacketSet]:
    """The sets of packets a path sends, ICMP first."""
    protocols = ("icmp", "udp") if path.udp else ("icmp",)
    return [
        PacketSet(protocol, path.mtu + extra, df, expect, path.ident + n)
        for protocol in protocols
        for n, (expect, extra, df) in enumerate(SETS)
    ]


def _require(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _whole(value: Any, low: int, high: int, what: str) -> int:
    _require(
        type(value) is int and low <= value <= high,
        f"{what} must be a whole number from {low} to {high}",
    )
    return int(value)


def _point(value: Any, what: str) -> str:
    _require(isinstance(value, str), f"{what} must be written node:interface")
    return str(lab.point(value))


def _path(raw: Any, at: str, ident: int) -> Path:
    _require(isinstance(raw, dict), f"{at} must be a mapping")
    required, optional = FIELDS
    missing = [key for key in required if key not in raw]
    unknown = sorted(set(raw) - {*required, *optional})
    _require(not missing, f"{at} needs {', '.join(missing)}")
    _require(not unknown, f"{at} has unknown keys: {', '.join(unknown)}")
    router = raw.get("router")
    if router is not None:
        try:
            router = str(
                ipaddress.IPv4Address(router if isinstance(router, str) else "")
            )
        except ValueError:
            _require(False, f"{at}: router must be an IPv4 address")
    udp = raw.get("udp", False)
    _require(isinstance(udp, bool), f"{at}: udp must be true or false")
    return Path(
        _point(raw["from"], f"{at}: from"),
        _point(raw["to"], f"{at}: to"),
        _whole(raw["mtu"], MIN_MTU, MAX_MTU, f"{at}: mtu"),
        ident,
        router,
        None if "mss" not in raw else _whole(raw["mss"], 1, MAX_MTU, f"{at}: mss"),
        udp,
        _whole(raw.get("port", DEFAULT_PORT), 1, 65535, f"{at}: port"),
    )


def parse(raw: Any, first_ident: int) -> tuple[Path, ...]:
    """Read a step's `mtu`; its paths take identifiers from `first_ident` up."""
    _require(isinstance(raw, list) and raw, "mtu needs a nonempty list of paths")
    last = first_ident + len(raw) * IDENTS_PER_PATH - 1
    most = (MAX_IDENT - FIRST_IDENT + 1) // IDENTS_PER_PATH
    _require(last <= MAX_IDENT, f"a test holds at most {most} MTU paths")
    return tuple(
        _path(entry, f"mtu {n}", first_ident + (n - 1) * IDENTS_PER_PATH)
        for n, entry in enumerate(raw, 1)
    )


def points(paths: Sequence[Path]) -> set[str]:
    """The points to capture: both ends of every path."""
    return {p for path in paths for p in (path.source, path.destination)}


def _flush(session: lab.Session, source: lab.Point) -> None:
    """Forget learnt path MTUs, so the sender neither fragments nor offers a lower MSS.

    This clears a kernel cache, not configuration: the next packet learns the
    path MTU again from the network.
    """
    session.lab.run(source.node, "ip", "-4", "route", "flush", "cache")


def run(session: lab.Session, paths: Sequence[Path], step: str) -> None:
    """Send every set of packets and open every connection of one step, one after another."""
    for path in paths:
        source, destination = lab.point(path.source), lab.point(path.destination)
        address = session.lab.ipv4(destination)
        for packet_set in packet_sets(path):
            _flush(session, source)
            reply = session.lab.run(
                source.node,
                sys.executable,
                "-c",
                SEND,
                source.interface,
                address,
                packet_set.protocol,
                str(packet_set.size),
                "1" if packet_set.df else "0",
                str(packet_set.ident),
                str(path.port),
                str(COUNT),
                str(GAP_S),
            )
            session.mark(
                "mtu_sent",
                step=step,
                ident=packet_set.ident,
                protocol=packet_set.protocol,
                size=packet_set.size,
                df=packet_set.df,
                source=path.source,
                address=address,
                reply=reply.splitlines(),
            )
        if path.mss is None:
            continue
        for start, end in ((source, destination), (destination, source)):
            target = session.lab.ipv4(end)
            _flush(session, start)
            reply = session.lab.run(
                start.node,
                sys.executable,
                "-c",
                CONNECT,
                start.interface,
                target,
                str(path.port),
                str(CONNECT_TIMEOUT_S),
            )
            session.mark(
                "mtu_connect",
                step=step,
                path_ident=path.ident,
                source=str(start),
                destination=str(end),
                source_address=session.lab.ipv4(start),
                address=target,
                port=path.port,
                reply=reply.strip(),
            )


def _numbers(value: str) -> tuple[int, ...]:
    return tuple(int(v) for v in value.split(",") if v)


def _first(value: str) -> int | None:
    numbers = _numbers(value)
    return numbers[0] if numbers else None


def _flag(value: str) -> bool:
    return value.split(",", maxsplit=1)[0] in ("1", "True")


def decode(pcap: FilePath) -> list[Packet]:
    """Every ICMP packet, UDP datagram and TCP SYN in one capture, fragments reassembled.

    A reassembled packet carries its fragment count. An ICMP error quotes the
    packet it answers, so its second ICMP type, its identifier and its UDP
    ports are the quoted packet's.
    """
    args = ["-Y", "icmp || udp || tcp.flags.syn == 1", "-T", "fields"]
    args += ["-E", "occurrence=a", "-E", "aggregator=,"]
    for name in DECODED:
        args.extend(("-e", name))
    packets = []
    for line in traffic.tshark(pcap, args, partial=True).splitlines():
        values = line.split("\t")
        stamp, src, dst, length, df, fragments, *rest = values
        icmp, code, ident, seq, mtu, usport, udport, syn, ack, *tcp = rest
        tsport, tdport, mss = tcp
        packets.append(
            Packet(
                int(Decimal(stamp) * traffic.NS),
                tuple(src.split(",")),
                tuple(dst.split(",")),
                _first(length),
                _flag(df),
                _first(fragments) or 0,
                _numbers(icmp),
                _first(code),
                _first(ident),
                _first(seq),
                _first(mtu),
                _first(usport),
                _first(udport),
                _flag(syn),
                _flag(ack),
                _first(tsport),
                _first(tdport),
                _first(mss),
            )
        )
    return packets


def _count(n: int, of: int) -> str:
    return f"{n} of {of}"


def _own(packet_set: PacketSet, port: int, packets: Sequence[Packet]) -> list[Packet]:
    """The packets of one set as they left or arrived, one per sequence for ICMP."""
    if packet_set.protocol == "udp":
        return [
            p
            for p in packets
            if not p.icmp and p.udp_sport == packet_set.ident and p.udp_dport == port
        ]
    found = {
        p.seq: p
        for p in packets
        if p.icmp[:1] == (ECHO_REQUEST,) and p.ident == packet_set.ident
    }
    return list(found.values())


def _refusals(packet_set: PacketSet, packets: Sequence[Packet]) -> list[Packet]:
    """The ICMP fragmentation needed errors that quote a packet of the set."""
    if packet_set.protocol == "udp":
        quotes = [p for p in packets if p.icmp == (UNREACHABLE,)]
        quotes = [p for p in quotes if p.udp_sport == packet_set.ident]
    else:
        quotes = [p for p in packets if p.icmp[:2] == (UNREACHABLE, ECHO_REQUEST)]
        quotes = [p for p in quotes if p.ident == packet_set.ident]
    return [p for p in quotes if p.code == FRAGMENTATION_NEEDED]


def _judge_set(
    packet_set: PacketSet,
    path: Path,
    sent: Sequence[Packet],
    received: Sequence[Packet],
) -> dict[str, Any]:
    left = _own(packet_set, path.port, sent)
    arrived = _own(packet_set, path.port, received)
    refusals = _refusals(packet_set, sent)
    count = len(left)
    answered = None
    if packet_set.protocol == "icmp":
        seqs = {p.seq for p in left}
        answered = len(
            {
                p.seq
                for p in sent
                if p.icmp[:1] == (ECHO_REPLY,) and p.ident == packet_set.ident
            }
            & seqs
        )
    whole = sum(not p.fragments for p in arrived)
    fragmented = sum(p.fragments > 1 for p in arrived)
    icmp = [
        {"router": router, "mtu": mtu}
        for router, mtu in sorted({(p.src[0], p.mtu or 0) for p in refusals})
    ]
    row: dict[str, Any] = {
        "protocol": packet_set.protocol,
        "size": packet_set.size,
        "df": packet_set.df,
        "expect": packet_set.expect,
        "ident": packet_set.ident,
        "sent": count,
        "answered": answered,
        "arrived_whole": whole,
        "arrived_fragmented": fragmented,
        "icmp": icmp,
    }
    split = sum(p.fragments > 0 for p in left)
    other = sorted(
        {
            (p.length, p.df)
            for p in left
            if not p.fragments and (p.length, p.df) != (packet_set.size, packet_set.df)
        }
    )
    flag = {True: "set", False: "clear"}
    if not count:
        error = f"{path.source} sent none"
    elif count < COUNT:
        error = f"{path.source} sent {_count(count, COUNT)}"
    elif split:
        error = f"{path.source} fragmented {_count(split, count)} itself"
    elif other:
        length, df = other[0]
        error = f"{path.source} sent {length} bytes with DF {flag[df]}"
    else:
        error = None
    if error:
        return {**row, "verdict": "error", "reason": error}
    problems = []
    if packet_set.expect == "fragmentation_needed":
        if answered:
            problems.append(f"{_count(answered, count)} were answered")
        if arrived:
            problems.append(f"{_count(len(arrived), count)} arrived")
        wanted = f"MTU {path.mtu}" + (f" from {path.router}" if path.router else "")
        wrong = [
            f"MTU {r['mtu']} from {r['router']}"
            for r in icmp
            if r["mtu"] != path.mtu or (path.router and r["router"] != path.router)
        ]
        if not icmp:
            problems.append(f"no ICMP fragmentation needed reached {path.source}")
        elif wrong:
            problems.append(f"ICMP gave {', '.join(wrong)}, not {wanted}")
    else:
        if answered is not None and answered < count:
            problems.append(f"{_count(count - answered, count)} got no reply")
        good = whole if packet_set.expect == "delivered" else fragmented
        if good < count:
            problems.append(
                f"{_count(count - good, count)} did not {EXPECTED[packet_set.expect]}"
            )
        if icmp:
            problems.append(f"ICMP fragmentation needed reached {path.source}")
    if problems:
        return {**row, "verdict": "fail", "reason": "; ".join(problems)}
    return {**row, "verdict": "pass"}


def _judge_mss(
    limit: int,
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
            and p.tcp_dport == event["port"]
            and (ports is None or p.tcp_sport in ports)
        ]

    left = syns(sent, None)
    came = syns(received, {p.tcp_sport for p in left if p.tcp_sport is not None})
    offered = sorted({p.mss for p in left if p.mss is not None})
    arrived = sorted({p.mss for p in came if p.mss is not None})
    row: dict[str, Any] = {
        "from": event["source"],
        "to": event["destination"],
        "port": event["port"],
        "mss": limit,
        "offered": offered,
        "arrived": arrived,
    }
    if not left:
        return {**row, "verdict": "error", "reason": f"{event['source']} sent no SYN"}
    if not offered or max(offered) <= limit:
        shown = ", ".join(map(str, offered)) or "none"
        reason = f"{event['source']} offered MSS {shown}, within {limit}, so clamping cannot show"
        return {**row, "verdict": "error", "reason": reason}
    if not came:
        reason = f"no SYN arrived at {event['destination']}"
    elif any(p.mss is None for p in came):
        reason = f"a SYN arrived at {event['destination']} without an MSS"
    elif max(arrived) > limit:
        reason = f"a SYN arrived at {event['destination']} with MSS {max(arrived)}, above {limit}"
    else:
        return {**row, "verdict": "pass"}
    return {**row, "verdict": "fail", "reason": reason}


def proof(
    paths: Sequence[Path],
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

    rows: list[dict[str, Any]] = []
    for path in paths:
        result: dict[str, Any] = {
            "from": path.source,
            "to": path.destination,
            "mtu": path.mtu,
            "sets": [],
            "mss": [],
        }
        rows.append(result)
        if unusable := [
            f"{p}: {invalid[p]}"
            for p in (path.source, path.destination)
            if p in invalid
        ]:
            result.update(verdict="error", reason="; ".join(unusable))
            continue
        sent = inside(path.source)
        received = inside(path.destination)
        for packet_set in packet_sets(path):
            if not any(
                e["name"] == "mtu_sent"
                and e["ident"] == packet_set.ident
                and e["protocol"] == packet_set.protocol
                for e in own
            ):
                row = {
                    "protocol": packet_set.protocol,
                    "size": packet_set.size,
                    "df": packet_set.df,
                }
                result["sets"].append(
                    {**row, "verdict": "error", "reason": "the packets were not sent"}
                )
                continue
            result["sets"].append(_judge_set(packet_set, path, sent, received))
        connects = [
            e
            for e in own
            if e["name"] == "mtu_connect" and e["path_ident"] == path.ident
        ]
        if path.mss is not None and len(connects) != 2:
            reason = "the TCP connections were not opened"
            result["mss"].append({"verdict": "error", "reason": reason})
        elif path.mss is not None:
            for event in connects:
                there = event["destination"] == path.destination
                ends = (sent, received) if there else (received, sent)
                result["mss"].append(_judge_mss(path.mss, event, *ends))
        verdicts = [r["verdict"] for r in (*result["sets"], *result["mss"])]
        result["verdict"] = _worst(verdicts)
        if result["verdict"] != "pass":
            result["reason"] = "; ".join(
                _row_reason(r)
                for r in (*result["sets"], *result["mss"])
                if r["verdict"] == result["verdict"]
            )
    verdict = _worst([r["verdict"] for r in rows])
    out: dict[str, Any] = {"verdict": verdict, "paths": rows}
    if verdict != "pass":
        out["reason"] = "; ".join(
            f"{r['from']} → {r['to']}: {r['reason']}"
            for r in rows
            if r["verdict"] == verdict
        )
    return out


def _worst(verdicts: Sequence[str]) -> str:
    return "fail" if "fail" in verdicts else "error" if "error" in verdicts else "pass"


def _row_reason(row: Mapping[str, Any]) -> str:
    if "protocol" in row:
        df = "with DF" if row["df"] else "without DF"
        return f"{row['protocol'].upper()} {row['size']} bytes {df}: {row['reason']}"
    if "from" in row:
        return f"TCP {row['from']} → {row['to']}: {row['reason']}"
    return str(row["reason"])
