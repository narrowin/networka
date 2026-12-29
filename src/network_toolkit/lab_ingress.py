# SPDX-License-Identifier: Apache-2.0
"""Relate source frames entering bridge ports to sampled host-entry changes."""

from __future__ import annotations

import itertools
import subprocess
from collections import Counter
from typing import TYPE_CHECKING, Any

from network_toolkit import lab, lab_mac_frames, lab_sync_entries, traffic

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from network_toolkit import lab_watch

# Keep examples of infrequent protocols even when a short move escaped the
# host-entry watch. Never truncate the frames in a sampled move's window.
EXAMPLES = 20


def filters(spec: lab_watch.Spec) -> dict[str, str]:
    bpf = " or ".join(f"ether src {mac}" for mac, _ in spec.ports)
    return {
        p: f"({bpf}) or ether proto 0x88b5" if p in spec.sync_points else bpf
        for p in spec.ingress
    }


def _require(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _moves(watch: Mapping[str, Any]) -> list[dict[str, Any]]:
    moves = []
    for device, details in watch["devices"].items():
        for mac, entry in details["entries"].items():
            for old, new in itertools.pairwise(entry["changes"]):
                if not old["port"] or not new["port"]:
                    continue
                moves.append(
                    {
                        "device": device,
                        "mac": mac,
                        "from": old["port"],
                        "to": new["port"],
                        "previous_start_s": new["previous_start_s"],
                        "previous_done_s": new["previous_done_s"],
                        "time_s": new["time_s"],
                        "done_s": new["done_s"],
                        "candidates": [],
                    }
                )
    return sorted(moves, key=lambda m: m["time_s"])


def _match(frame: dict[str, Any], moves: list[dict[str, Any]]) -> bool:
    """Keep ambiguous frames too. A read may reflect any instant during the request."""
    matched = False
    # Saved host-entry read bounds round to the nearest microsecond.
    margin = 0.000001
    for move in moves:
        if move["mac"] != frame["source"] or move["to"] != frame["port"]:
            continue
        t = frame["time_s"]
        if move["previous_start_s"] - margin <= t <= move["done_s"] + margin:
            matched = True
            move["candidates"].append(
                {
                    "point": frame["point"],
                    "number": frame["number"],
                    "between_reads": move["previous_done_s"] + margin
                    < t
                    < move["time_s"] - margin,
                    "local": lab.point(frame["point"]).node == move["device"],
                }
            )
    return matched


def measure(
    folder: Path,
    events: Sequence[Mapping[str, Any]],
    spec: lab_watch.Spec,
    watch: Mapping[str, Any],
    zero: int,
) -> dict[str, Any]:
    """Check capture coverage before reporting frames, even when no move was seen."""
    point = ""
    try:
        _require(watch["verdict"] != "error", "Host-entry samples are incomplete.")
        [stopped] = [e for e in events if e["name"] == "stopped"]
        [ended] = [e for e in events if e["name"] == "ingress_captures_end"]
        [start] = [e["epoch_ns"] for e in events if e["name"] == "host_watch_started"]
        [end] = [e["epoch_ns"] for e in events if e["name"] == "host_watch_stopped"]
        _require(
            start < end <= ended["epoch_ns"] <= stopped["epoch_ns"],
            "Ingress captures did not cover the host-entry watch.",
        )
        _require(
            abs(stopped["clock_delta_ns"]) < lab.CLOCK_LIMIT_NS,
            "Capture and sample times cannot be aligned.",
        )
        moves = _moves(watch)
        frames = []
        counts: dict[str, Any] = {}
        sync = []
        for point, bpf in sorted(filters(spec).items()):
            [capture] = [
                e
                for e in events
                if e["name"] == "ingress_capture_started" and e["point"] == point
            ]
            name = lab.ingress_capture_name(point)
            path = (
                folder / "captures" / f"{lab.file_name(lab.point(point))}.ingress.pcap"
            )
            _require(
                capture["pcap"] == str(path.relative_to(folder))
                and capture["bpf"] == bpf,
                "Wrong ingress capture or source filter.",
            )
            _require(
                capture["epoch_ns"] <= start and name not in stopped["early_exits"],
                "The capture did not run throughout the watch.",
            )
            _require(
                traffic.check_capture(path, path.with_suffix(".log"))["valid"],
                "Missing ingress capture, missing drop count or kernel drops.",
            )
            counts[point] = {}
            for mac, _ in spec.ports:
                totals: Counter[str] = Counter()
                for frame in lab_mac_frames.decode(path, mac):
                    if not start <= frame["epoch_ns"] <= end:
                        continue
                    frame.update(
                        point=point,
                        port=spec.ingress[point],
                        time_s=traffic.seconds(frame["epoch_ns"] - zero),
                    )
                    totals[frame["protocol"]] += 1
                    if (
                        _match(frame, moves)
                        or frame["protocol"] == "ARP"
                        or totals[frame["protocol"]] <= EXAMPLES
                    ):
                        frames.append(frame)
                counts[point][mac] = dict(sorted(totals.items()))
                if point in spec.sync_points:
                    for record in lab_sync_entries.decode(path, mac):
                        if start <= record["epoch_ns"] <= end:
                            record.update(
                                point=point,
                                port=spec.ingress[point],
                                time_s=traffic.seconds(record["epoch_ns"] - zero),
                            )
                            sync.append(record)
        sync.sort(key=lambda f: (f["epoch_ns"], f["point"], f["number"]))
        frames.sort(key=lambda f: (f["epoch_ns"], f["point"], f["number"]))
        return {
            "verdict": "pass",
            "counts": counts,
            "sync": sync,
            "frames": frames,
            "moves": moves,
            "examples_per_protocol": EXAMPLES,
        }
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        lab.LabError,
        subprocess.SubprocessError,
    ) as error:
        return {
            "verdict": "error",
            "reason": f"{point or 'Host-entry watch'}: {traffic.tshark_failure(error)}",
        }
