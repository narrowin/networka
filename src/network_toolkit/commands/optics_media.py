# SPDX-License-Identifier: Apache-2.0
"""Render the optics and cabling inventory in either report."""

from html import escape
from math import isfinite
from typing import Any


def _cell(text: str) -> str:
    return escape(" ".join(text.splitlines())).replace("|", "\\|")


def _label(value: Any, unit: str = "") -> str:
    if value is None:
        return "Unreported"
    if isinstance(value, (int, float)):
        return f"{value:g} {unit}".strip()
    return _cell(
        str(value)
        .replace("_", " ")
        .replace("no-separable-connector", "no separable connector")
    )


def _reach_label(medium: str, distance: float) -> str:
    fiber = "single-mode fiber" if medium == "SM" else medium
    length = f"{distance / 1000:g} km" if distance >= 1000 else f"{distance:g} m"
    if "(as reported)" in fiber:
        return f"{fiber} · {length}"
    return f"{fiber} up to {length}"


def module_media_labels(
    media: dict[str, Any], *, include_reach: bool = False
) -> list[str]:
    labels = [
        str(media[key])
        .replace("_", " ")
        .replace("no-separable-connector", "no separable connector")
        for key in ("standard", "assembly_type", "connector")
        if media.get(key) not in (None, "unknown")
    ]
    if (wavelength := media.get("wavelength_nm")) is not None:
        labels.append(f"{wavelength:g} nm")
    for field, label in (("tx_wavelength_nm", "TX"), ("rx_wavelength_nm", "RX")):
        if (wavelength := media.get(field)) is not None:
            labels.append(f"{label} {wavelength:g} nm")
    if (length := media.get("cable_length_m")) is not None:
        labels.append(f"{length:g} m cable")
    if include_reach:
        distances = [
            _reach_label(row["medium"], row["distance_m"])
            for row in media.get("reach") or []
            if isinstance(row.get("medium"), str)
            and type(row.get("distance_m")) in (int, float)
            and isfinite(row["distance_m"])
            and row["distance_m"] >= 0
        ]
        if distances:
            labels.append("Reported reach " + ", ".join(distances))
    if media.get("classification_status") == "conflicting":
        labels.append("Conflicting media evidence")
    return labels


def media_markdown(
    latest: dict[str, Any], *, earlier: dict[str, Any] | None = None
) -> list[str]:
    if not latest["occupied_ports"] and (
        earlier is None or not earlier["occupied_ports"]
    ):
        return []
    captures = (earlier, latest) if earlier is not None else (latest,)
    headers = "Earlier ports | Later ports" if earlier is not None else "Occupied ports"
    separator = " ---: |" * len(captures)
    lines = [
        "## Optics and cabling",
        "",
        "SR means short reach and LR means long reach. Counts refer to occupied physical ports, including each end of a cable assembly.",
        "",
        f"| Reported media or hardware | {headers} |",
        f"| --- |{separator}",
    ]
    for table, field, title, unit in (
        ("standard", "standard", "Media standard", ""),
        ("assembly", "assembly_type", "Assembly type", ""),
        ("medium", "medium", "Transmission medium", ""),
        ("connector", "connector", "Connector", ""),
        ("wavelength", "wavelength_nm", "Wavelength", "nm"),
        ("cable_length", "cable_length_m", "Assembly cable length", "m"),
    ):
        counts = [
            {row[field]: row["occupied_ports"] for row in capture[f"by_{table}"]}
            for capture in captures
        ]
        for value in dict.fromkeys(value for count in counts[::-1] for value in count):
            totals = " | ".join(f"{count.get(value, 0):,}" for count in counts)
            lines.append(f"| {title} · {_label(value, unit)} | {totals} |")
    lines += [
        "",
        "The readings describe the module and any attached cable assembly it identifies. Installed patch-fiber type, route and length need cabling records or a physical check.",
    ]
    if any(capture["conflicting_media_ports"] for capture in captures):
        conflicts = " → ".join(
            f"{capture['conflicting_media_ports']:,}" for capture in captures
        )
        lines.append(f"Physical ports with conflicting media evidence — {conflicts}.")
    cables = [
        {
            (row["assembly_type"], row["vendor_name"], row["part_number"]): row[
                "occupied_ports"
            ]
            for row in capture["cable_parts"]
        }
        for capture in captures
    ]
    if any(cables):
        lines += [
            "",
            "<details><summary>Cable assemblies by vendor and part</summary>",
            "",
            f"| Assembly type | Vendor and part | {headers} |",
            f"| --- | --- |{separator}",
        ]
        for assembly, vendor, part in dict.fromkeys(
            key for count in cables[::-1] for key in count
        ):
            name = " ".join(value for value in (vendor, part) if value) or "Unreported"
            totals = " | ".join(
                f"{count.get((assembly, vendor, part), 0):,}" for count in cables
            )
            lines.append(f"| {_label(assembly)} | {_cell(name)} | {totals} |")
        lines += ["", "</details>"]
    reach = [
        {
            (row["standard"], row["medium"], row["distance_m"]): row["occupied_ports"]
            for row in capture["reported_reach"]
        }
        for capture in captures
    ]
    if any(reach):
        lines += [
            "",
            "<details><summary>Reported module reach by fiber or cable rating</summary>",
            "",
            f"| Media standard | Reported reach | {headers} |",
            f"| --- | --- |{separator}",
        ]
        for standard, medium, distance in dict.fromkeys(
            key for count in reach[::-1] for key in count
        ):
            totals = " | ".join(
                f"{count.get((standard, medium, distance), 0):,}" for count in reach
            )
            lines.append(
                f"| {_label(standard)} | {_cell(_reach_label(medium, distance))} | {totals} |"
            )
        lines += ["", "</details>"]
    return [*lines, ""]
