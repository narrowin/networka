# SPDX-License-Identifier: Apache-2.0
"""Outage measurement for ping streams from packet captures.

A capture point is written as `node:interface` and has one pcap. A stream is a
steady series of pings from one capture point to another, and its ICMP
identifier tells streams apart. A ping's sequence and echoed payload identify
each ping. Its source capture point sees the requests leave and the replies
return. Its destination capture point sees the requests arrive and the replies
leave.

A ping is delivered when the request and the reply appear at both capture
points and the reply returns within 0.5 s of the request. A stream to a fixed
address, such as a VRRP address on a router, has no destination capture point.
Its pings are delivered when the reply returns to the source in time. A run of pings that
were not delivered is an outage. Its lower bound is the time between the first and
the last lost request. Its upper bound is the time between the last delivered
request before the outage and the first delivered request after it. An outage counts
in every window it overlaps, with its outage and its lost pings alike.

Captures at other points, such as the points of a path check, can locate the
lost pings of each outage: how many of its requests and replies each point saw.
"""

from __future__ import annotations

import itertools
import re
import subprocess
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from network_toolkit.intent import Verdict

NS = 1_000_000_000
# One ping every 100 ms resolves an outage to 0.1 s, ten times finer than a 1 s limit.
INTERVAL_NS = 100_000_000
# A working lab path answers within milliseconds, so a reply after 500 ms counts as lost.
LATE_REPLY_NS = 500_000_000
# Leave half a ping interval below the late-reply deadline so a sender pause cannot hide it.
SEND_GAP_LIMIT_NS = LATE_REPLY_NS - INTERVAL_NS // 2
# A test's small pcaps decode within seconds, so a minute only stops a hung tshark.
TSHARK_TIMEOUT_S = 60
REQUEST, REPLY = 8, 0
FIELDS = ("frame.time_epoch", "icmp.ident", "icmp.type", "icmp.seq", "@icmp")
# TShark before 4.4 rejects the raw-bytes field `@icmp`, so every ping would read as lost.
TSHARK_MINIMUM = (4, 4)
ICMP_HEADER_LENGTH = 8
ICMP_SEQUENCE_MODULUS = 1 << 16

# (ICMP identifier, ICMP type, ping) to the epoch time in ns of each sighting.
Ping = tuple[int, bytes]  # Sequence and payload, which includes the send timestamp.
Frames = dict[tuple[int, int, Ping], list[int]]


@dataclass(frozen=True, slots=True)
class Stream:
    """One ping stream between two capture points, told apart by its ICMP identifier.

    With `source_only`, the destination is a fixed address without a capture.
    """

    name: str
    ident: int
    source: str
    destination: str
    source_only: bool = False


@dataclass(frozen=True, slots=True)
class Window:
    """One part of a test, from its start to its end in epoch ns."""

    name: str
    start_ns: int
    end_ns: int


@dataclass(frozen=True, slots=True)
class CableOutage:
    """The cable action times used to measure a planned interruption."""

    up_step: str
    down_start_ns: int
    down_observed_ns: int
    up_start_ns: int
    up_observed_ns: int


def seconds(value: int) -> float:
    return round(value / NS, 6)


def lost_text(lost: int, lower_s: float | None, upper_s: float | None) -> str:
    """A count of lost pings with the interval and the time it stands for."""
    every = f"at one ping every {INTERVAL_NS // 1_000_000} ms"
    if lower_s is None:
        return f"0 pings lost {every}, traffic stopped for 0 s"
    count = f"{lost} ping{'' if lost == 1 else 's'} lost {every}"
    if upper_s is None:
        return f"{count}, traffic stopped for at least {round(lower_s, 3):g} s"
    return (
        f"{count}, traffic stopped for {round(lower_s, 3):g} to {round(upper_s, 3):g} s"
    )


def tshark_problem() -> str | None:
    """Why the installed TShark cannot decode the captures, or None when it can."""
    minimum = ".".join(map(str, TSHARK_MINIMUM))
    args = ["tshark", "--version"]
    try:
        done = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=TSHARK_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return f"TShark {minimum} or newer is needed and cannot be started: {error}"
    found = re.search(r"TShark \(Wireshark\) (\d+)\.(\d+)(\.\d+)?", done.stdout)
    if found is None:
        return (
            f"TShark {minimum} or newer is needed; `tshark --version` names no version"
        )
    if (int(found.group(1)), int(found.group(2))) < TSHARK_MINIMUM:
        version = found.group(0).removeprefix("TShark (Wireshark) ")
        return f"TShark {version} found; nw test needs TShark {minimum} or newer"
    return None


def tshark(
    pcap: Path,
    args: Sequence[str],
    timeout: float = TSHARK_TIMEOUT_S,
    *,
    partial: bool = False,
) -> str:
    """TShark's output for one capture, which Networka feeds it through a pipe.

    Ubuntu's AppArmor profile for TShark lets it open files only in /tmp and
    /var/tmp, and tcpdump leaves its pcaps owned by its own user, so TShark
    must not open the pcap itself. With `partial`, a capture still being
    written may end in half a packet; TShark says so and decodes the rest.
    A failure raises OSError or subprocess.SubprocessError.
    """
    command = ["tshark", "-n", "-r", "-", *args]
    done = subprocess.run(
        command,
        input=pcap.read_bytes(),
        capture_output=True,
        timeout=timeout,
        check=False,
        start_new_session=True,  # A signal to Networka's process group spares it.
    )
    stdout = done.stdout.decode(errors="replace")
    stderr = done.stderr.decode(errors="replace")
    if done.returncode and not (
        partial and "cut short in the middle of a packet" in stderr
    ):
        raise subprocess.CalledProcessError(
            done.returncode, [*command, f"< {pcap}"], stdout, stderr
        )
    return stdout


def tshark_failure(error: Exception) -> str:
    """The reason a TShark read failed: its last error line, else the error itself."""
    stderr = getattr(error, "stderr", None)
    lines = stderr.strip().splitlines() if isinstance(stderr, str) else []
    return lines[-1] if lines else str(error)


def decode(pcap: Path, *, partial: bool = True) -> Frames:
    """Every echo request and reply in one capture, in capture order."""
    args = ["-Y", "icmp", "-T", "fields", "-E", "occurrence=f"]
    for name in FIELDS:
        args.extend(("-e", name))
    output = tshark(pcap, args, partial=partial)
    frames: Frames = defaultdict(list)
    for line in output.splitlines():
        stamp, ident, kind, seq, raw = line.split("\t")
        if ident and kind in ("0", "8"):
            # iputils can retry a sequence after a send error with a new timestamp.
            # The echo preserves these bytes, including on hosts with different clocks.
            payload = bytes.fromhex(raw.replace(":", ""))[ICMP_HEADER_LENGTH:]
            frames[int(ident), int(kind), (int(seq), payload)].append(
                int(Decimal(stamp) * NS)
            )
    return frames


def kernel_drops(log: str) -> int | None:
    """The kernel drop count that tcpdump prints when it stops, or None."""
    found = re.search(r"^(\d+) packets? dropped by kernel$", log, re.MULTILINE)
    return int(found.group(1)) if found else None


def check_capture(pcap: Path, log: Path) -> dict[str, Any]:
    """Whether a capture is usable: the pcap exists and the kernel dropped nothing."""
    present = pcap.is_file()
    dropped = kernel_drops(log.read_text(errors="replace")) if log.is_file() else None
    return {
        "present": present,
        "kernel_dropped": dropped,
        "valid": present and dropped == 0,
    }


def first_reply(frames: Frames, ident: int) -> int | None:
    """The epoch ns of the first reply of a stream at its source, or None."""
    stamps = [
        s[0] for (i, kind, _), s in frames.items() if i == ident and kind == REPLY
    ]
    return min(stamps, default=None)


def decode_points(
    captures: Mapping[str, Path], points: Iterable[str]
) -> dict[str, Frames]:
    """Decode the capture of every point once."""
    wanted = sorted(set(points))
    missing = [point for point in wanted if point not in captures]
    if missing:
        msg = f"No capture for {', '.join(missing)}"
        raise ValueError(msg)
    return {point: decode(captures[point]) for point in wanted}


def measure(
    captures: Mapping[str, Path],
    streams: Sequence[Stream],
    windows: Sequence[Window],
) -> dict[str, Any]:
    """Decode the captures that the streams use and measure every stream."""
    points = {s.source for s in streams} | {
        s.destination for s in streams if not s.source_only
    }
    return measure_frames(decode_points(captures, points), streams, windows)


def measure_frames(
    frames: Mapping[str, Frames],
    streams: Sequence[Stream],
    windows: Sequence[Window],
    along: Mapping[str, Frames | None] | None = None,
    *,
    cable_outages: Mapping[str, Sequence[CableOutage]] | None = None,
    reboot_windows: Mapping[str, Sequence[tuple[Window, Window]]] | None = None,
) -> dict[str, Any]:
    """Measure every stream from decoded frames.

    Only requests sent from the start of the first window to the end of the
    last window count. Times in the result are seconds from that start.
    With `along`, each outage gives `seen_at`: per point other than the
    stream's ends, how many of its lost requests and replies the point saw,
    or None for a point whose capture cannot be used. For each named cable
    outage, keep the full evidence and judge the intervals on either side.
    Each pair of reboot windows measures the outage before and after the
    cables come back without changing the full step measurement.
    """
    start, end = windows[0].start_ns, windows[-1].end_ns
    result: dict[str, Any] = {
        "start_ns": start,
        "end_ns": end,
        "interval_s": seconds(INTERVAL_NS),
        "streams": {},
        "windows": {
            w.name: {
                "start_s": seconds(w.start_ns - start),
                "end_s": seconds(w.end_ns - start),
                "streams": {},
            }
            for w in windows
        },
    }
    window_ends = {window.name: window.end_ns for window in windows}
    for stream in streams:
        measured, sends, bad, duplicates = _stream(
            stream,
            frames[stream.source],
            None if stream.source_only else frames[stream.destination],
            windows,
            {
                point: seen
                for point, seen in (along or {}).items()
                if point not in (stream.source, stream.destination)
            },
        )
        result["streams"][stream.name] = measured
        good = sends.keys() - bad.keys()
        outages = measured["outages"]
        if reboot_windows and stream.name in reboot_windows:
            seen = sorted(sends, key=sends.__getitem__)
            for failover, rejoin in reboot_windows[stream.name]:
                result.setdefault("reboot_outages", {}).setdefault(rejoin.name, {})[
                    stream.name
                ] = {
                    label: _reboot_outage(seen, sends, bad, windows, stream.ident, span)
                    for label, span in (("failover", failover), ("rejoin", rejoin))
                }
        expected = (cable_outages or {}).get(stream.name, ())
        judged_pings: AbstractSet[Ping] = sends.keys()
        if expected:
            judged_pings = {
                p
                for p, stamp in sends.items()
                if all(
                    not cut.down_start_ns <= stamp < cut.up_observed_ns
                    for cut in expected
                )
            }
            outages = _outside_cable_outages(
                sends, bad, windows, stream.ident, expected
            )
            measured["judged_outages"] = outages
            for cut in expected:
                disconnected = {
                    p
                    for p, stamp in sends.items()
                    if cut.down_observed_ns <= stamp < cut.up_start_ns
                }
                up_end = window_ends[cut.up_step]
                sent_after_up = {
                    p
                    for p, stamp in sends.items()
                    if cut.up_observed_ns <= stamp < up_end
                }
                delivered = min((sends[p] for p in sent_after_up & good), default=None)
                lost_before_delivery = [
                    sends[p]
                    for p in sent_after_up - good
                    if delivered is None or sends[p] < delivered
                ]
                last_lost = max(lost_before_delivery, default=cut.up_observed_ns)
                result.setdefault("cable_outages", {}).setdefault(cut.up_step, {})[
                    stream.name
                ] = {
                    "sent": len(disconnected),
                    "delivered": len(disconnected & good),
                    "recovery_lower_s": seconds(last_lost - cut.up_observed_ns)
                    if sent_after_up
                    else None,
                    "recovery_upper_s": None
                    if delivered is None
                    else seconds(delivered - cut.up_observed_ns),
                }
        for w in windows:
            inside = {
                ping for ping, stamp in sends.items() if w.start_ns <= stamp < w.end_ns
            }
            judged = inside & judged_pings if expected else inside
            own = [outage for outage in outages if w.name in outage["windows"]]
            outage = _longest(own)
            lost = outage["lost"] if outage else 0
            result["windows"][w.name]["streams"][stream.name] = {
                "sent": len(judged),
                "delivered": len(judged & good),
                "lost": lost,
                "duplicates": len(inside & duplicates),
                "outage": outage,
                "summary": lost_text(
                    lost,
                    outage["lower_s"] if outage else None,
                    outage["upper_s"] if outage else None,
                ),
            }
    return result


def _stream(
    stream: Stream,
    sent: Frames,
    received: Frames | None,
    windows: Sequence[Window],
    along: Mapping[str, Frames | None],
) -> tuple[dict[str, Any], dict[Ping, int], dict[Ping, str], set[Ping]]:
    """Match requests and replies of one stream at both ends and find its outages.

    Without `received`, the stream is judged from the source capture alone.
    """
    ident = stream.ident
    start, end = windows[0].start_ns, windows[-1].end_ns
    sends = {
        ping: stamps[0]
        for (i, kind, ping), stamps in sent.items()
        if i == ident and kind == REQUEST and start <= stamps[0] < end
    }
    seen = sorted(sends, key=sends.__getitem__)
    bad: dict[Ping, str] = {}
    good: set[Ping] = set()
    duplicates: set[Ping] = set()
    mismatches = []
    for ping in seen:
        outbound, reply = (ident, REQUEST, ping), (ident, REPLY, ping)
        if len(sent.get(reply, [])) > 1 or (
            received is not None and len(received.get(outbound, [])) > 1
        ):
            duplicates.add(ping)
        if (
            received is not None
            and reply in sent
            and (outbound not in received or reply not in received)
        ):
            mismatches.append(ping[0])
        if received is not None and outbound not in received:
            bad[ping] = "request absent at destination"
        elif received is not None and reply not in received:
            bad[ping] = "reply absent at destination"
        elif reply not in sent:
            bad[ping] = "reply absent at source"
        elif sent[reply][0] - sends[ping] > LATE_REPLY_NS:
            bad[ping] = "late reply"
        else:
            good.add(ping)
    outages = _outages(seen, sends, bad, windows, ident, along)
    gap_limit = SEND_GAP_LIMIT_NS
    by_time = [(sends[ping], ping[0]) for ping in seen]
    bounds: list[tuple[int, int | None]] = [(start, None), *by_time, (end, None)]
    max_interval = max(b - a for (a, _), (b, _) in itertools.pairwise(bounds))
    pauses = [
        {
            "from_s": seconds(a - start),
            "to_s": seconds(b - start),
            "gap_s": seconds(b - a),
            "after_seq": before,
            "before_seq": after,
        }
        for (a, before), (b, after) in itertools.pairwise(bounds)
        if b - a > gap_limit
    ]
    measured = {
        "ident": ident,
        "source": stream.source,
        "destination": stream.destination,
        "interval_s": seconds(INTERVAL_NS),
        "sent": len(sends),
        "delivered": len(good),
        "lost_seqs": sorted(ping[0] for ping in bad),
        "duplicates": sorted(ping[0] for ping in duplicates),
        "capture_mismatches": mismatches,
        "outages": outages,
        "max_send_interval_s": seconds(max_interval),
        "send_gap_limit_s": seconds(gap_limit),
        "send_pauses": pauses,
        "cadence_ok": not pauses,
    }
    return measured, sends, bad, duplicates


def _outside_cable_outages(
    sends: Mapping[Ping, int],
    bad: Mapping[Ping, str],
    windows: Sequence[Window],
    ident: int,
    cuts: Sequence[CableOutage],
) -> list[dict[str, Any]]:
    """Judged outages on each side of the intentional interruptions."""
    seen = sorted(sends, key=sends.__getitem__)
    starts = [windows[0].start_ns, *(cut.up_observed_ns for cut in cuts)]
    ends = [*(cut.down_start_ns for cut in cuts), windows[-1].end_ns]
    outages = []
    for n, (start, end) in enumerate(zip(starts, ends, strict=True)):
        segment = [p for p in seen if start <= sends[p] < end]
        outages.extend(
            _outages(
                segment,
                sends,
                bad,
                windows,
                ident,
                {},
                restored_ns=start if n else None,
            )
        )
    return outages


def _outages(
    seen: Sequence[Ping],
    sends: Mapping[Ping, int],
    bad: Mapping[Ping, str],
    windows: Sequence[Window],
    ident: int,
    along: Mapping[str, Frames | None],
    *,
    restored_ns: int | None = None,
    within: Window | None = None,
) -> list[dict[str, Any]]:
    """Locate outages between delivered pings, leaving slots for unseen sequences."""
    start = windows[0].start_ns
    indexed: dict[int, Ping] = {}
    position = 0
    previous_seq = seen[0][0] if seen else 0
    for ping in seen:
        seq = ping[0]
        position += max(1, (seq - previous_seq) % ICMP_SEQUENCE_MODULUS)
        indexed[position] = ping
        previous_seq = seq
    delivered = [slot for slot, ping in indexed.items() if ping not in bad]
    outages = []
    for previous, next_delivered in itertools.pairwise([0, *delivered, position + 1]):
        first, last = previous + 1, next_delivered - 1
        if first > last:
            continue
        lost = [indexed[slot] for slot in range(first, last + 1) if slot in indexed]
        before, after = indexed.get(previous), indexed.get(next_delivered)
        prev = sends[before] if before is not None else restored_ns
        nxt = sends[after] if after is not None else None
        lower = 0
        if lost:
            first_lost = (
                restored_ns
                if before is None and restored_ns is not None
                else sends[lost[0]]
            )
            lower = sends[lost[-1]] - first_lost
        upper = nxt - prev if prev is not None and nxt is not None else None
        if within is not None:
            # Use the same consecutive loss across the boundary, excluding the
            # time and lost pings outside this part of the reboot.
            inside = [p for p in lost if within.start_ns <= sends[p] < within.end_ns]
            if not inside:
                continue
            lower = min(sends[lost[-1]], within.end_ns) - max(
                sends[lost[0]], within.start_ns
            )
            if nxt is not None:
                upper = min(nxt, within.end_ns) - max(
                    within.start_ns, prev if prev is not None else within.start_ns
                )
            outages.append(
                {
                    "lost": len(inside),
                    "lower_s": seconds(lower),
                    "upper_s": seconds(upper) if upper is not None else None,
                }
            )
            continue
        if lost:
            begins, ends = sends[lost[0]], sends[lost[-1]]
        else:
            begins = ends = prev if prev is not None else start
        upper_s = seconds(upper) if upper is not None else None
        first_seq = indexed[first][0] if first in indexed else indexed[previous][0] + 1
        last_seq = (
            indexed[last][0] if last in indexed else indexed[next_delivered][0] - 1
        )
        outage: dict[str, Any] = {
            "first_seq": first_seq % ICMP_SEQUENCE_MODULUS,
            "last_seq": last_seq % ICMP_SEQUENCE_MODULUS,
            "lost": len(lost),
            "absent_at_source": last - first + 1 - len(lost),
            "lower_s": seconds(lower),
            "upper_s": upper_s,
            "summary": lost_text(len(lost), seconds(lower), upper_s),
            "begins_s": seconds(begins - start),
            "ends_s": seconds(ends - start),
            "windows": [
                w.name for w in windows if begins < w.end_ns and ends >= w.start_ns
            ],
            "where": sorted({bad[ping] for ping in lost}),
        }
        if along:
            outage["seen_at"] = _seen_at(lost, ident, along)
        outages.append(outage)
    return outages


def _reboot_outage(
    seen: Sequence[Ping],
    sends: Mapping[Ping, int],
    bad: Mapping[Ping, str],
    windows: Sequence[Window],
    ident: int,
    span: Window,
) -> dict[str, Any]:
    inside = [p for p in seen if span.start_ns <= sends[p] < span.end_ns]
    outages = _outages(seen, sends, bad, windows, ident, {}, within=span)
    edges_ok = (
        bool(inside)
        and max(sends[inside[0]] - span.start_ns, span.end_ns - sends[inside[-1]])
        <= SEND_GAP_LIMIT_NS
    )
    return {
        "sent": len(inside),
        "delivered": sum(p not in bad for p in inside),
        "outage": _longest(outages),
        "cadence_ok": edges_ok
        and all(
            sends[b] - sends[a] <= SEND_GAP_LIMIT_NS
            and b[0] == (a[0] + 1) % ICMP_SEQUENCE_MODULUS
            for a, b in itertools.pairwise(seen)
            if sends[a] < span.end_ns and span.start_ns < sends[b]
        ),
    }


def _seen_at(
    lost: Sequence[Ping], ident: int, along: Mapping[str, Frames | None]
) -> list[dict[str, Any]]:
    """Per point, how many of the lost pings' requests and replies it saw."""
    return [
        {
            "point": point,
            "requests": None
            if frames is None
            else sum((ident, REQUEST, ping) in frames for ping in lost),
            "replies": None
            if frames is None
            else sum((ident, REPLY, ping) in frames for ping in lost),
        }
        for point, frames in sorted(along.items())
    ]


def _longest(outages: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The longest outage of the outages and the pings they lost."""
    if not outages:
        return None
    uppers = [outage["upper_s"] for outage in outages]
    return {
        "lower_s": max(outage["lower_s"] for outage in outages),
        "upper_s": None if None in uppers else max(uppers),
        "lost": sum(outage["lost"] for outage in outages),
    }


def judge(
    outage: Mapping[str, Any] | None,
    limit: float,
    *,
    summary: str | None = None,
    unit: str = "ping",
) -> tuple[Verdict, str]:
    """The verdict of one stream's outage in one step against its limit.

    `unit` names what the stream carries: a ping, a datagram or a record.
    A 0 s limit allows no lost and no late ping. Otherwise pass when the upper
    bound is at most the limit, and fail when the lower bound is above it. A
    lost ping makes the outage longer than its lower bound, so a lower bound
    equal to the limit also fails. Bounds that straddle the limit cannot
    decide, which is error.
    """
    if outage is None:
        return "pass", summary or lost_text(0, None, None)
    lower, upper = outage["lower_s"], outage["upper_s"]
    text = summary or lost_text(outage["lost"], lower, upper)
    if limit == 0:
        return "fail", f"{text}, and a 0 s limit allows no lost or late {unit}"
    if lower > limit or (outage["lost"] and lower >= limit):
        return "fail", f"{text}, above {limit:g} s"
    if upper is not None and upper <= limit:
        return "pass", f"{text}, within {limit:g} s"
    return "error", f"{text}, which straddles {limit:g} s"


def quiet(result: Mapping[str, Any], window: str) -> dict[str, Any]:
    """Measure a window against the quiet rule: no lost and no duplicate ping, and enough delivered.

    Each stream gets `ok`; the judge sets the window verdict.

    Allow a 10 percent longer send interval on a busy host, and subtract one
    ping because the window edges can cut a ping interval.
    """
    measured = result["windows"][window]
    length_ns = round((measured["end_s"] - measured["start_s"]) * NS)
    minimum = length_ns // (INTERVAL_NS * 11 // 10) - 1
    streams = {
        name: {
            "delivered": counts["delivered"],
            "min_delivered": minimum,
            "lost": counts["lost"],
            "duplicates": counts["duplicates"],
            "summary": counts["summary"],
            "ok": counts["delivered"] >= minimum
            and not counts["outage"]
            and not counts["duplicates"],
        }
        for name, counts in measured["streams"].items()
    }
    return {
        "window": window,
        "start_s": measured["start_s"],
        "end_s": measured["end_s"],
        "streams": streams,
    }


def quiet_problems(verdict: Mapping[str, Any]) -> list[str]:
    """One sentence per stream that breaks the quiet window rule."""
    return [
        f"{name} delivered {s['delivered']} of at least {s['min_delivered']} pings, "
        f"{s['summary']}, {s['duplicates']} duplicated"
        for name, s in verdict["streams"].items()
        if not s["ok"]
    ]
