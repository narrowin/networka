# SPDX-License-Identifier: Apache-2.0
"""Readers for the device replies used in an optics report."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

import yaml

_NOS_PORT = re.compile(r"swp\d+(?:s\d+)?")
_DBM = r"([-+]?(?:\d+(?:\.\d+)?|inf))\s*dBm"
_LIMITS = ("high-alarm", "high-warning", "low-warning", "low-alarm")
NVUE_MODULES = "nv show platform transceiver --output json"
NVUE_THRESHOLDS = "nv sh int {transceiver} transceiver thresholds -o json"
NVUE_PHY = "nv sh int {transceiver} link phy-detail -o json"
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
    "rs-fec-codewords",
    "rs-fec-symbol-error",
    "rx-align-error",
    "rx-length-error",
    "rx-fragment",
    "rx-jabber",
    "rx-overflow",
    "rx-too-long",
    "rx-too-short",
    "tx-fcs-error",
    "tx-collision",
    "tx-drop-packet",
    "tx-drop-byte",
)
_ROUTEROS_MODULE = {
    "sfp-vendor-name": "maker",
    "sfp-vendor-part-number": "part",
    "sfp-vendor-serial": "serial",
    "sfp-type": "identifier",
    "sfp-module-present": "present",
    "sfp-rx-loss": "rx_loss",
    "sfp-tx-fault": "tx_fault",
    "fec": "fec",
    "rate": "rate",
    "sfp-connector-type": "connector",
    "sfp-vendor-revision": "revision",
}
_ROUTEROS_DOM = {
    "sfp-temperature": ("temperature_c", "C", 1),
    "sfp-supply-voltage": ("voltage_v", "V", 1000),
    "sfp-tx-bias-current": ("tx_bias_ma", "mA", 1),
    "sfp-wavelength": ("wavelength_nm", "nm", 100),
}
_ROUTEROS_OPTICS = (
    *_ROUTEROS_MODULE,
    *_ROUTEROS_DOM,
    "status",
    "sfp-rx-power",
    "sfp-tx-power",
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
    phy: dict[str, Any] | None = None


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
            name: row[key] for key, name in _ROUTEROS_MODULE.items() if key in row
        }
        for name in ("present", "rx_loss", "tx_fault"):
            if name in module:
                module[name] = module[name] in (True, "yes", "true")
        status = row.get("status")
        powers = []
        if module.get("present") is not False:
            for key, (field_name, unit, scale) in _ROUTEROS_DOM.items():
                raw = row.get(key)
                if (
                    native
                    and isinstance(raw, (float, int))
                    and not isinstance(raw, bool)
                ):
                    module[field_name] = raw / scale
                elif isinstance(raw, str) and (
                    m := re.fullmatch(r"([-+]?\d+(?:\.\d+)?)\s*" + unit, raw)
                ):
                    module[field_name] = float(m[1])
            for direction in ("rx", "tx"):
                measured = _power(row.get(f"sfp-{direction}-power"), millidbm=native)
                if measured is not None:
                    powers.append(Power(direction, measured))
        carrier = status == "link-ok" if status is not None else None
        readings.append(
            PortReading(port, carrier=carrier, cage=port, module=module, power=powers)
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
                "fifo_errors",
                "missed_errors",
                "over_errors",
                "carrier_errors",
                "aborted_errors",
                "window_errors",
                "heartbeat_errors",
                "collisions",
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
    fields = ("identifier", "maker", "part", "serial", "revision")
    readings = []
    for line in lines[2:]:
        port, *values = (line[a:b].strip() for a, b in pairwise([*starts, len(line)]))
        if _NOS_PORT.fullmatch(port):
            module = {"present": True, **dict(zip(fields, values, strict=True))}
            readings.append(PortReading(port, cage=port, module=module))
    return readings


def nvue_cages(output: str) -> dict[str, Any]:
    """Accept only front-panel port names before using them in a device command."""
    data = json.loads(output)
    if not isinstance(data, dict) or any(
        not _NOS_PORT.fullmatch(port) or not isinstance(row, dict)
        for port, row in data.items()
    ):
        msg = "expected a JSON object of Cumulus front-panel transceivers"
        raise ValueError(msg)
    return data


def _cumulus_modules_json(output: str, *, nclu: bool) -> list[PortReading]:
    keys = (
        (
            "identifierDescription",
            "vendorName",
            "vendorPartNumber",
            "vendorSerialNumber",
            "vendorRev",
        )
        if nclu
        else ("identifier", "vendor-name", "vendor-pn", "vendor-sn", "vendor-rev")
    )
    fields = ("identifier", "maker", "part", "serial", "revision")
    readings = []
    for port, row in nvue_cages(output).items():
        module = {
            field: row[key]
            for field, key in zip(fields, keys, strict=True)
            if key in row
        }
        if not module:
            msg = f"missing transceiver inventory fields for {port}"
            raise ValueError(msg)
        readings.append(
            PortReading(port, cage=port, module={"present": True, **module})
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
        channels = (
            view.get("channel")
            if module.get("medium") in ("Optical module", "Active cable")
            else None
        )
        for lane, channel in (channels or {}).items():
            for direction in ("rx", "tx"):
                values = channel.get(f"{direction}-power") or {}
                reading = _power(values.get("power"))
                if reading is None:
                    continue
                limits = {
                    name: threshold
                    for name in _LIMITS
                    if (threshold := _power(values.get(f"{name}-threshold")))
                    is not None
                }
                powers.append(Power(direction, reading, str(lane), limits))
        readings.append(PortReading(port, cage=port, module=module, power=powers))
    return readings


def _nvue_thresholds(port: str, output: str) -> list[PortReading]:
    if "High Alarm" not in output:
        msg = "expected NVUE transceiver threshold columns"
        raise ValueError(msg)
    powers = []
    dom: dict[str, Any] = {}
    direction = ""
    for line in output.splitlines():
        if match := re.match(r"^[\w-]+", line):
            direction = match[0]
        unit = {"temperature": "C", "voltage": "V", "tx-bias-current": "mA"}.get(
            direction
        )
        if unit:
            values_with_units = re.findall(
                r"[-+]?\d+(?:\.\d+)?\s+" + unit + r"\b", line
            )
            if len(values_with_units) >= 5:
                field = "current" if direction == "tx-bias-current" else direction
                dom_row = dict(
                    zip(
                        (field, *(f"{key}-threshold" for key in _LIMITS)),
                        values_with_units[:5],
                        strict=True,
                    )
                )
                if field == "current":
                    if lane := re.match(r"^(?:[\w-]+)?\s+(\d+)\s+", line):
                        dom.setdefault(direction, {})[f"channel-{lane[1]}"] = dom_row
                else:
                    dom[f"if-{field}"] = dom_row
            continue
        if direction not in ("rx-power", "tx-power"):
            continue
        lane = re.match(r"^(?:[\w-]+)?\s+(\d+)\s+", line)
        values = [_power(m[0]) for m in re.finditer(_DBM, line)]
        if lane and len(values) == 5 and (reading := values[0]) is not None:
            limits = {
                name: limit
                for name, limit in zip(_LIMITS, values[1:], strict=True)
                if limit is not None
            }
            powers.append(Power(direction[:2], reading, f"channel-{lane[1]}", limits))
    return [
        PortReading(port, cage=port, module={"dom": dom} if dom else {}, power=powers)
    ]


def _nvue_thresholds_json(port: str, output: str) -> list[PortReading]:
    data = json.loads(output)
    if not isinstance(data, dict):
        msg = f"expected NVUE threshold fields for {port}"
        raise ValueError(msg)
    channels = data.get("if-channel", {})
    powers = []
    for lane, channel in channels.items():
        for direction in ("rx", "tx"):
            values = channel.get(f"{direction}-power", {})
            reading = _power(values.get("power"))
            if reading is not None:
                limits = {
                    key: limit
                    for key in _LIMITS
                    if (limit := _power(values.get(f"{key}-threshold"))) is not None
                }
                powers.append(Power(direction, reading, lane, limits))
    diagnostics = {
        key: data[key] for key in ("if-temperature", "if-voltage") if key in data
    }
    bias = {
        lane: ch["tx-bias-current"]
        for lane, ch in channels.items()
        if "tx-bias-current" in ch
    }
    if bias:
        diagnostics["tx-bias-current"] = bias
    module = {"dom": diagnostics} if diagnostics else {}
    return [PortReading(port, cage=port, module=module, power=powers)]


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
    if match := re.fullmatch(
        r"nv sh int (swp\d+(?:s\d+)?) link phy-detail -o json", command
    ):
        data = json.loads(output)
        if not isinstance(data, dict) or not data:
            msg = "no NVUE PHY readings for this port"
            raise ValueError(msg)
        counters: dict[str, Counter] = {
            key: value
            for key, raw in data.items()
            if key.startswith(("phy-raw-errors-", "rs-num-corr-err-bin"))
            or key in ("phy-received-bits", "symbol-errors", "effective-errors")
            if (value := _count(raw)) is not None
        }
        if not counters:
            msg = "no numeric NVUE PHY counters"
            raise ValueError(msg)
        return [PortReading(match[1], counters=counters, phy=data)]
    if command in (NVUE_MODULES, "net show interface pluggables json"):
        return _cumulus_modules_json(output, nclu=command.startswith("net "))
    if match := re.fullmatch(
        r"nv sh int (swp\d+(?:s\d+)?) transceiver thresholds -o json", command
    ):
        return _nvue_thresholds_json(match[1], output)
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
