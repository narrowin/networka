# SPDX-License-Identifier: Apache-2.0
"""Report optical link findings from a stored Networka optics inventory."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from network_toolkit.api.optics_comparison import compare_inventories
from network_toolkit.api.optics_evidence import load_metadata, part_key
from network_toolkit.api.optics_finding_comparison import compare_findings
from network_toolkit.api.optics_findings import (
    endpoint_findings,
    finding_order,
    priority_rank,
)
from network_toolkit.api.optics_intervals import counter_intervals
from network_toolkit.api.optics_inventory import build_optics_inventory
from network_toolkit.api.optics_models import (
    Cage,
    CounterSample,
    Endpoint,
    Link,
    Measurement,
    Metadata,
    OpticsInventory,
    PublishedLimit,
    Source,
)
from network_toolkit.exceptions import NetworkToolkitError
from network_toolkit.intent import load_json

_LIMIT_KEYS = ("low_alarm", "low_warning", "high_warning", "high_alarm")


def _validate_inventory(data: Any, path: Path) -> OpticsInventory:
    try:
        return OpticsInventory.model_validate(data)
    except ValidationError as error:
        msg = f"{path}: {error}"
        raise ValueError(msg) from error


def _inventory_input(paths: list[Path]) -> OpticsInventory | None:
    for path in paths:
        if path.suffix != ".json" or path.is_dir():
            continue
        data = load_json(path.read_text(encoding="utf-8"))
        if path.name != "inventory.json" and not (
            isinstance(data, dict) and ({"schema_version", "cages"} & data.keys())
        ):
            continue
        if len(paths) != 1:
            msg = "supply one inventory.json or saved replies, without combining input modes"
            raise ValueError(msg)
        return _validate_inventory(data, path)
    return None


def _timestamp(source: Source) -> datetime:
    return source.collected_at or datetime.min.replace(tzinfo=UTC)


def _module(
    cage: Cage, flags: list[dict[str, Any]], diagnostics: list[dict[str, Any]]
) -> dict[str, Any]:
    identity = cage.identity
    module: dict[str, Any] = {
        "present": None if cage.presence == "unknown" else cage.presence == "present",
    }
    if identity:
        module.update(
            maker=identity.vendor_name,
            part=identity.part_number,
            serial=identity.serial_number,
            identifier=identity.identifier_raw,
            form_factor=identity.form_factor,
            connector=identity.connector_reported,
            revision=identity.revision,
            wavelength_nm=identity.wavelength_nm,
        )
    for name, legacy in (
        ("temperature", "temperature_c"),
        ("voltage", "voltage_v"),
        ("tx_bias", "tx_bias_ma"),
    ):
        readings = [
            item["value"]
            for item in diagnostics
            if item["name"] == name and item.get("lane") is None
        ]
        if readings:
            module[legacy] = readings[-1]
    if flags:
        module["flags"] = flags
        for flag_name, legacy in (("rx_los", "rx_loss"), ("tx_fault", "tx_fault")):
            values = [flag["value"] for flag in flags if flag["name"] == flag_name]
            if values:
                module[legacy] = any(values)
    return module


def _published(
    cage: Cage, metadata: Metadata, inventory: OpticsInventory
) -> list[tuple[PublishedLimit, str]]:
    current = next(
        (item for item in cage.occupancies if item.id == cage.active_occupancy), None
    )
    if current is None or current.identity is None:
        return []
    identity = current.identity
    if not identity.vendor_name or not identity.part_number:
        return []
    key = part_key(identity.vendor_name, identity.part_number)
    limits = [
        (item, inventory.sources[item.sources[0]].locator)
        for item in current.published_limits
        if part_key(item.maker, item.part) == key
    ]
    for entry in metadata.receiver_limits:
        if part_key(entry.maker, entry.part) == key:
            limit = PublishedLimit(
                value=entry.sensitivity_dbm,
                sources=[],
                **entry.model_dump(exclude={"source", "sensitivity_dbm"}),
            )
            # Explicit reporting metadata can supply or update the exact part's limit.
            return [(limit, entry.source)]
    return limits


def _power(
    sample: Measurement,
    cage: Cage,
    inventory: OpticsInventory,
    published: list[tuple[PublishedLimit, str]],
) -> dict[str, Any]:
    source = inventory.sources[sample.source]
    direction = sample.name[:2]
    limits: dict[str, float] = {}
    details: dict[str, Any] = {}
    classification = next(
        (
            item.classification
            for item in cage.occupancies
            if item.id == sample.occupancy
        ),
        None,
    )
    inapplicable = sample.applicability == "inapplicable" or (
        classification is not None and classification.excludes_optical_power
    )
    if not inapplicable:
        for field in _LIMIT_KEYS:
            if (value := getattr(sample, field)) is not None:
                key = field.replace("_", "-")
                limits[key] = value
                details[key] = {
                    "kind": key,
                    "value": value,
                    "unit": "dBm",
                    "basis": sample.power_basis,
                    "source": source.reference(),
                    "device_threshold": True,
                }
        if direction == "rx" and not limits:
            if limit := _receiver_limit(sample, cage, inventory.sources, published):
                limits[limit["kind"]] = limit["value"]
                details[limit["kind"]] = limit
    crossings = [
        name
        for name, threshold in limits.items()
        if (
            sample.value > threshold
            if name.startswith("high-")
            else sample.value < threshold
        )
    ]
    low = limits.get(
        "low-warning", limits.get("receiver-sensitivity", limits.get("low-alarm"))
    )
    selected: dict[str, Any] = next(iter(details.values()), {})
    selected_source = selected.get("source")
    return {
        "lane": sample.lane,
        "direction": direction,
        "dbm": sample.value,
        "unit": "dBm",
        "power_basis": sample.power_basis,
        "interface": sample.interface,
        "applicability": "inapplicable"
        if inapplicable
        else (sample.applicability or "unverified"),
        "limits_dbm": limits,
        "limit_details": details,
        "crossings": crossings,
        "low_margin_db": round(sample.value - low, 3) if low is not None else None,
        "threshold_source": source.command
        if isinstance(selected_source, dict)
        else selected_source,
        "evidence": source.reference(),
    }


def _receiver_limit(
    sample: Measurement,
    cage: Cage,
    sources: dict[str, Source],
    published: list[tuple[PublishedLimit, str]],
) -> dict[str, Any] | None:
    if not published:
        return None
    source = sources[sample.source]
    speed_samples = [
        port
        for port in cage.interface_samples
        if port.name == sample.interface
        and port.occupancy == sample.occupancy
        and port.speed_bps is not None
        and (
            port.source == sample.source
            or (
                source.collected_at is not None
                and sources[port.source].collected_at is not None
                and sources[port.source].time_basis == source.time_basis
                and _timestamp(sources[port.source]) <= source.collected_at
            )
        )
    ]
    rate = max(
        speed_samples, key=lambda item: _timestamp(sources[item.source]), default=None
    )
    current = next(item for item in cage.occupancies if item.id == sample.occupancy)
    selected: set[str] = {
        app.name for app in current.applications if app.state == "selected"
    }
    for limit, citation in published:
        if limit.basis != (sample.power_basis or "unspecified"):
            continue
        if limit.rate_bps is not None and (
            rate is None or rate.speed_bps != limit.rate_bps
        ):
            continue
        if limit.lane_scope is not None and limit.lane_scope != sample.lane:
            continue
        if limit.application is not None and limit.application not in selected:
            continue
        if limit.test_conditions:
            continue
        return {
            **limit.model_dump(mode="json", exclude={"sources"}, exclude_none=True),
            "source": citation,
            "device_threshold": False,
            "reading_time_basis": source.time_basis,
            "rate_evidence": sources[rate.source].reference()
            if rate and limit.rate_bps
            else None,
        }
    return None


def _sample_port(
    cage: Cage,
    logical: list[str],
    by_lane: dict[str, set[str]],
    interface: str,
    lane: str | None,
) -> str:
    members = by_lane.get(lane, set()) if lane else set()
    if len(members) == 1:
        return next(iter(members))
    if lane is None and interface in logical:
        return interface
    if len(logical) == 1:
        return logical[0]
    return cage.cage


def _flags_by_port(
    cage: Cage,
    sources: dict[str, Source],
    logical: list[str],
    by_lane: dict[str, set[str]],
    *,
    reject_conflicts: bool = False,
) -> dict[str, list[dict[str, Any]]]:
    latest: dict[
        tuple[str, str | None, str, str, str], tuple[datetime, dict[str, Any]]
    ] = {}
    conflicts: set[tuple[str, str | None, str, str, str]] = set()
    for flag in sorted(cage.flags, key=lambda item: _timestamp(sources[item.source])):
        if flag.occupancy != cage.active_occupancy:
            continue
        port = _sample_port(cage, logical, by_lane, flag.interface, flag.lane)
        for name in ("rx_los", "tx_fault", "tx_los", "tx_disable"):
            if (value := getattr(flag, name)) is not None:
                key = (port, flag.lane, flag.scope, flag.semantics, name)
                source = sources[flag.source]
                at = _timestamp(source)
                previous = latest.get(key)
                if reject_conflicts and previous is not None:
                    if previous[0] != at:
                        conflicts.discard(key)
                    elif previous[1]["value"] != value:
                        conflicts.add(key)
                latest[key] = (
                    at,
                    {
                        "name": name,
                        "value": value,
                        "lane": flag.lane,
                        "scope": flag.scope,
                        "semantics": flag.semantics,
                        "evidence": source.reference(),
                    },
                )
    flags: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for stored_key, (_, payload) in latest.items():
        if stored_key not in conflicts:
            flags[stored_key[0]].append(payload)
    return flags


def _power_views(
    cage: Cage,
    inventory: OpticsInventory,
    metadata: Metadata,
    logical: list[str],
    by_lane: dict[str, set[str]],
    *,
    reject_conflicts: bool = False,
) -> dict[str, list[dict[str, Any]]]:
    powers: dict[tuple[str, str | None, str], Measurement] = {}
    conflicts: set[tuple[str, str | None, str]] = set()
    for sample in cage.measurements:
        if sample.name not in ("tx_power", "rx_power") or sample.unit != "dBm":
            continue
        if sample.occupancy != cage.active_occupancy:
            continue
        port = _sample_port(cage, logical, by_lane, sample.interface, sample.lane)
        key = (port, sample.lane, sample.name)
        previous = powers.get(key)
        at = _timestamp(inventory.sources[sample.source])
        old_at = _timestamp(inventory.sources[previous.source]) if previous else None
        if old_at is None or at > old_at:
            conflicts.discard(key)
            powers[key] = sample
        elif at == old_at:
            if (
                reject_conflicts
                and previous
                and (
                    previous.model_dump(exclude={"source"})
                    != sample.model_dump(exclude={"source"})
                )
            ):
                conflicts.add(key)
            powers[key] = sample
    published = _published(cage, metadata, inventory)
    by_port: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for key, sample in sorted(
        powers.items(),
        key=lambda item: (item[0][0], item[0][1] or "", item[0][2]),
    ):
        if key not in conflicts:
            by_port[key[0]].append(_power(sample, cage, inventory, published))
    return by_port


def _views(
    inventory: OpticsInventory,
    metadata: Metadata,
    *,
    reject_conflicts: bool = False,
) -> dict[Endpoint, dict[str, Any]]:
    views: dict[Endpoint, dict[str, Any]] = {}
    mapped_lanes: dict[Endpoint, set[str]] = defaultdict(set)
    for link in metadata.links:
        for index, (original, port) in enumerate(link.endpoints):
            name = metadata.aliases.get(original, original)
            mapped_lanes[name, port].update(pair[index] for pair in link.lanes)
    for cage in inventory.cages:
        device = metadata.aliases.get(cage.device, cage.device)
        sources = inventory.sources
        occupancy_starts = {
            item.id: sources[item.first_source] for item in cage.occupancies
        }
        logical = [
            port.name
            for port in cage.interfaces
            if port.counter_eligible
            or port.media_lanes
            or mapped_lanes.get((device, port.name))
        ]
        by_lane: dict[str, set[str]] = defaultdict(set)
        for interface in cage.interfaces:
            for lane in set(interface.media_lanes or ()) | mapped_lanes.get(
                (device, interface.name), set()
            ):
                by_lane[lane].add(interface.name)
        powers = _power_views(
            cage,
            inventory,
            metadata,
            logical,
            by_lane,
            reject_conflicts=reject_conflicts,
        )
        faults = _flags_by_port(
            cage, sources, logical, by_lane, reject_conflicts=reject_conflicts
        )
        clear_times = {
            measurement.source: measurement.value
            for measurement in cage.measurements
            if measurement.name == "time-since-last-clear"
        }
        counters: dict[str, list[CounterSample]] = defaultdict(list)
        for counter in cage.counter_samples:
            counters[counter.interface].append(counter)
        for port in sorted(set(logical) | {cage.cage} | powers.keys() | faults.keys()):
            if (
                port == cage.cage
                and logical
                and port not in logical
                and port not in powers
                and port not in faults
            ):
                continue
            states = [
                state
                for state in cage.interface_samples
                if state.name == port and state.carrier is not None
            ]
            intervals = counter_intervals(
                counters[port], sources, clear_times, occupancy_starts
            )
            carrier_by_locator = {
                sources[state.source].locator: state.carrier for state in states
            }
            for interval in intervals:
                interval["carrier_dropped"] = (
                    carrier_by_locator.get(interval["before"]["source"]) is True
                    and carrier_by_locator.get(interval["after"]["source"]) is False
                )
            phy = [sample for sample in cage.phy_samples if sample.interface == port]
            phy_commands = {sources[item.source].command for item in phy}
            state = states[-1] if states else None
            if reject_conflicts and states:
                latest_state = max(
                    states, key=lambda row: _timestamp(sources[row.source])
                )
                at = _timestamp(sources[latest_state.source])
                state = (
                    latest_state
                    if all(
                        row.carrier == latest_state.carrier
                        or _timestamp(sources[row.source]) != at
                        for row in states
                    )
                    else None
                )
            present = next(
                (item for item in cage.interfaces if item.name == port), None
            )
            diagnostics = [
                {
                    **sample.model_dump(exclude_none=True, exclude={"source"}),
                    "evidence": sources[sample.source].reference(),
                }
                for sample in cage.measurements
                if sample.occupancy == cage.active_occupancy
                and sample.name not in ("rx_power", "tx_power")
                and _sample_port(
                    cage,
                    logical,
                    by_lane,
                    sample.interface,
                    sample.lane if sample.scope == "media_lane" else None,
                )
                == port
            ]
            module = _module(cage, faults[port], diagnostics)
            if present and present.fec_active:
                module["fec"] = present.fec_active
            view = {
                "device": device,
                "port": port,
                "cage": cage.cage,
                "scope": "interface" if port in logical else "cage",
                "carrier": state.carrier if state else None,
                "carrier_evidence": sources[state.source].reference()
                if state
                else None,
                "admin_state": present.admin_state if present else None,
                "speed_bps": present.speed_bps if present else None,
                "cage_members": logical,
                "module": module,
                "diagnostics": diagnostics,
                "media_lanes": present.media_lanes if present else None,
                "module_evidence": sources[cage.identity.sources[-1]].reference()
                if cage.identity
                else None,
                "classification": cage.classification.model_dump(exclude_none=True)
                if cage.classification
                else None,
                "power": powers[port],
                "intervals": [
                    item for item in intervals if item["series"] not in phy_commands
                ],
                "phy_intervals": [
                    item for item in intervals if item["series"] in phy_commands
                ],
                "counter_sources": len({counter.source for counter in counters[port]}),
                "current_occupancy": cage.active_occupancy,
            }
            if phy:
                view.update(
                    phy=phy[-1].values, phy_evidence=sources[phy[-1].source].reference()
                )
            if (device, port) in views:
                msg = f"multiple inventory records map to {device}/{port}; rebuild with the report aliases"
                raise ValueError(msg)
            views[device, port] = view
    return views


def _directional_power(ends: list[dict[str, Any]], link: Link) -> list[dict[str, Any]]:
    directions = []
    for index, (sender, receiver) in enumerate((ends, ends[::-1])):
        pairs: list[tuple[str | None, str | None]] = [
            (pair[index], pair[1 - index]) for pair in link.lanes
        ]
        if not pairs:
            tx_lanes, rx_lanes = sender.get("media_lanes"), receiver.get("media_lanes")
            pairs = (
                [(tx_lanes[0], rx_lanes[0])]
                if tx_lanes and rx_lanes and len(tx_lanes) == len(rx_lanes) == 1
                else [(None, None)]
            )
        for tx_lane, rx_lane in pairs:
            readings = []
            for end, lane, direction in (
                (sender, tx_lane, "tx"),
                (receiver, rx_lane, "rx"),
            ):
                matches = [
                    power
                    for power in end.get("power", [])
                    if power["direction"] == direction
                    and power["lane"] == lane
                    and power["power_basis"] == "average"
                    and power["applicability"] != "inapplicable"
                ]
                if len(matches) == 1:
                    readings.append(matches[0])
            if len(readings) == 2:
                tx, rx = readings
                at_tx, at_rx = tx["evidence"]["at"], rx["evidence"]["at"]
                directions.append(
                    {
                        "from": [sender["device"], sender["port"]],
                        "to": [receiver["device"], receiver["port"]],
                        "tx_lane": tx_lane,
                        "rx_lane": rx_lane,
                        "tx_dbm": tx["dbm"],
                        "rx_dbm": rx["dbm"],
                        "difference_db": round(tx["dbm"] - rx["dbm"], 3),
                        "simultaneous": (
                            at_tx == at_rx
                            and tx["evidence"]["time_basis"] == "recorded"
                            and rx["evidence"]["time_basis"] == "recorded"
                        )
                        if at_tx and at_rx
                        else None,
                        "evidence": [tx["evidence"], rx["evidence"]],
                        "mapping_source": link.source,
                    }
                )
    return directions


def _links(
    views: dict[Endpoint, dict[str, Any]],
    metadata: Metadata,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    links = []
    all_findings = []

    def add(endpoints: list[Endpoint], mapping: Link | None = None) -> None:
        ends = []
        expected = mapping.expected_up if mapping else None
        findings = []
        for device, port in endpoints:
            end = views.get((device, port)) or {
                "device": device,
                "port": port,
                "scope": "missing",
                "carrier": None,
                "module": {},
                "intervals": [],
            }
            selected = endpoint_findings(end, expected_up=expected)
            findings.extend(selected)
            ends.append({**end, "findings": [item["reason"] for item in selected]})
        all_findings.extend(findings)
        links.append(
            {
                "rank": min(
                    (priority_rank(finding["priority"]) for finding in findings),
                    default=9,
                ),
                "expected_up": expected,
                "endpoints": ends,
                "directional_power": _directional_power(ends, mapping)
                if mapping
                else [],
            }
        )

    mapped: set[Endpoint] = set()
    for link in metadata.links:
        pair = [
            (metadata.aliases.get(device, device), port)
            for device, port in link.endpoints
        ]
        if len(set(pair)) != 2 or mapped.intersection(pair):
            msg = f"duplicate endpoint in link mapping: {link.endpoints}"
            raise ValueError(msg)
        if any(
            len({lane[side] for lane in link.lanes}) != len(link.lanes)
            for side in (0, 1)
        ):
            msg = f"duplicate lane in link mapping: {link.endpoints}"
            raise ValueError(msg)
        add(pair, link)
        mapped.update(pair)
    for endpoint in sorted(views.keys() - mapped):
        add([endpoint])
    return (
        sorted(
            links,
            key=lambda item: (
                item["rank"],
                [(end["device"], end["port"]) for end in item["endpoints"]],
            ),
        ),
        sorted(all_findings, key=finding_order),
    )


def _coverage(
    inventory: OpticsInventory,
    views: dict[Endpoint, dict[str, Any]],
    links: list[dict[str, Any]],
) -> dict[str, Any]:
    interfaces = [port for port in views.values() if port["scope"] == "interface"]
    counters = [
        port for port in interfaces if port["intervals"] or port["counter_sources"]
    ]
    reasons: dict[str, int] = defaultdict(int)
    for port in interfaces:
        if not port["intervals"]:
            label = (
                "missing-or-untimed-interval"
                if port["counter_sources"]
                else "no-counter-sample"
            )
        else:
            label = port["intervals"][0]["status"]
        reasons[label] += 1
    powers = [power for port in views.values() for power in port["power"]]
    optical = {}
    for direction in ("rx", "tx"):
        raw = [power for power in powers if power["direction"] == direction]
        applicable = [
            power for power in raw if power["applicability"] != "inapplicable"
        ]
        optical[direction] = {
            "reported": len(raw),
            "eligible": len(applicable),
            "with_applicable_limit": sum(
                bool(power["limit_details"]) for power in applicable
            ),
            "inapplicable_medium": len(raw) - len(applicable),
        }
    devices = inventory.device_results
    return {
        "devices": {
            "targets": inventory.target_count,
            "measured": sum(
                item.status in ("responded", "partial") for item in devices
            ),
            "partial": sum(item.status == "partial" for item in devices),
            "failed": sum(item.status == "failed" for item in devices),
            "unmeasured": sum(item.status == "unmeasured" for item in devices),
        },
        "interfaces": len(interfaces),
        "cages": len(inventory.cages),
        "counter_intervals": {
            "eligible_interfaces": len(interfaces),
            "interfaces_with_samples": len(counters),
            "latest_comparable_interfaces": reasons.get("comparable", 0),
            "latest_status_counts": dict(sorted(reasons.items())),
        },
        "phy_intervals": {
            "interfaces_with_intervals": sum(
                bool(port["phy_intervals"]) for port in interfaces
            ),
            "latest_comparable_interfaces": sum(
                bool(
                    port["phy_intervals"]
                    and port["phy_intervals"][0]["status"] == "comparable"
                )
                for port in interfaces
            ),
        },
        "optical_power": optical,
        "mapped_links": sum(len(link["endpoints"]) == 2 for link in links),
        "unpaired_endpoints": sum(len(link["endpoints"]) == 1 for link in links),
    }


def reported_port_speed(cage: dict[str, Any]) -> tuple[bool, tuple[int | None, ...]]:
    """Return rates for the installed module, retaining explicitly split port members."""
    occupancy = cage.get("active_occupancy")
    if occupancy is None:
        return False, ()
    speeds: dict[str, int] = {}
    speed_sources: dict[str, str | None] = {}
    split_ports = set()
    samples = [
        sample
        for sample in cage["interface_samples"]
        if sample.get("occupancy") == occupancy
    ]
    if not cage["interface_samples"] and len(cage["occupancies"]) == 1:
        samples = cage["interfaces"]
    for sample in samples:
        name = sample["name"]
        if sample.get("breakout_mode") == "split" and name != cage["cage"]:
            split_ports.add(name)
        if sample.get("carrier") is False:
            speeds.pop(name, None)
        elif sample.get("speed_bps") is not None:
            speeds[name] = sample["speed_bps"]
            speed_sources[name] = sample.get("source")
    if not split_ports:
        # A lane name by itself is also used for unsplit cages.
        active_lanes = {
            port["host_lanes"][0]: port["name"]
            for port in cage["interfaces"]
            if len(port.get("host_lanes", ())) == 1 and port["name"] in speeds
        }
        observations = {speed_sources[name] for name in active_lanes.values()}
        if (
            len(active_lanes) > 1
            and len(observations) == 1
            and None not in observations
        ):
            split_ports.update(active_lanes.values())
    if split_ports:
        rates = (speeds.get(port) for port in split_ports)
        return True, tuple(sorted(rates, key=lambda rate: (rate is None, rate or 0)))
    return False, tuple(sorted(set(speeds.values())))


def _port_counts(counts: Counter[str | None], field: str) -> list[dict[str, Any]]:
    return [
        {field: value, "occupied_ports": count}
        for value, count in sorted(
            counts.items(), key=lambda item: (item[0] is None, -item[1], item[0] or "")
        )
    ]


def _fleet_summary(installed: list[dict[str, Any]]) -> dict[str, Any]:
    ports = [cage for cage in installed if cage["mapping"] == "physical"]
    vendors: dict[str, dict[str, Any]] = {}
    parts = set()
    speed_forms: dict[tuple[bool, tuple[int | None, ...]], Counter[str | None]] = (
        defaultdict(Counter)
    )
    forms: Counter[str | None] = Counter()
    standards: Counter[str | None] = Counter()
    assemblies: Counter[str | None] = Counter()
    connectors: Counter[str | None] = Counter()
    conflicts = 0
    for cage in ports:
        identity = cage.get("identity") or {}
        classification = cage.get("classification") or {}
        form = identity.get("form_factor")
        forms[form] += 1
        speed_forms[reported_port_speed(cage)][form] += 1
        standards[classification.get("standard")] += 1
        assembly = classification.get("assembly_type")
        assemblies[None if assembly == "unknown" else assembly] += 1
        connectors[identity.get("connector_reported")] += 1
        conflicts += classification.get("status") == "conflicting"
        name = (identity.get("vendor_name") or "").strip()
        key = name.casefold()
        row = vendors.setdefault(key, {"vendor": name or None, "occupied_ports": 0})
        row["occupied_ports"] += 1
        if name and (part := identity.get("part_number")):
            parts.add(part_key(name, part))
    return {
        "occupied_ports": len(ports),
        "devices": len({cage["device"] for cage in ports}),
        "unmapped_records": len(installed) - len(ports),
        "vendors": len(vendors.keys() - {""}),
        "vendor_parts": len(parts),
        "by_speed": [
            {
                "breakout": breakout,
                "rates_bps": list(rates),
                "occupied_ports": counts.total(),
                "by_form_factor": _port_counts(counts, "form_factor"),
            }
            for (breakout, rates), counts in sorted(
                speed_forms.items(),
                key=lambda item: (
                    not item[0][1] or item[0][1][0] is None,
                    tuple(-1 if rate is None else rate for rate in item[0][1]),
                    item[0][0],
                ),
            )
        ],
        "by_form_factor": _port_counts(forms, "form_factor"),
        "by_standard": _port_counts(standards, "standard"),
        "by_assembly": _port_counts(assemblies, "assembly_type"),
        "by_connector": _port_counts(connectors, "connector"),
        "conflicting_media_ports": conflicts,
        "by_vendor": sorted(
            vendors.values(),
            key=lambda row: (-row["occupied_ports"], (row["vendor"] or "").casefold()),
        ),
    }


def build_optics_report(
    paths: list[Path], *, metadata_path: Path | None = None
) -> dict[str, Any]:
    """Report from one versioned inventory or build it from the supplied replies."""
    try:
        metadata = load_metadata(metadata_path)
        inventory = _inventory_input(paths)
        if inventory is None:
            inventory = build_optics_inventory(paths, metadata=metadata)
        views = _views(inventory, metadata)
        links, findings = _links(views, metadata)
        installed = [
            cage.model_dump(mode="json", exclude_none=True)
            for cage in inventory.cages
            if cage.presence == "present"
        ]
        return {
            "collection_id": inventory.collection_id,
            "inventory_schema_version": inventory.schema_version,
            "inventory": {
                "summary": _fleet_summary(installed),
                "cages": installed,
                **inventory.model_dump(
                    mode="json", include={"sources"}, exclude_none=True
                ),
            },
            "links": links,
            "findings": findings,
            "coverage": _coverage(inventory, views, links),
            "issues": [
                {
                    "device": issue.device,
                    "error": issue.error,
                    **inventory.sources[issue.source].reference(),
                }
                for issue in inventory.issues
            ],
        }
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise NetworkToolkitError(str(error)) from error


def build_optics_comparison(
    paths: list[Path], *, metadata_path: Path | None = None
) -> dict[str, Any]:
    """Report changes between two versioned inventories, in capture order."""
    try:
        if len(paths) != 2 or any(
            path.suffix != ".json" or not path.is_file() for path in paths
        ):
            msg = "--compare requires two saved optics inventory JSON files, earlier then later"
            raise ValueError(msg)
        earlier, later = paths
        if earlier.samefile(later):
            msg = "--compare requires two different inventories"
            raise ValueError(msg)
        before = _validate_inventory(
            load_json(earlier.read_text(encoding="utf-8")), earlier
        )
        after = _validate_inventory(load_json(later.read_text(encoding="utf-8")), later)
        metadata = load_metadata(metadata_path)
        comparison = compare_inventories(before, after, metadata.aliases)
        before_views = _views(before, metadata, reject_conflicts=True)
        after_views = _views(after, metadata, reject_conflicts=True)
        _, before_findings = _links(before_views, metadata)
        _, after_findings = _links(after_views, metadata)
        findings = compare_findings(
            before_views, after_views, before_findings, after_findings, comparison
        )
        comparison["findings"] = findings
        comparison["coverage"]["findings"] = dict(
            sorted(Counter(row["status"] for row in findings).items())
        )
        return {"comparison": comparison}
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise NetworkToolkitError(str(error)) from error
