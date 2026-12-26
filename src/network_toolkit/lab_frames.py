# SPDX-License-Identifier: Apache-2.0
"""Limit the frames of one EtherType at the points of one cable.

A lab file lists frame-rate checks under `frame_rate`. Each names an
EtherType, the points that see the same cable and the most frames any window
of `window_s` seconds may hold. The check is judged over each whole capture,
so it covers every step, the quiet window and the closing window.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from network_toolkit import lab, traffic

FIELDS = (("name", "ethertype", "points", "max_frames", "window_s"), ())
# Values below 0x0600 in this field of a frame are a length, not an EtherType.
ETHERTYPE_MIN = 0x0600
ETHERTYPE_MAX = 0xFFFF
SECOND_NS = traffic.NS

# Why a point has no capture to judge.
STOPPED = "the test stops its switch, so it is not captured"
MISSING = "no capture"


@dataclass(frozen=True)
class Check:
    """One frame-rate check of a lab file."""

    name: str
    ethertype: int
    points: tuple[str, ...]
    max_frames: int
    window_s: float


@dataclass(frozen=True)
class Frame:
    """One captured frame of the EtherType: its time and its source MAC."""

    epoch_ns: int
    source: str


@dataclass(frozen=True)
class Capture:
    """The frames of one EtherType at one point.

    `doubt` says why the capture may have missed frames. Such a capture can
    only count too few, so it still proves a window above the limit.
    """

    frames: tuple[Frame, ...]
    doubt: str | None = None


def _require(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _whole(value: Any, low: int, high: int | None, what: str) -> int:
    _require(
        not isinstance(value, bool)
        and isinstance(value, int)
        and value >= low
        and (high is None or value <= high),
        what,
    )
    return int(value)


def parse(raw: Any) -> tuple[Check, ...]:
    """Read a lab file's `frame_rate` list."""
    _require(isinstance(raw, list) and raw, "frame_rate needs a list of checks")
    required, _ = FIELDS
    checks: list[Check] = []
    for n, entry in enumerate(raw, 1):
        at = f"frame_rate {n}"
        _require(isinstance(entry, dict), f"{at} must be a mapping")
        unknown = sorted(set(entry) - set(required))
        _require(
            not unknown,
            f"{at}: unknown field {', '.join(map(str, unknown))}; "
            f"allowed: {', '.join(required)}",
        )
        missing = [key for key in required if key not in entry]
        _require(not missing, f"{at}: missing field {', '.join(missing)}")
        name = entry["name"]
        _require(isinstance(name, str) and name.strip(), f"{at}: name must be text")
        _require(
            name not in {check.name for check in checks},
            f"{at}: the name {name!r} is used twice",
        )
        ethertype = _whole(
            entry["ethertype"],
            ETHERTYPE_MIN,
            ETHERTYPE_MAX,
            f"{at}: ethertype must be a whole number from 0x0600 to 0xFFFF",
        )
        points = entry["points"]
        _require(
            isinstance(points, list)
            and points
            and all(isinstance(point, str) for point in points),
            f"{at}: points must be a nonempty list of node:interface",
        )
        named = tuple(str(lab.point(point)) for point in points)
        _require(len(set(named)) == len(named), f"{at}: points repeat a point")
        max_frames = _whole(
            entry["max_frames"],
            1,
            None,
            f"{at}: max_frames must be a whole number of frames, 1 or more",
        )
        window_s = entry["window_s"]
        _require(
            not isinstance(window_s, bool)
            and isinstance(window_s, int | float)
            and 0 < window_s < float("inf"),
            f"{at}: window_s must be a number of seconds above 0",
        )
        checks.append(Check(name, ethertype, named, max_frames, float(window_s)))
    return tuple(checks)


def points(checks: Sequence[Check]) -> set[str]:
    """Every point the checks name."""
    return {point for check in checks for point in check.points}


def decode(pcap: Path, ethertype: int) -> tuple[Frame, ...]:
    """The frames of one outer EtherType in a capture, in time order.

    A frame with a VLAN tag has the tag's EtherType outside, so it is not
    counted under the EtherType inside the tag.
    """
    args = ["-Y", f"eth.type == {ethertype:#06x}", "-T", "fields"]
    args += ["-E", "occurrence=f", "-e", "frame.time_epoch", "-e", "eth.src"]
    frames = []
    for line in traffic.tshark(pcap, args, partial=True).splitlines():
        stamp, _, source = line.partition("\t")
        if stamp:
            frames.append(Frame(int(Decimal(stamp) * SECOND_NS), source))
    return tuple(sorted(frames, key=lambda frame: frame.epoch_ns))


def highest(frames: Sequence[Frame], window_ns: int) -> tuple[int, int | None]:
    """The most frames in any window of `window_ns`, and when that window starts.

    A window starts at a frame and holds every frame less than `window_ns`
    after it. Returns 0 and None without frames.
    """
    best, start, end = 0, None, 0
    for first, frame in enumerate(frames):
        while end < len(frames) and frames[end].epoch_ns < frame.epoch_ns + window_ns:
            end += 1
        if end - first > best:
            best, start = end - first, frame.epoch_ns
    return best, start


def _row(check: Check, point: str, capture: Capture | str) -> dict[str, Any]:
    """What one point shows for one check, with the point's own verdict."""
    row: dict[str, Any] = {"point": point}
    if isinstance(capture, str):
        row.update(verdict=None if capture == STOPPED else "error", reason=capture)
        return row
    frames = capture.frames
    most, start = highest(frames, round(check.window_s * SECOND_NS))
    in_one_second, _ = highest(frames, SECOND_NS)
    senders = Counter(frame.source for frame in frames)
    row.update(
        frames=len(frames),
        highest_window=most,
        highest_window_start_ns=start,
        highest_second=in_one_second,
        sources=dict(sorted(senders.items())),
    )
    if most > check.max_frames:
        row.update(
            verdict="fail",
            reason=f"{most} frames in {check.window_s:g} s, above the limit of "
            f"{check.max_frames}",
        )
    elif capture.doubt:
        row.update(verdict="error", reason=capture.doubt)
    elif not frames:
        row.update(
            verdict="error",
            reason=f"no frame of EtherType {check.ethertype:#06x} in the whole capture",
        )
    else:
        row["verdict"] = "pass"
    return row


def proof(
    checks: Sequence[Check], captures: Mapping[str, Mapping[str, Capture | str]]
) -> list[dict[str, Any]]:
    """Judge every check from what each of its points captured.

    `captures` gives, per check name and point, the frames of the check's
    EtherType or the reason the point has no capture. One point with a sound
    capture decides a check, because every point of a check sees the same
    cable. A check gets no verdict when the test stops the switch of each of
    its points: nothing can capture that cable in such a test.
    """
    results = []
    for check in checks:
        rows = [
            _row(check, point, captures[check.name][point]) for point in check.points
        ]
        verdicts = [row["verdict"] for row in rows]
        result: dict[str, Any] = {
            "name": check.name,
            "ethertype": f"{check.ethertype:#06x}",
            "max_frames": check.max_frames,
            "window_s": check.window_s,
            "points": rows,
        }
        failed = [row for row in rows if row["verdict"] == "fail"]
        if failed:
            where = ", ".join(f"{row['point']}: {row['reason']}" for row in failed)
            result.update(verdict="fail", reason=where)
        elif "pass" in verdicts:
            result["verdict"] = "pass"
        elif all(verdict is None for verdict in verdicts):
            result.update(
                verdict=None,
                reason="not captured: the test stops the switch of every point",
            )
        else:
            undecided = [row for row in rows if row["verdict"] == "error"]
            where = "; ".join(f"{row['point']}: {row['reason']}" for row in undecided)
            result.update(verdict="error", reason=where)
        results.append(result)
    return results
