# SPDX-License-Identifier: Apache-2.0
"""Build a deterministic optics report from saved Networka replies."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from network_toolkit.api.optics_readers import (
    Counter,
    PortReading,
    Power,
    read_ports,
    routeros_ports,
)
from network_toolkit.exceptions import NetworkToolkitError

Endpoint = tuple[str, str]
_TIME = re.compile(
    r"(?:[A-Z][A-Z_0-9]*(?:\s+\d+)?\s+)?"
    r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d))"
)


class Link(BaseModel):
    model_config = ConfigDict(extra="forbid")
    endpoints: tuple[Endpoint, Endpoint]
    expected_up: bool = False


class ReceiverLimit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    maker: str
    part: str
    sensitivity_dbm: FiniteFloat
    source: str


class ReportMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")
    aliases: dict[str, str] = Field(default_factory=dict)
    links: list[Link] = Field(default_factory=list)
    receiver_limits: list[ReceiverLimit] = Field(default_factory=list)


@dataclass(frozen=True)
class Reply:
    device: str
    command: str
    output: str
    source: str
    at: datetime | None

    def reference(self) -> dict[str, str | None]:
        return {
            "source": self.source,
            "command": self.command,
            "at": self.at.isoformat() if self.at is not None else None,
        }


Observation = tuple[Reply, PortReading]


@dataclass
class Cage:
    members: list[str] = field(default_factory=list)
    module: dict[str, Any] = field(default_factory=dict)
    module_evidence: dict[str, str | None] | None = None
    powers: dict[tuple[str | None, str], tuple[Power, Reply]] = field(
        default_factory=dict
    )
    serials: list[tuple[datetime, str]] = field(default_factory=list)

    def update(self, value: PortReading, reply: Reply) -> None:
        if value.module:
            serial = value.module.get("serial")
            previous = self.module.get("serial")
            if (serial and previous and serial != previous) or value.module.get(
                "present"
            ) is False:
                self.module.clear()
                self.powers.clear()
            self.module.update(value.module)
            if "dom" in value.module:
                self.module["dom_evidence"] = reply.reference()
            if value.module.keys() - {"dom"}:
                self.module_evidence = reply.reference()
            if isinstance(serial, str) and serial and reply.at:
                self.serials.append((reply.at, serial))
        for power in value.power:
            self.powers[power.lane, power.direction] = power, reply


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        # Older --store-results records use local, timezone-naive timestamps.
        # Their ordering cannot establish an unambiguous duration.
        return None
    return parsed


def _records(path: Path) -> list[tuple[dict[str, Any], str, datetime | None]]:
    if path.is_dir():
        return [
            entry for child in sorted(path.rglob("*.json")) for entry in _records(child)
        ]
    content = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        record = json.loads(content)
        if not isinstance(record, dict):
            msg = f"{path}: expected a saved Networka result object"
            raise ValueError(msg)
        return [(record, str(path), _timestamp(record.get("timestamp")))]
    records = []
    at = None
    for number, line in enumerate(content.splitlines(), 1):
        if match := _TIME.fullmatch(line.strip()):
            at = _timestamp(match[1])
        elif line.lstrip().startswith("{"):
            source = f"{path}:{number}"
            try:
                record = json.loads(line)
                records.append(
                    (record, source, _timestamp(record.get("timestamp")) or at)
                )
            except ValueError as error:
                msg = f"{source}: {error}"
                raise ValueError(msg) from error
    return records


def _load_replies(
    paths: list[Path], metadata: ReportMetadata
) -> tuple[list[Reply], list[dict[str, str]]]:
    replies, issues = [], []
    for path in paths:
        records = _records(path)
        if not records:
            msg = f"{path}: no saved Networka records"
            raise ValueError(msg)
        for entry, source, at in records:
            device = entry.get("device", entry.get("device_name"))
            if not isinstance(device, str):
                continue
            device = metadata.aliases.get(device, device)
            if entry.get("error") is not None:
                issues.append(
                    {"device": device, "source": source, "error": str(entry["error"])}
                )
                continue
            if entry.get("event") != "result" and "nw_command" not in entry:
                continue
            if "commands_executed" in entry and "results_summary" in entry:
                continue
            command = entry.get("cmd", entry.get("command"))
            output = entry.get("output")
            if not isinstance(command, str) or not isinstance(output, str):
                msg = f"{source}: saved reply requires a command and output"
                raise ValueError(msg)
            replies.append(Reply(device, command, output, source, at))
    return replies, issues


def _observations(
    replies: list[Reply], issues: list[dict[str, str]]
) -> dict[Endpoint, list[Observation]]:
    known: dict[str, set[str]] = defaultdict(set)
    for reply in replies:
        if "/interface/ethernet/print terse" in reply.command:
            known[reply.device].update(routeros_ports(reply.output))
    ports: dict[Endpoint, list[Observation]] = defaultdict(list)
    for reply in replies:
        try:
            readings = read_ports(reply.command, reply.output, known[reply.device])
        except (ValueError, TypeError, AttributeError, yaml.YAMLError) as error:
            issues.append(
                {"device": reply.device, "source": reply.source, "error": str(error)}
            )
            continue
        for reading in readings or ():
            ports[reply.device, reading.port].append((reply, reading))
    return ports


def _intervals(
    observations: list[Observation], cage: Cage | None
) -> list[dict[str, Any]]:
    series: dict[str, dict[datetime, list[Observation]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for reply, reading in observations:
        if reading.counters and reply.at is not None:
            series[reply.command][reply.at].append((reply, reading))
    intervals = []
    serial_history = sorted(cage.serials, reverse=True) if cage else []
    for samples in series.values():
        for start, end in pairwise(sorted(samples)):
            before, first = samples[start][0]
            after, last = samples[end][0]
            common = first.counters.keys() & last.counters.keys()
            values: dict[str, Counter] = {}
            for key in sorted(common):
                left, right = first.counters[key], last.counters[key]
                if isinstance(left, int) and isinstance(right, int):
                    values[key] = right - left
                elif (
                    isinstance(left, tuple)
                    and isinstance(right, tuple)
                    and len(left) == len(right)
                ):
                    values[key] = tuple(b - a for a, b in zip(left, right, strict=True))
            serials = {serial for at, serial in serial_history if start < at <= end}
            if serial := next(
                (serial for at, serial in serial_history if at <= start), None
            ):
                serials.add(serial)
            status = "comparable"
            if any(
                reading != group[0][1]
                for group in (samples[start], samples[end])
                for _, reading in group[1:]
            ):
                status = "conflicting-samples"
            elif first.counter_identity != last.counter_identity:
                status = "interface-identity-changed"
            elif len(serials) > 1:
                status = "module-changed"
            elif any(
                (value if isinstance(value, int) else min(value)) < 0
                for value in values.values()
            ):
                status = "counter-decrease"
            elif not values:
                status = "no-common-counters"
            elapsed = (end - start).total_seconds()
            intervals.append(
                {
                    "before": before.reference(),
                    "after": after.reference(),
                    "before_counts": first.counters,
                    "after_counts": last.counters,
                    "seconds": elapsed,
                    "status": status,
                    "carrier_dropped": first.carrier is True and last.carrier is False,
                    "deltas": values if status == "comparable" else {},
                    "per_second": {
                        key: round(value / elapsed, 6)
                        if isinstance(value, int)
                        else tuple(round(delta / elapsed, 6) for delta in value)
                        for key, value in values.items()
                    }
                    if status == "comparable"
                    else {},
                }
            )
    return sorted(
        intervals,
        key=lambda item: (
            _timestamp(item["after"]["at"]),
            _timestamp(item["before"]["at"]),
            item["after"]["command"],
        ),
        reverse=True,
    )


def _power_report(cage: Cage, metadata: ReportMetadata) -> list[dict[str, Any]]:
    maker = str(cage.module.get("maker", "")).strip().casefold()
    part = str(cage.module.get("part", "")).strip()
    published = next(
        (
            limit
            for limit in metadata.receiver_limits
            if limit.maker.strip().casefold() == maker and limit.part == part
        ),
        None,
    )
    readings = []
    for _, (power, reply) in sorted(
        cage.powers.items(), key=lambda item: (item[0][0] or "", item[0][1])
    ):
        limits = power.limits.copy()
        if published is not None and power.direction == "rx" and not limits:
            limits["receiver-sensitivity"] = published.sensitivity_dbm
        crossings = [
            name
            for name, threshold in limits.items()
            if (
                power.dbm > threshold
                if name.startswith("high-")
                else power.dbm < threshold
            )
        ]
        low = limits.get(
            "low-warning", limits.get("receiver-sensitivity", limits.get("low-alarm"))
        )
        readings.append(
            {
                "lane": power.lane,
                "direction": power.direction,
                "dbm": power.dbm,
                "limits_dbm": limits,
                "crossings": crossings,
                "low_margin_db": round(power.dbm - low, 3) if low is not None else None,
                "threshold_source": published.source
                if published and "receiver-sensitivity" in limits
                else reply.command
                if limits
                else None,
                "evidence": reply.reference(),
            }
        )
    return readings


def _findings(port: dict[str, Any], *, expected_up: bool) -> list[tuple[int, str]]:
    intervals = port["intervals"]
    latest = intervals[0] if intervals else {}
    delta = latest.get("deltas", {})

    def increased(key: str) -> bool:
        value: Counter = delta.get(key, 0)
        return any(value) if isinstance(value, tuple) else value > 0

    results = []
    if (expected_up and port["carrier"] is False) or latest.get("carrier_dropped"):
        results.append((1, "carrier-down"))
    if increased("rx-fcs-error") or increased("rx-crc-errors"):
        results.append((2, "rx-fcs-or-crc-increased"))
    phy_intervals = port.get("phy_intervals", [])
    phy_delta = phy_intervals[0]["deltas"] if phy_intervals else {}
    if any(
        phy_delta.get(key, 0) > 0 for key in ("effective-errors", "symbol-errors")
    ) or any(
        increased(key)
        for key in (
            "rx-error-events",
            "rx-align-error",
            "rx-length-error",
            "rx-jabber",
            "rx-fragment",
            "tx-fcs-error",
            "rx-errors",
            "rx-frame-errors",
            "rx-length-errors",
            "tx-errors",
            "rs-fec-uncorrected",
            "fc-fec-uncorrected",
        )
    ):
        results.append((3, "interface-errors-increased"))
    crossings = {limit for row in port.get("power", []) for limit in row["crossings"]}
    if port["module"].get("rx_loss") or port["module"].get("tx_fault"):
        results.append((4, "optical-signal-fault"))
    if any(
        limit.endswith("alarm") or limit == "receiver-sensitivity"
        for limit in crossings
    ):
        results.append((4, "optical-limit-crossed"))
    if any(limit.endswith("warning") for limit in crossings):
        results.append((5, "optical-warning-crossed"))
    if port["scope"] != "cage" and latest.get("status") != "comparable":
        results.append((8, "counter-interval-missing-or-unusable"))
    return results


def _rank_links(
    ports: dict[Endpoint, dict[str, Any]], metadata: ReportMetadata
) -> list[dict[str, Any]]:
    links = []

    def add(endpoints: list[Endpoint], *, expected_up: bool) -> None:
        views = []
        rank = 9
        for device, port in endpoints:
            view = ports.get((device, port))
            if view is None:
                view = {
                    "device": device,
                    "port": port,
                    "carrier": None,
                    "scope": "missing",
                    "module": {},
                    "intervals": [],
                }
            findings = sorted(_findings(view, expected_up=expected_up))
            if findings:
                rank = min(rank, findings[0][0])
            views.append({**view, "findings": [reason for _, reason in findings]})
        links.append({"rank": rank, "expected_up": expected_up, "endpoints": views})

    seen: set[Endpoint] = set()
    for link in metadata.links:
        if len(set(link.endpoints)) != 2 or seen.intersection(link.endpoints):
            msg = f"duplicate endpoint in link mapping: {link.endpoints}"
            raise ValueError(msg)
        seen.update(link.endpoints)
        add(sorted(link.endpoints), expected_up=link.expected_up)
    for endpoint in ports.keys() - seen:
        add([endpoint], expected_up=False)
    return sorted(
        links,
        key=lambda link: (
            link["rank"],
            [(view["device"], view["port"]) for view in link["endpoints"]],
        ),
    )


def _port_views(
    observations: dict[Endpoint, list[Observation]], metadata: ReportMetadata
) -> dict[Endpoint, dict[str, Any]]:
    cages: dict[Endpoint, Cage] = defaultdict(Cage)
    views: dict[Endpoint, dict[str, Any]] = {}
    for (device, port), readings in observations.items():
        carrier = None
        carrier_evidence = None
        cage_name = None
        for reply, reading in sorted(
            readings,
            key=lambda item: (item[0].at is not None, item[0].at, item[0].source),
        ):
            if reading.cage:
                cage_name = reading.cage
                cages[device, cage_name].update(reading, reply)
            if reading.carrier is not None:
                carrier = reading.carrier
                carrier_evidence = reply.reference()
        if all(
            reply.command.startswith(("nv ", "net ")) and reading.phy is None
            for reply, reading in readings
        ):
            continue
        view = views[device, port] = {
            "device": device,
            "port": port,
            "scope": "interface",
            "carrier": carrier,
            "carrier_evidence": carrier_evidence,
            "module": {},
            "intervals": [],
        }
        if cage_name:
            view["cage"] = cage_name
            cages[device, cage_name].members.append(port)

    for (device, port), view in views.items():
        cage_name = view.get("cage")
        cage = cages[device, cage_name] if cage_name else None
        readings = observations[device, port]
        view["intervals"] = _intervals(
            [item for item in readings if item[1].phy is None], cage
        )
        phy = [item for item in readings if item[1].phy is not None]
        if phy:
            latest, sample = max(
                phy,
                key=lambda item: (item[0].at is not None, item[0].at, item[0].source),
            )
            view["phy"] = sample.phy
            view["phy_evidence"] = latest.reference()
            view["phy_intervals"] = _intervals(phy, cage)
    for (device, cage_name), cage in sorted(cages.items()):
        if not cage.module and not cage.powers:
            continue
        if len(cage.members) == 1:
            view = views[device, cage.members[0]]
        else:
            view = views.setdefault(
                (device, cage_name),
                {
                    "device": device,
                    "port": cage_name,
                    "scope": "cage",
                    "carrier": None,
                    "intervals": [],
                },
            )
            view["cage_members"] = sorted(cage.members)
        view.update(
            module=cage.module,
            module_evidence=cage.module_evidence,
            power=_power_report(cage, metadata),
        )
    return views


def build_optics_report(
    paths: list[Path], *, metadata_path: Path | None = None
) -> dict[str, Any]:
    """Read saved replies and report optical power and matched counter intervals."""
    try:
        data = yaml.safe_load(metadata_path.read_text()) if metadata_path else None
        metadata = ReportMetadata.model_validate(data or {})
        parts = [
            (limit.maker.strip().casefold(), limit.part)
            for limit in metadata.receiver_limits
        ]
        if len(set(parts)) != len(parts):
            msg = "duplicate published receiver limit for the same maker and part"
            raise ValueError(msg)
        replies, issues = _load_replies(paths, metadata)
        observations = _observations(replies, issues)
        if not observations:
            msg = "no supported Ethernet or transceiver replies"
            raise ValueError(msg)
        views = _port_views(observations, metadata)
        return {"links": _rank_links(views, metadata), "issues": issues}
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise NetworkToolkitError(str(error)) from error
