# SPDX-License-Identifier: Apache-2.0
"""Sample device state at a fixed interval alongside timed lab steps.

The host-entry watch judges RouterOS bridge host entries. The MLAG-state
watch and the host-bond watch are diagnostic: they save timed replies, and
the report lists each change they saw. They never change a verdict.
"""

from __future__ import annotations

import itertools
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import TYPE_CHECKING, Any, ClassVar

from network_toolkit import intent, lab, lab_reboot, traffic
from network_toolkit.platforms.linux import intent as linux
from network_toolkit.platforms.mikrotik_routeros import intent as routeros

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence

    from network_toolkit.client import NetworkaClient

UNREACHABLE = "unreachable"
COUNTERS = ("tx_packets", "rx_packets")
# The member fields whose change the timeline shows, with their words.
MEMBER_FIELDS = {
    "carrier": "carrier",
    "aggregator": "aggregator",
    "eligible": "eligible",
    "partner_system": "partner system",
}


@dataclass(frozen=True)
class _Watch:
    interval_s: float
    devices: tuple[str, ...]

    folder: ClassVar[str]
    event: ClassVar[str]
    platform: ClassVar[str]

    def commands(self) -> tuple[str, ...]:
        raise NotImplementedError

    def read(
        self, client: NetworkaClient, device: str, options: Mapping[str, Any]
    ) -> dict[str, intent.Reply]:
        return routeros.read_replies(client, device, *self.commands(), **options)


@dataclass(frozen=True)
class Spec(_Watch):
    """The host-entry watch."""

    bridge: str
    macs: tuple[str, ...]

    folder = "host-entries"
    event = "host_watch"
    platform = "mikrotik_routeros"

    def commands(self) -> tuple[str, ...]:
        return (
            routeros.bridge_print(self.bridge),
            *(routeros.host_print(mac) for mac in self.macs),
        )


@dataclass(frozen=True)
class MlagSpec(_Watch):
    """The MLAG-state watch."""

    bridge: str

    folder = "mlag-state"
    event = "mlag_watch"
    platform = "mikrotik_routeros"

    def commands(self) -> tuple[str, ...]:
        return routeros.bridge_print(self.bridge), routeros.bridge_monitor(self.bridge)


@dataclass(frozen=True)
class BondSpec(_Watch):
    """The host-bond watch."""

    bond: str

    folder = "host-bonds"
    event = "bond_watch"
    platform = "linux"

    def commands(self) -> tuple[str, ...]:
        return (linux.bond_files(self.bond),)

    def read(
        self, client: NetworkaClient, device: str, options: Mapping[str, Any]
    ) -> dict[str, intent.Reply]:
        [command] = self.commands()
        return {command: intent.read(client, device, command, options)}


def _common(raw: Any, where: str, keys: set[str]) -> tuple[float, tuple[str, ...]]:
    """Check the keys, `interval_s` and `devices` that every watch has."""
    if not isinstance(raw, dict) or set(raw) != keys:
        msg = f"{where}: requires {', '.join(sorted(keys))}"
        raise lab.LabError(msg)
    period = raw["interval_s"]
    if (
        isinstance(period, bool)
        or not isinstance(period, (float, int))
        or not math.isfinite(period)
        or period <= 0
    ):
        msg = f"{where}: interval_s must be a positive number"
        raise lab.LabError(msg)
    try:
        if not isinstance(raw["devices"], list):
            msg = "devices must be a list"
            raise ValueError(msg)
        devices = tuple(intent.name(n, "device") for n in raw["devices"])
        if (
            not devices
            or len(set(devices)) != len(devices)
            or any("/" in n for n in devices)
        ):
            msg = "devices must be non-empty, unique lab node names"
            raise ValueError(msg)
    except ValueError as error:
        msg = f"{where}: {error}"
        raise lab.LabError(msg) from None
    return float(period), devices


def _checked(where: str, read: Callable[[], Any]) -> Any:
    try:
        return read()
    except ValueError as error:
        msg = f"{where}: {error}"
        raise lab.LabError(msg) from None


def _macs(raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, list):
        msg = "macs must be a list"
        raise ValueError(msg)
    macs = tuple(intent.mac(m).lower() for m in raw)
    if not macs or len(set(macs)) != len(macs):
        msg = "macs must be a non-empty list of distinct addresses"
        raise ValueError(msg)
    return macs


def parse(raw: Any, where: str) -> Spec:
    """Read the interval, bridge, devices and MACs, once for live and replay."""
    period, devices = _common(raw, where, {"interval_s", "bridge", "devices", "macs"})
    bridge = _checked(where, lambda: intent.name(raw["bridge"], "bridge"))
    return Spec(period, devices, bridge, _checked(where, lambda: _macs(raw["macs"])))


def parse_mlag(raw: Any, where: str) -> MlagSpec:
    """Read the interval, bridge and RouterOS devices of the MLAG-state watch."""
    period, devices = _common(raw, where, {"interval_s", "bridge", "devices"})
    bridge = _checked(where, lambda: intent.name(raw["bridge"], "bridge"))
    return MlagSpec(period, devices, bridge)


def parse_bonds(raw: Any, where: str) -> BondSpec:
    """Read the interval, bond and Linux hosts of the host-bond watch."""
    period, devices = _common(raw, where, {"interval_s", "bond", "devices"})
    spec = BondSpec(period, devices, raw["bond"])
    _checked(where, spec.commands)
    return spec


def _sample(
    client: NetworkaClient,
    watch: _Watch,
    device: str,
    address: tuple[str, int],
    path: Path,
    stop: Event,
    options: Mapping[str, Any],
) -> int:
    """Read one device once per interval until stopped, saving each timed reading.

    After a failed read, the next read waits for the SSH greeting, so a
    rebooting switch gets no login attempts from the watch.
    """
    samples = 0
    failed = False
    with path.open("w", encoding="utf-8", buffering=1) as target:
        while not stop.is_set():
            tick = time.monotonic()
            started = time.time_ns()
            raw: dict[str, intent.Reply]
            if failed and not lab_reboot.ssh_ready(*address):
                raw = {
                    c: {"command": c, "output": None, "error": "no SSH greeting"}
                    for c in watch.commands()
                }
            else:
                raw = watch.read(client, device, options)
            failed = any(reply["error"] is not None for reply in raw.values())
            sample = {"started_ns": started, "done_ns": time.time_ns(), "raw": raw}
            target.write(json.dumps(sample) + "\n")
            samples += 1
            stop.wait(max(0, watch.interval_s - (time.monotonic() - tick)))
    return samples


@contextmanager
def sample(
    client: NetworkaClient,
    session: lab.Session,
    watches: Sequence[_Watch],
    options: Mapping[str, Any],
) -> Iterator[None]:
    """Run every watch without adding communication time to any cable hold."""
    if not watches:
        yield
        return
    jobs = []
    for watch in watches:
        for node in watch.devices:
            device = client.devices.get(node)
            if device is None or device.device_type != watch.platform:
                msg = (
                    f"the {watch.folder} watch needs {watch.platform} device "
                    f"{node} in the lab inventory"
                )
                raise lab.LabError(msg)
            port = device.port or client.config.general.port
            address = (session.lab.node(node).address, port)
            jobs.append((watch, node, address))
    stop = Event()
    for watch in watches:
        (session.directory / watch.folder).mkdir()
        session.mark(
            f"{watch.event}_started", devices=watch.devices, interval_s=watch.interval_s
        )
    with ThreadPoolExecutor(max_workers=len(jobs)) as workers:
        futures = [
            (
                watch,
                node,
                workers.submit(
                    _sample,
                    client,
                    watch,
                    node,
                    address,
                    session.directory / watch.folder / f"{node}.jsonl",
                    stop,
                    options,
                ),
            )
            for watch, node, address in jobs
        ]
        original: BaseException | None = None
        try:
            yield
        except BaseException as error:
            original = error
            raise
        finally:
            stop.set()
            for watch in watches:
                try:
                    counts = {
                        node: future.result()
                        for owner, node, future in futures
                        if owner is watch
                    }
                    session.mark(f"{watch.event}_stopped", samples=counts)
                except Exception as error:
                    session.record_restore_errors(
                        [f"{watch.folder} watch shutdown: {error}"], original
                    )


def _rows(
    folder: Path, events: Sequence[Mapping[str, Any]], watch: _Watch, device: str
) -> list[dict[str, Any]]:
    """The saved samples of one device, which must match the stop event."""
    raw = folder / watch.folder / f"{device}.jsonl"
    rows = [
        intent.load_json(line) for line in raw.read_text(encoding="utf-8").splitlines()
    ]
    [stopped] = [e for e in events if e["name"] == f"{watch.event}_stopped"]
    stamps = [row["started_ns"] for row in rows]
    if len(rows) != stopped["samples"][device] or stamps != sorted(set(stamps)):
        msg = f"{device}: saved samples are missing or out of order"
        raise ValueError(msg)
    return rows


def _longest(rows: Sequence[Mapping[str, Any]]) -> float:
    return max(
        (
            traffic.seconds(b["started_ns"] - a["started_ns"])
            for a, b in itertools.pairwise(rows)
        ),
        default=0,
    )


def proof(
    folder: Path, events: Sequence[Mapping[str, Any]], spec: Spec
) -> dict[str, Any]:
    """Require a decisive sample on both peers in each step and each target MAC to remain present."""
    problems: list[str] = []
    details: dict[str, Any] = {}
    result = {"verdict": "error", "interval_s": spec.interval_s, "devices": details}
    try:
        [started] = [event for event in events if event["name"] == "host_watch_started"]
        [stopped] = [event for event in events if event["name"] == "host_watch_stopped"]
        [end] = [event["epoch_ns"] for event in events if event["name"] == "steps_end"]
        starts = [
            (event["step"], event["epoch_ns"])
            for event in events
            if event["name"] == "step_start"
        ]
        if (
            not starts
            or tuple(started["devices"]) != spec.devices
            or started["interval_s"] != spec.interval_s
        ):
            msg = "The saved host watch does not match the configured watch"
            raise ValueError(msg)
        first = starts[0][1]
        if not started["epoch_ns"] <= first < stopped["epoch_ns"] <= end:
            msg = "The saved host watch did not cover the step sequence"
            raise ValueError(msg)
        for device in spec.devices:
            rows = _rows(folder, events, spec, device)
            counts: dict[str, int] = {}
            missing: dict[str, list[float]] = {mac: [] for mac in spec.macs}
            for n, (name, lower) in enumerate(starts):
                upper = starts[n + 1][1] if n + 1 < len(starts) else end
                # Cable command and confirmation time are outside the hold.
                applied = next(
                    (
                        event["epoch_ns"]
                        for event in events
                        if event["name"] == "cable_observed"
                        and lower <= event["epoch_ns"] < upper
                    ),
                    lower,
                )
                samples = [
                    row
                    for row in rows
                    if applied <= row["started_ns"] <= row["done_ns"] < upper
                ]
                if not samples:
                    msg = f"{device}: no host-table sample in {name}"
                    raise ValueError(msg)
                counts[name] = len(samples)
                for row in samples:
                    if not row["started_ns"] <= row["done_ns"] <= stopped["epoch_ns"]:
                        msg = f"{device}: host sample timestamps are inconsistent"
                        raise ValueError(msg)
                    for mac in spec.macs:
                        if routeros.host_entry(row["raw"], spec.bridge, mac) is None:
                            missing[mac].append(
                                traffic.seconds(row["started_ns"] - first)
                            )
            details[device] = {
                "samples_per_step": counts,
                "missing_samples_s": missing,
                "max_sample_interval_s": _longest(rows),
            }
            problems.extend(
                f"{device} lost {mac} from its bridge host table"
                for mac, times in missing.items()
                if times
            )
    except (OSError, KeyError, TypeError, ValueError) as error:
        return {**result, "reason": str(error)}
    if problems:
        return {**result, "verdict": "fail", "reason": ". ".join(problems)}
    return {**result, "verdict": "pass"}


def _states(
    rows: Sequence[Mapping[str, Any]], normalize: Callable[[Any], Any]
) -> list[tuple[str, Any]]:
    """Per sample `("read", fields)`, `("unreachable", error)` or `("unreadable", reason)`."""
    states: list[tuple[str, Any]] = []
    for row in rows:
        errors = [reply["error"] for reply in row["raw"].values() if reply["error"]]
        if errors:
            states.append((UNREACHABLE, errors[0]))
            continue
        try:
            states.append(("read", normalize(row["raw"])))
        except ValueError as error:
            states.append(("unreadable", str(error)))
    return states


def _summary(
    rows: Sequence[Mapping[str, Any]], states: Sequence[tuple[str, Any]]
) -> dict[str, Any]:
    return {
        "samples": len(rows),
        "unreachable": sum(kind == UNREACHABLE for kind, _ in states),
        "max_sample_interval_s": _longest(rows),
    }


def _key(kind: str, value: Any) -> Any:
    """What a change compares: an unreachable device is one state, whatever the error."""
    return kind if kind == UNREACHABLE else (kind, value)


def mlag_changes(
    folder: Path, events: Sequence[Mapping[str, Any]], spec: MlagSpec, zero: int
) -> dict[str, Any]:
    """Each switch's mlag-state and mlag-active-role at its first sample and each change.

    Times are seconds from `zero` to the start of the sample.
    """
    details: dict[str, Any] = {}
    result: dict[str, Any] = {"interval_s": spec.interval_s, "devices": details}
    try:
        for device in spec.devices:
            rows = _rows(folder, events, spec, device)
            states = _states(rows, lambda raw: routeros.mlag_fields(raw, spec.bridge))
            changes = []
            last: Any = None
            for row, (kind, value) in zip(rows, states, strict=True):
                if _key(kind, value) == last:
                    continue
                last = _key(kind, value)
                detail = (
                    ", ".join(f"{k} {v or '—'}" for k, v in value.items())
                    if kind == "read"
                    else f"{kind}: {value}"
                )
                changes.append(
                    {
                        "time_s": traffic.seconds(row["started_ns"] - zero),
                        "detail": detail,
                    }
                )
            details[device] = {**_summary(rows, states), "changes": changes}
    except (OSError, KeyError, TypeError, ValueError) as error:
        return {**result, "reason": str(error)}
    return result


def _word(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value)


def _member_changes(
    rows: Sequence[Mapping[str, Any]],
    states: Sequence[tuple[str, Any]],
    bond: str,
    zero: int,
) -> list[dict[str, Any]]:
    """The first value of each member field and every later change, per member."""
    changes: list[dict[str, Any]] = []
    last: Any = ("read", None)
    previous: dict[str, dict[str, Any]] = {}
    for row, (kind, value) in zip(rows, states, strict=True):
        time_s = traffic.seconds(row["started_ns"] - zero)
        if kind != "read":
            if _key(kind, value) != last:
                changes.append(
                    {"time_s": time_s, "member": bond, "detail": f"{kind}: {value}"}
                )
            last = _key(kind, value)
            continue
        if last[0] != "read":
            changes.append({"time_s": time_s, "member": bond, "detail": "read again"})
        last = ("read", None)
        for member, fields in value.items():
            before = previous.get(member)
            parts = [
                f"{word} {_word(fields[key])}"
                if before is None
                else f"{word} {_word(before[key])} → {_word(fields[key])}"
                for key, word in MEMBER_FIELDS.items()
                if before is None or before[key] != fields[key]
            ]
            if parts:
                changes.append(
                    {"time_s": time_s, "member": member, "detail": ", ".join(parts)}
                )
            previous[member] = fields
    return changes


def _deltas(
    readable: Sequence[tuple[int, dict[str, Any]]],
    lower: int,
    upper: int | None,
    zero: int,
) -> dict[str, Any]:
    """Each member's tx and rx packet counts between two samples around one step.

    The first sample is the last one started at or before the step began,
    or else the step's first; the second is the last started before `upper`.
    """
    inside = [r for r in readable if upper is None or r[0] < upper]
    before = [r for r in inside if r[0] <= lower]
    after = [r for r in inside if r[0] > lower]
    if not after:
        return {}
    first = before[-1] if before else after[0]
    last = after[-1]
    found = {}
    for member, fields in last[1].items():
        start = first[1].get(member, {})
        found[member] = {
            "from_s": traffic.seconds(first[0] - zero),
            "to_s": traffic.seconds(last[0] - zero),
            **{
                counter: None
                if start.get(counter) is None or fields[counter] is None
                else fields[counter] - start[counter]
                for counter in COUNTERS
            },
        }
    return found


def bond_changes(
    folder: Path, events: Sequence[Mapping[str, Any]], spec: BondSpec, zero: int
) -> dict[str, Any]:
    """Member changes per host and, per step, each member's tx and rx packet counts."""
    details: dict[str, Any] = {}
    result: dict[str, Any] = {"interval_s": spec.interval_s, "devices": details}
    try:
        starts = [
            (e["step"], e["epoch_ns"]) for e in events if e["name"] == "step_start"
        ]
        end = next((e["epoch_ns"] for e in events if e["name"] == "steps_end"), None)
        for device in spec.devices:
            rows = _rows(folder, events, spec, device)
            states = _states(rows, lambda raw: linux.bond_report(raw, spec.bond))
            readable = [
                (row["started_ns"], value)
                for row, (kind, value) in zip(rows, states, strict=True)
                if kind == "read"
            ]
            details[device] = {
                **_summary(rows, states),
                "changes": _member_changes(rows, states, spec.bond, zero),
                "steps": {
                    name: _deltas(
                        readable,
                        lower,
                        starts[n + 1][1] if n + 1 < len(starts) else end,
                        zero,
                    )
                    for n, (name, lower) in enumerate(starts)
                },
            }
    except (OSError, KeyError, TypeError, ValueError) as error:
        return {**result, "reason": str(error)}
    return result
