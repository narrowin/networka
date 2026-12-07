# SPDX-License-Identifier: Apache-2.0
"""Readers for the device replies used in an optics report."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from typing import Any

import yaml

_NOS_PORT = re.compile(r"swp\d+(?:s\d+)?")
_DBM = r"([-+]?(?:\d+(?:\.\d+)?|inf))\s*dBm"
_LIMITS = ("high-alarm", "high-warning", "low-warning", "low-alarm")
_ROUTEROS_COUNTERS = (
    "rx-bytes",
    "tx-bytes",
    "rx-fcs-error",
    "rx-error-events",
    "tx-drop",
    "rx-unicast",
    "rx-broadcast",
    "rx-multicast",
    "tx-unicast",
    "tx-broadcast",
    "tx-multicast",
    "fc-fec-corrected",
    "fc-fec-uncorrected",
    "rs-fec-corrected",
    "rs-fec-uncorrected",
)
_ROUTEROS_OPTICS = (
    "status",
    "rate",
    "sfp-module-present",
    "sfp-type",
    "sfp-vendor-name",
    "sfp-vendor-part-number",
    "sfp-vendor-serial",
    "sfp-rx-power",
    "sfp-tx-power",
    "sfp-rx-loss",
    "sfp-tx-fault",
    "fec",
)

Counter = int | tuple[int, ...]


@dataclass(frozen=True)
class Power:
    direction: str
    dbm: float
    lane: str | None = None
    limits: dict[str, float] = field(default_factory=dict)


@dataclass
class PortReading:
    port: str
    carrier: bool | None = None
    counters: dict[str, Counter] = field(default_factory=dict)
    counter_identity: tuple[object, ...] = ()
    cage: str | None = None
    module: dict[str, Any] = field(default_factory=dict)
    power: list[Power] = field(default_factory=list)


def _rows(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list) and all(isinstance(row, dict) for row in value):
        return value
    msg = "expected a table of device records"
    raise ValueError(msg)


def _power(value: Any, *, millidbm: bool = False) -> float | None:
    if millidbm and type(value) in (int, float):
        reading = value / 1000
    elif isinstance(value, str) and (match := re.search(_DBM + r"\b", value)):
        reading = float(match[1])
    else:
        return None
    return reading if math.isfinite(reading) else None


def _count(value: Any) -> int | None:
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"\d+|\d{1,3}(?: \d{3})+", value):
        return int(value.replace(" ", ""))
    return None


def _routeros_count(value: Any) -> Counter | None:
    if (
        isinstance(value, list)
        and value
        and all(type(item) is int and item >= 0 for item in value)
    ):
        return tuple(value)
    return _count(value)


def _routeros_table(
    output: str, fields: tuple[str, ...], *, right_aligned: bool, known: set[str]
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    columns: list[tuple[int, int, dict[str, Any]]] = []
    for line in output.splitlines():
        match = re.match(r"\s*([\w-]+):", line)
        if not match:
            continue
        key = match[1]
        if key == "name":
            columns = []
            for part in re.finditer(r"\S+", line[match.end() :]):
                row: dict[str, Any] = {"name": part[0]}
                columns.append(
                    (match.end() + part.start(), match.end() + part.end(), row)
                )
                if not known or part[0] in known:
                    records.append(row)
        elif key in fields:
            for index, (column_start, column_end, row) in enumerate(columns):
                if right_aligned:
                    start = columns[index - 1][1] if index else match.end()
                    end = column_end
                    if end > len(line) or (end < len(line) and line[end].isdigit()):
                        continue
                else:
                    start = column_start
                    end = (
                        columns[index + 1][0] if index + 1 < len(columns) else len(line)
                    )
                if value := line[start:end].strip():
                    row[key] = value
    if output.strip() and not columns:
        msg = "expected a RouterOS Ethernet table"
        raise ValueError(msg)
    return records


def routeros_ports(output: str) -> set[str]:
    ports = set()
    for line in output.splitlines():
        name = re.search(r'(?<![-\w])name=(?:"([^"]+)"|(\S+))', line)
        default = re.search(r'\bdefault-name=(?:"([^"]+)"|(\S+))', line)
        if name and default and (default[1] or default[2]).startswith(("sfp", "qsfp")):
            ports.add(name[1] or name[2])
    return ports


def _routeros_stats(output: str, known: set[str]) -> list[PortReading]:
    if output.lstrip().startswith(("[", "{")):
        rows = _rows(json.loads(output))
    elif re.search(r"(?:^|;)name=", output):
        rows = [
            dict(re.findall(r"(?:^|;)([.\w-]+)=([^;\r\n]*)", line))
            for line in output.splitlines()
        ]
    else:
        rows = _routeros_table(
            output, _ROUTEROS_COUNTERS, right_aligned=True, known=known
        )
    return [
        PortReading(
            row["name"],
            counters={
                key: value
                for key in _ROUTEROS_COUNTERS
                if (value := _routeros_count(row.get(key))) is not None
            },
            counter_identity=(row.get(".id"),),
        )
        for row in rows
        if isinstance(row.get("name"), str)
    ]


def _routeros_monitor(output: str, known: set[str]) -> list[PortReading]:
    native = output.lstrip().startswith(("[", "{"))
    rows = (
        _rows(json.loads(output))
        if native
        else _routeros_table(output, _ROUTEROS_OPTICS, right_aligned=False, known=known)
    )
    readings = []
    for row in rows:
        port = row.get("name")
        if not isinstance(port, str):
            msg = "Ethernet monitor record has no interface name"
            raise ValueError(msg)
        module = {
            name: row[key]
            for key, name in (
                ("sfp-vendor-name", "maker"),
                ("sfp-vendor-part-number", "part"),
                ("sfp-vendor-serial", "serial"),
                ("sfp-type", "identifier"),
                ("sfp-module-present", "present"),
                ("sfp-rx-loss", "rx_loss"),
                ("sfp-tx-fault", "tx_fault"),
                ("fec", "fec"),
                ("rate", "rate"),
            )
            if key in row
        }
        for name in ("present", "rx_loss", "tx_fault"):
            if name in module:
                module[name] = module[name] in (True, "yes", "true")
        status = row.get("status")
        readings.append(
            PortReading(
                port,
                carrier=status == "link-ok" if status is not None else None,
                cage=port,
                module=module,
                power=[
                    Power(direction, reading)
                    for direction in ("rx", "tx")
                    if (
                        reading := _power(
                            row.get(f"sfp-{direction}-power"), millidbm=native
                        )
                    )
                    is not None
                    and module.get("present") is not False
                ],
            )
        )
    return readings


def _cumulus_cage(port: str) -> str:
    return re.sub(r"s\d+$", "", port)


def _linux_links(output: str) -> list[PortReading]:
    readings = []
    for row in _rows(json.loads(output)):
        port = row.get("ifname")
        if not isinstance(port, str) or not _NOS_PORT.fullmatch(port):
            continue
        width = "stats64" if isinstance(row.get("stats64"), dict) else "stats"
        stats = row.get(width) or {}
        counters: dict[str, Counter] = {}
        for direction in ("rx", "tx"):
            for name in (
                "bytes",
                "errors",
                "dropped",
                "crc_errors",
                "frame_errors",
                "length_errors",
            ):
                if (value := _count(stats.get(direction, {}).get(name))) is not None:
                    counters[f"{direction}-{name.replace('_', '-')}"] = value
        flags = row.get("flags")
        readings.append(
            PortReading(
                port,
                "LOWER_UP" in flags if isinstance(flags, list) else None,
                counters,
                (row.get("ifindex"), row.get("address"), width),
                _cumulus_cage(port),
            )
        )
    return readings


def _module_inventory(output: str) -> list[PortReading]:
    lines = output.splitlines()
    if len(lines) < 2 or not re.match(
        r"^(Transceiver|Interface)\s+Identifier\s+Vendor [Nn]ame", lines[0]
    ):
        msg = "expected a Cumulus pluggables table"
        raise ValueError(msg)
    starts = [m.start() for m in re.finditer(r"-+", lines[1])]
    if len(starts) != 6:
        msg = "unexpected Cumulus pluggables columns"
        raise ValueError(msg)
    readings = []
    for line in lines[2:]:
        cells = [
            line[a:b].strip()
            for a, b in zip(starts, [*starts[1:], len(line)], strict=False)
        ]
        if _NOS_PORT.fullmatch(cells[0]):
            port = cells[0]
            readings.append(
                PortReading(
                    port,
                    cage=port,
                    module={
                        "present": True,
                        **dict(
                            zip(
                                ("identifier", "maker", "part", "serial", "revision"),
                                cells[1:],
                                strict=False,
                            )
                        ),
                    },
                )
            )
    return readings


def _nvue_detail(output: str) -> list[PortReading]:
    data = yaml.safe_load(output)
    if not isinstance(data, dict):
        msg = "expected NVUE transceiver detail"
        raise ValueError(msg)
    readings = []
    for port, view in data.items():
        if (
            not isinstance(port, str)
            or not _NOS_PORT.fullmatch(port)
            or not isinstance(view, dict)
        ):
            continue
        module = {
            name: view[key]
            for key, name in (
                ("identifier", "identifier"),
                ("vendor-name", "maker"),
                ("vendor-pn", "part"),
                ("vendor-sn", "serial"),
                ("cable-type", "medium"),
                ("diagnostics-status", "diagnostics"),
            )
            if key in view
        }
        if view.get("status") in ("Inserted", "Removed"):
            module["present"] = view["status"] == "Inserted"
        powers = []
        if module.get("medium") in ("Optical module", "Active cable"):
            for lane, channel in (view.get("channel") or {}).items():
                for direction in ("rx", "tx"):
                    values = channel.get(f"{direction}-power") or {}
                    if (reading := _power(values.get("power"))) is not None:
                        powers.append(
                            Power(
                                direction,
                                reading,
                                str(lane),
                                {
                                    name: threshold
                                    for name in _LIMITS
                                    if (
                                        threshold := _power(
                                            values.get(f"{name}-threshold")
                                        )
                                    )
                                    is not None
                                },
                            )
                        )
        readings.append(PortReading(port, cage=port, module=module, power=powers))
    return readings


def _nvue_thresholds(port: str, output: str) -> list[PortReading]:
    if "High Alarm" not in output:
        msg = "expected NVUE transceiver threshold columns"
        raise ValueError(msg)
    powers = []
    direction = ""
    for line in output.splitlines():
        if match := re.match(r"^[\w-]+", line):
            direction = match[0]
        if direction not in ("rx-power", "tx-power"):
            continue
        lane = re.match(r"^(?:[\w-]+)?\s+(\d+)\s+", line)
        values = [_power(m[0]) for m in re.finditer(_DBM, line)]
        if lane and len(values) == 5 and (reading := values[0]) is not None:
            powers.append(
                Power(
                    direction[:2],
                    reading,
                    f"channel-{lane[1]}",
                    {
                        name: limit
                        for name, limit in zip(_LIMITS, values[1:], strict=True)
                        if limit is not None
                    },
                )
            )
    return [PortReading(port, cage=port, power=powers)]


def read_ports(command: str, output: str, known: set[str]) -> list[PortReading] | None:
    """Return observations for recognized read commands, or None for other commands."""
    if "/interface/ethernet/print terse" in command:
        return [PortReading(port) for port in sorted(routeros_ports(output))]
    if "/interface/ethernet/print stats" in command:
        return _routeros_stats(output, known)
    if "/interface/ethernet/monitor " in command:
        return _routeros_monitor(output, known)
    if command == "ip -s -s -j link show":
        return _linux_links(output)
    if command == "ip -br link show":
        return [
            PortReading(
                port, carrier="LOWER_UP" in flags.split(","), cage=_cumulus_cage(port)
            )
            for port, flags in re.findall(
                r"^(swp\d+(?:s\d+)?)\s+\S+\s+\S+\s+<([^>]*)>", output, re.M
            )
        ]
    if command in (
        "nv show platform transceiver",
        "nv show interface pluggables",
        "net show interface pluggables",
    ):
        return _module_inventory(output)
    if command == "nv show platform transceiver detail":
        return _nvue_detail(output)
    if match := re.fullmatch(
        r"nv show interface (swp\d+(?:s\d+)?) transceiver thresholds", command
    ):
        return _nvue_thresholds(match[1], output)
    return None
