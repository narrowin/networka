# SPDX-License-Identifier: Apache-2.0
"""Read RouterOS MLAG host-entry records from a peer-link capture."""

from __future__ import annotations

import re
from decimal import Decimal
from hashlib import sha256
from typing import TYPE_CHECKING, Any

from network_toolkit import traffic

if TYPE_CHECKING:
    from pathlib import Path


ETHERNET_HEADER_LENGTH = 14
# RouterOS records seen on the wire use a one-byte or little-endian
# four-byte VLAN value, then a bond's MLAG ID and the six-byte address.
HOST_ENTRY = re.compile(
    rb"\x04\x00\x00(?:\x09(?P<vid8>.)|\x08(?P<vid32>..\x00\x00))"
    rb".{8,15}?\x02\x00\x00\x09(?P<mlag_id>.)\x03\x00\x00\x31\x06(?P<mac>.{6})",
    re.DOTALL,
)


def decode(path: Path, mac: str) -> list[dict[str, Any]]:
    """Return recognized records for a MAC in original capture order."""
    mac = mac.lower()
    address = bytes.fromhex(mac.replace(":", ""))
    fields = (
        "frame.number",
        "frame.time_epoch",
        "frame.len",
        "eth.src",
        "eth.dst",
        "@frame",
    )
    args = [
        "-Y",
        "eth.type == 0x88b5 && eth.dst == 01:80:c2:00:00:0e",
        "-T",
        "fields",
        "-E",
        "occurrence=f",
    ]
    for field in fields:
        args.extend(("-e", field))

    entries = []
    for line in traffic.tshark(path, args).splitlines():
        number, stamp, length, source, destination, raw = line.split("\t")
        frame = bytes.fromhex(raw.replace(":", ""))
        if len(frame) != int(length):
            msg = f"MLAG sync frame {number} is truncated in {path.name}"
            raise ValueError(msg)
        for record in HOST_ENTRY.finditer(frame, ETHERNET_HEADER_LENGTH):
            if record["mac"] != address:
                continue
            vlan = int.from_bytes(record["vid8"] or record["vid32"], "little")
            mlag_id = record["mlag_id"][0]
            entries.append(
                {
                    "number": int(number),
                    "epoch_ns": int(Decimal(stamp) * traffic.NS),
                    "length": len(frame),
                    "sha256": sha256(frame).hexdigest(),
                    "source": source,
                    "destination": destination,
                    "protocol": "MLAG sync",
                    "detail": f"VLAN {vlan}, mlag-id {mlag_id}, MAC {mac}",
                    "vlan": vlan,
                    "mlag_id": mlag_id,
                    "mac": mac,
                }
            )
    return entries
