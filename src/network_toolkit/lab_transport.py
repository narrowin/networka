# SPDX-License-Identifier: Apache-2.0
"""Run and judge continuous TCP records and UDP datagrams in a lab."""

import json
import re
import secrets
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from itertools import accumulate, pairwise
from pathlib import Path
from typing import Any

from network_toolkit import lab, traffic
from network_toolkit.lab_transport_worker import STALL_NS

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
# has none and is judged by the same rules.
EVIDENCE_VERSION = 3
# A worker stops by itself after this long, in case nothing stops it.
MAX_RUN_S = 3600.0
QUIET = "quiet window"
CLOSING = "after the steps"
# What the path did with a record: delivered it in time, delivered it late or
# not at all, or it cannot be told because a worker ran late.
# A record that is unread when the records end, with its arrival deadline still
# ahead, is pending.
IN_TIME, LATE, UNSURE, PENDING = "in time", "late", "unsure", "pending"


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


@dataclass(frozen=True)
class _Window:
    """One stretch of a run and what it allows the transport stream.

    The quiet and closing windows must be clean, as for ping streams.
    """

    name: str
    start: int
    stop: int
    limit: float = 0.0
    duplicates: int = 0

    @property
    def step(self) -> bool:
        return self.name not in (QUIET, CLOSING)


@dataclass(frozen=True)
class _Stretch:
    """Consecutive late records: what an outage is proven by."""

    begin: int
    stop: int
    count: int
    length: int


@dataclass(frozen=True)
class _Outage:
    start: int
    stop: int
    proven: list[_Stretch]
    upper: int | None
    hidden: list[str]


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
    original: BaseException | None = None
    bindings: set[tuple[str, str, str, int]] = set()
    manifests: dict[str, Any] = {}
    commands: list[tuple[Spec, str, str, dict[str, Any]]] = []
    for spec in specs:
        addresses = [lab.point(spec.source), lab.point(spec.destination)]
        for point in addresses:
            if session.lab.node(point.node).kind != "linux":
                msg = f"{point}: transport streams require a Linux host"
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
    except BaseException as error:
        original = error
        raise
    finally:
        with lab.holding_stop_signal(raise_held=False):
            try:
                try:
                    session.mark("transport_cutoff")
                    # The ping senders stop first, so that the closing window of the
                    # pings ends here and does not cover the drain of the workers.
                    session.stop_streams()
                finally:
                    stop.touch()
                    _reap(session, processes)
            except Exception as error:
                if original is None:
                    raise
                # The error that stopped the run stands, and names this one too.
                original.add_note(f"ending the traffic measurement: {error}")


def _reap(session: lab.Session, processes: Sequence[lab.Process]) -> None:
    """Wait for the workers to drain and end, and mark each that did not end well."""
    deadline = time.monotonic() + 7
    for process in processes:
        try:
            status = process.child.wait(timeout=max(0, deadline - time.monotonic()))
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

    Half an interval below the arrival deadline, as for ping streams. A lost
    datagram is an outage whatever its arrival deadline is, so for UDP the
    deadline of a ping is the most that counts. At a long interval it is a
    send that came later than a worker may run late without a record of it.
    """
    interval = spec.interval_ms * MS
    deadline = spec.arrival_ms * MS
    if spec.protocol == "udp":
        deadline = min(deadline, traffic.LATE_REPLY_NS)
    return max(deadline - interval // 2, interval + STALL_NS)


def _stalls(workers: Sequence[Sequence[Mapping[str, Any]]]) -> list[tuple[int, int]]:
    """The stretches in which a worker of the transport stream ran late, merged."""
    merged: list[tuple[int, int]] = []
    for start, stop in sorted(
        (event["from_ns"], event["mono_ns"])
        for events in workers
        for event in events
        if event["event"] == "stalled"
    ):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], stop))
        else:
            merged.append((start, stop))
    return merged


def _since(stalls: Sequence[tuple[int, int]], stamp: int, slack: int) -> int:
    """Since when something stamped up to `slack` after a worker woke may be true.

    A worker that ran late sees on waking what happened while it did, so that
    is the begin of the stretch it ran late in. Otherwise it is `stamp`.
    """
    return min((a for a, b in stalls if a < stamp <= b + slack), default=stamp)


def _unseen(stalls: Sequence[tuple[int, int]], start: int, stop: int) -> int:
    """How much of a stretch fell while a worker ran late."""
    return sum(max(0, min(stop, b) - max(start, a)) for a, b in stalls)


def _states(
    spec: Spec,
    offers: Mapping[int, int],
    reads: Mapping[int, int],
    end: int,
    stalls: Sequence[tuple[int, int]],
) -> dict[int, str]:
    """What the path did with each record: IN_TIME, LATE, UNSURE or PENDING.

    A record is in time when it is read within the arrival deadline of its
    offer. While a worker ran late nothing was observed, so that time does
    not count against the path, and neither does up to one more deadline
    after it, in which the records that queued up behind the worker arrive.
    A record that is late, or still unread at `end`, only with that time is
    unsure. A record that is unread at `end` with its arrival deadline still
    ahead is pending.
    """
    deadline = spec.arrival_ms * MS
    states = {}
    for n, offer in offers.items():
        arrived = reads.get(n, end)
        woke = [b for a, b in stalls if a < arrived and offer < b]
        queued = min(max(0, arrived - woke[-1]), deadline) if woke else 0
        if arrived - offer <= deadline:
            states[n] = IN_TIME if n in reads else PENDING
        elif arrived - offer - _unseen(stalls, offer, arrived) - queued > deadline:
            states[n] = LATE
        else:
            states[n] = UNSURE
    return states


def _outages(
    spec: Spec,
    offers: Mapping[int, int],
    reads: Mapping[int, int],
    states: Mapping[int, str],
    end: int,
    cutoff: int,
    stalls: Sequence[tuple[int, int]],
) -> list[_Outage]:
    """The outages of one direction: runs of records not delivered in time.

    An outage has two extents. What is proven are its stretches of late
    records, each with its begin, its end, the number of its records and its
    length, the lower bound. A lost datagram is gone, so a UDP stretch ends
    with its last lost send, as a ping outage does. TCP holds a record and
    delivers it late, so a TCP stretch ends when its last late record is read,
    or at `end` when it never is. An unsure record ends a stretch, and so does
    a pause of the sender.

    What is possible runs from `start` to `stop` and gives the `upper` bound,
    which starts at the last record delivered in time before the run. It also
    covers what `hidden` names: an unsure record, and a pause of the sender,
    in which nothing was on its way. A pause with no run beside it is an
    outage with nothing proven, as the send pause of a ping stream is, and so
    is a pause that is still open at `cutoff`. No upper bound exists when no
    record was delivered in time before the outage, when a pause is open at
    `cutoff`, when no datagram was delivered in time after it, or when its
    last TCP record is unread.
    """
    tcp = spec.protocol == "tcp"
    interval = spec.interval_ms * MS
    deadline = spec.arrival_ms * MS
    pause = _pause(spec)

    def arrival(n: int) -> int:
        return reads.get(n, end) if tcp else offers[n]

    def paused(n: int, after: int | None) -> bool:
        """Whether a pause of the sender between record `n` and the next one hides anything.

        A datagram sent in the pause could have been lost, so for UDP the
        spacing of the sends decides. TCP delivers in order: a record sent on
        schedule would have been read no later than the next record, so a
        late send hides something only when that read is too late for the
        slot it missed. A TCP sender that waits for room in the socket writes
        its next record when the one before it gets through, so behind a
        record that was not delivered in time the pause counts from the read
        of that record, or from when the worker that read it stopped looking.
        """
        until = cutoff if after is None else offers[after]
        if not tcp:
            return until - offers[n] > pause
        free = offers[n]
        if states[n] != IN_TIME:
            free = max(free, _since(stalls, arrival(n), deadline))
        read = end if after is None else reads.get(after, end)
        late = until - free > interval + STALL_NS
        return late and read - free - interval > deadline

    def stretches(run: Sequence[int]) -> list[_Stretch]:
        """The stretches of late records in a run."""
        found = []
        stretch: list[int] = []
        for m in [*run, None]:
            late = m is not None and states[m] == LATE
            if stretch and not (late and not paused(stretch[-1], m)):
                begin, stop = offers[stretch[0]], arrival(stretch[-1])
                unseen = _unseen(stalls, begin, stop) if tcp else 0
                # A record read as a worker woke may have arrived when it stopped looking.
                shown = max(begin, _since(stalls, stop, deadline)) if tcp else stop
                found.append(
                    _Stretch(begin, shown, len(stretch), stop - begin - unseen)
                )
                stretch = []
            if late and m is not None:
                stretch.append(m)
        return found

    outages: list[_Outage] = []
    before: int | None = None
    run: list[int] = []
    for n in [*offers, None]:
        if n is not None and states[n] in (LATE, UNSURE):
            run.append(n)
            continue
        # `n` was delivered in time or is pending, or the records ended.
        chain = run if before is None else [before, *run]
        pauses = [paused(a, b) for a, b in pairwise([*chain, n]) if a is not None]
        if run or any(pauses):
            last = chain[-1]
            lead, trail = before is not None and pauses[0], pauses[-1]
            hidden = ["sending paused"] if any(pauses) else []
            if any(states[m] == UNSURE for m in run):
                hidden.append("a worker ran late")
            after = cutoff if n is None else offers[n]
            closed = n is not None and states[n] == IN_TIME
            # Where a pause before `n` stops hiding anything: at the last slot the
            # sender skipped, or for TCP when `n` is read.
            resumed = after if n is None else after - interval
            if tcp and n is not None and closed:
                resumed = reads[n]
            upper: int | None = None
            # Only a record delivered in time bounds an outage from above.
            if before is None or states[before] != IN_TIME:
                pass
            elif not tcp:
                upper = after - offers[before] if closed else None
            elif last in reads and (closed or not trail):
                upper = (resumed if trail else reads[last]) - offers[before]
            outages.append(
                _Outage(
                    # From the first slot of the schedule that a leading pause covers.
                    offers[before] + interval
                    if before is not None and lead
                    else offers[run[0]],
                    max(arrival(last), resumed) if trail else arrival(last),
                    stretches(run),
                    upper,
                    hidden,
                )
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
    hidden = " and ".join(outage["hidden"])
    if not lost:
        text = f"{hidden}, which hides an outage of " + (
            "unknown length" if upper is None else f"up to {round(upper, 3):g} s"
        )
        if not limit:
            # Nothing is proven late, and what is hidden may be what a 0 s limit forbids.
            return "error", f"{text}, and a 0 s limit cannot judge that"
        return traffic.judge(outage, limit, summary=text, unit=unit)
    if tcp:
        text = f"{lost} record{'' if lost == 1 else 's'} late"
    else:
        text = (
            f"{lost} datagram{'' if lost == 1 else 's'} lost at one every "
            f"{spec.interval_ms} ms"
        )
    if hidden:
        text += f" and {hidden}"
    return traffic.judge(
        outage, limit, summary=f"{text}, an outage of {span}", unit=unit
    )


def _within(
    spec: Spec,
    outages: Sequence[_Outage],
    window: _Window,
    stalls: Sequence[tuple[int, int]],
) -> dict[str, Any] | None:
    """What the outages that overlap a window add up to, or None without one.

    An outage counts in every window it overlaps, with its whole length: as
    proven where a stretch of its late records overlaps the window, and as
    possible where only what it hides does.
    """

    def proven(stretch: _Stretch) -> bool:
        if spec.protocol == "udp":
            return stretch.begin < window.stop and stretch.stop >= window.start
        # What a late record waited while a worker ran late proves nothing.
        low, high = max(stretch.begin, window.start), min(stretch.stop, window.stop)
        return high - low > _unseen(stalls, low, high)

    own = []
    here: list[_Stretch] = []
    causes: set[str] = set()
    for o in outages:
        if not (o.start < window.stop and o.stop >= window.start):
            continue
        found = [s for s in o.proven if proven(s)]
        if not found and not o.hidden:
            # Its late records touch this window only while a worker ran late.
            if not _unseen(
                stalls, max(o.start, window.start), min(o.stop, window.stop)
            ):
                continue
            causes.add("a worker ran late")
        own.append(o)
        here += found
        causes.update(o.hidden)
    if not own:
        return None
    uppers = [o.upper for o in own if o.upper is not None]
    return {
        "lost": sum(s.count for s in here),
        "lower_s": traffic.seconds(max((s.length for s in here), default=0)),
        "upper_s": traffic.seconds(max(uppers)) if len(uppers) == len(own) else None,
        "hidden": sorted(causes, reverse=True),
    }


def _direction(
    spec: Spec,
    sender: Sequence[Mapping[str, Any]],
    receiver: Sequence[Mapping[str, Any]],
    windows: Sequence[_Window],
    cutoff: int,
    end: int | None,
    stalls: Sequence[tuple[int, int]],
) -> tuple[dict[str, Any], list[str]]:
    """One direction of a transport stream: its counts and verdict per window.

    Only records offered before `cutoff` count. The records end at `end`, or
    else when the receive drain ended. `stalls` are the stretches in which a
    worker ran late.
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
    # Bytes of a TCP record that is still on its way are no stray bytes. Where the
    # records end early, at a stop or a reset, that record may not be among them.
    on_its_way = tcp and (end is not None or len(reads) < len(sends))
    if drained["partial_bytes"] and not on_its_way:
        msg = "the receiver kept bytes that belong to no record"
        raise ValueError(msg)
    if end is None:
        end = drained["mono_ns"]
    offers = {n: stamp for n, stamp in sends.items() if stamp < cutoff}
    states = _states(spec, offers, reads, end, stalls)
    refused = [
        event for event in sender if event["event"] == "sent" and event.get("refused")
    ]
    # A datagram that the sending host refused never left, whatever a worker missed.
    states |= {e["sequence"]: LATE for e in refused if e["sequence"] in offers}
    outages = _outages(spec, offers, reads, states, end, cutoff, stalls)
    copies = Counter(event["sequence"] for event in received)
    # `reads` holds the first arrivals in their order.
    reordered = {
        n for n, top in zip(reads, accumulate(reads, max), strict=True) if n < top
    }

    rows: dict[str, Any] = {}
    notes = []
    for window in windows:
        offered = [n for n, at in offers.items() if window.start <= at < window.stop]
        # A pending record proves nothing yet and is not judged.
        inside = [n for n in offered if states[n] != PENDING]
        on_time = {n for n in inside if states[n] == IN_TIME}
        late = {n for n in inside if states[n] == LATE}
        outage = _within(spec, outages, window, stalls)
        verdict, reason = _judge(spec, outage, window.limit)
        row: dict[str, Any] = {
            "sent": len(inside),
            "delivered": len(on_time),
            # Records that are late or unread only with the time a worker ran late.
            "unobserved": len(inside) - len(on_time) - len(late),
        }
        if tcp:
            row["late"] = len(late)
        else:
            repeated = sum(copies[n] - 1 for n in inside if n in copies)
            variation = [
                abs((reads[n] - reads[n - 1]) - (sends[n] - sends[n - 1])) / NS
                for n in on_time - reordered
                if n - 1 in offers
                and states[n - 1] == IN_TIME
                and n - 1 not in reordered
            ]
            row |= {
                "lost": len(late),
                "late": len(late & reads.keys()),
                "duplicates": repeated,
                "reordered": len(reordered.intersection(inside)),
                "max_abs_ipdv_s": round(max(variation), 6) if variation else None,
                "ipdv_pairs": len(variation),
            }
            if window.duplicates:
                row["duplicate_limit"] = window.duplicates
            if repeated > window.duplicates and verdict != "fail":
                verdict, reason = "fail", f"{repeated} duplicated datagrams"
                if window.duplicates:
                    reason += f", more than the {window.duplicates} allowed"
        if verdict == "pass" and not inside and not outage:
            verdict, reason = "error", f"no {unit} was offered"
        # Allow a 10 percent longer send interval on a busy lab machine, less one at the edges.
        minimum = (window.stop - window.start) // (spec.interval_ms * MS * 11 // 10) - 1
        if verdict == "pass" and not window.step and len(on_time) < minimum:
            verdict = "error"
            reason = f"{len(on_time)} of at least {minimum} {unit}s delivered"
        if window.name == QUIET and verdict == "fail":
            # An unclean quiet window makes the measurement unsound, not the network faulty.
            verdict = "error"
        if window.stop <= window.start:
            # A run that stopped early has no closing window to measure.
            verdict, reason = "error", "nothing was measured"
        if verdict == "pass" and window.step:
            if window.stop >= cutoff:
                # The measurement ended inside this step, so its rest is unknown.
                verdict = "error"
                reason += ", but the step stopped before it completed"
            elif pending := len(offered) - len(inside):
                # A stop or a reset soon after the step cut its last records off.
                verdict = "error"
                reason += f", but the measurement ended with {pending} on the way"
        rows[window.name] = {
            **row,
            "lower_s": outage["lower_s"] if outage else 0.0,
            "upper_s": outage["upper_s"] if outage else 0.0,
            "limit_s": window.limit,
            "verdict": verdict,
            "reason": reason,
        }
        if verdict != "pass":
            notes.append(f"{window.name}: {reason}")
    if refused:
        notes.append(
            f"the sending host refused {len(refused)} datagrams "
            f"({refused[0]['refused']}), which count as lost"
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
    workers: Sequence[Sequence[Mapping[str, Any]]],
    windows: Sequence[_Window],
    cutoff: int,
    end: int | None,
) -> tuple[dict[str, Any], dict[str, str], list[str]]:
    """Both directions of a transport stream, and the verdict of each window."""
    stalls = _stalls(workers)
    first, second = workers
    forward, notes = _direction(spec, first, second, windows, cutoff, end, stalls)
    reverse, more = _direction(spec, second, first, windows, cutoff, end, stalls)
    verdicts = {
        w.name: _rollup([d["windows"][w.name]["verdict"] for d in (forward, reverse)])
        for w in windows
    }
    return (
        {"forward": forward, "reverse": reverse},
        verdicts,
        [f"forward, {note}" for note in notes] + [f"reverse, {note}" for note in more],
    )


def _check_opened(
    events: Sequence[Mapping[str, Any]],
    sockets: Sequence[Any],
    namespace: int,
) -> None:
    """Refuse the records of a worker that are cut or from another socket or clock."""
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
    if len(opened) != 1 or opened[0]["time_namespace_inode"] != namespace:
        msg = "socket identity or lab clock is missing"
        raise ValueError(msg)
    if [opened[0]["local"], opened[0]["peer"]] != sockets:
        msg = "socket addresses differ from the run's binding"
        raise ValueError(msg)
    for event in events:
        if event["event"] == "worker_error":
            msg = f"worker reported: {event['reason']}"
            raise ValueError(msg)


def _check_ended(
    spec: Spec, events: Sequence[Mapping[str, Any]], cutoff: int, *, stopped: bool
) -> None:
    """Refuse the records of a worker that do not cover the measurement."""
    endings = [event for event in events if event["event"] == "sender_end"]
    drained = [e["mono_ns"] for e in events if e["event"] == "receiver_end"]
    if (
        len(endings) != 1
        or endings[0]["count"] != len(_stamps(events, "sent"))
        or endings[0]["mono_ns"] < cutoff
        or not drained
        # A reset after a stopped run's `cutoff` comes from its cleanup.
        or (not stopped and any(e["event"] == "socket_error" for e in events))
    ):
        msg = "worker records are incomplete or the worker reported an error"
        raise ValueError(msg)
    if spec.protocol == "udp" and max(drained) < cutoff + spec.arrival_ms * MS:
        msg = "UDP receiver did not cover the arrival deadline"
        raise ValueError(msg)


def _failures(
    spec: Spec, events: Sequence[Mapping[str, Any]], identity: str, cutoff: int
) -> Iterator[tuple[int, int, str, bool]]:
    """What a worker recorded that no outage explains.

    When it was recorded, since when the worker had not looked, what it was,
    and whether the records end with it. A worker that ran late sees a failure
    when it wakes, so the failure happened somewhere in that stretch.
    """
    stalls = _stalls([events])
    read = 0
    for event in events:
        kind, at = event["event"], event["mono_ns"]
        since = _since(stalls, at, STALL_NS)
        if kind == "invalid_record" or (
            kind == "received" and event.get("identity") != identity
        ):
            yield at, since, "wrong application identity or payload", False
        if spec.protocol == "udp":
            continue
        if kind in ("unexpected_eof", "socket_error") and at < cutoff:
            yield at, since, "the original TCP socket closed before cutoff", True
        if kind == "received":
            # One socket delivers its records in the order they were sent.
            if event["sequence"] != read:
                yield at, since, "TCP records arrived out of order", False
            read += 1


def _failed(
    spec: Spec,
    workers: Sequence[Sequence[Mapping[str, Any]]],
    windows: Sequence[_Window],
    failure: tuple[int, int, str, bool],
    end: int | None,
) -> dict[str, Any]:
    """The result of a transport stream that a failure ended.

    The records end at `end`, or with the failure when that ends them.
    """
    time_ns, since, reason, ended = failure

    def window(stamp: int) -> int | None:
        found = (n for n, w in enumerate(windows) if w.start <= stamp < w.stop)
        return next(found, None)

    at, first = window(time_ns), window(since)
    # The step of the failure, when it is known.
    step = windows[at].name if at is not None and at == first else None
    verdict = "error" if step in (None, QUIET) else "fail"
    if at != first:
        reason += ", seen when a worker that ran late woke, so its step is unknown"
    # Nothing was measured after the failure, so the later steps stay error.
    steps = {w.name: "error" for w in windows if w.step}
    if first and at is not None:
        # The records up to the failure still decide the steps before it.
        try:
            _, judged, _ = _directions(
                spec, workers, windows, time_ns, time_ns if ended else end
            )
            steps |= {w.name: judged[w.name] for w in windows[1:first]}
        except (TypeError, KeyError, ValueError, IndexError):
            pass
    if step in steps:
        steps[step] = verdict
    return {
        "verdict": verdict,
        "reason": reason,
        "steps": steps,
        **({"continuous": False} if spec.protocol == "tcp" else {}),
    }


def _proof(
    spec: Spec,
    folder: Path,
    started: Mapping[str, Any],
    windows: Sequence[_Window],
    cutoff: int,
    *,
    stopped: bool,
) -> dict[str, Any]:
    """Judge a transport stream; the measurement of a `stopped` run ends at `cutoff`."""
    manifest = started["streams"][spec.name]
    sockets, identity = manifest["sockets"], manifest["identity"]
    workers = [_read(_log(folder, spec.name, role)) for role in ROLES]
    for events, ends in zip(workers, (sockets, sockets[::-1]), strict=True):
        _check_opened(events, ends, started["time_namespace_inode"])
    failures = [f for w in workers for f in _failures(spec, w, identity, cutoff)]
    if not failures:
        for events in workers:
            _check_ended(spec, events, cutoff, stopped=stopped)
    end = None
    if stopped:
        # What was sent or read after `cutoff` may show the cleanup of the run.
        end = cutoff
        workers = [
            [
                event
                for event in events
                if event["event"] not in ("sent", "received")
                or event["mono_ns"] < cutoff
            ]
            for events in workers
        ]
    if failures:
        return _failed(spec, workers, windows, min(failures), end)
    directions, verdicts, notes = _directions(spec, workers, windows, cutoff, end)
    return {
        "verdict": _rollup(list(verdicts.values())),
        **({"reason": "; ".join(notes)} if notes else {}),
        "directions": directions,
        "sockets": sockets,
        "steps": {w.name: verdicts[w.name] for w in windows if w.step},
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
            stopped = "steps_end" not in marks
            cutoff = marks["transport_cutoff"]["mono_ns"]
            if stopped and "actions_end" in marks:
                # The cleanup of a stopped run undoes its changes after this mark.
                cutoff = marks["actions_end"]["mono_ns"]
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
            end = cutoff if stopped else marks["steps_end"]["mono_ns"]
            quiet_from = max(
                start["mono_ns"], quiet_at - round(quiet_seconds([spec]) * NS)
            )
            if not quiet_from < steps[0][1] <= end <= cutoff:
                msg_0 = "transport measurement windows do not cover the steps"
                raise ValueError(msg_0)
            windows = [
                _Window(QUIET, quiet_from, steps[0][1]),
                *(
                    _Window(
                        name,
                        time_ns,
                        next_ns,
                        float(limits[name][spec.name]),
                        duplicates.get(name, {}).get(spec.name, 0),
                    )
                    for (name, time_ns), (_, next_ns) in pairwise(
                        [*steps, (CLOSING, end)]
                    )
                ),
                _Window(CLOSING, end, cutoff),
            ]
            row = _proof(spec, folder, start, windows, cutoff, stopped=stopped)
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
        # The judge turns a send pause in the quiet window into ERROR.
        and all(b - a <= _pause(spec) for a, b in pairwise(sorted(sends.values())))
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
