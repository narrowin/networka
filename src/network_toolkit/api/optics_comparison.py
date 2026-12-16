# SPDX-License-Identifier: Apache-2.0
"""Compare module state and compatible metrics across two saved inventories."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from network_toolkit.api.optics_findings import counter_category
from network_toolkit.api.optics_intervals import (
    counter_cleared,
    counter_delta,
    counter_key,
)
from network_toolkit.api.optics_models import (
    Cage,
    CounterSample,
    DeviceResult,
    Endpoint,
    Measurement,
    OpticsInventory,
    Source,
)

_METRIC_NAMES = {"rx_power", "tx_power"}
_MIN_TIME = datetime.min.replace(tzinfo=UTC)
_UNKNOWN_IDENTITY = {
    "",
    "-",
    "--",
    "n/a",
    "none",
    "not available",
    "not reported",
    "unknown",
    "unspecified",
}


def _reading_time(source: Source | None) -> datetime | None:
    if (
        source is not None
        and source.collected_at is not None
        and source.kind == "device_reply"
        and source.time_basis
        in (
            "recorded",
            "batch-marker",
            "file-write",
        )
    ):
        return source.collected_at.astimezone(UTC)
    return None


def _window(
    inventory: OpticsInventory,
) -> tuple[dict[str, Any], datetime | None, datetime | None]:
    times = [
        at for source in inventory.sources.values() if (at := _reading_time(source))
    ]
    first, last = min(times, default=None), max(times, default=None)
    return (
        {
            "collection_id": inventory.collection_id,
            "first_at": first.isoformat() if first is not None else None,
            "last_at": last.isoformat() if last is not None else None,
        },
        first,
        last,
    )


@dataclass
class _Capture:
    sources: dict[str, Source]
    devices: dict[str, DeviceResult]
    ports: dict[Endpoint, Cage]
    targets: int | None

    @classmethod
    def from_inventory(
        cls, inventory: OpticsInventory, aliases: dict[str, str]
    ) -> _Capture:
        devices: dict[str, DeviceResult] = {}
        names: dict[str, str] = {}
        for device in inventory.device_results:
            key = aliases.get(device.device, device.device)
            if key in devices:
                msg = "device aliases collapse distinct records in one optics inventory"
                raise ValueError(msg)
            devices[key] = device
            names[key] = device.device
        ports: dict[Endpoint, Cage] = {}
        for cage in inventory.cages:
            key = aliases.get(cage.device, cage.device)
            if (
                names.setdefault(key, cage.device) != cage.device
                or (key, cage.cage) in ports
            ):
                msg = "device aliases collapse distinct port records in one optics inventory"
                raise ValueError(msg)
            ports[key, cage.cage] = cage
        return cls(inventory.sources, devices, ports, inventory.target_count)

    def device_coverage(self) -> dict[str, int | None]:
        counts = Counter(device.status for device in self.devices.values())
        return {
            "targets": self.targets,
            "measured": counts["responded"] + counts["partial"],
            "partial": counts["partial"],
            "failed": counts["failed"],
            "unmeasured": counts["unmeasured"],
        }

    def missing_port(self, device: str, period: str) -> str:
        result = self.devices.get(device)
        if result is None:
            return f"{period.capitalize()} inventory has no record of this device."
        if result.status in ("failed", "unmeasured"):
            return f"{period.capitalize()} inventory records this device as {result.status}."
        return f"{period.capitalize()} readings omit this physical port."


def _identity(cage: Cage) -> dict[str, str] | None:
    identity = cage.identity
    if identity is None:
        return None
    fields = {}
    for name in ("vendor_name", "part_number", "serial_number"):
        value = getattr(identity, name)
        if value is not None and value.strip().casefold() not in _UNKNOWN_IDENTITY:
            fields[name] = value
    return fields or None


def _module_state(
    cage: Cage | None, source: Source | None, inventory_sources: dict[str, Source]
) -> dict[str, Any] | None:
    if cage is None:
        return None
    return {
        "presence": cage.presence,
        "mapping": cage.mapping,
        "identity": _identity(cage),
        "evidence": source.reference() if source is not None else None,
        "identity_evidence": [
            inventory_sources[key].reference()
            for key in (cage.identity.sources if cage.identity else ())
        ],
    }


def _measurement_order(
    left: Source | None, right: Source | None, *, require_same_basis: bool = True
) -> tuple[float | None, str | None]:
    start, end = _reading_time(left), _reading_time(right)
    if left is None or right is None or start is None or end is None:
        return None, "A dated reading is missing on one or both sides."
    elapsed = (end - start).total_seconds()
    if elapsed <= 0:
        return None, "Reading times do not establish a later observation."
    if require_same_basis and left.time_basis != right.time_basis:
        return None, "The time bases of the two readings differ."
    return elapsed, None


def _module_status(
    key: Endpoint,
    before: _Capture,
    after: _Capture,
    left: Cage | None,
    right: Cage | None,
    left_source: Source | None,
    right_source: Source | None,
) -> tuple[str, str]:
    if left is None:
        return "unavailable", before.missing_port(key[0], "earlier")
    if right is None:
        return "unavailable", after.missing_port(key[0], "later")
    if left.mapping != "physical" or right.mapping != "physical":
        return (
            "unavailable",
            "The physical port was unconfirmed in one or both readings.",
        )
    if left.platform != right.platform:
        return "unavailable", "The recorded device platforms differ."
    if left.presence == "unknown" or right.presence == "unknown":
        return "unavailable", "Module presence was unknown in one or both readings."
    if error := _measurement_order(left_source, right_source, require_same_basis=False)[
        1
    ]:
        return "unavailable", error
    if left.presence == right.presence == "absent":
        return "unchanged", "Both readings confirmed an empty port."
    if left.presence == "absent":
        return "installed", "The port was empty and now has a module."
    if right.presence == "absent":
        return "removed", "The port held a module and is now empty."
    old_identity, new_identity = _identity(left), _identity(right)
    if old_identity is None or new_identity is None:
        return "unavailable", "Module identity was missing on one or both sides."
    old_identity = {k: v.strip().casefold() for k, v in old_identity.items()}
    new_identity = {k: v.strip().casefold() for k, v in new_identity.items()}
    old_serial, new_serial = (
        old_identity.get("serial_number"),
        new_identity.get("serial_number"),
    )
    if old_serial and new_serial and old_serial != new_serial:
        return (
            "replaced",
            "The installed modules have different reported serial numbers.",
        )
    old_part, new_part = (
        old_identity.get("part_number"),
        new_identity.get("part_number"),
    )
    if (
        not (old_serial and new_serial)
        and old_part
        and new_part
        and old_part != new_part
    ):
        return "replaced", "The installed modules have different reported part numbers."
    if old_identity == new_identity and len(old_identity) == 3:
        return "unchanged", "Vendor, part number and serial number agree."
    if (
        old_serial
        and old_serial == new_serial
        and any(
            old_identity[field] != new_identity[field]
            for field in old_identity.keys() & new_identity.keys()
        )
    ):
        return (
            "unavailable",
            "The reported serial matches, while the recorded vendor or part differs.",
        )
    return (
        "unavailable",
        "The readings do not establish compatible vendor, part and serial identities.",
    )


def _module_row(key: Endpoint, before: _Capture, after: _Capture) -> dict[str, Any]:
    left, right = before.ports.get(key), after.ports.get(key)
    left_source = before.sources.get(left.presence_source or "") if left else None
    right_source = after.sources.get(right.presence_source or "") if right else None
    status, reason = _module_status(
        key, before, after, left, right, left_source, right_source
    )
    return {
        "device": key[0],
        "port": key[1],
        "status": status,
        "reason": reason,
        "before": _module_state(left, left_source, before.sources),
        "after": _module_state(right, right_source, after.sources),
    }


@dataclass
class _Latest[T: Measurement | CounterSample]:
    sample: T
    source: Source
    conflict: bool = False

    @property
    def time(self) -> datetime:
        return _reading_time(self.source) or _MIN_TIME

    def equals(self, other: T) -> bool:
        return self.sample.model_dump(exclude={"source"}) == other.model_dump(
            exclude={"source"}
        )


def _latest[T: Measurement | CounterSample, K](
    samples: Iterable[T], key: Callable[[T], K], sources: dict[str, Source]
) -> dict[K, _Latest[T]]:
    latest: dict[K, _Latest[T]] = {}
    for sample in samples:
        name = key(sample)
        reading = _Latest(sample, sources[sample.source])
        current = latest.get(name)
        if current is None or current.time < reading.time:
            latest[name] = reading
        elif current.time == reading.time and not current.equals(sample):
            current.conflict = True
    return latest


def _occupancy_source(cage: Cage | None, sources: dict[str, Source]) -> Source | None:
    if cage is not None and cage.active_occupancy is not None:
        for occupancy in cage.occupancies:
            if occupancy.id == cage.active_occupancy:
                return sources[occupancy.first_source]
    return None


def _active_reading(
    reading: _Latest[Measurement] | _Latest[CounterSample],
    cage: Cage | None,
    start: Source | None,
) -> bool:
    sample = reading.sample
    return (
        cage is not None
        and cage.active_occupancy is not None
        and sample.occupancy == cage.active_occupancy
        and start is not None
        and reading.source.at_or_after(start)
        and (not isinstance(sample, CounterSample) or not sample.occupancy_inferred)
    )


@dataclass
class _PortPair:
    key: Endpoint
    before: _Capture
    after: _Capture
    same_module: bool

    @property
    def left(self) -> Cage | None:
        return self.before.ports.get(self.key)

    @property
    def right(self) -> Cage | None:
        return self.after.ports.get(self.key)

    def metric_order(
        self,
        left: _Latest[Measurement] | _Latest[CounterSample] | None,
        right: _Latest[Measurement] | _Latest[CounterSample] | None,
        first: Source | None,
        second: Source | None,
    ) -> tuple[float | None, str | None]:
        if left is None or right is None:
            return None, "This reading is missing on one side."
        seconds, reason = _measurement_order(left.source, right.source)
        if reason is not None:
            return seconds, reason
        if not self.same_module:
            return (
                seconds,
                "The readings do not establish continuity of the installed module.",
            )
        if left.conflict or right.conflict:
            return seconds, "The latest readings with the same time disagree."
        if not _active_reading(left, self.left, first) or not _active_reading(
            right, self.right, second
        ):
            return (
                seconds,
                "One or both samples cannot be assigned to the installed module.",
            )
        return seconds, None

    def values(
        self,
        left: _Latest[Measurement] | _Latest[CounterSample] | None,
        right: _Latest[Measurement] | _Latest[CounterSample] | None,
        unit: str,
        seconds: float | None,
        delta: float | int | list[int] | None,
        reason: str | None,
    ) -> dict[str, Any]:
        return {
            "device": self.key[0],
            "port": self.key[1],
            "status": "comparable" if reason is None else "unavailable",
            "reason": reason,
            "before": left.sample.value if left is not None else None,
            "after": right.sample.value if right is not None else None,
            "delta": delta,
            "unit": unit,
            "elapsed_seconds": seconds,
            "before_evidence": left.source.reference() if left is not None else None,
            "after_evidence": right.source.reference() if right is not None else None,
        }


def _active_samples[T: Measurement | CounterSample](
    samples: list[T], cage: Cage
) -> Iterable[T]:
    return (
        sample
        for sample in samples
        if sample.occupancy is None or sample.occupancy == cage.active_occupancy
    )


def _power_key(sample: Measurement) -> tuple[str, str, str, str]:
    # A media channel belongs to the cage. Unassigned readings keep their reported interface.
    interface = sample.interface if sample.scope == "unassigned" else ""
    return sample.name, sample.scope, sample.lane or "", interface


def _power_samples(cage: Cage | None) -> Iterable[Measurement]:
    if cage is None:
        return ()
    return (
        sample
        for sample in _active_samples(cage.measurements, cage)
        if sample.name in _METRIC_NAMES and sample.unit == "dBm"
    )


def _inapplicable(cage: Cage | None, sample: Measurement) -> bool:
    return sample.applicability == "inapplicable" or (
        cage is not None
        and cage.classification is not None
        and cage.classification.excludes_optical_power
    )


def _power_rows(pair: _PortPair) -> Iterable[dict[str, Any]]:
    before = _latest(_power_samples(pair.left), _power_key, pair.before.sources)
    after = _latest(_power_samples(pair.right), _power_key, pair.after.sources)
    first = _occupancy_source(pair.left, pair.before.sources)
    second = _occupancy_source(pair.right, pair.after.sources)
    for key in sorted(before.keys() | after.keys()):
        left, right = before.get(key), after.get(key)
        current = after[key] if key in after else before[key]
        seconds, reason = pair.metric_order(left, right, first, second)
        delta = None
        if reason is None and left is not None and right is not None:
            if _inapplicable(pair.left, left.sample) or _inapplicable(
                pair.right, right.sample
            ):
                reason = "The module evidence excludes an optical comparison."
            elif (
                left.sample.power_basis in (None, "unspecified")
                or left.sample.power_basis != right.sample.power_basis
            ):
                reason = (
                    "The readings do not establish the same optical measurement basis."
                )
            else:
                delta = round(right.sample.value - left.sample.value, 6)
        yield {
            **pair.values(left, right, "dB", seconds, delta, reason),
            "interface": current.sample.interface,
            "direction": current.sample.name[:2],
            "lane": current.sample.lane,
            "scope": current.sample.scope,
            "basis": current.sample.power_basis,
        }


def _counter_series(sample: CounterSample) -> tuple[str, str, str]:
    return sample.interface, sample.layer, sample.series


def _series_key(sample: CounterSample) -> tuple[Any, ...]:
    # Keep distinct counter sources and layers even when native counter names coincide.
    return sample.layer, sample.series, *counter_key(sample)


@dataclass
class _CounterReadings:
    readings: dict[tuple[Any, ...], _Latest[CounterSample]]
    layouts: dict[tuple[str, tuple[str, str, str]], set[tuple[Any, ...]]]
    clears: dict[tuple[str, str], float]

    @classmethod
    def for_port(
        cls, cage: Cage | None, sources: dict[str, Source]
    ) -> _CounterReadings:
        if cage is None:
            return cls({}, {}, {})
        layout: dict[tuple[str, tuple[str, str, str]], set[tuple[Any, ...]]] = (
            defaultdict(set)
        )
        for sample in _active_samples(cage.counter_samples, cage):
            layout[(sample.source, _counter_series(sample))].add(counter_key(sample))
        return cls(
            _latest(_active_samples(cage.counter_samples, cage), _series_key, sources),
            layout,
            {
                (item.source, item.interface): item.value
                for item in cage.measurements
                if item.name == "time-since-last-clear" and item.unit == "s"
            },
        )


_COUNTER_REASONS = {
    "interface-identity-changed": "The interface continuity identifier changed.",
    "counter-layout-changed": "The counter layout or width changed.",
    "counter-decrease": "The counter decreased and continuity cannot be established.",
}


def _counter_rows(pair: _PortPair) -> Iterable[dict[str, Any]]:
    before = _CounterReadings.for_port(pair.left, pair.before.sources)
    after = _CounterReadings.for_port(pair.right, pair.after.sources)
    first = _occupancy_source(pair.left, pair.before.sources)
    second = _occupancy_source(pair.right, pair.after.sources)
    candidates = []
    discontinuities: dict[tuple[str, str, tuple[str, str, str]], str] = {}
    for key in sorted(before.readings.keys() | after.readings.keys(), key=repr):
        left, right = before.readings.get(key), after.readings.get(key)
        seconds, reason = pair.metric_order(left, right, first, second)
        delta = None
        series_pair = None
        if (
            reason is None
            and left is not None
            and right is not None
            and seconds is not None
        ):
            old, new = left.sample, right.sample
            series = _counter_series(old)
            series_pair = old.source, new.source, series
            old_clear = before.clears.get((old.source, old.interface))
            new_clear = after.clears.get((new.source, new.interface))
            if counter_cleared(old_clear, new_clear, seconds):
                reason = "The device reports a counter clear between readings."
            elif (
                before.layouts[old.source, series] != after.layouts[new.source, series]
            ):
                reason = _COUNTER_REASONS["counter-layout-changed"]
            else:
                status, delta = counter_delta(old, new)
                reason = _COUNTER_REASONS.get(status)
            if reason is not None:
                discontinuities.setdefault(series_pair, reason)
        candidates.append((key, left, right, seconds, reason, delta, series_pair))

    for key, left, right, seconds, reason, delta, series_pair in candidates:
        current = after.readings[key] if key in after.readings else before.readings[key]
        sample = current.sample
        unavailable = (
            discontinuities.get(series_pair, reason)
            if series_pair is not None
            else reason
        )
        yield {
            **pair.values(
                left,
                right,
                sample.unit,
                seconds,
                delta if unavailable is None else None,
                unavailable,
            ),
            "interface": sample.interface,
            "direction": sample.direction,
            "lane": sample.lane,
            "name": sample.name,
            "native_name": sample.native_name,
            "category": counter_category(sample.name),
            "layer": sample.layer,
            "series": sample.series,
            "scope": sample.scope,
            "queue": sample.queue,
        }


def _counts(rows: Iterable[dict[str, Any]]) -> dict[str, int]:
    return dict(sorted(Counter(row["status"] for row in rows).items()))


def compare_inventories(
    before: OpticsInventory, after: OpticsInventory, aliases: dict[str, str]
) -> dict[str, Any]:
    """Compare physical ports in two ordered inventories, keeping incomplete evidence visible."""
    if before.collection_id == after.collection_id:
        msg = "supply two different optics inventories"
        raise ValueError(msg)
    earlier, first_before, last_before = _window(before)
    later, first_after, last_after = _window(after)
    if (
        first_before is not None
        and last_after is not None
        and first_before > last_after
    ):
        msg = "supply the earlier optics inventory first"
        raise ValueError(msg)
    elapsed = None
    if (
        last_before is not None
        and first_after is not None
        and last_after is not None
        and last_before < first_after
    ):
        elapsed = (last_after - last_before).total_seconds()

    left = _Capture.from_inventory(before, aliases)
    right = _Capture.from_inventory(after, aliases)
    ports = sorted(
        {key for key, item in left.ports.items() if item.mapping == "physical"}
        | {key for key, item in right.ports.items() if item.mapping == "physical"}
    )
    modules: list[dict[str, Any]] = []
    powers: list[dict[str, Any]] = []
    counters: list[dict[str, Any]] = []
    for key in ports:
        module = _module_row(key, left, right)
        modules.append(module)
        same_module = (
            module["status"] == "unchanged"
            and module["before"]["presence"] == "present"
        )
        pair = _PortPair(key, left, right, same_module)
        powers.extend(_power_rows(pair))
        counters.extend(_counter_rows(pair))

    return {
        "before": earlier,
        "after": later,
        "elapsed_seconds": elapsed,
        "modules": modules,
        "power": powers,
        "counters": counters,
        "coverage": {
            "before_devices": left.device_coverage(),
            "after_devices": right.device_coverage(),
            "unmapped": {
                label: sum(
                    cage.mapping != "physical" and cage.presence == "present"
                    for cage in capture.ports.values()
                )
                for label, capture in (("before", left), ("after", right))
            },
            "modules": _counts(modules),
            "power": _counts(powers),
            "counters": _counts(counters),
        },
    }
