# SPDX-License-Identifier: Apache-2.0
"""Run and judge continuous TCP records and UDP datagrams in a lab."""

import json
import math
import re
import secrets
import subprocess
import sys
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any

from network_toolkit import lab

FIELDS = (
    ("name", "protocol", "from", "to", "from_port", "to_port"),
    ("interval_ms", "size", "max_gap_s", "arrival_ms", "max_loss"),
)
NS = 1_000_000_000
MS = 1_000_000
MAX_STREAMS = 16
DIRECTORY = "transport"
ROLES = ("from", "to")
# Three LACP messages at the fast rate of one per second, so a bond still settling loses pings here and not in a step.
QUIET_S = 3.0
# Version 2 adds to each TCP send record when the socket had taken the whole
# record and how late the worker ran while it waited, and to a UDP send record
# why the host refused the datagram. Version 1 records, which lack these, are
# still judged.
EVIDENCE_VERSION = 2
# A worker stops by itself after this long, in case nothing stops it.
MAX_RUN_S = 3600.0
QUIET = "quiet window"
CLOSING = "after the steps"


@dataclass(frozen=True)
class Spec:
    name: str
    protocol: str
    source: str
    destination: str
    source_port: int
    destination_port: int
    interval_ms: int
    size: int
    max_gap_s: float
    arrival_ms: int
    max_loss: int


def parse(raw: Any) -> tuple[Spec, ...]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_STREAMS:
        msg = f"transport_streams needs 1 to {MAX_STREAMS} entries"
        raise ValueError(msg)
    result: list[Spec] = []
    required, optional = map(set, FIELDS)
    for item in raw:
        if (
            not isinstance(item, dict)
            or not required <= item.keys() <= required | optional
        ):
            msg = "transport stream fields must match its protocol"
            raise ValueError(msg)
        name, protocol = item["name"], item["protocol"]
        if not isinstance(name, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]*", name
        ):
            msg = "transport stream name needs letters, digits, dots, dashes or underscores"
            raise ValueError(msg)
        if name in {spec.name for spec in result}:
            msg = f"transport stream {name!r} is listed twice"
            raise ValueError(msg)
        if protocol not in ("tcp", "udp"):
            msg = f"{name}: protocol must be tcp or udp"
            raise ValueError(msg)
        for field in ("from", "to"):
            if not isinstance(item[field], str):
                msg = f"{name}: {field} must be a node:interface"
                raise ValueError(msg)
            lab.point(item[field])
        if item["from"] == item["to"]:
            msg = f"{name}: the two points must be distinct"
            raise ValueError(msg)
        unused = {"arrival_ms", "max_loss"} if protocol == "tcp" else {"max_gap_s"}
        if unused & item.keys():
            msg = f"{name}: fields for the other protocol are not allowed"
            raise ValueError(msg)
        gap = item.get("max_gap_s", 1)
        if type(gap) not in (int, float) or not math.isfinite(gap) or not 0 < gap <= 30:
            msg = f"{name}: max_gap_s must be greater than 0 and at most 30"
            raise ValueError(msg)
        result.append(
            Spec(
                name,
                protocol,
                item["from"],
                item["to"],
                _integer(item, "from_port", 1024, 65535),
                _integer(item, "to_port", 1024, 65535),
                _integer(item, "interval_ms", 20, 1000, 50),
                _integer(item, "size", 24, 1200, 1024 if protocol == "tcp" else 256),
                float(gap),
                _integer(item, "arrival_ms", 1, 5000, 500),
                _integer(item, "max_loss", 0, 1_000_000, 0),
            )
        )
    return tuple(result)


def _integer(
    item: Mapping[str, Any], field: str, low: int, high: int, default: int = 0
) -> int:
    value = item.get(field, default)
    if type(value) is not int or not low <= value <= high:
        msg = f"{item['name']}: {field} must be an integer from {low} to {high}"
        raise ValueError(msg)
    return value


def _log(folder: Path, name: str, role: str) -> Path:
    return folder / DIRECTORY / f"{name}-{role}.jsonl"


def _read(path: Path, *, live: bool = False) -> list[dict[str, Any]]:
    content = path.read_text()
    if live and not content.endswith("\n"):
        content = content.rpartition("\n")[0]
    return [json.loads(row) for row in content.splitlines()]


def _arrival_allowance(spec: Spec) -> int:
    if spec.protocol == "udp":
        return spec.arrival_ms * MS
    return round(spec.max_gap_s * NS)


def _rollup(verdicts: Sequence[str]) -> str:
    return "fail" if "fail" in verdicts else "error" if "error" in verdicts else "pass"


def quiet_seconds(specs: Sequence[Spec]) -> float:
    """Allow a few sends to age past their deadline before preflight judging."""
    return max(
        QUIET_S,
        max(
            (
                (_arrival_allowance(spec) + 3 * spec.interval_ms * MS) / NS
                for spec in specs
            ),
            default=0,
        ),
    )


def _wait(processes: Sequence[lab.Process], event: str) -> None:
    deadline = time.monotonic() + 8
    while True:
        for process in processes:
            if process.child.poll() is not None:
                msg = f"{process.name} exited before {event}: {process.log.read_text()}"
                raise lab.LabError(msg)
        try:
            if all(any(r["event"] == event for r in _read(p.log)) for p in processes):
                return
        except json.JSONDecodeError:
            # A worker may still be writing the last line.
            pass
        if time.monotonic() >= deadline:
            msg = f"transport workers did not reach {event} within 8 seconds"
            raise lab.LabError(msg)
        time.sleep(0.025)


@contextmanager
def running(session: lab.Session, specs: Sequence[Spec]) -> Iterator[tuple[int, int]]:
    """Own transport workers from before the quiet window through receive drain."""
    if not specs:
        yield (0, 0)
        return
    directory = session.directory.resolve() / DIRECTORY
    directory.mkdir()
    stop, start = directory / "stop", directory / "start"
    processes: list[lab.Process] = []
    bindings: set[tuple[str, str, str, int]] = set()
    manifests: dict[str, Any] = {}
    commands: list[tuple[Spec, str, str, dict[str, Any]]] = []
    for spec in specs:
        addresses = [lab.point(spec.source), lab.point(spec.destination)]
        for point in addresses:
            if session.lab.node(point.node).kind != "linux":
                msg = f"{point}: transport streams require a Linux lab host"
                raise lab.LabError(msg)
        sockets = [
            (session.lab.ipv4(point), port)
            for point, port in zip(
                addresses, (spec.source_port, spec.destination_port), strict=True
            )
        ]
        token = secrets.token_hex(16)
        manifests[spec.name] = {**asdict(spec), "sockets": sockets, "identity": token}
        for i, point in enumerate(addresses):
            key = (point.node, spec.protocol, *sockets[i])
            if key in bindings:
                msg = f"transport streams bind {point.node} {sockets[i]} more than once"
                raise lab.LabError(msg)
            bindings.add(key)
            commands.append(
                (
                    spec,
                    ROLES[i],
                    point.node,
                    {
                        "protocol": spec.protocol,
                        "role": ROLES[i],
                        "interface": point.interface,
                        "local": sockets[i],
                        "peer": sockets[1 - i],
                        "size": spec.size,
                        "token": token,
                        "interval": spec.interval_ms / 1000,
                        "stop": str(stop),
                        "start": str(start),
                        "drain": max(spec.arrival_ms / 1000 + 0.2, 2),
                        "max_run": MAX_RUN_S,
                    },
                )
            )

    def launch(item: tuple[Spec, str, str, dict[str, Any]]) -> lab.Process:
        spec, role, node, config = item
        command = session.lab.ns(
            node,
            sys.executable,
            "-m",
            "network_toolkit.lab_transport_worker",
            json.dumps(config),
        )
        process = session.launch(
            "transport",
            f"{spec.name}/{role}",
            command,
            _log(session.directory, spec.name, role),
        )
        processes.append(process)
        return process

    try:
        listeners = [launch(item) for item in commands if item[1] == "to"]
        _wait(
            [
                p
                for p, spec in zip(listeners, specs, strict=True)
                if spec.protocol == "tcp"
            ],
            "ready",
        )
        for item in commands:
            if item[1] == "from":
                launch(item)
        _wait(processes, "opened")
        clock = Path("/proc/self/ns/time").stat().st_ino
        if any(
            next(
                r["time_namespace_inode"]
                for r in _read(p.log)
                if r["event"] == "opened"
            )
            != clock
            for p in processes
        ):
            msg = "transport workers do not share the lab machine's time namespace"
            raise lab.LabError(msg)
        started = session.mark(
            "transport_started",
            streams=manifests,
            time_namespace_inode=clock,
            version=EVIDENCE_VERSION,
        )
        start.touch()
        yield started["epoch_ns"], started["mono_ns"]
    finally:
        with lab.holding_stop_signal(raise_held=False):
            session.mark("transport_cutoff")
            stop.touch()
            deadline = time.monotonic() + 7
            for process in processes:
                try:
                    status = process.child.wait(
                        timeout=max(0, deadline - time.monotonic())
                    )
                    if status:
                        session.mark(
                            "transport_worker_error",
                            worker=process.name,
                            reason=f"exit status {status}",
                        )
                except subprocess.TimeoutExpired as error:
                    # Only this run's worker is reaped.
                    if process.child.poll() is None:
                        process.child.kill()
                        process.child.wait()
                    session.mark(
                        "transport_worker_error", worker=process.name, reason=str(error)
                    )


def _stamps(events: Sequence[Mapping[str, Any]], kind: str) -> dict[int, int]:
    stamps: dict[int, int] = {}
    for event in events:
        if event["event"] == kind:
            stamps.setdefault(event["sequence"], event["mono_ns"])
    return stamps


def _udp_outages(
    sends: Mapping[int, int],
    missing: set[int],
) -> list[tuple[int, int, int | None, int | None]]:
    """Bounds use the surrounding delivered sends, even across adjacent steps."""
    sequences = list(sends)
    outages: list[tuple[int, int, int | None, int | None]] = []
    i = 0
    while i < len(sequences):
        if sequences[i] not in missing:
            i += 1
            continue
        start = i
        while i < len(sequences) and sequences[i] in missing:
            i += 1
        outages.append(
            (
                sends[sequences[start]],
                sends[sequences[i - 1]],
                sends[sequences[start - 1]] if start else None,
                sends[sequences[i]] if i < len(sequences) else None,
            )
        )
    return outages


def _unpaced(
    spec: Spec,
    version: int,
    sender: Sequence[Mapping[str, Any]],
    receiver: Sequence[Mapping[str, Any]],
    started: int,
    cutoff: int,
) -> list[tuple[int, int]]:
    """The times in which a worker fell behind its pace for a reason of its own.

    A sender offers each record one interval after the socket took the record
    before. A TCP socket without room makes the sender wait for the path. That
    wait is backpressure: it leaves the worker's records valid, and the receive
    interval it causes is a measurement. Version 2 records give when the
    socket had taken each record and how late the worker itself ran while it
    waited. Version 1 records give neither, so a pause counts as backpressure
    for as long as the peer had not read the record offered before it.
    """
    pacing = max(250 * MS, 5 * spec.interval_ms * MS)
    arrivals = _stamps(receiver, "received")
    stamps = list(_stamps(sender, "sent").items())
    if (
        len(stamps) < 2
        or stamps[0][1] < started
        or any(b < a for (_, a), (_, b) in pairwise(stamps))
    ):
        msg = "sender did not maintain a measurable pace"
        raise ValueError(msg)
    rows: dict[int, Mapping[str, Any]] = {}
    if spec.protocol == "tcp" and version > 1:
        for event in sender:
            if event["event"] == "sent":
                rows.setdefault(event["sequence"], event)
        if any(
            type(row.get("late_ns")) is not int
            or type(row.get("queued_ns")) not in (int, type(None))
            for row in rows.values()
        ):
            msg = "TCP send records lack their queueing times"
            raise ValueError(msg)

    def released(n: int, offered: int) -> int | None:
        """When the sender was free of record `n`; None if it never was."""
        if spec.protocol == "udp":
            return offered
        moment = rows[n]["queued_ns"] if rows else arrivals.get(n)
        return None if moment is None else max(moment, offered)

    def late(n: int) -> bool:
        return bool(rows) and rows[n]["late_ns"] > pacing

    spans = [(started, stamps[0][1])] if stamps[0][1] > started + pacing else []
    for (n, a), (following, b) in pairwise(stamps):
        free = released(n, a)
        if rows and (free is None or free > b):
            msg = "TCP send records contradict their queueing times"
            raise ValueError(msg)
        if late(n) or (free is not None and b - free > pacing):
            # The receive interval this pause causes ends with the next record.
            spans.append((a, max(b, arrivals.get(following, b))))
    n, a = stamps[-1]
    free = released(n, a)
    if late(n) or (free is not None and free + pacing < cutoff):
        spans.append((a if free is None else free, cutoff))
    return spans


def _direction(
    spec: Spec,
    sender: Sequence[Mapping[str, Any]],
    receiver: Sequence[Mapping[str, Any]],
    windows: Sequence[tuple[str, int, int]],
    cutoff: int,
    started: int,
    quiet_at: int,
    sender_behind: Sequence[tuple[int, int]],
    receiver_behind: Sequence[tuple[int, int]],
) -> tuple[dict[str, Any], list[str]]:
    sends = _stamps(sender, "sent")
    received = [r for r in receiver if r["event"] == "received"]
    arrivals = _stamps(receiver, "received")
    if list(sends) != list(range(len(sends))) or not arrivals.keys() <= sends.keys():
        msg = "send and receive sequence records do not match"
        raise ValueError(msg)
    if any(event["mono_ns"] < sends[event["sequence"]] for event in received):
        msg = "receive timestamp precedes its send"
        raise ValueError(msg)
    measured_sends = {n: stamp for n, stamp in sends.items() if stamp < cutoff}
    deadline = spec.arrival_ms * MS
    on_time = {
        n
        for n, stamp in arrivals.items()
        if n in measured_sends and stamp <= measured_sends[n] + deadline
    }
    missing = set(measured_sends) - on_time
    outages = _udp_outages(measured_sends, missing) if spec.protocol == "udp" else []
    latest = -1
    reordered: set[int] = set()
    seen: set[int] = set()
    copies: dict[int, int] = {}
    for row in received:
        n = row["sequence"]
        copies[n] = copies.get(n, 0) + 1
        if n not in seen:
            if n < latest:
                reordered.add(n)
            latest = max(latest, n)
            seen.add(n)
    # One socket delivers records in the order sent. A record that no reset or
    # close cut off and that had not arrived when the receive drain ended is
    # still on its way: it lengthens the last receive interval.
    order = [r["sequence"] for r in received]
    continuity = order == list(range(len(order)))
    drained = [r for r in receiver if r["event"] == "receiver_end"][-1]
    undelivered = len(sends) - len(arrivals) if spec.protocol == "tcp" else 0
    if drained["partial_bytes"] and not undelivered:
        msg = "the receiver kept bytes that belong to no record"
        raise ValueError(msg)
    receive_times = sorted(arrivals.values())
    gaps = list(pairwise(receive_times))
    # A worker the lab machine held up neither sends nor reads on time.
    unpaced = [*sender_behind, *receiver_behind]
    behind: list[str] = []

    rows: dict[str, Any] = {}
    for name, start, end in windows:
        inside = {n for n, stamp in measured_sends.items() if start <= stamp < end}
        open_at_end = bool(undelivered) and name == windows[-1][0]
        paused = any(low < end and high > start for low, high in unpaced)
        if spec.protocol == "tcp":
            intervals = [(a, b) for a, b in gaps if a < end and b > start]
            no_receive = not any(start <= t < end for t in receive_times)
            if not receive_times or receive_times[-1] < end:
                # No later record ends this interval, so its length is a lower bound.
                intervals.append(
                    (
                        receive_times[-1] if receive_times else start,
                        max(end, drained["mono_ns"]) if open_at_end else end,
                    )
                )
            lengths = [
                (min(b, end) - max(a, start) if name == QUIET else b - a) / NS
                for a, b in intervals
            ]
            gap = max(lengths, default=0)
            # A receive interval proves an outage only where the sender kept its pace.
            proven = any(
                length > spec.max_gap_s
                and not any(low < b and high > a for low, high in unpaced)
                for length, (a, b) in zip(lengths, intervals, strict=True)
            )
            verdict = "fail" if not continuity or proven else "pass"
            # A longer interval that a sender pause may have caused decides nothing.
            paused = paused or (gap > spec.max_gap_s and not proven)
            if ((no_receive and not inside) or open_at_end) and verdict == "pass":
                verdict = "error"
            rows[name] = {
                "sent": len(inside),
                "delivered": len(inside & arrivals.keys()),
                "max_receive_gap_s": round(gap, 6),
                "limit_s": spec.max_gap_s,
                "verdict": verdict,
            }
        else:
            lost = len(inside & missing)
            duplicates = sum(copies.get(n, 1) - 1 for n in inside)
            late = len(inside & missing & arrivals.keys())
            delivered = len(inside & on_time)
            overlaps = [
                o
                for o in outages
                if o[0] < end
                and (o[3] or o[1]) >= start
                and (o[1] >= start or (o[3] is not None and o[3] > start))
            ]
            lower = (
                max((last - first for first, last, _, _ in overlaps), default=0) / NS
            )
            upper = (
                None
                if any(a is None or b is None for _, _, a, b in overlaps)
                else max(
                    (
                        b - a
                        for _, _, a, b in overlaps
                        if a is not None and b is not None
                    ),
                    default=0,
                )
                / NS
            )
            variation = [
                abs((arrivals[n] - arrivals[n - 1]) - (sends[n] - sends[n - 1])) / NS
                for n in sorted(inside & on_time)
                if n - 1 in on_time and n not in reordered and n - 1 not in reordered
            ]
            allowance = 0 if name in (QUIET, CLOSING) else spec.max_loss
            verdict = "fail" if lost > allowance or duplicates else "pass"
            if not inside and verdict == "pass":
                verdict = "error"
            rows[name] = {
                "sent": len(inside),
                "delivered": delivered,
                "lost": lost,
                "late": late,
                "duplicates": duplicates,
                "reordered": len(inside & reordered),
                "max_abs_ipdv_s": round(max(variation), 6) if variation else None,
                "ipdv_pairs": len(variation),
                "outage_lower_s": round(lower, 6),
                "outage_upper_s": round(upper, 6) if upper is not None else None,
                "max_loss": allowance,
                "verdict": verdict,
            }
        if name == QUIET:
            rows[name]["verdict"] = (
                "pass"
                if _quiet_direction(spec, sender, receiver, started, quiet_at)
                else "error"
            )
        # Lost datagrams stay proven when only their sender fell behind.
        unread = spec.protocol == "udp" and any(
            low < end and high > start for low, high in receiver_behind
        )
        if (paused and rows[name]["verdict"] != "fail") or unread:
            rows[name]["verdict"] = "error"
            behind.append(name)
    notes = []
    if behind:
        notes.append(
            f"a worker did not maintain a measurable pace in {', '.join(behind)}"
        )
    refused = [
        event["refused"]
        for event in sender
        if event["event"] == "sent" and event.get("refused")
    ]
    if refused:
        notes.append(
            f"the sending host refused {len(refused)} datagrams ({refused[0]}), "
            "which count as lost"
        )
    if undelivered:
        notes.append(
            f"{undelivered} TCP records were still undelivered when the receive drain ended"
        )
    observed = {
        "sent": len(sends),
        "received": len(received),
        "bytes": len(received) * spec.size,
        **({"continuous": continuity} if spec.protocol == "tcp" else {}),
        "windows": rows,
    }
    return observed, notes


def _directions(
    spec: Spec,
    endpoints: Sequence[Sequence[Mapping[str, Any]]],
    windows: Sequence[tuple[str, int, int]],
    cutoff: int,
    started: Mapping[str, Any],
    quiet_at: int,
) -> tuple[dict[str, Any], list[str]]:
    """Both directions of a transport stream, judged from its records up to `cutoff`."""
    behind = [
        _unpaced(
            spec,
            started["version"],
            endpoints[i],
            endpoints[1 - i],
            started["mono_ns"],
            cutoff,
        )
        for i in range(len(ROLES))
    ]
    directions = {}
    notes = []
    for i, direction in enumerate(("forward", "reverse")):
        directions[direction], found = _direction(
            spec,
            endpoints[i],
            endpoints[1 - i],
            windows,
            cutoff,
            started["mono_ns"],
            quiet_at,
            behind[i],
            behind[1 - i],
        )
        notes += [f"{direction}: {note}" for note in found]
    return directions, notes


def _proof(
    spec: Spec,
    folder: Path,
    started: Mapping[str, Any],
    windows: Sequence[tuple[str, int, int]],
    cutoff: int,
    quiet_at: int,
) -> dict[str, Any]:
    manifest = started["streams"][spec.name]
    endpoints = [_read(_log(folder, spec.name, role)) for role in ROLES]
    failures: list[tuple[int, str]] = []
    for i, events in enumerate(endpoints):
        if (
            not events
            or any(
                event["ordinal"] != number or type(event["mono_ns"]) is not int
                for number, event in enumerate(events)
            )
            or events[-1]["event"] != "finished"
        ):
            msg = "worker event sequence is incomplete"
            raise ValueError(msg)
        opened = [event for event in events if event["event"] == "opened"]
        if (
            len(opened) != 1
            or opened[0]["time_namespace_inode"] != started["time_namespace_inode"]
        ):
            msg = "socket identity or lab clock is missing"
            raise ValueError(msg)
        if (
            opened[0]["local"] != manifest["sockets"][i]
            or opened[0]["peer"] != manifest["sockets"][1 - i]
        ):
            msg = "socket addresses differ from the run's binding"
            raise ValueError(msg)
        if any(event["event"] == "worker_error" for event in events):
            reason = next(e["reason"] for e in events if e["event"] == "worker_error")
            msg_0 = f"worker reported: {reason}"
            raise ValueError(msg_0)
        failures.extend(
            (event["mono_ns"], "wrong application identity or payload")
            for event in events
            if event["event"] == "invalid_record"
            or (
                event["event"] == "received"
                and event.get("identity") != manifest["identity"]
            )
        )
        failures.extend(
            (event["mono_ns"], "the original TCP socket closed before cutoff")
            for event in events
            if spec.protocol == "tcp"
            and event["event"] in ("unexpected_eof", "socket_error")
            and event["mono_ns"] < cutoff
        )
    if failures:
        time_ns, reason = min(failures)
        at = next(
            (n for n, (_, start, end) in enumerate(windows) if start <= time_ns < end),
            None,
        )
        step = windows[at][0] if at is not None else None
        verdict = "fail" if step is not None and step != QUIET else "error"
        earlier: dict[str, str] = {}
        if at and verdict == "fail":
            # The records up to the failure still decide the steps before it.
            # Nothing was measured after it, so the later steps stay error.
            try:
                judged, _ = _directions(
                    spec, endpoints, windows, time_ns, started, quiet_at
                )
                earlier = {
                    name: _rollup(
                        [side["windows"][name]["verdict"] for side in judged.values()]
                    )
                    for name, _, _ in windows[:at]
                }
            except (TypeError, KeyError, ValueError, IndexError):
                pass
        return {
            "verdict": verdict,
            "reason": reason,
            "steps": {
                name: "fail"
                if name == step and verdict == "fail"
                else earlier.get(name, "error")
                for name, _, _ in windows
                if name not in (QUIET, CLOSING)
            },
            **({"continuous": False} if spec.protocol == "tcp" else {}),
        }
    for events in endpoints:
        endings = [event for event in events if event["event"] == "sender_end"]
        if (
            len(endings) != 1
            or endings[0]["count"] != len(_stamps(events, "sent"))
            or endings[0]["mono_ns"] < cutoff
            or not events
            or events[-1]["event"] != "finished"
            or not any(event["event"] == "receiver_end" for event in events)
            or any(
                event["event"] in ("worker_error", "socket_error") for event in events
            )
        ):
            msg = "endpoint records are incomplete or the worker reported an error"
            raise ValueError(msg)
        if spec.protocol == "udp" and not any(
            event["event"] == "receiver_end"
            and event["mono_ns"] >= cutoff + spec.arrival_ms * MS
            for event in events
        ):
            msg = "UDP receiver did not cover the arrival deadline"
            raise ValueError(msg)
    directions, notes = _directions(spec, endpoints, windows, cutoff, started, quiet_at)
    verdicts = [
        row["verdict"] for d in directions.values() for row in d["windows"].values()
    ]
    return {
        "verdict": _rollup(verdicts),
        **({"reason": "; ".join(notes)} if notes else {}),
        "directions": directions,
        "sockets": manifest["sockets"],
        "steps": {
            name: _rollup(
                [
                    direction["windows"][name]["verdict"]
                    for direction in directions.values()
                ]
            )
            for name, _, _ in windows
            if name not in (QUIET, CLOSING)
        },
    }


def proof(
    specs: Sequence[Spec],
    folder: Path,
    events: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    marks = {event["name"]: event for event in events}
    output = {}
    for spec in specs:
        try:
            start = marks["transport_started"]
            if start["version"] not in (1, EVIDENCE_VERSION):
                msg = "unsupported transport evidence version"
                raise ValueError(msg)
            cutoff = marks["transport_cutoff"]["mono_ns"]
            quiet_at = marks["quiet_checked"]["transport_checked_at"]
            if any(
                event["name"] == "transport_worker_error"
                and event["worker"].split("/")[0] == spec.name
                for event in events
            ):
                msg = "transport worker cleanup did not complete"
                raise ValueError(msg)
            steps = [
                (e["step"], e["mono_ns"]) for e in events if e["name"] == "step_start"
            ]
            if not steps:
                msg = "no measured steps started"
                raise ValueError(msg)
            end = marks["steps_end"]["mono_ns"] if "steps_end" in marks else cutoff
            quiet_from = max(
                start["mono_ns"], quiet_at - round(quiet_seconds([spec]) * NS)
            )
            quiet_end = quiet_at - _arrival_allowance(spec)
            if not quiet_from < quiet_end <= steps[0][1] <= end <= cutoff:
                msg_0 = "transport measurement windows do not cover the steps"
                raise ValueError(msg_0)
            windows = [
                (QUIET, quiet_from, quiet_end),
                *(
                    (name, time_ns, next_ns)
                    for (name, time_ns), (_, next_ns) in pairwise(
                        [(steps[0][0], quiet_end), *steps[1:], (CLOSING, end)]
                    )
                ),
                (CLOSING, end, cutoff),
            ]
            row = _proof(spec, folder, start, windows, cutoff, quiet_at)
            if "steps_end" not in marks and row["verdict"] == "pass":
                row = {**row, "verdict": "error", "reason": "the steps did not finish"}
        except (OSError, TypeError, KeyError, ValueError, IndexError) as error:
            row = {
                "verdict": "error",
                "reason": f"transport evidence cannot decide: {error}",
            }
        output[spec.name] = {"protocol": spec.protocol, **row}
    return output


def _quiet_direction(
    spec: Spec,
    sender: Sequence[Mapping[str, Any]],
    receiver: Sequence[Mapping[str, Any]],
    started: int,
    checked_at: int,
) -> bool:
    allowance = _arrival_allowance(spec)
    quiet_from = max(started, checked_at - round(quiet_seconds([spec]) * NS))
    sends = {
        seq: stamp
        for seq, stamp in _stamps(sender, "sent").items()
        if quiet_from <= stamp < checked_at - allowance
    }
    arrivals = [
        r
        for r in receiver
        if r["event"] == "received"
        and r["mono_ns"] < checked_at
        and r["sequence"] in sends
    ]
    return (
        len(sends) >= 2
        and len(arrivals) == len(sends)
        and {r["sequence"] for r in arrivals} == sends.keys()
        and all(0 <= r["mono_ns"] - sends[r["sequence"]] <= allowance for r in arrivals)
        and not any(
            r["event"]
            in ("worker_error", "socket_error", "unexpected_eof", "invalid_record")
            and r["mono_ns"] < checked_at
            for r in sender
        )
    )


def quiet_problems(
    folder: Path,
    specs: Sequence[Spec],
    started: int,
    checked_at: int,
) -> list[str]:
    """Prove both directions carry clean traffic before taking the first action."""
    problems = []
    for spec in specs:
        sides = [_read(_log(folder, spec.name, role), live=True) for role in ROLES]
        for i, role in enumerate(ROLES):
            if not _quiet_direction(spec, sides[i], sides[1 - i], started, checked_at):
                problems.append(
                    f"{spec.name} {role} did not deliver clean traffic in the quiet window"
                )
    return problems
