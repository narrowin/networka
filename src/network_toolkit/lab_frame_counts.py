# SPDX-License-Identifier: Apache-2.0
"""Count a source MAC or outer EtherType within an observe step."""

from __future__ import annotations

import re
from bisect import bisect_left
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from network_toolkit import lab, lab_frames, traffic
from network_toolkit.intent_inputs import MAC_PATTERN

FIELDS = (("point",), ("source_mac", "ethertype", "min_frames", "max_frames"))


@dataclass(frozen=True)
class Count:
    point: str
    source_mac: str | None
    ethertype: int | None
    minimum: int | None
    maximum: int | None

    @property
    def selector(self) -> str:
        if self.source_mac is not None:
            return f"eth.src == {self.source_mac}"
        assert self.ethertype is not None
        return f"eth.type == {self.ethertype:#06x}"


def parse(raw: Any) -> tuple[Count, ...]:
    if not isinstance(raw, list) or not raw:
        msg = "frame_counts needs a nonempty list"
        raise ValueError(msg)
    result = []
    for item in raw:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("point"), str)
            or set(item).difference(*FIELDS)
        ):
            msg = "frame_counts needs a point and only the documented fields"
            raise ValueError(msg)
        if ("source_mac" in item) == ("ethertype" in item):
            msg = "give exactly one of source_mac and ethertype"
            raise ValueError(msg)
        mac = item.get("source_mac")
        if "source_mac" in item and (
            not isinstance(mac, str) or not re.fullmatch(MAC_PATTERN, mac)
        ):
            msg = "source_mac needs a six-byte MAC address"
            raise ValueError(msg)
        kind = item.get("ethertype")
        if "ethertype" in item and (
            type(kind) is not int
            or not lab_frames.ETHERTYPE_MIN <= kind <= lab_frames.ETHERTYPE_MAX
        ):
            msg = "ethertype needs an integer from 0x0600 to 0xFFFF"
            raise ValueError(msg)
        for field in ("min_frames", "max_frames"):
            if field in item and (type(item[field]) is not int or item[field] < 0):
                msg = f"{field} needs a nonnegative integer"
                raise ValueError(msg)
        low, high = item.get("min_frames"), item.get("max_frames")
        if low is not None and high is not None and low > high:
            msg = "min_frames exceeds max_frames"
            raise ValueError(msg)
        result.append(
            Count(
                str(lab.point(item["point"])),
                mac.lower() if mac else None,
                kind,
                low,
                high,
            )
        )
    return tuple(result)


def decode(pcap: Path, selector: str) -> list[int]:
    """Decode a complete capture once per point and selector, using the outer Ethernet header."""
    field, value = selector.split(" == ")
    lines = traffic.tshark(
        pcap,
        ["-T", "fields", "-E", "occurrence=f", "-e", "frame.time_epoch", "-e", field],
    )
    times = []
    for line in lines.splitlines():
        stamp, actual = line.split("\t")
        if actual and (
            actual.lower() == value
            if field == "eth.src"
            else int(actual, 0) == int(value, 0)
        ):
            times.append(int(Decimal(stamp) * traffic.NS))
    return sorted(times)


def proof(
    count: Count,
    times: list[int],
    window: traffic.Window,
    zero: int,
    problem: str | None,
) -> dict[str, Any]:
    """A missing or invalid capture never proves silence."""
    row: dict[str, Any] = {
        "point": count.point,
        "selector": count.selector,
        "min_frames": count.minimum,
        "max_frames": count.maximum,
    }
    if problem or window.end_ns <= window.start_ns:
        return {
            **row,
            "verdict": "error",
            "reason": problem or "no observation interval",
        }
    first = bisect_left(times, window.start_ns)
    stop = bisect_left(times, window.end_ns)
    n = stop - first
    row.update(
        frames=n,
        first_s=traffic.seconds(times[first] - zero) if n else None,
        last_s=traffic.seconds(times[stop - 1] - zero) if n else None,
        last_before_end_s=traffic.seconds(times[stop - 1] - zero) if stop else None,
    )
    if count.minimum is not None and n < count.minimum:
        return {
            **row,
            "verdict": "fail",
            "reason": f"below the minimum of {count.minimum}",
        }
    if count.maximum is not None and n > count.maximum:
        return {
            **row,
            "verdict": "fail",
            "reason": f"above the maximum of {count.maximum}",
        }
    return {**row, "verdict": "pass"}
