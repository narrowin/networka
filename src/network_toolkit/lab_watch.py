# SPDX-License-Identifier: Apache-2.0
"""Sample device state at a fixed interval alongside timed lab steps.

The host-entry watch judges RouterOS bridge host entries. The MLAG-state,
host-bond and VRRP watches save timed diagnostic replies and report changes.
"""

from __future__ import annotations

import itertools
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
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
# The name labtest gives the quiet window.
QUIET = "quiet window"
COUNTERS = ("tx_packets", "rx_packets")
WATCH_FIELDS = {
    "watch_host_entries": ("interval_s", "devices", "bridge", "macs"),
    "watch_mlag_state": ("interval_s", "devices", "bridge"),
    "watch_host_bonds": ("interval_s", "devices", "bond"),
    "watch_vrrp": ("interval_s", "devices", "interface"),
}
HOST_ENTRY_WATCH_OPTIONAL = ("ports", "ingress", "sync_points")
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
    ports: tuple[tuple[str, str], ...] = ()
    ingress: dict[str, str] = field(default_factory=dict)
    sync_points: tuple[str, ...] = ()

    folder = "host-entries"
    event = "host_watch"
    platform = "mikrotik_routeros"

    def commands(self) -> tuple[str, ...]:
        return (
            routeros.bridge_print(self.bridge),
            *(routeros.host_print(mac) for mac in self.macs),
        )


@dataclass(frozen=True)
class StateSpec(_Watch):
    """Use monotonic times to judge complete readings during a watch."""

    platform = "mikrotik_routeros"


@dataclass(frozen=True)
class GatewaySpec(StateSpec):
    table: str
    prefix: str
    folder = "gateway-state"
    event = "gateway_watch"

    def commands(self) -> tuple[str, ...]:
        return (routeros.gateway_print(self.table, self.prefix),)


@dataclass(frozen=True)
class VrrpSpec(StateSpec):
    """Timed VRRP roles on RouterOS."""

    interface: str
    folder = "vrrp-state"
    event = "vrrp_watch"

    def commands(self) -> tuple[str, ...]:
        return (routeros.menu_print("/interface/vrrp"),)


@dataclass(frozen=True)
class BridgeSpec(StateSpec):
    """Timed bridge replies for state checks during a test or step."""

    bridge: str
    folder = "bridge-state"
    event = "bridge_watch"

    def commands(self) -> tuple[str, ...]:
        return (
            routeros.bridge_print(self.bridge),
            routeros.bridge_monitor(self.bridge),
        )


@dataclass(frozen=True)
class MlagSpec(BridgeSpec):
    """The MLAG-state watch."""

    folder = "mlag-state"
    event = "mlag_watch"

    def commands(self) -> tuple[str, ...]:
        return (*super().commands(), routeros.INTERFACE_STATS)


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


def _common(
    raw: Any, where: str, watch: str, *, optional: tuple[str, ...] = ()
) -> tuple[float, tuple[str, ...]]:
    """Check the keys, `interval_s` and `devices` that every watch has."""
    keys = set(WATCH_FIELDS[watch])
    if not isinstance(raw, dict) or not keys <= raw.keys() <= keys.union(optional):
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
    return float(period), watch_devices(raw["devices"], where)


def watch_devices(names: Any, where: str) -> tuple[str, ...]:
    """Require unique node names before using them in evidence paths."""
    try:
        if not isinstance(names, list):
            msg = "devices must be a list"
            raise ValueError(msg)
        devices = tuple(intent.name(n, "device") for n in names)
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
    return devices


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


def _ports(raw: Any, macs: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    if not isinstance(raw, dict) or not raw:
        msg = "ports must map watched MAC addresses to expected ports"
        raise ValueError(msg)
    ports: dict[str, str] = {}
    for key, port in raw.items():
        mac = intent.mac(key).lower()
        if mac not in macs or mac in ports:
            msg = f"ports must name each watched MAC at most once: {key}"
            raise ValueError(msg)
        ports[mac] = intent.name(port, "expected port")
    return tuple((mac, ports[mac]) for mac in macs if mac in ports)


def _ingress(raw: Any, devices: tuple[str, ...]) -> dict[str, str]:
    if not isinstance(raw, dict) or not raw:
        msg = "ingress must map watched nodes' capture points to bridge ports"
        raise ValueError(msg)
    ingress: dict[str, str] = {}
    file_names: set[str] = set()
    for point, port in raw.items():
        if not isinstance(point, str) or "/" in point or "\0" in point:
            msg = f"ingress needs a node:interface point, got {point!r}"
            raise ValueError(msg)
        try:
            end = lab.point(point)
        except lab.LabError as error:
            raise ValueError(str(error)) from None
        if end.node not in devices:
            msg = f"ingress point {point!r} must name a watched node"
            raise ValueError(msg)
        file_name = lab.file_name(end)
        if file_name in file_names:
            msg = (
                f"ingress point {point!r} shares a capture file name with another point"
            )
            raise ValueError(msg)
        file_names.add(file_name)
        ingress[point] = intent.name(port, "ingress bridge port")
    return ingress


def _sync_points(raw: Any, ingress: Mapping[str, str]) -> tuple[str, ...]:
    if (
        not isinstance(raw, list)
        or not raw
        or any(not isinstance(point, str) or point not in ingress for point in raw)
    ):
        msg = "sync_points must be a non-empty list of ingress points"
        raise ValueError(msg)
    if len(set(raw)) != len(raw):
        msg = "sync_points must be distinct"
        raise ValueError(msg)
    return tuple(raw)


def parse(raw: Any, where: str) -> Spec:
    """Read the host-entry watch and its optional ingress capture points."""
    period, devices = _common(
        raw, where, "watch_host_entries", optional=HOST_ENTRY_WATCH_OPTIONAL
    )
    bridge = _checked(where, lambda: intent.name(raw["bridge"], "bridge"))
    macs = _checked(where, lambda: _macs(raw["macs"]))
    ports = (
        _checked(where, lambda: _ports(raw["ports"], macs)) if "ports" in raw else ()
    )
    ingress = {}
    if "ingress" in raw:
        if not ports:
            msg = f"{where}: ingress requires ports for the watched MAC addresses"
            raise lab.LabError(msg)
        ingress = _checked(where, lambda: _ingress(raw["ingress"], devices))
    sync_points = (
        _checked(where, lambda: _sync_points(raw["sync_points"], ingress))
        if "sync_points" in raw
        else ()
    )
    return Spec(period, devices, bridge, macs, ports, ingress, sync_points)


def parse_vrrp(raw: Any, where: str) -> VrrpSpec:
    period, devices = _common(raw, where, "watch_vrrp")
    interface = _checked(where, lambda: intent.name(raw["interface"], "VRRP interface"))
    return VrrpSpec(period, devices, interface)


def parse_mlag(raw: Any, where: str) -> MlagSpec:
    """Read the interval, bridge and RouterOS devices of the MLAG-state watch."""
    period, devices = _common(raw, where, "watch_mlag_state")
    bridge = _checked(where, lambda: intent.name(raw["bridge"], "bridge"))
    return MlagSpec(period, devices, bridge)


def parse_bonds(raw: Any, where: str) -> BondSpec:
    """Read the interval, bond and Linux hosts of the host-bond watch."""
    period, devices = _common(raw, where, "watch_host_bonds")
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
        due = time.monotonic()
        while not stop.is_set():
            tick = time.monotonic()
            start_mono_ns = time.monotonic_ns()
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
            if isinstance(watch, StateSpec):
                sample.update(
                    start_mono_ns=start_mono_ns, done_mono_ns=time.monotonic_ns()
                )
            target.write(json.dumps(sample) + "\n")
            samples += 1
            if isinstance(watch, StateSpec):
                now = time.monotonic()
                due += (1 + int((now - due) // watch.interval_s)) * watch.interval_s
                stop.wait(max(0, due - now))
            else:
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


def state_rows(
    folder: Path, events: Sequence[Mapping[str, Any]], watch: StateSpec, device: str
) -> list[dict[str, Any]]:
    """Use the session's monotonic clock for state verdicts, including replay."""
    return [
        {
            "started_ns": row["start_mono_ns"],
            "done_ns": row["done_mono_ns"],
            "raw": row["raw"],
        }
        for row in _rows(folder, events, watch, device)
    ]


def _longest(rows: Sequence[Mapping[str, Any]]) -> float:
    return max(
        (
            traffic.seconds(b["started_ns"] - a["started_ns"])
            for a, b in itertools.pairwise(rows)
        ),
        default=0,
    )


def proof(
    folder: Path, events: Sequence[Mapping[str, Any]], spec: Spec, zero: int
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
            entries: dict[str, Any] = {
                mac: {"expected_port": port, "steps": {}, "changes": []}
                for mac, port in spec.ports
            }
            previous: Mapping[str, Any] | None = None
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
                for entry in entries.values():
                    entry["steps"][name] = {
                        "moves": 0,
                        "missing": 0,
                        "unexpected": 0,
                        "last_port": None,
                    }
                for row in samples:
                    if not row["started_ns"] <= row["done_ns"] <= stopped["epoch_ns"]:
                        msg = f"{device}: host sample timestamps are inconsistent"
                        raise ValueError(msg)
                    for mac in spec.macs:
                        port = routeros.host_entry(row["raw"], spec.bridge, mac)
                        if port is None:
                            missing[mac].append(
                                traffic.seconds(row["started_ns"] - first)
                            )
                        if mac in entries:
                            _placement(entries[mac], row, port, name, zero, previous)
                    if spec.ingress:
                        previous = row
            details[device] = {
                "samples_per_step": counts,
                "missing_samples_s": missing,
                "max_sample_interval_s": _longest(rows),
            }
            if entries:
                details[device]["entries"] = entries
                problems.extend(
                    f"{device} learned {mac} away from {entry['expected_port']}"
                    for mac, entry in entries.items()
                    if any(step["unexpected"] for step in entry["steps"].values())
                )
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


def _placement(
    entry: dict[str, Any],
    row: Mapping[str, Any],
    port: str | None,
    step: str,
    zero: int,
    previous: Mapping[str, Any] | None,
) -> None:
    """Count proven placements and moves between successive observed ports."""
    window = entry["steps"][step]
    window["last_port"] = port
    window["missing"] += port is None
    window["unexpected"] += port is not None and port != entry["expected_port"]
    changes = entry["changes"]
    if changes and changes[-1]["port"] == port:
        return
    if changes and changes[-1]["port"] is not None and port is not None:
        window["moves"] += 1
    change = {"step": step, "port": port, **_read_times(row, zero)}
    if previous is not None:
        change.update(
            previous_start_s=traffic.seconds(previous["started_ns"] - zero),
            previous_done_s=traffic.seconds(previous["done_ns"] - zero),
        )
    changes.append(change)


def _read_times(row: Mapping[str, Any], zero: int) -> dict[str, float]:
    return {
        "time_s": traffic.seconds(row["started_ns"] - zero),
        "done_s": traffic.seconds(row["done_ns"] - zero),
    }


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


def vrrp_changes(
    folder: Path, events: Sequence[Mapping[str, Any]], spec: VrrpSpec, zero: int
) -> dict[str, Any]:
    """Time the first read of each role and any interruption to role readings."""
    details: dict[str, Any] = {}
    result: dict[str, Any] = {
        "interval_s": spec.interval_s,
        "interface": spec.interface,
        "devices": details,
    }
    try:
        for device in spec.devices:
            rows = _rows(folder, events, spec, device)
            states = _states(rows, lambda raw: routeros.vrrp_role(raw, spec.interface))
            changes = []
            last = None
            for row, (kind, value) in zip(rows, states, strict=True):
                key = _key(kind, value)
                if key != last:
                    changes.append(
                        {
                            **_read_times(row, zero),
                            "detail": value if kind == "read" else f"{kind}: {value}",
                        }
                    )
                last = key
            details[device] = {**_summary(rows, states), "changes": changes}
    except (OSError, KeyError, TypeError, ValueError) as error:
        return {**result, "reason": str(error)}
    return result


def windows(events: Sequence[Mapping[str, Any]]) -> list[tuple[str, int, int | None]]:
    """The quiet window and each step, as name, start and end in epoch ns.

    The quiet window ends where the first step starts; a step ends where
    the next one starts, and the last one at the end of the steps. An end
    is None when the run stopped before it.
    """
    starts = [(e["step"], e["epoch_ns"]) for e in events if e["name"] == "step_start"]
    end = next((e["epoch_ns"] for e in events if e["name"] == "steps_end"), None)
    found: list[tuple[str, int, int | None]] = []
    quiet = next((e for e in events if e["name"] == "quiet_checked"), None)
    if quiet is not None and not quiet["problems"]:
        found.append((QUIET, quiet["start_ns"], starts[0][1] if starts else end))
    found += [
        (name, lower, starts[n + 1][1] if n + 1 < len(starts) else end)
        for n, (name, lower) in enumerate(starts)
    ]
    return found


def _session(
    samples: Sequence[tuple[int, str, str, Any]],
    lower: int,
    upper: int | None,
    back: Mapping[str, float | None] | None,
    zero: int,
) -> dict[str, Any]:
    """What the watched switches reported between an action and the end of its step.

    `back` gives each stream's end of its longest outage in the step, None
    for a stream without an outage, or is None when traffic was not judged.
    """
    inside = [s for s in samples if lower <= s[0] and (upper is None or s[0] < upper)]
    other = next(
        (s for s in inside if s[2] == "read" and s[3]["mlag-state"] != "connected"),
        None,
    )
    unreachable = next((s for s in inside if s[2] == UNREACHABLE), None)
    last = {device: (kind, value) for _, device, kind, value in inside}
    times = [t for t in (back or {}).values() if t is not None]
    first_s = traffic.seconds(other[0] - zero) if other else None
    return {
        "other_state": None
        if other is None
        else {"time_s": first_s, "device": other[1], "state": other[3]["mlag-state"]},
        "unreachable": None
        if unreachable is None
        else {
            "time_s": traffic.seconds(unreachable[0] - zero),
            "device": unreachable[1],
        },
        "back_s": back,
        "before_back": None
        if back is None
        else first_s is not None and (not times or first_s < max(times)),
        "connected_at_end": bool(last)
        and all(
            kind == "read" and value["mlag-state"] == "connected"
            for kind, value in last.values()
        ),
        "last": {
            device: value["mlag-state"] if kind == "read" else kind
            for device, (kind, value) in last.items()
        },
    }


def mlag_changes(
    folder: Path,
    events: Sequence[Mapping[str, Any]],
    spec: MlagSpec,
    zero: int,
    actions: Mapping[str, Mapping[str, float | None] | None],
) -> dict[str, Any]:
    """Each switch's MLAG state at its first sample and each change, and its port counts.

    Times are seconds from `zero` to the start of the sample. Per window,
    each interface's tx and rx packets; per step in `actions`, what the
    switches reported after the action, against the time traffic came back.
    """
    details: dict[str, Any] = {}
    result: dict[str, Any] = {"interval_s": spec.interval_s, "devices": details}
    try:
        spans = windows(events)
        samples: list[tuple[int, str, str, Any]] = []
        for device in spec.devices:
            rows = _rows(folder, events, spec, device)
            states = _states(rows, lambda raw: routeros.mlag_fields(raw, spec.bridge))
            changes = []
            last: Any = None
            for row, (kind, value) in zip(rows, states, strict=True):
                samples.append((row["started_ns"], device, kind, value))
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
            readable = [
                (row["started_ns"], ports)
                for row, (kind, ports) in zip(
                    rows, _states(rows, routeros.interface_packets), strict=True
                )
                if kind == "read"
            ]
            details[device] = {
                **_summary(rows, states),
                "changes": changes,
                "windows": {
                    name: _deltas(readable, lower, upper, zero)
                    for name, lower, upper in spans
                },
            }
        samples.sort(key=lambda s: s[0])
        result["after_actions"] = {
            name: _session(samples, lower, upper, actions[name], zero)
            for name, lower, upper in spans
            if name in actions
        }
    except (OSError, KeyError, TypeError, ValueError) as error:
        return {**result, "reason": str(error)}
    return result


def mlag_rejoin(
    folder: Path,
    events: Sequence[Mapping[str, Any]],
    spec: MlagSpec,
    device: str,
    start_ns: int,
    end_ns: int,
    zero: int,
) -> dict[str, Any]:
    """Bound a sampled non-connected to connected transition by the read intervals."""
    result: dict[str, Any] = {"after_s": None, "by_s": None}
    try:
        disconnected: int | None = None
        first_connected: int | None = None
        for row in _rows(folder, events, spec, device):
            started, done = row["started_ns"], row["done_ns"]
            if not start_ns <= started <= done < end_ns:
                continue
            try:
                state = routeros.mlag(row["raw"], spec.bridge)["state"]
            except ValueError:
                continue
            if state != "connected":
                disconnected = started
            elif disconnected is not None:
                return {
                    "after_s": traffic.seconds(disconnected - zero),
                    "by_s": traffic.seconds(done - zero),
                }
            elif first_connected is None:
                first_connected = done
        if first_connected is not None:
            result["first_connected_by_s"] = traffic.seconds(first_connected - zero)
        result["reason"] = (
            "The watch did not read connected after a non-connected state."
            if disconnected is not None
            else "The watch did not read a non-connected state during the reboot."
        )
    except (OSError, KeyError, TypeError, ValueError) as error:
        result["reason"] = str(error)
    return result


def _word(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value)


def _window(seen_ns: int, row: Mapping[str, Any], zero: int) -> str:
    """The bounds of a change, rounded outward to the millisecond."""
    lower = (seen_ns - zero) // 1_000_000
    upper = -(-(row["done_ns"] - zero) // 1_000_000)
    return f"; between {lower / 1000:.3f} and {upper / 1000:.3f} s"


def _member_changes(
    rows: Sequence[Mapping[str, Any]],
    states: Sequence[tuple[str, Any]],
    bond: str,
    zero: int,
) -> list[dict[str, Any]]:
    """The first value of each member field and every later change, per member.

    A change ends with its bounds, rounded outward to the millisecond: after
    the start of the last sample that saw the old value, and by the end of the
    sample that saw the new one, as a read can take most of a short interval.
    A bond state change counts from the sample before; a member change from
    the last sample that read that member, so a failed read in between widens
    the window. A member's first value has no bounds.
    """
    changes: list[dict[str, Any]] = []
    last: Any = ("read", None)
    previous: dict[str, dict[str, Any]] = {}
    seen: dict[str, int] = {}
    for n, (row, (kind, value)) in enumerate(zip(rows, states, strict=True)):
        time_s = traffic.seconds(row["started_ns"] - zero)
        bounds = "" if n == 0 else _window(rows[n - 1]["started_ns"], row, zero)
        if kind != "read":
            if _key(kind, value) != last:
                changes.append(
                    {
                        "time_s": time_s,
                        "member": bond,
                        "detail": f"{kind}: {value}{bounds}",
                    }
                )
            last = _key(kind, value)
            continue
        if last[0] != "read":
            changes.append(
                {"time_s": time_s, "member": bond, "detail": f"read again{bounds}"}
            )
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
                window = "" if before is None else _window(seen[member], row, zero)
                changes.append(
                    {
                        "time_s": time_s,
                        "member": member,
                        "detail": ", ".join(parts) + window,
                    }
                )
            previous[member] = fields
            seen[member] = row["started_ns"]
    return changes


def _deltas(
    readable: Sequence[tuple[int, dict[str, Any]]],
    lower: int,
    upper: int | None,
    zero: int,
) -> dict[str, Any]:
    """Each interface's tx and rx packets from the sample nearest a window's start to its last.

    The first sample is the last one started at or before the window began,
    or else its first; the last is the last started before `upper`. The
    count adds the increase between each two readable samples, and a counter
    that went back, as after a reboot, counts from zero.
    """
    inside = [r for r in readable if upper is None or r[0] < upper]
    before = [r for r in inside if r[0] <= lower]
    after = [r for r in inside if r[0] > lower]
    if not after:
        return {}
    span = before[-1:] + after
    found = {}
    for name in span[-1][1]:
        counts: dict[str, int | None] = {}
        for counter in COUNTERS:
            values = [sample[1].get(name, {}).get(counter) for sample in span]
            counts[counter] = (
                None
                if None in values
                else sum(b - a if b >= a else b for a, b in itertools.pairwise(values))
            )
        found[name] = {
            "from_s": traffic.seconds(span[0][0] - zero),
            "to_s": traffic.seconds(span[-1][0] - zero),
            **counts,
        }
    return found


def bond_changes(
    folder: Path, events: Sequence[Mapping[str, Any]], spec: BondSpec, zero: int
) -> dict[str, Any]:
    """Member changes per host and, per window, each member's tx and rx packets."""
    details: dict[str, Any] = {}
    result: dict[str, Any] = {"interval_s": spec.interval_s, "devices": details}
    try:
        spans = windows(events)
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
                "windows": {
                    name: _deltas(readable, lower, upper, zero)
                    for name, lower, upper in spans
                },
            }
    except (OSError, KeyError, TypeError, ValueError) as error:
        return {**result, "reason": str(error)}
    return result
