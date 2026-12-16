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
_BRIEF_LINK = re.compile(
    r"(\S+)\s+(?:UNKNOWN|NOTPRESENT|DOWN|LOWERLAYERDOWN|TESTING|DORMANT|UP)"
    r"(?:\s+\S+)?\s+<([^>]*)>"
)
_DBM = r"([-+]?(?:\d+(?:\.\d+)?|inf))\s*dBm"
_LIMITS = ("high-alarm", "high-warning", "low-warning", "low-alarm")
NVUE_MODULES = "nv show platform transceiver --output json"
NVUE_THRESHOLDS = "nv sh int {transceiver} transceiver thresholds -o json"
NVUE_PHY = "nv sh int {transceiver} link phy-detail -o json"
_ROUTEROS_COUNTER = re.compile(r"(?:driver-)?(?:rx|tx)-[\w-]+|(?:fc|rs)-fec-[\w-]+")
_ROUTEROS_QUEUE = re.compile(r"(?:rx|tx)-(?:drop-)?queue(\d+)-")
_ROUTEROS_QSFP_LANE = re.compile(r"(qsfp(?:plus\d+|\d+-\d+))-([1-4])")
_ROUTEROS_EEPROM_ROW = re.compile(
    r"\s*([\da-fA-F]{4}):((?:[ \t]+[\da-fA-F]{2}){16})(?=\s|$)"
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
_ROUTEROS_IDENTITY = {
    "sfp-type": "identifier_raw",
    "sfp-vendor-name": "vendor_name",
    "sfp-vendor-part-number": "part_number",
    "sfp-vendor-serial": "serial_number",
    "sfp-vendor-revision": "revision",
    "sfp-connector-type": "connector_reported",
    "sfp-encoding": "encoding",
    "sfp-manufacturing-date": "date_reported_raw",
}
_ROUTEROS_REACH = {
    "sfp-link-length-sm": "SM",
    "sfp-link-length-om1": "OM1",
    "sfp-link-length-om2": "OM2",
    "sfp-link-length-om3": "OM3",
    "sfp-link-length-copper-active-om4": "copper, active cable or OM4 (as reported)",
}
_ROUTEROS_MODES = {
    "supported": "host_supported_modes",
    "advertising": "local_advertised_modes",
    "link-partner-advertising": "partner_advertised_modes",
}
_ROUTEROS_OPTICS = (
    *_ROUTEROS_MODULE,
    *_ROUTEROS_DOM,
    *_ROUTEROS_IDENTITY,
    *_ROUTEROS_REACH,
    *_ROUTEROS_MODES,
    "status",
    "sfp-supported",
    "sfp-power-class",
    "sfp-dwdm-channel-spacing",
    "eeprom-checksum",
    "eeprom",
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
    basis: str = "unspecified"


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
    identity: dict[str, Any] = field(default_factory=dict)
    interface: dict[str, Any] = field(default_factory=dict)
    measurements: list[dict[str, Any]] = field(default_factory=list)
    flags: list[dict[str, Any]] = field(default_factory=list)
    applications: list[dict[str, Any]] = field(default_factory=list)
    medium: str | None = None
    assembly_type: str | None = None
    gaps: list[dict[str, str]] = field(default_factory=list)
    counter_layer: str = "interface"
    counter_layers: dict[str, str] = field(default_factory=dict)
    counter_lanes: dict[str, str] = field(default_factory=dict)
    counter_queues: dict[str, str] = field(default_factory=dict)
    counter_names: dict[str, str] = field(default_factory=dict)
    counter_units: dict[str, str] = field(default_factory=dict)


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
        elif key in fields or (right_aligned and _ROUTEROS_COUNTER.fullmatch(key)):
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
    if not columns:
        msg = "expected a RouterOS Ethernet table"
        raise ValueError(msg)
    return records


def is_routeros_inventory(command: str) -> bool:
    return "/interface/ethernet/print terse" in command or (
        "/interface/ethernet/print detail" in command and "as-value" in command
    )


def _routeros_inventory(command: str, output: str) -> list[PortReading]:
    if ":serialize" in command:
        rows = _rows(json.loads(output))
    else:
        rows = [
            {key: quoted or plain for key, quoted, plain in fields}
            for line in output.splitlines()
            if (
                fields := re.findall(
                    r'(?<!\S)([\w.-]+)=(?:"((?:[^"\\]|\\.)*)"|([^\s"]+))',
                    line,
                )
            )
        ]
        if not rows:
            msg = "expected a RouterOS Ethernet interface list"
            raise ValueError(msg)
    readings = []
    for row in rows:
        port, default = row.get("name"), row.get("default-name")
        if (
            not isinstance(port, str)
            or not port
            or not isinstance(default, str)
            or not default
        ):
            msg = "expected interface name and hardware default name in RouterOS Ethernet records"
            raise ValueError(msg)
        if not default.startswith(("sfp", "qsfp")):
            continue
        lane = _ROUTEROS_QSFP_LANE.fullmatch(default)
        interface: dict[str, Any] = {"host_lanes": [lane[2]]} if lane else {}
        if isinstance(fec := row.get("fec-mode"), str) and fec.strip():
            interface["fec_configured"] = fec
        readings.append(
            PortReading(
                port,
                cage=lane[1] if lane else default,
                interface=interface,
            )
        )
    return readings


def routeros_cages(command: str, output: str) -> dict[str, str]:
    """Map named interfaces to cages using the reported hardware default names."""
    readings = _routeros_inventory(command, output)
    return {row.port: row.cage for row in readings if row.cage is not None}


def _routeros_bool(value: object) -> bool | None:
    if value is True or value in ("yes", "true"):
        return True
    if value is False or value in ("no", "false"):
        return False
    return None


def _routeros_counter_unit(name: str) -> str:
    if name.endswith(("-byte", "-bytes")):
        return "bytes"
    if name.endswith("-codewords"):
        return "codewords"
    if name.endswith("-symbol-error"):
        return "symbol_errors"
    if "fec" in name:
        return "events"
    if name.endswith(("-packet", "-packets")):
        return "packets"
    if name.endswith(("-fcs-error", "-pause", "-unicast", "-multicast", "-broadcast")):
        return "frames"
    if re.fullmatch(r"(?:tx-rx|rx|tx)-\d+(?:-\d+|-max)?", name):
        return "frames"
    return "events"


def _routeros_stats(
    output: str, cages: dict[str, str], *, native: bool
) -> list[PortReading]:
    if native:
        rows = _rows(json.loads(output))
    elif re.search(r"(?:^|;)name=", output):
        rows = [
            dict(re.findall(r"(?:^|;)([.\w-]+)=([^;\r\n]*)", line))
            for line in output.splitlines()
        ]
    else:
        rows = _routeros_table(output, (), right_aligned=True, known=set(cages))
    readings = []
    for row in rows:
        port = row.get("name")
        if not isinstance(port, str):
            msg = "Ethernet statistics record has no interface name"
            raise ValueError(msg)
        counters = {
            name: count
            for name, value in row.items()
            if _ROUTEROS_COUNTER.fullmatch(name)
            if (count := _routeros_count(value)) is not None
        }
        if not counters:
            msg = f"no readable RouterOS Ethernet counters for {port}"
            raise ValueError(msg)
        queues = {
            name: match[1]
            for name in counters
            if (match := _ROUTEROS_QUEUE.match(name))
        }
        layers = {
            name: "driver" if name.startswith("driver-") else "fec"
            for name in counters
            if name.startswith(("driver-", "rs-fec-", "fc-fec-"))
        }
        layers.update(dict.fromkeys(queues, "queue"))
        interface: dict[str, Any] = {}
        if (disabled := _routeros_bool(row.get("disabled"))) is not None:
            interface["admin_state"] = "down" if disabled else "up"
        if (running := _routeros_bool(row.get("running"))) is not None:
            interface["carrier"] = running
        readings.append(
            PortReading(
                port,
                counters=counters,
                counter_identity=(row.get(".id"),),
                cage=cages.get(port),
                interface=interface,
                counter_layer="asic",
                counter_layers=layers,
                counter_queues=queues,
                counter_units={name: _routeros_counter_unit(name) for name in counters},
            )
        )
    return readings


def _routeros_number(raw: object, unit: str, native_scale: int = 1) -> float | None:
    if type(raw) in (int, float) and isinstance(raw, (int, float)):
        number = raw / native_scale
    elif isinstance(raw, str) and (
        match := re.fullmatch(r"([-+]?\d+(?:\.\d+)?)\s*" + unit, raw)
    ):
        number = float(match[1])
    else:
        return None
    return number if math.isfinite(number) else None


def _routeros_modes(value: object) -> list[str] | None:
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return value
    if isinstance(value, str):
        return [mode.strip() for mode in value.split(",") if mode.strip()]
    return None


def _routeros_interface(row: dict[str, Any], *, carrier: bool | None) -> dict[str, Any]:
    result: dict[str, Any] = {
        name: modes
        for key, name in _ROUTEROS_MODES.items()
        if (modes := _routeros_modes(row.get(key))) is not None
    }
    if carrier is not None:
        result["carrier"] = carrier
    if carrier is True and isinstance(rate := row.get("rate"), str):
        if match := re.fullmatch(r"(\d+(?:\.\d+)?)\s*([MG])bps", rate):
            result["speed_bps"] = int(
                float(match[1]) * {"M": 10**6, "G": 10**9}[match[2]]
            )
    if carrier is True and isinstance(fec := row.get("fec"), str):
        result["fec_active"] = fec
    return result


def _routeros_eeprom(dump: str) -> dict[int, int]:
    memory: dict[int, int] = {}
    for line in dump.splitlines():
        if line.strip() in ("", "*"):
            continue
        if not (match := _ROUTEROS_EEPROM_ROW.match(line)):
            return {}
        offset = int(match[1], 16)
        if any(address in memory for address in range(offset, offset + 16)):
            return {}
        memory.update(enumerate(bytes.fromhex(match[2]), offset))
    return memory


def _routeros_decode_sfp(
    memory: dict[int, int], reading: PortReading
) -> dict[str, str]:
    identity = reading.identity
    if (code := memory.get(0)) is not None:
        identity["identifier_code"] = code
    if (
        memory.get(0) != 0x03
        or memory.get(1) != 0x04
        or not all(address in memory for address in range(96))
        or memory[94] == 0
    ):
        reading.gaps.append(
            {
                "field": "identity.eeprom",
                "reason": "EEPROM layout or revision is unqualified",
            }
        )
        return {}

    page = bytes(memory[address] for address in range(96))
    base_ok = sum(page[:63]) % 256 == page[63]
    ext_ok = sum(page[64:95]) % 256 == page[95]
    identity["management_format"] = "SFF-8472"
    identity["management_revision_raw"] = f"0x{page[94]:02x}"
    identity["checksum_status"] = (
        "CC_BASE and CC_EXT verified"
        if base_ok and ext_ok
        else "SFF-8472 checksum mismatch"
    )
    identity["eeprom_blocks"] = [
        {
            "address": "A0h",
            "offset": 0,
            "length": len(page),
            "checksum_status": identity["checksum_status"],
        }
    ]
    identity["raw_codes"] = [
        {
            "location": f"A0h byte {offset}",
            "table": table,
            "code": f"0x{page[offset]:02x}",
        }
        for offset, table in (
            (3, "SFF-8472 Table 5-3"),
            (92, "SFF-8472 diagnostic type"),
        )
    ]
    if not base_ok or not ext_ok:
        reading.gaps.append(
            {
                "field": "applications",
                "reason": "SFF-8472 identity checksums do not match",
            }
        )
        return {}

    identity.update(
        extended_identifier_code=page[1],
        connector_code=page[2],
        vendor_oui=page[37:40].hex(":"),
    )
    if all(32 <= value < 127 for value in page[84:92]):
        identity["date_code_raw"] = page[84:92].decode("ascii")
        if lot := identity["date_code_raw"][6:].strip():
            identity["lot_code"] = lot
    if page[12] not in (0, 255):
        identity["nominal_signaling_rate_bd"] = page[12] * 100_000_000
    for bit, standard in ((4, "10GBASE-SR"), (5, "10GBASE-LR")):
        if page[3] & (1 << bit):
            reading.applications.append(
                {
                    "name": standard,
                    "state": "advertised",
                    "nominal_rate_bps": 10**10,
                    "raw": {
                        "table": "SFF-8472 Table 5-3",
                        "location": "A0h byte 3",
                        "bit": bit,
                    },
                }
            )
    if reading.applications:
        reading.medium = "fiber"
        reading.assembly_type = "optical_transceiver"

    diagnostic_type = page[92]
    if not diagnostic_type & 0x40:
        identity["diagnostic_capability"] = "DOM not advertised"
        return {}
    identity["diagnostic_capability"] = "DOM advertised"
    calibration = diagnostic_type & 0x30
    if calibration in (0x10, 0x20):
        identity["calibration"] = "internal" if calibration == 0x20 else "external"
    return {"rx": "average" if diagnostic_type & 0x08 else "OMA", "tx": "average"}


def _routeros_module_data(row: dict[str, Any], reading: PortReading) -> dict[str, str]:
    identity = reading.identity
    identity.update(
        {
            field: raw
            for key, field in _ROUTEROS_IDENTITY.items()
            if isinstance(raw := row.get(key), str) and raw.strip()
        }
    )
    if form := identity.get("identifier_raw"):
        identity["form_factor"] = form
    if (modes := _routeros_modes(row.get("sfp-supported"))) is not None:
        identity["raw_module_modes"] = modes
    if type(power_class := row.get("sfp-power-class")) in (int, str):
        identity["power_class"] = str(power_class)
    if (wavelength := reading.module.get("wavelength_nm")) is not None:
        identity["wavelength_nm"] = wavelength
    if reach := [
        {"medium": medium, "distance_m": distance}
        for key, medium in _ROUTEROS_REACH.items()
        if (distance := _routeros_number(row.get(key), "m")) is not None
    ]:
        identity["reach"] = reach
    reported_codes = {
        key: row[key]
        for key in ("sfp-dwdm-channel-spacing", "eeprom-checksum", "eeprom")
        if key in row
    }
    if reported_codes:
        identity["raw"] = reported_codes
    if isinstance(checksum := row.get("eeprom-checksum"), str):
        identity["checksum_status"] = checksum
    if isinstance(dump := row.get("eeprom"), str) and dump.strip():
        return _routeros_decode_sfp(_routeros_eeprom(dump), reading)
    reading.gaps.append({"field": "identity.eeprom", "reason": "EEPROM not reported"})
    return {}


def _routeros_monitor(
    output: str, cages: dict[str, str], *, native: bool
) -> list[PortReading]:
    rows = (
        _rows(json.loads(output))
        if native
        else _routeros_table(
            output, _ROUTEROS_OPTICS, right_aligned=False, known=set(cages)
        )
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
            if (flag := _routeros_bool(module.get(name))) is not None:
                module[name] = flag
            else:
                module.pop(name, None)
        status = row.get("status")
        carrier = status == "link-ok" if status in ("link-ok", "no-link") else None
        if (
            carrier is None
            and not module
            and not any(
                key in row
                for key in (
                    *_ROUTEROS_IDENTITY,
                    *_ROUTEROS_DOM,
                    "sfp-rx-power",
                    "sfp-tx-power",
                )
            )
        ):
            msg = f"no readable RouterOS Ethernet monitor fields for {port}"
            raise ValueError(msg)
        cage = cages.get(port)
        reading = PortReading(
            port,
            carrier=carrier,
            cage=cage,
            module=module,
            interface=_routeros_interface(row, carrier=carrier),
        )
        if module.get("present") is not False:
            for key, (field_name, unit, scale) in _ROUTEROS_DOM.items():
                if (value := _routeros_number(row.get(key), unit, scale)) is not None:
                    module[field_name] = value
                    if field_name != "wavelength_nm":
                        names = {
                            "temperature_c": "temperature",
                            "voltage_v": "voltage",
                            "tx_bias_ma": "tx_bias",
                        }
                        reading.measurements.append(
                            {
                                "name": names[field_name],
                                "value": value,
                                "unit": "degC" if unit == "C" else unit,
                                "scope": "unassigned" if unit == "mA" else "module",
                            }
                        )
            has_identity = any(key in row for key in _ROUTEROS_IDENTITY)
            if has_identity or module.get("present") is True:
                bases = _routeros_module_data(row, reading)
            else:
                bases = {}
            for direction in ("rx", "tx"):
                measured = _power(row.get(f"sfp-{direction}-power"), millidbm=native)
                if measured is not None:
                    reading.power.append(
                        Power(
                            direction,
                            measured,
                            basis=bases.get(direction, "unspecified"),
                        )
                    )
            if not reading.power:
                reading.gaps.append(
                    {"field": "optical_power", "reason": "DOM power not reported"}
                )
        flags = {
            label: module[key]
            for key, label in (("rx_loss", "rx_los"), ("tx_fault", "tx_fault"))
            if key in module
        }
        if flags:
            reading.flags.append(
                {"scope": "unassigned", "semantics": "current", **flags}
            )
        readings.append(reading)
    return readings


def _cumulus_cage(port: str) -> str:
    return re.sub(r"s\d+$", "", port)


def _split_interface(port: str) -> dict[str, str]:
    return {"breakout_mode": "split"} if port != _cumulus_cage(port) else {}


def _linux_links(output: str) -> list[PortReading]:
    readings = []
    for row in _rows(json.loads(output)):
        port = row.get("ifname")
        if not isinstance(port, str):
            msg = "expected an iproute2 interface name in each link record"
            raise ValueError(msg)
        flags = row.get("flags")
        has_flags = isinstance(flags, list) and all(
            isinstance(flag, str) for flag in flags
        )
        width = "stats64" if isinstance(row.get("stats64"), dict) else "stats"
        stats = row.get(width, {})
        directions = ("rx", "tx")
        if not isinstance(stats, dict) or any(
            not isinstance(stats.get(direction, {}), dict) for direction in directions
        ):
            msg = f"unreadable iproute2 statistics for {port}"
            raise ValueError(msg)
        if not has_flags and not any(stats.get(direction) for direction in directions):
            msg = f"expected iproute2 link state or statistics for {port}"
            raise ValueError(msg)
        if not _NOS_PORT.fullmatch(port):
            continue
        counters: dict[str, Counter] = {}
        names = {}
        units = {}
        for direction in directions:
            for name, raw in stats.get(direction, {}).items():
                if (value := _count(raw)) is None:
                    continue
                key = f"{direction}-{name.replace('_', '-')}"
                counters[key] = value
                names[key] = f"{width}.{direction}.{name}"
                if name == "bytes":
                    units[key] = "bytes"
                elif name in ("packets", "multicast", "dropped", "nohandler"):
                    units[key] = "packets"
                else:
                    units[key] = "events"
        if not has_flags and not counters:
            msg = f"no readable iproute2 counters for {port}"
            raise ValueError(msg)
        interface = _split_interface(port)
        if isinstance(flags, list):
            interface["admin_state"] = "up" if "UP" in flags else "down"
        readings.append(
            PortReading(
                port,
                "LOWER_UP" in flags if isinstance(flags, list) else None,
                counters,
                (row.get("ifindex"), row.get("address"), width),
                _cumulus_cage(port),
                interface=interface,
                counter_names=names,
                counter_units=units,
            )
        )
    return readings


def _cumulus_identity(module: dict[str, Any]) -> dict[str, Any]:
    identity = {
        field: module[key]
        for key, field in (
            ("identifier", "identifier_raw"),
            ("maker", "vendor_name"),
            ("part", "part_number"),
            ("serial", "serial_number"),
            ("revision", "revision"),
            ("diagnostics", "diagnostic_capability"),
            ("medium", "media_technology_raw"),
        )
        if isinstance(module.get(key), str) and module[key].strip()
    }
    form_factor = identity.get("identifier_raw", "").strip("()").strip()
    if form_factor in ("SFP", "SFP+", "SFP28", "QSFP", "QSFP+", "QSFP28", "QSFP-DD"):
        identity["form_factor"] = form_factor
    return identity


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
        if not line.strip():
            continue
        port, *values = (line[a:b].strip() for a, b in pairwise([*starts, len(line)]))
        if not _NOS_PORT.fullmatch(port) or not any(values):
            msg = "unreadable Cumulus pluggables row"
            raise ValueError(msg)
        module = {"present": True, **dict(zip(fields, values, strict=True))}
        readings.append(
            PortReading(
                port,
                cage=_cumulus_cage(port),
                module=module,
                identity=_cumulus_identity(module),
                interface=_split_interface(port),
            )
        )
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
        identity = _cumulus_identity(module)
        if nclu and (code := _count(row.get("identifier"))) is not None:
            identity["identifier_code"] = code
        identity["raw"] = row
        readings.append(
            PortReading(
                port,
                cage=_cumulus_cage(port),
                module={"present": True, **module},
                identity=identity,
                interface=_split_interface(port),
            )
        )
    return readings


_NVUE_ASSEMBLIES = {
    "Optical module": ("fiber", "optical_transceiver"),
    "Passive copper cable": ("copper", "passive_copper_cable"),
    "Active copper cable": ("copper", "active_copper_cable"),
    "Active optical cable": ("fiber", "active_optical_cable"),
}
_NO_OPTICAL_POWER = {
    "field": "optical_power",
    "reason": "No finite optical power in the threshold reply.",
}


def _nvue_detail(output: str) -> list[PortReading]:
    data = yaml.safe_load(output)
    if not isinstance(data, dict) or any(
        not isinstance(port, str)
        or not _NOS_PORT.fullmatch(port)
        or not isinstance(view, dict)
        for port, view in data.items()
    ):
        msg = "expected NVUE transceiver detail"
        raise ValueError(msg)
    readings = []
    for port, view in data.items():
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
        identity = _cumulus_identity(module)
        measurements, flags, powers = _nvue_diagnostics(view, view.get("channel") or {})
        if not (module or measurements or flags or powers):
            msg = (
                f"expected NVUE transceiver status, identity or diagnostics for {port}"
            )
            raise ValueError(msg)
        assembly = _NVUE_ASSEMBLIES.get(str(module.get("medium", "")))
        readings.append(
            PortReading(
                port,
                cage=_cumulus_cage(port),
                module=module,
                power=powers,
                identity=identity,
                interface=_split_interface(port),
                measurements=measurements,
                flags=flags,
                medium=assembly[0] if assembly else None,
                assembly_type=assembly[1] if assembly else None,
            )
        )
    return readings


def _unit_number(value: object, unit: str) -> float | None:
    if isinstance(value, str) and (
        match := re.fullmatch(r"\s*([-+]?\d+(?:\.\d+)?)\s*" + unit + r"\s*", value)
    ):
        number = float(match[1])
        return number if math.isfinite(number) else None
    return None


def _nvue_measure(
    values: dict[str, Any], field: str, unit: str, *, lane: str | None = None
) -> dict[str, Any] | None:
    value = _unit_number(values.get(field), unit)
    if value is None:
        return None
    measure = {
        "name": "tx-bias-current" if field == "current" else field,
        "value": value,
        "unit": "degC" if unit == "C" else unit,
        "scope": "media_lane" if lane is not None else "module",
    }
    if lane is not None:
        measure["lane"] = lane
    for limit in _LIMITS:
        if (
            threshold := _unit_number(values.get(f"{limit}-threshold"), unit)
        ) is not None:
            measure[limit.replace("-", "_")] = threshold
    return measure


def _nvue_diagnostics(
    data: dict[str, Any], channels: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[Power]]:
    measurements = []
    flags = []
    powers = []
    for key, quantity, unit in (
        ("if-temperature", "temperature", "C"),
        ("if-voltage", "voltage", "V"),
    ):
        if measure := _nvue_measure(_nvue_record(data, key), quantity, unit):
            measurements.append(measure)
    for label, channel in channels.items():
        if not isinstance(channel, dict):
            msg = f"expected an NVUE diagnostic object for channel {label}"
            raise ValueError(msg)
        lane = str(label)
        if measure := _nvue_measure(
            _nvue_record(channel, "tx-bias-current"), "current", "mA", lane=lane
        ):
            measurements.append(measure)
        state = {
            key.replace("-", "_"): channel[key]
            for key in ("rx-los", "tx-los", "tx-fault", "tx-disable")
            if isinstance(channel.get(key), bool)
        }
        if state:
            flags.append({"scope": "media_lane", "lane": lane, **state})
        for direction in ("rx", "tx"):
            values = _nvue_record(channel, f"{direction}-power")
            reading = _power(values.get("power"))
            if reading is not None:
                limits = {
                    key: limit
                    for key in _LIMITS
                    if (limit := _power(values.get(f"{key}-threshold"))) is not None
                }
                powers.append(Power(direction, reading, lane, limits))
    return measurements, flags, powers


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
    channels = {
        lane: {"tx-bias-current": reading}
        for lane, reading in dom.get("tx-bias-current", {}).items()
    }
    measurements, flags, _ = _nvue_diagnostics(dom, channels)
    return [
        PortReading(
            port,
            cage=_cumulus_cage(port),
            module={"dom": dom} if dom else {},
            power=powers,
            interface=_split_interface(port),
            measurements=measurements,
            flags=flags,
            gaps=[] if powers else [_NO_OPTICAL_POWER],
        )
    ]


def _nvue_record(data: dict[str, Any], field: str) -> dict[str, Any]:
    value = data.get(field, {})
    if not isinstance(value, dict):
        msg = f"expected an NVUE diagnostic object for {field}"
        raise ValueError(msg)
    return value


def _nvue_thresholds_json(port: str, output: str) -> list[PortReading]:
    data = json.loads(output)
    if not isinstance(data, dict) or (
        data and not data.keys() & {"if-channel", "if-temperature", "if-voltage"}
    ):
        msg = f"expected NVUE threshold fields for {port}"
        raise ValueError(msg)
    channels = _nvue_record(data, "if-channel")
    measurements, flags, powers = _nvue_diagnostics(data, channels)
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
    return [
        PortReading(
            port,
            cage=_cumulus_cage(port),
            module=module,
            power=powers,
            interface=_split_interface(port),
            measurements=measurements,
            flags=flags,
            gaps=[] if powers else [_NO_OPTICAL_POWER],
        )
    ]


def _cumulus_link_state(output: str, *, nclu: bool) -> list[PortReading]:
    data = json.loads(output)
    if not isinstance(data, dict):
        msg = "expected a Cumulus interface state object"
        raise ValueError(msg)
    readings = []
    readable = False
    statuses = {"up": True, "dn": False, "down": False, "unknown": None}
    for port, row in data.items():
        front_panel = _NOS_PORT.fullmatch(port) is not None
        link = row if nclu or not isinstance(row, dict) else row.get("link")
        key = "linkstate" if nclu else "oper-status"
        if (
            not isinstance(link, dict)
            or not isinstance(status := link.get(key), str)
            or status.lower() not in statuses
        ):
            if front_panel:
                msg = f"expected a Cumulus link status for {port}"
                raise ValueError(msg)
            continue
        readable = True
        if not front_panel:
            continue
        carrier = statuses[status.lower()]
        interface: dict[str, Any] = _split_interface(port)
        if link.get("admin-status") in ("up", "down"):
            interface["admin_state"] = link["admin-status"]
        speed = str(link.get("speed", ""))
        if carrier and (match := re.fullmatch(r"(\d+(?:\.\d+)?)\s*([KMG])", speed)):
            interface["speed_bps"] = round(
                float(match[1]) * {"K": 10**3, "M": 10**6, "G": 10**9}[match[2]]
            )
        readings.append(
            PortReading(
                port, carrier=carrier, cage=_cumulus_cage(port), interface=interface
            )
        )
    if data and not readable:
        msg = "expected Cumulus interface link statuses"
        raise ValueError(msg)
    return readings


def _cumulus_asic(port: str, output: str) -> list[PortReading]:
    counters: dict[str, Counter] = {}
    layers, queues, units = {}, {}, {}
    measurements = []
    for name, value in re.findall(r"^\s*((?:HwIf|Soft)\w+):\s*(\d+)\s*$", output, re.M):
        if name == "HwIfOutQLen":
            measurements.append(
                {
                    "name": name,
                    "value": int(value),
                    "unit": "packets",
                    "scope": "unassigned",
                }
            )
            continue
        counters[name] = int(value)
        layers[name] = "asic" if name.startswith("HwIf") else "driver"
        if queue := re.match(r"HwIfOutQ(\d+)", name):
            queues[name] = queue[1]
        if name.endswith("Octets"):
            units[name] = "bytes"
        elif name.endswith(("Pkt", "Pkts", "Drops", "Discards")):
            units[name] = "packets"
        else:
            units[name] = "events"
    if not counters:
        msg = "no supported Cumulus hardware statistics in the ethtool reply"
        raise ValueError(msg)
    return [
        PortReading(
            port,
            counters=counters,
            cage=_cumulus_cage(port),
            interface=_split_interface(port),
            measurements=measurements,
            counter_layers=layers,
            counter_queues=queues,
            counter_units=units,
        )
    ]


def _nvue_phy(port: str, output: str) -> list[PortReading]:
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
    layers, lanes, units = {}, {}, {}
    measurements = []
    for key in counters:
        if key.startswith("rs-num-corr-err-bin"):
            layers[key] = "fec"
            units[key] = "codewords"
        else:
            units[key] = "bits" if key == "phy-received-bits" else "events"
        if lane := re.search(r"(lane\d+)$", key):
            lanes[key] = lane[1]
    for key, raw in data.items():
        if not re.fullmatch(r"(?:raw|symbol|effective)-ber(?:-lane\d+)?", key):
            continue
        try:
            ratio = float(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(raw, bool) or not 0 <= ratio <= 1:
            continue
        measurement = {
            "name": key,
            "value": ratio,
            "unit": "ratio",
            "scope": "unassigned",
        }
        if lane := re.search(r"(lane\d+)$", key):
            measurement["lane"] = lane[1]
        measurements.append(measurement)
    if (minutes := _count(data.get("time-since-last-clear-min"))) is not None:
        measurements.append(
            {
                "name": "time-since-last-clear",
                "value": minutes * 60,
                "unit": "s",
                "scope": "unassigned",
            }
        )
    if not counters and not measurements:
        msg = "no numeric NVUE PHY readings"
        raise ValueError(msg)
    return [
        PortReading(
            port,
            counters=counters,
            cage=_cumulus_cage(port),
            phy=data,
            interface=_split_interface(port),
            measurements=measurements,
            counter_layer="phy",
            counter_layers=layers,
            counter_lanes=lanes,
            counter_units=units,
        )
    ]


def read_ports(
    command: str,
    output: str,
    *,
    routeros_mapping: dict[str, str],
) -> list[PortReading] | None:
    """Read supported commands and return None for other commands."""
    native = ":serialize" in command
    if is_routeros_inventory(command):
        return _routeros_inventory(command, output)
    if "/interface/ethernet/print stats" in command:
        return _routeros_stats(output, routeros_mapping, native=native)
    if "/interface/ethernet/monitor " in command:
        return _routeros_monitor(output, routeros_mapping, native=native)
    if command == "ip -s -s -j link show":
        return _linux_links(output)
    if command in ("nv sh int -o json", "net show interface json"):
        return _cumulus_link_state(output, nclu=command.startswith("net "))
    if match := re.fullmatch(r"ethtool -S (swp\d+(?:s\d+)?)", command):
        return _cumulus_asic(match[1], output)
    if match := re.fullmatch(
        r"nv sh int (swp\d+(?:s\d+)?) link phy-detail -o json", command
    ):
        return _nvue_phy(match[1], output)
    if command in (NVUE_MODULES, "net show interface pluggables json"):
        return _cumulus_modules_json(output, nclu=command.startswith("net "))
    if match := re.fullmatch(
        r"nv sh int (swp\d+(?:s\d+)?) transceiver thresholds -o json", command
    ):
        return _nvue_thresholds_json(match[1], output)
    if command == "ip -br link show":
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        if not lines:
            msg = "expected an iproute2 brief link table"
            raise ValueError(msg)
        readings = []
        for line in lines:
            match = _BRIEF_LINK.fullmatch(line)
            if not match:
                msg = "unreadable iproute2 brief link row"
                raise ValueError(msg)
            port, raw_flags = match.groups()
            if not _NOS_PORT.fullmatch(port):
                continue
            flags = raw_flags.split(",")
            readings.append(
                PortReading(
                    port,
                    carrier="LOWER_UP" in flags,
                    cage=_cumulus_cage(port),
                    interface={
                        **_split_interface(port),
                        "admin_state": "up" if "UP" in flags else "down",
                    },
                )
            )
        return readings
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
