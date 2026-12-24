# SPDX-License-Identifier: Apache-2.0
"""Run and judge continuous TCP records and UDP datagrams in a lab."""

import json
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

from network_toolkit import lab, traffic

FIELDS = (
    ("name", "protocol", "from", "to", "from_port", "to_port"),
    ("interval_ms", "size", "arrival_ms"),
)
NS = 1_000_000_000
MS = 1_000_000
MAX_STREAMS = 16
DIRECTORY = "transport"
ROLES = ("from", "to")
# Three LACP messages at the fast rate of one per second, so a bond still settling loses pings here and not in a step.
QUIET_S = 3.0
# Version 2 adds to a UDP send record why the host refused the datagram.
# Version 3 workers send on a fixed schedule and write a `stalled` record for
# each stretch in which they ran later than they asked to. Earlier evidence
# has none and is judged the same way.
EVIDENCE_VERSION = 3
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
    arrival_ms: int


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
            msg = "a transport stream takes its required fields, interval_ms, size and arrival_ms"
            if isinstance(item, dict) and item.keys() - required - optional:
                msg += f", not {', '.join(sorted(item.keys() - required - optional))}"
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
                _integer(item, "arrival_ms", 1, 5000, 500),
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


def _rollup(verdicts: Sequence[str]) -> str:
    return "fail" if "fail" in verdicts else "error" if "error" in verdicts else "pass"


def quiet_seconds(specs: Sequence[Spec]) -> float:
    """Allow a few sends to age past their deadline before preflight judging."""
    return max(
        QUIET_S,
        max(
            ((spec.arrival_ms + 3 * spec.interval_ms) * MS / NS for spec in specs),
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


def _pause(spec: Spec) -> int:
    """The spacing of two sends from which the sender paused.

    Half an interval below the arrival deadline, as for ping streams, and
    never below two intervals.
    """
    interval = spec.interval_ms * MS
    return max(spec.arrival_ms * MS - interval // 2, 2 * interval)


def _stalls(endpoints: Sequence[Sequence[Mapping[str, Any]]]) -> list[tuple[int, int]]:
    """The stretches in which a worker of the transport stream ran late, merged."""
    merged: list[tuple[int, int]] = []
    for start, stop in sorted(
        (event["from_ns"], event["mono_ns"])
        for events in endpoints
        for event in events
        if event["event"] == "stalled"
    ):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], stop))
        else:
            merged.append((start, stop))
    return merged


def _proven(
    spec: Spec,
    run: Sequence[int],
    offers: Mapping[int, int],
    reads: Mapping[int, int],
    end: int,
    stalls: Sequence[tuple[int, int]],
) -> tuple[int, int]:
    """How many of a run the path lost or delayed, and the longest stretch of them.

    While a worker ran late nothing was observed, so that time does not count
    against the path. A record that is late only with that time proves
    nothing: it is neither late nor delivered, and it ends the stretch
    before it. So does a pause between two lost datagrams.
    """

    def observed(start: int, stop: int) -> int:
        unseen = sum(max(0, min(stop, b) - max(start, a)) for a, b in stalls)
        return stop - start - unseen

    deadline = spec.arrival_ms * MS
    count = lower = 0
    stretch: list[int] = []

    def close() -> None:
        nonlocal lower, stretch
        if stretch and spec.protocol == "tcp":
            stop = reads.get(stretch[-1], end)
            lower = max(lower, observed(offers[stretch[0]], stop))
        elif stretch:
            lower = max(lower, offers[stretch[-1]] - offers[stretch[0]])
        stretch = []

    for n in run:
        if n in reads and observed(offers[n], reads[n]) <= deadline:
            close()
            continue
        if (
            stretch
            and spec.protocol == "udp"
            and offers[n] - offers[stretch[-1]] > _pause(spec)
        ):
            close()
        count += 1
        stretch.append(n)
    close()
    return count, lower


def _outages(
    spec: Spec,
    offers: Mapping[int, int],
    reads: Mapping[int, int],
    end: int,
    stalls: Sequence[tuple[int, int]],
) -> list[dict[str, Any]]:
    """The outages of one direction: runs of records not delivered in time.

    A record or datagram is delivered in time when it is read within the
    arrival deadline of its offer. A lower bound covers the run itself, an
    upper bound starts at the last one delivered in time before it.

    A lost datagram is gone, so a UDP outage ends with its last lost send and
    is bounded above by the next send that was delivered, as a ping outage is.
    TCP holds a record and delivers it late, so a TCP outage ends when its
    last late record is read. One still unread at `end` has no upper bound.

    A sender that paused while nothing was late hides what happened in the
    pause. That leaves an outage with no loss and only an upper bound, as the
    send pause of a ping stream does. So does a run that is late only with
    the time in `stalls`, in which a worker itself ran late.
    """
    deadline = spec.arrival_ms * MS
    outages: list[dict[str, Any]] = []
    before: int | None = None
    run: list[int] = []
    for n in [*offers, None]:
        if n is not None and (n not in reads or reads[n] - offers[n] > deadline):
            run.append(n)
            continue
        # `n` was delivered in time, or the records ended.
        start = None if before is None else offers[before]
        if run:
            begins = offers[run[0]]
            if spec.protocol == "tcp":
                read = reads.get(run[-1])
                ends = end if read is None else read
                upper = None if read is None or start is None else read - start
            else:
                ends = offers[run[-1]]
                upper = None if n is None or start is None else offers[n] - start
            lost, lower = _proven(spec, run, offers, reads, end, stalls)
            outages.append(
                {
                    "begins": begins,
                    "ends": ends,
                    "lost": lost,
                    "lower": lower,
                    "upper": upper,
                    "hidden": "a worker ran late",
                }
            )
        elif n is not None and start is not None and offers[n] - start > _pause(spec):
            outages.append(
                {
                    # The first slot of the schedule that the sender missed.
                    "begins": start + spec.interval_ms * MS,
                    "ends": offers[n],
                    "lost": 0,
                    "lower": 0,
                    "upper": offers[n] - start,
                    "hidden": "sending paused",
                }
            )
        before, run = n, []
    return outages


def _judge(
    spec: Spec, outage: Mapping[str, Any] | None, limit: float
) -> tuple[str, str]:
    """The verdict of one direction in one window from its outages."""
    tcp = spec.protocol == "tcp"
    unit = "record" if tcp else "datagram"
    if outage is None:
        return "pass", f"no {unit} {'late' if tcp else 'lost'}"
    lost, lower, upper = outage["lost"], outage["lower_s"], outage["upper_s"]
    span = (
        f"at least {round(lower, 3):g} s"
        if upper is None
        else f"{round(lower, 3):g} to {round(upper, 3):g} s"
    )
    if not lost:
        text = f"{outage['hidden']}, which hides an outage of " + (
            "unknown length" if upper is None else f"up to {round(upper, 3):g} s"
        )
        if not limit:
            # Nothing is proven late, and what is hidden may be what a 0 s limit forbids.
            return "error", f"{text}, and a 0 s limit cannot judge that"
    elif tcp:
        text = f"{lost} record{'' if lost == 1 else 's'} late, an outage of {span}"
    else:
        text = (
            f"{lost} datagram{'' if lost == 1 else 's'} lost at one every "
            f"{spec.interval_ms} ms, an outage of {span}"
        )
    return traffic.judge(outage, limit, summary=text, unit=unit)


def _direction(
    spec: Spec,
    sender: Sequence[Mapping[str, Any]],
    receiver: Sequence[Mapping[str, Any]],
    windows: Sequence[tuple[str, int, int]],
    cutoff: int,
    end: int | None,
    limits: Mapping[str, Mapping[str, float]],
    duplicates: Mapping[str, Mapping[str, int]],
    stalls: Sequence[tuple[int, int]],
) -> tuple[dict[str, Any], list[str]]:
    """One direction of a transport stream: its counts and verdict per window.

    Only records offered before `cutoff` count. An outage still open at `end`,
    or else when the receive drain ended, has no upper bound. `stalls` are the
    stretches in which a worker ran late.
    """
    tcp = spec.protocol == "tcp"
    unit = "record" if tcp else "datagram"
    sends = _stamps(sender, "sent")
    received = [r for r in receiver if r["event"] == "received"]
    reads = _stamps(receiver, "received")
    if list(sends) != list(range(len(sends))) or not reads.keys() <= sends.keys():
        msg = "send and receive sequence records do not match"
        raise ValueError(msg)
    if any(event["mono_ns"] < sends[event["sequence"]] for event in received):
        msg = "receive timestamp precedes its send"
        raise ValueError(msg)
    drained = [r for r in receiver if r["event"] == "receiver_end"][-1]
    # Bytes of a TCP record that is still on its way are no stray bytes.
    if drained["partial_bytes"] and not (tcp and len(reads) < len(sends)):
        msg = "the receiver kept bytes that belong to no record"
        raise ValueError(msg)
    offers = {n: stamp for n, stamp in sends.items() if stamp < cutoff}
    deadline = spec.arrival_ms * MS
    on_time = {n for n in offers if n in reads and reads[n] - offers[n] <= deadline}
    outages = _outages(
        spec, offers, reads, drained["mono_ns"] if end is None else end, stalls
    )
    latest = -1
    reordered: set[int] = set()
    seen: set[int] = set()
    copies: dict[int, int] = {}
    for event in received:
        n = event["sequence"]
        copies[n] = copies.get(n, 0) + 1
        if n not in seen:
            if n < latest:
                reordered.add(n)
            latest = max(latest, n)
            seen.add(n)

    rows: dict[str, Any] = {}
    notes = []
    for name, start, stop in windows:
        inside = {n for n, stamp in offers.items() if start <= stamp < stop}
        delivered = len(inside & on_time)
        # The quiet and closing windows must be clean, as for ping streams.
        step = name not in (QUIET, CLOSING)
        limit = float(limits[name][spec.name]) if step else 0.0
        # An outage counts in every window it overlaps, with its whole length.
        own = [o for o in outages if o["begins"] < stop and o["ends"] >= start]
        uppers = [o["upper"] for o in own]
        outage = (
            {
                "lost": sum(o["lost"] for o in own),
                "lower_s": round(max(o["lower"] for o in own) / NS, 6),
                "upper_s": None if None in uppers else round(max(uppers) / NS, 6),
                "hidden": own[0]["hidden"],
            }
            if own
            else None
        )
        verdict, reason = _judge(spec, outage, limit)
        row: dict[str, Any] = {"sent": len(inside), "delivered": delivered}
        if tcp:
            row["late"] = len(inside) - delivered
        else:
            repeated = sum(copies.get(n, 1) - 1 for n in inside)
            allowed = duplicates.get(name, {}).get(spec.name, 0) if step else 0
            variation = [
                abs((reads[n] - reads[n - 1]) - (sends[n] - sends[n - 1])) / NS
                for n in sorted(inside & on_time)
                if n - 1 in on_time and n not in reordered and n - 1 not in reordered
            ]
            row |= {
                "lost": len(inside) - delivered,
                "late": len(inside & reads.keys()) - delivered,
                "duplicates": repeated,
                "reordered": len(inside & reordered),
                "max_abs_ipdv_s": round(max(variation), 6) if variation else None,
                "ipdv_pairs": len(variation),
            }
            if allowed:
                row["duplicate_limit"] = allowed
            if repeated > allowed and verdict != "fail":
                verdict, reason = "fail", f"{repeated} duplicated datagrams"
                if allowed:
                    reason += f", more than the {allowed} allowed"
        if verdict == "pass" and not inside:
            verdict, reason = "error", f"no {unit} was offered"
        # Allow a 10 percent longer send interval on a busy host, less one at the edges.
        minimum = (stop - start) // (spec.interval_ms * MS * 11 // 10) - 1
        if verdict == "pass" and not step and delivered < minimum:
            verdict = "error"
            reason = f"{delivered} of at least {minimum} {unit}s delivered"
        if name == QUIET and verdict == "fail":
            # An unclean quiet window makes the measurement unsound, not the network faulty.
            verdict = "error"
        rows[name] = {
            **row,
            "lower_s": outage["lower_s"] if outage else 0.0,
            "upper_s": outage["upper_s"] if outage else 0.0,
            "limit_s": limit,
            "verdict": verdict,
            "reason": reason,
        }
        if verdict != "pass":
            notes.append(f"{name}: {reason}")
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
    observed = {
        "sent": len(sends),
        "received": len(received),
        "bytes": len(received) * spec.size,
        **({"continuous": True} if tcp else {}),
        "windows": rows,
    }
    return observed, notes


def _directions(
    spec: Spec,
    endpoints: Sequence[Sequence[Mapping[str, Any]]],
    windows: Sequence[tuple[str, int, int]],
    cutoff: int,
    end: int | None,
    limits: Mapping[str, Mapping[str, float]],
    duplicates: Mapping[str, Mapping[str, int]],
) -> tuple[dict[str, Any], list[str]]:
    """Both directions of a transport stream, judged from its records up to `cutoff`."""
    directions = {}
    notes = []
    stalls = _stalls(endpoints)
    for i, direction in enumerate(("forward", "reverse")):
        directions[direction], found = _direction(
            spec,
            endpoints[i],
            endpoints[1 - i],
            windows,
            cutoff,
            end,
            limits,
            duplicates,
            stalls,
        )
        notes += [f"{direction}, {note}" for note in found]
    return directions, notes


def _proof(
    spec: Spec,
    folder: Path,
    started: Mapping[str, Any],
    windows: Sequence[tuple[str, int, int]],
    cutoff: int,
    limits: Mapping[str, Mapping[str, float]],
    duplicates: Mapping[str, Mapping[str, int]],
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
        if spec.protocol == "tcp":
            failures.extend(
                (event["mono_ns"], "the original TCP socket closed before cutoff")
                for event in events
                if event["event"] in ("unexpected_eof", "socket_error")
                and event["mono_ns"] < cutoff
            )
            # One socket delivers its records in the order they were sent.
            read = [event for event in events if event["event"] == "received"]
            failures.extend(
                (event["mono_ns"], "TCP records arrived out of order")
                for number, event in enumerate(read)
                if event["sequence"] != number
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
                    spec, endpoints, windows, time_ns, time_ns, limits, duplicates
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
            or not any(event["event"] == "receiver_end" for event in events)
            or any(event["event"] == "socket_error" for event in events)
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
    directions, notes = _directions(
        spec, endpoints, windows, cutoff, None, limits, duplicates
    )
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
    limits: Mapping[str, Mapping[str, float]],
    duplicates: Mapping[str, Mapping[str, int]],
) -> dict[str, Any]:
    """Judge every transport stream of a run from its saved worker records.

    `limits` gives, per step, the longest outage each transport stream may
    have, and `duplicates` the duplicated datagrams a step allows.
    """
    marks = {event["name"]: event for event in events}
    output = {}
    for spec in specs:
        try:
            start = marks["transport_started"]
            if not 1 <= start["version"] <= EVIDENCE_VERSION:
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
            if not quiet_from < steps[0][1] <= end <= cutoff:
                msg_0 = "transport measurement windows do not cover the steps"
                raise ValueError(msg_0)
            windows = [
                (QUIET, quiet_from, steps[0][1]),
                *(
                    (name, time_ns, next_ns)
                    for (name, time_ns), (_, next_ns) in pairwise(
                        [*steps, (CLOSING, end)]
                    )
                ),
                (CLOSING, end, cutoff),
            ]
            row = _proof(spec, folder, start, windows, cutoff, limits, duplicates)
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
    allowance = spec.arrival_ms * MS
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
