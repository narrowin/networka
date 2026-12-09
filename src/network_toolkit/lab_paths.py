# SPDX-License-Identifier: Apache-2.0
"""Check from the packet captures which points the pings of a stream cross."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from network_toolkit import lab, traffic

KINDS = ("requests", "replies")
# Points captured to locate lost pings, which the delivered pings need not cross.
LOCATE = "locate"


@dataclass(frozen=True)
class StreamPath:
    """The points that every delivered ping of one stream must cross.

    `locate` names points that are only captured, so they locate lost pings
    without being judged.
    """

    stream: str
    requests: tuple[str, ...]
    replies: tuple[str, ...]
    locate: tuple[str, ...] = ()


def parse(raw: Any, streams: Sequence[str]) -> tuple[StreamPath, ...]:
    """Read a step's `path`: per stream, the points of its requests and replies."""
    if not isinstance(raw, dict) or not raw:
        msg = "path needs a mapping of stream names"
        raise ValueError(msg)
    paths = []
    for stream, entry in raw.items():
        if stream not in streams:
            msg = f"path names no stream of the lab: {stream!r}"
            raise ValueError(msg)
        if (
            not isinstance(entry, dict)
            or not set(entry) & set(KINDS)
            or set(entry) - {*KINDS, LOCATE}
        ):
            msg = f"the path of {stream} needs requests, replies or both"
            raise ValueError(msg)
        points: dict[str, tuple[str, ...]] = {}
        for kind in (*KINDS, LOCATE):
            values = entry.get(kind, [])
            if not isinstance(values, list) or (kind in entry and not values):
                msg = f"the path {kind} of {stream} must be a nonempty list"
                raise ValueError(msg)
            if not all(isinstance(value, str) for value in values):
                msg = "a path point must be written node:interface"
                raise ValueError(msg)
            points[kind] = tuple(str(lab.point(value)) for value in values)
            if len(set(points[kind])) != len(points[kind]):
                msg = f"the path {kind} of {stream} repeat a point"
                raise ValueError(msg)
        if set(points[LOCATE]) & {*points["requests"], *points["replies"]}:
            msg = f"the path locate of {stream} names a point it already checks"
            raise ValueError(msg)
        paths.append(
            StreamPath(stream, points["requests"], points["replies"], points[LOCATE])
        )
    return tuple(paths)


def points(paths: Sequence[StreamPath]) -> set[str]:
    """Every point to capture: the checked points and those that only locate."""
    return {p for path in paths for p in (*path.requests, *path.replies, *path.locate)}


def proof(
    paths: Sequence[StreamPath],
    frames: Mapping[str, traffic.Frames],
    streams: Mapping[str, traffic.Stream],
    window: traffic.Window,
    invalid: Mapping[str, str],
) -> dict[str, Any]:
    """Judge whether every ping delivered in the window crossed the stated points.

    A ping counts as delivered when its reply returned to the source capture
    within the late-reply allowance. `invalid` gives the points whose capture
    cannot be used, with the reason.
    """
    result: dict[str, Any] = {"verdict": "pass", "streams": {}}
    problems: list[str] = []
    unusable: list[str] = []
    for path in paths:
        stream = streams[path.stream]
        sent = frames[stream.source]
        delivered = [
            ping
            for (ident, kind, ping), stamps in sent.items()
            if ident == stream.ident
            and kind == traffic.REQUEST
            and window.start_ns <= stamps[0] < window.end_ns
            and (reply := sent.get((ident, traffic.REPLY, ping)))
            and reply[0] - stamps[0] <= traffic.LATE_REPLY_NS
        ]
        rows: list[dict[str, Any]] = []
        for kind, wanted, where in (
            ("requests", traffic.REQUEST, path.requests),
            ("replies", traffic.REPLY, path.replies),
        ):
            for point in where:
                if point in invalid:
                    unusable.append(f"{point}: {invalid[point]}")
                    rows.append({"kind": kind, "point": point, "seen": None})
                    continue
                seen = sum(
                    (stream.ident, wanted, ping) in frames[point] for ping in delivered
                )
                rows.append({"kind": kind, "point": point, "seen": seen})
                if seen < len(delivered):
                    problems.append(
                        f"{path.stream}: {len(delivered) - seen} of {len(delivered)} "
                        f"delivered {kind} did not cross {point}."
                    )
        result["streams"][path.stream] = {"delivered": len(delivered), "points": rows}
        if not delivered:
            unusable.append(f"{path.stream} delivered no ping in the step")
    if problems:
        result.update(verdict="fail", reason=" ".join(problems))
    elif unusable:
        result.update(
            verdict="error",
            reason=f"The path cannot be checked: {'; '.join(unusable)}.",
        )
    return result
