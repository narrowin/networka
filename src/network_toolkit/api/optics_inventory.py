# SPDX-License-Identifier: Apache-2.0
"""Assemble the optics inventory from supported Networka replies."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

import yaml

from network_toolkit.api.optics_evidence import (
    Evidence,
    Reply,
    load_evidence,
    load_metadata,
    part_key,
)
from network_toolkit.api.optics_models import (
    SCHEMA_VERSION,
    Application,
    Cage,
    Classification,
    ClassificationClaim,
    CollectionIssue,
    CounterSample,
    DeviceResult,
    Endpoint,
    Flags,
    Gap,
    Identity,
    Interface,
    InterfaceSample,
    Measurement,
    Medium,
    Metadata,
    Occupancy,
    OpticsInventory,
    PhySample,
    PublishedLimit,
    Source,
)
from network_toolkit.api.optics_readers import (
    PortReading,
    is_routeros_inventory,
    read_ports,
    routeros_cages,
)
from network_toolkit.common.versions import cumulus_version
from network_toolkit.exceptions import NetworkToolkitError

Reading = tuple[Reply, PortReading]
_ID_FIELDS = {
    "maker": "vendor_name",
    "part": "part_number",
    "serial": "serial_number",
    "identifier": "identifier_raw",
    "connector": "connector_reported",
    "revision": "revision",
    "wavelength_nm": "wavelength_nm",
}
_DOM_FIELDS = {
    "temperature_c": ("temperature", "degC"),
    "voltage_v": ("voltage", "V"),
    "tx_bias_ma": ("tx_bias", "mA"),
}
_ID_KEY = ("vendor_name", "part_number", "serial_number")
_EMPTY_ID = {"", "n/a", "na", "none", "unknown", "--", "-"}
_ASSEMBLY_MEDIA: dict[str, Medium] = {
    "optical_transceiver": "fiber",
    "active_optical_cable": "fiber",
    "passive_copper_cable": "copper",
    "active_copper_cable": "copper",
    "twisted_pair_transceiver": "copper",
}


@dataclass
class Device:
    platform: str = "unknown"
    os_version: str | None = None
    measured: bool = False


@dataclass
class Fitting:
    first: str
    last: str
    identity: dict[str, Any] = field(default_factory=dict)
    identities: list[Identity] = field(default_factory=list)
    applications: list[Application] = field(default_factory=list)
    claims: list[ClassificationClaim] = field(default_factory=list)


def _readings(
    evidence: Evidence,
) -> tuple[dict[Endpoint, list[Reading]], dict[str, Device]]:
    maps: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for reply in evidence.replies:
        if is_routeros_inventory(reply.command):
            try:
                for port, cage in routeros_cages(reply.command, reply.output).items():
                    maps[reply.device][port].add(cage)
            except ValueError:
                # The reader records the issue with the original source below.
                continue
    mappings = {
        device: {
            port: next(iter(cages)) for port, cages in ports.items() if len(cages) == 1
        }
        for device, ports in maps.items()
    }
    devices = {name: Device() for name in evidence.device_sources}
    cages: dict[Endpoint, list[Reading]] = defaultdict(list)
    for reply in sorted(evidence.replies, key=lambda item: _order(evidence, item)):
        device = devices[reply.device]
        try:
            _device_details(reply, device)
            mapping = mappings.get(reply.device, {})
            readings = read_ports(reply.command, reply.output, routeros_mapping=mapping)
        except (ValueError, TypeError, AttributeError, yaml.YAMLError) as error:
            evidence.issues.append(
                CollectionIssue(
                    device=reply.device, source=reply.source, error=str(error)
                )
            )
            continue
        device.measured |= readings is not None
        for reading in readings or ():
            cages[reply.device, reading.cage or reading.port].append((reply, reading))
    return cages, devices


def _device_details(reply: Reply, device: Device) -> None:
    if "/interface/ethernet/" in reply.command or "/system/resource/" in reply.command:
        device.platform = "mikrotik_routeros"
        if reply.command == ":put [/system/resource/get version]":
            device.os_version = reply.output.strip().split(" (", 1)[0]
        elif reply.command == "/system/resource/print":
            if version := re.search(r"^\s*version:\s+(\S+)", reply.output, re.M):
                device.os_version = version[1]
    elif reply.command.startswith(
        ("nv ", "net ", "ip ", "ethtool ", "cat /etc/os-release")
    ):
        device.platform = "cumulus_linux"
        if reply.command == "cat /etc/os-release":
            try:
                device.os_version = cumulus_version(reply.output)
            except ValueError:
                if version := re.search(
                    r'^VERSION_ID=["\']?(\d+(?:\.\d+)+)', reply.output, re.M
                ):
                    device.os_version = version[1]


def _order(evidence: Evidence, reply: Reply) -> tuple[bool, datetime | None, int]:
    source = evidence.sources[reply.source]
    return (
        source.collected_at is not None,
        source.collected_at,
        int(reply.source.split("-")[-1]),
    )


def _identity(reading: PortReading) -> dict[str, Any]:
    identity = {
        name: value
        for native, name in _ID_FIELDS.items()
        if isinstance(value := reading.module.get(native), (str, int, float))
        and str(value).strip().casefold() not in _EMPTY_ID
    }
    return {**identity, **reading.identity}


def _conflicts(active: dict[str, Any], new: dict[str, Any]) -> bool:
    return any(
        str(active[key]).strip().casefold() != str(new[key]).strip().casefold()
        for key in _ID_KEY
        if active.get(key) and new.get(key)
    )


def _record_fitting(
    fitting: Fitting, reply: Reply, reading: PortReading, identity: dict[str, Any]
) -> None:
    if identity:
        fitting.last = reply.source
        fitting.identity.update(identity)
        fitting.identities.append(
            Identity.model_validate({**identity, "sources": [reply.source]})
        )
    for application in reading.applications:
        item = Application.model_validate({**application, "sources": [reply.source]})
        if item not in fitting.applications:
            fitting.applications.append(item)
        fitting.claims.append(
            ClassificationClaim.model_validate(
                {
                    "standard": item.name,
                    "medium": reading.medium or "unknown",
                    "assembly_type": reading.assembly_type or "unknown",
                    "basis": "standard_decode"
                    if item.raw and item.raw.get("table")
                    else "device_field",
                    "sources": [reply.source],
                }
            )
        )
    if reading.medium or reading.assembly_type:
        fitting.claims.append(
            ClassificationClaim.model_validate(
                {
                    "medium": reading.medium or "unknown",
                    "assembly_type": reading.assembly_type or "unknown",
                    "basis": "device_field",
                    "sources": [reply.source],
                }
            )
        )


def _citation(evidence: Evidence, locator: str, *, catalog: bool = False) -> str:
    key = f"citation-{sha256(locator.encode()).hexdigest()[:20]}"
    evidence.sources.setdefault(
        key,
        Source(
            kind="catalog" if catalog else "specification",
            locator=locator,
            time_basis="specification",
        ),
    )
    return key


def _occupancy(
    index: int, fitting: Fitting, metadata: Metadata, evidence: Evidence
) -> Occupancy:
    claims = list(fitting.claims)
    applications = list(fitting.applications)
    published = []
    maker = fitting.identity.get("vendor_name")
    part = fitting.identity.get("part_number")
    if isinstance(maker, str) and isinstance(part, str):
        match = part_key(maker, part)
        for entry in metadata.parts:
            if part_key(entry.maker, entry.part) == match:
                sources = [_citation(evidence, entry.source, catalog=True)]
                claims.append(
                    ClassificationClaim(
                        assembly_type=entry.assembly_type,
                        medium=entry.medium
                        if entry.medium != "unknown"
                        else _ASSEMBLY_MEDIA.get(entry.assembly_type, "unknown"),
                        standard=entry.standard,
                        basis="part_specification",
                        sources=sources,
                    )
                )
                if entry.standard:
                    applications.append(
                        Application(
                            name=entry.standard,
                            state="catalog_supported",
                            sources=sources,
                        )
                    )
        for limit in metadata.receiver_limits:
            if part_key(limit.maker, limit.part) == match:
                published.append(
                    PublishedLimit(
                        value=limit.sensitivity_dbm,
                        sources=[_citation(evidence, limit.source)],
                        **limit.model_dump(exclude={"sensitivity_dbm", "source"}),
                    )
                )
    classification = _classify(claims, fitting.first)
    identity = (
        Identity.model_validate(
            {
                **fitting.identity,
                "sources": list(
                    dict.fromkeys(item.sources[0] for item in fitting.identities)
                ),
            }
        )
        if fitting.identity
        else None
    )
    return Occupancy(
        id=index,
        first_source=fitting.first,
        last_source=fitting.last,
        identity=identity,
        identity_samples=fitting.identities,
        classification=classification,
        applications=applications,
        published_limits=published,
    )


def _classify(claims: list[ClassificationClaim], first: str) -> Classification:
    catalog = [claim for claim in claims if claim.basis == "part_specification"]
    fields: dict[str, Any] = {}
    conflict = False
    for name in ("assembly_type", "medium", "standard"):
        all_values = {getattr(claim, name) for claim in claims} - {"unknown", None}
        preferred = {getattr(claim, name) for claim in catalog} - {"unknown", None}
        candidates = preferred or all_values
        if len(candidates) == 1:
            fields[name] = next(iter(candidates))
        # Several advertised media standards can coexist on one module.
        conflict |= len(preferred) > 1 or (
            len(all_values) > 1 and (name == "medium" or bool(preferred))
        )
    dominant = next(
        (
            basis
            for basis in ("part_specification", "standard_decode", "device_field")
            if any(claim.basis == basis for claim in claims)
        ),
        "insufficient_evidence",
    )
    return Classification.model_validate(
        {
            **fields,
            "status": "conflicting"
            if conflict
            else ("resolved" if fields else "unknown"),
            "basis": dominant,
            "sources": sorted({source for claim in claims for source in claim.sources})
            or [first],
            "claims": claims,
        }
    )


def _interface(reading: PortReading, source: str) -> dict[str, Any]:
    result = dict(reading.interface)
    if reading.carrier is not None:
        result["carrier"] = reading.carrier
    return {
        "name": reading.port,
        "sources": [source],
        **result,
        "counter_eligible": bool(
            reading.counters
            or reading.carrier is not None
            or reading.interface.get("speed_bps")
        ),
    }


def _counters(
    reply: Reply, reading: PortReading, occupancy: int | None
) -> list[CounterSample]:
    samples = []
    for key, value in sorted(reading.counters.items()):
        layer = reading.counter_layers.get(key, reading.counter_layer)
        unit = reading.counter_units.get(key, "events")
        direction = (
            key.replace("_", "-").partition("-")[0]
            if not key.startswith("tx-rx-")
            else "unknown"
        )
        if key.startswith(("HwIfIn", "SoftIn")):
            direction = "rx"
        elif key.startswith(("HwIfOut", "SoftOut")):
            direction = "tx"
        elif key.startswith(("driver-rx-", "driver-tx-")):
            direction = key.split("-", 2)[1]
        lane, queue = reading.counter_lanes.get(key), reading.counter_queues.get(key)
        discontinuity = (
            json.dumps(reading.counter_identity) if reading.counter_identity else None
        )
        samples.append(
            CounterSample.model_validate(
                {
                    "name": key,
                    "native_name": reading.counter_names.get(key, key),
                    "interface": reading.port,
                    "direction": direction if direction in ("rx", "tx") else "unknown",
                    "value": list(value) if isinstance(value, tuple) else value,
                    "unit": unit,
                    "layer": layer,
                    "lane": lane,
                    "queue": queue,
                    "scope": (
                        "lane"
                        if lane
                        else "queue"
                        if queue
                        else "unassigned"
                        if isinstance(value, tuple)
                        else "interface"
                    ),
                    "source": reply.source,
                    "series": reply.command,
                    "discontinuity_id": discontinuity,
                    "occupancy": occupancy,
                }
            )
        )
    return samples


def _measurements(
    reply: Reply, reading: PortReading, occupancy: int | None
) -> list[Measurement]:
    samples = list(reading.measurements)
    provided = {sample["name"] for sample in samples}
    for key, (name, unit) in _DOM_FIELDS.items():
        if key in reading.module and name not in provided:
            samples.append(
                {
                    "name": name,
                    "unit": unit,
                    "scope": "module",
                    "value": reading.module[key],
                }
            )
    for power in reading.power:
        scope = "media_lane" if power.lane else "unassigned"
        samples.append(
            {
                "name": f"{power.direction}_power",
                "value": power.dbm,
                "unit": "dBm",
                "scope": scope,
                "lane": power.lane,
                "power_basis": power.basis,
                **{key.replace("-", "_"): limit for key, limit in power.limits.items()},
            }
        )
    return [
        Measurement.model_validate(
            {
                **sample,
                "source": reply.source,
                "interface": reading.port,
                "occupancy": occupancy,
            }
        )
        for sample in samples
    ]


def _flags(reply: Reply, reading: PortReading, occupancy: int | None) -> list[Flags]:
    flags = list(reading.flags)
    if not flags:
        module = {
            name: reading.module[key]
            for key, name in (("rx_loss", "rx_los"), ("tx_fault", "tx_fault"))
            if key in reading.module
        }
        if module:
            flags.append({"scope": "module", "semantics": "current", **module})
    return [
        Flags.model_validate(
            {
                **flag,
                "source": reply.source,
                "interface": reading.port,
                "occupancy": occupancy,
            }
        )
        for flag in flags
    ]


def _presence(reading: PortReading, identity: dict[str, Any]) -> bool | None:
    present = reading.module.get("present")
    if isinstance(present, bool):
        return present
    if any(identity.get(key) for key in _ID_KEY) or reading.power:
        return True
    return None


def _assemble_cage(
    endpoint: Endpoint,
    readings: list[Reading],
    device: Device,
    metadata: Metadata,
    evidence: Evidence,
) -> Cage:
    device_name, cage_name = endpoint
    interfaces: dict[str, dict[str, Any]] = {}
    interface_samples: list[InterfaceSample] = []
    fitted: list[Fitting] = []
    measurements: list[Measurement] = []
    counters: list[CounterSample] = []
    flags: list[Flags] = []
    phy: list[PhySample] = []
    gaps: dict[tuple[str, str], Gap] = {}
    occupancy = None
    presence: bool | None = None
    presence_source = None
    for reply, reading in readings:
        identity = _identity(reading)
        present = _presence(reading, identity)
        if present is not None:
            presence, presence_source = present, reply.source
        if present is False:
            occupancy = None
        elif present is True and (
            occupancy is None or _conflicts(fitted[occupancy].identity, identity)
        ):
            occupancy = len(fitted)
            fitted.append(Fitting(reply.source, reply.source))
        if occupancy is not None:
            _record_fitting(fitted[occupancy], reply, reading, identity)
        state = _interface(reading, reply.source)
        fields = interfaces.setdefault(
            reading.port, {"sources": [], "counter_eligible": False}
        )
        sources = fields["sources"] + state.pop("sources")
        eligible = fields["counter_eligible"] or state["counter_eligible"]
        fields.update(state, sources=sources, counter_eligible=eligible)
        interface_samples.append(
            InterfaceSample.model_validate(
                {
                    **state,
                    "sources": [reply.source],
                    "source": reply.source,
                    "occupancy": occupancy,
                }
            )
        )
        measurements.extend(_measurements(reply, reading, occupancy))
        counter_occupancy = occupancy
        if occupancy is not None and not evidence.sources[reply.source].at_or_after(
            evidence.sources[fitted[occupancy].first]
        ):
            counter_occupancy = None
        counters.extend(_counters(reply, reading, counter_occupancy))
        flags.extend(_flags(reply, reading, occupancy))
        if reading.phy is not None:
            phy.append(
                PhySample(
                    source=reply.source,
                    interface=reading.port,
                    occupancy=occupancy,
                    values=reading.phy,
                )
            )
        for gap in reading.gaps:
            key = (gap["field"], gap["reason"])
            gaps[key] = Gap(**gap, source=reply.source)
    occupancies = [
        _occupancy(index, item, metadata, evidence) for index, item in enumerate(fitted)
    ]
    for sample in measurements:
        if sample.name not in ("rx_power", "tx_power"):
            continue
        classification = (
            occupancies[sample.occupancy].classification
            if sample.occupancy is not None
            else None
        )
        sample.applicability = (
            "inapplicable"
            if classification and classification.excludes_optical_power
            else "applicable"
            if classification and classification.medium == "fiber"
            else "unverified"
        )
    current = occupancies[occupancy] if occupancy is not None else None
    if presence is None:
        gaps["presence", "no_module_state"] = Gap(
            field="presence", reason="no_module_state"
        )
    if current and not current.classification.standard:
        gaps["classification.standard", "not_reported_or_unresolved"] = Gap(
            field="classification.standard",
            reason="not_reported_or_unresolved",
        )
    if current and not any(
        sample.occupancy == occupancy and sample.name in ("rx_power", "tx_power")
        for sample in measurements
    ):
        gaps["optical_power", "unavailable"] = Gap(
            field="optical_power", reason="unavailable"
        )
    provisional = any(field == "cage" for field, _ in gaps) or not any(
        reading.cage for _, reading in readings
    )
    if provisional and not any(field == "cage" for field, _ in gaps):
        gaps["cage", "mapping_unavailable"] = Gap(
            field="cage", reason="mapping_unavailable"
        )
    if any(
        fields.get("breakout_mode") == "split" and not fields.get("media_lanes")
        for fields in interfaces.values()
    ):
        gaps["interfaces.media_lanes", "mapping_unavailable"] = Gap(
            field="interfaces.media_lanes",
            reason="mapping_unavailable",
        )
    if current and not any(
        fields.get("fec_configured") for fields in interfaces.values()
    ):
        gaps["interfaces.fec_configured", "not_reported"] = Gap(
            field="interfaces.fec_configured",
            reason="not_reported",
        )
    return Cage(
        device=device_name,
        platform=device.platform,
        os_version=device.os_version,
        cage=cage_name,
        mapping="as-reported" if provisional else "physical",
        presence="present"
        if presence
        else "absent"
        if presence is False
        else "unknown",
        presence_source=presence_source,
        active_occupancy=occupancy,
        identity=current.identity if current else None,
        classification=current.classification if current else None,
        interfaces=[
            Interface.model_validate(item) for _, item in sorted(interfaces.items())
        ],
        interface_samples=interface_samples,
        occupancies=occupancies,
        measurements=measurements,
        flags=flags,
        counter_samples=counters,
        phy_samples=phy,
        gaps=list(gaps.values()),
    )


def _device_results(
    devices: dict[str, Device], evidence: Evidence
) -> list[DeviceResult]:
    errors: dict[str, list[str]] = defaultdict(list)
    for issue in evidence.issues:
        errors[issue.device].append(issue.error)
    return [
        DeviceResult(
            device=name,
            platform=device.platform,
            os_version=device.os_version,
            status=("partial" if errors[name] else "responded")
            if device.measured
            else ("failed" if errors[name] else "unmeasured"),
            sources=evidence.device_sources[name],
            reason="; ".join(dict.fromkeys(errors[name])) or None,
        )
        for name, device in sorted(devices.items())
    ]


def build_optics_inventory(
    paths: list[Path],
    *,
    metadata_path: Path | None = None,
    metadata: Metadata | None = None,
) -> OpticsInventory:
    """Read optic state and counters from saved replies into the versioned inventory."""
    try:
        if metadata is not None and metadata_path is not None:
            msg = "supply parsed metadata or a metadata path"
            raise ValueError(msg)
        if metadata is None:
            metadata = load_metadata(metadata_path)
        evidence = load_evidence(paths, metadata)
        recorded_outcome = bool(evidence.issues or evidence.targets)
        readings, devices = _readings(evidence)
        if not recorded_outcome and not any(
            device.measured for device in devices.values()
        ):
            if evidence.issues:
                issue = evidence.issues[0]
                msg = f"{evidence.sources[issue.source].locator}: {issue.error}"
                raise ValueError(msg)
            msg = "no supported Ethernet or transceiver replies or explicit device failures"
            raise ValueError(msg)
        cages = [
            _assemble_cage(key, items, devices[key[0]], metadata, evidence)
            for key, items in sorted(readings.items())
        ]
        identifier = sha256(
            json.dumps(
                {
                    "replies": [
                        (reply.device, reply.command, reply.output)
                        for reply in evidence.replies
                    ],
                    "sources": [
                        source.model_dump(mode="json", exclude={"locator"})
                        for source in evidence.sources.values()
                    ],
                    "issues": [issue.model_dump() for issue in evidence.issues],
                    "aliases": metadata.aliases,
                    "parts": [part.model_dump() for part in metadata.parts],
                    "limits": [
                        limit.model_dump() for limit in metadata.receiver_limits
                    ],
                },
                sort_keys=True,
            ).encode()
        ).hexdigest()
        denominator = (
            len(evidence.targets)
            if (
                evidence.targets
                and not evidence.scope_incomplete
                and devices.keys() <= evidence.targets
            )
            else None
        )
        return OpticsInventory(
            schema_version=SCHEMA_VERSION,
            collection_id=f"sha256:{identifier}",
            sources=evidence.sources,
            device_results=_device_results(devices, evidence),
            cages=cages,
            target_count=denominator,
            issues=evidence.issues,
        )
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise NetworkToolkitError(str(error)) from error
