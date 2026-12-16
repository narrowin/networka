# SPDX-License-Identifier: Apache-2.0
"""Project reported optics media and count occupied physical ports."""

from collections import Counter
from collections.abc import Iterable
from math import isfinite
from typing import Any

from network_toolkit.api.optics_models import Cage

_CABLE_ASSEMBLIES = {
    "active_optical_cable",
    "passive_copper_cable",
    "active_copper_cable",
}


def module_media(cage: Cage) -> dict[str, Any]:
    """Return module media and capabilities in the saved inventory."""
    identity, classification = cage.identity, cage.classification
    return {
        "standard": classification.standard if classification else None,
        "assembly_type": classification.assembly_type
        if classification and classification.assembly_type != "unknown"
        else None,
        "medium": classification.medium
        if classification and classification.medium != "unknown"
        else None,
        "connector": identity.connector_reported if identity else None,
        "wavelength_nm": identity.wavelength_nm if identity else None,
        "tx_wavelength_nm": identity.tx_wavelength_nm if identity else None,
        "rx_wavelength_nm": identity.rx_wavelength_nm if identity else None,
        "reach": (identity.reach or []) if identity else [],
        "cable_length_m": identity.cable_length_m if identity else None,
        "classification_status": classification.status if classification else None,
    }


def media_summary(cages: Iterable[Cage]) -> dict[str, Any]:
    """Count only occupied physical ports, once per value and port."""
    installed = [
        cage
        for cage in cages
        if cage.presence == "present" and cage.mapping == "physical"
    ]
    ports = [module_media(cage) for cage in installed]
    counts = {}
    for name, field in (
        ("standard", "standard"),
        ("assembly", "assembly_type"),
        ("medium", "medium"),
        ("connector", "connector"),
        ("wavelength", "wavelength_nm"),
        ("cable_length", "cable_length_m"),
    ):
        totals = Counter(port[field] for port in ports)
        counts[f"by_{name}"] = [
            {field: value, "occupied_ports": count}
            for value, count in sorted(
                totals.items(),
                key=lambda item: (item[0] is None, -item[1], str(item[0])),
            )
        ]
    reach = Counter(
        (port["standard"], grade, distance)
        for port in ports
        for grade, distance in {
            (reading.get("medium"), reading.get("distance_m"))
            for reading in port["reach"]
            if isinstance(reading.get("medium"), str)
            and type(reading.get("distance_m")) in (int, float)
            and isfinite(reading["distance_m"])
            and reading["distance_m"] >= 0
        }
    )
    cables = Counter(
        (
            port["assembly_type"],
            cage.identity.vendor_name if cage.identity else None,
            cage.identity.part_number if cage.identity else None,
        )
        for cage, port in zip(installed, ports, strict=True)
        if port["assembly_type"] in _CABLE_ASSEMBLIES
    )
    return {
        **counts,
        "occupied_ports": len(ports),
        "conflicting_media_ports": sum(
            port["classification_status"] == "conflicting" for port in ports
        ),
        "reported_reach": [
            {
                "standard": standard,
                "medium": medium,
                "distance_m": distance,
                "occupied_ports": count,
            }
            for (standard, medium, distance), count in sorted(
                reach.items(), key=lambda item: (item[0][0] or "", *item[0][1:])
            )
        ],
        "cable_parts": [
            {
                "assembly_type": assembly,
                "vendor_name": vendor,
                "part_number": part,
                "occupied_ports": count,
            }
            for (assembly, vendor, part), count in sorted(
                cables.items(),
                key=lambda item: (-item[1], *(value or "" for value in item[0])),
            )
        ],
    }
