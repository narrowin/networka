# SPDX-License-Identifier: Apache-2.0
"""Identify the Ethernet frames that could teach a switch a source MAC."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

from network_toolkit import traffic

_ETHERNET = "1"  # TShark's frame.encap_type for Ethernet.
_ETHERNET_HEADER = 14
_VLAN_TYPES = {0x8100, 0x88A8, 0x9100, 0x9200, 0x9300}

_PROTOCOLS: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "vrrp": (
        "VRRP",
        (
            ("version", "vrrp.version"),
            ("vrid", "vrrp.virt_rtr_id"),
            ("priority", "vrrp.prio"),
        ),
    ),
    "icmp": (
        "ICMP",
        (("type", "icmp.type"), ("id", "icmp.ident"), ("seq", "icmp.seq")),
    ),
    "icmpv6": (
        "ICMPv6",
        (
            ("type", "icmpv6.type"),
            ("id", "icmpv6.echo.identifier"),
            ("seq", "icmpv6.echo.sequence_number"),
        ),
    ),
    "arp": (
        "ARP",
        (
            ("op", "arp.opcode"),
            ("spa", "arp.src.proto_ipv4"),
            ("tpa", "arp.dst.proto_ipv4"),
            ("sha", "arp.src.hw_mac"),
            ("tha", "arp.dst.hw_mac"),
        ),
    ),
    "cdp": ("CDP", (("device", "cdp.deviceid"), ("port", "cdp.portid"))),
    "lldp": (
        "LLDP",
        (("system", "lldp.tlv.system.name"), ("chassis", "lldp.chassis.id.mac")),
    ),
    "mndp": ("MNDP", (("identity", "mndp.identity"), ("mac", "mndp.mac"))),
}
_FIELDS = (
    "frame.number",
    "frame.time_epoch",
    "frame.encap_type",
    "frame.cap_len",
    "frame.len",
    "frame.protocols",
    "@frame",
    "_ws.col.protocol",
    "ip.src",
    "ip.dst",
    "ipv6.src",
    "ipv6.dst",
    *(field for _, fields in _PROTOCOLS.values() for _, field in fields),
)


def _first(layers: Mapping[str, Sequence[str]], field: str) -> str:
    return layers.get(field, ("",))[0]


def _ethernet_payload(frame: bytes) -> tuple[int, list[int]]:
    """The inner EtherType or 802.3 length, and the VLAN IDs in wire order."""
    offset = 12
    protocol = int.from_bytes(frame[offset : offset + 2], "big")
    vlans = []
    while protocol in _VLAN_TYPES and len(frame) >= offset + 6:
        vlans.append(int.from_bytes(frame[offset + 2 : offset + 4], "big") & 0x0FFF)
        offset += 4
        protocol = int.from_bytes(frame[offset : offset + 2], "big")
    return protocol, vlans


def _describe(layers: Mapping[str, Sequence[str]], ethertype: int) -> tuple[str, str]:
    protocols = _first(layers, "frame.protocols").split(":")
    kind = next((name for name in protocols if name in _PROTOCOLS), "")
    protocol, fields = _PROTOCOLS.get(kind, ("", ()))
    network = next((name for name in protocols if name in {"ip", "ipv6"}), None)
    if network:
        fields = (("src", f"{network}.src"), ("dst", f"{network}.dst"), *fields)
    details = []
    for label, field in fields:
        value = " ".join(_first(layers, field).split())
        if value:
            if field == "arp.opcode":
                value = {"1": "request", "2": "reply"}.get(value, value)
            details.append(f"{label}={value}")
    if protocol:
        return protocol, " ".join(details)
    payload = f"EtherType {ethertype:#06x}" if ethertype >= 0x0600 else "IEEE 802.3"
    label = _first(layers, "_ws.col.protocol")
    if not label or label.lower().startswith("0x"):
        label = payload
    return label, " ".join((payload, *details))


def decode(path: Path, mac: str) -> list[dict[str, Any]]:
    """Read frames with this outer Ethernet source, in original capture order.

    A partial or unreadable capture cannot establish the exact bytes of a frame.
    The caller separately checks tcpdump's log for dropped frames.
    """
    if re.fullmatch(r"(?:[\da-fA-F]{2}:){5}[\da-fA-F]{2}", mac, re.ASCII) is None:
        msg = f"Invalid Ethernet MAC address: {mac!r}"
        raise ValueError(msg)
    source = bytes.fromhex(mac.replace(":", ""))
    source_mac = source.hex(":")
    # Match the outer source bytes even if a dissector finds another Ethernet header.
    # Select invalid records even if a truncated record does not expose a source MAC.
    selector = (
        f"frame[6:6] == {source_mac} || frame.cap_len != frame.len "
        f"|| frame.cap_len < {_ETHERNET_HEADER} || frame.encap_type != {_ETHERNET}"
    )
    args = ["-Y", selector, "-T", "json"]
    for field in _FIELDS:
        args.extend(("-e", field))
    try:
        packets = json.loads(traffic.tshark(path, args))
    except (subprocess.SubprocessError, json.JSONDecodeError) as error:
        msg = f"Cannot decode {path}: {traffic.tshark_failure(error)}"
        raise ValueError(msg) from error

    frames: list[dict[str, Any]] = []
    for packet in packets:
        layers = packet["_source"]["layers"]
        number = int(_first(layers, "frame.number"))
        if _first(layers, "frame.encap_type") != _ETHERNET:
            msg = f"{path} frame {number} is not Ethernet"
            raise ValueError(msg)
        length = int(_first(layers, "frame.len"))
        cap_len = int(_first(layers, "frame.cap_len"))
        frame = bytes.fromhex(_first(layers, "@frame").replace(":", ""))
        if length < _ETHERNET_HEADER or length != cap_len or cap_len != len(frame):
            msg = (
                f"{path} frame {number} is incomplete ({len(frame)} of {length} bytes)"
            )
            raise ValueError(msg)
        if frame[6:12] != source:
            continue
        ethertype, vlans = _ethernet_payload(frame)
        protocol, detail = _describe(layers, ethertype)
        row: dict[str, Any] = {
            "number": number,
            "epoch_ns": int(Decimal(_first(layers, "frame.time_epoch")) * traffic.NS),
            "source": source_mac,
            "destination": frame[:6].hex(":"),
            "length": length,
            "protocol": protocol,
            "detail": detail,
            "sha256": hashlib.sha256(frame).hexdigest(),
        }
        if vlans:
            row["vlan"] = vlans[0] if len(vlans) == 1 else vlans
        frames.append(row)
    return frames
