# SPDX-License-Identifier: Apache-2.0
"""Render the optics and cabling inventory in either report."""

from collections import Counter
from html import escape
from math import isfinite
from typing import Any

_CONNECTION_LABELS = {
    "optical_transceiver": "Optical transceiver",
    "active_optical_cable": "Active optical cable (AOC)",
    "passive_copper_cable": "Passive direct-attach copper (DAC)",
    "active_copper_cable": "Active copper cable",
    "twisted_pair_transceiver": "Twisted-pair transceiver",
}
_PART_LOOKUPS = 5


def _cell(text: str) -> str:
    return escape(" ".join(text.splitlines())).replace("|", "\\|")


def _label(value: Any, unit: str = "") -> str:
    if value is None:
        return "—"
    if isinstance(value, (int, float)):
        return f"{value:g} {unit}".strip()
    return str(value).replace("no-separable-connector", "No separable connector")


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


def _table(
    columns: tuple[str, ...],
    counts: list[dict[tuple[str, ...], int]],
    *,
    group_order: tuple[str, ...] = (),
) -> list[str]:
    if not any(counts):
        return []
    headers = ("Earlier ports", "Later ports") if len(counts) == 2 else ("Ports",)
    lines = [
        "| " + " | ".join((*columns, *headers)) + " |",
        "|" + " --- |" * len(columns) + " ---: |" * len(counts),
    ]
    keys = list(dict.fromkeys(key for capture in counts[::-1] for key in capture))
    if group_order:
        order = {label: index for index, label in enumerate(group_order)}
        keys.sort(key=lambda key: order.get(key[0], len(order)))
    for key in keys:
        cells = [
            *(_cell(label) for label in key),
            *(f"{capture.get(key, 0):,}" for capture in counts),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return [*lines, ""]


def _gap_count(counts: list[int]) -> str:
    if len(counts) == 2:
        return f"{counts[0]:,} earlier, {counts[1]:,} later"
    return f"{counts[0]:,} ports"


def _coverage(captures: tuple[dict[str, Any], ...]) -> list[str]:
    lines = []
    conflicts = [capture["conflicting_media_ports"] for capture in captures]
    if any(conflicts):
        lines += [
            f"- **Conflicting evidence ({_gap_count(conflicts)}).** Check the original claims against the exact part specification before counting these ports under a connection type."
        ]
    for key, label, guidance in (
        (
            "with_part_identity",
            "Media unresolved",
            "The saved replies identify the maker and part but do not establish the media. Match exact parts to manufacturer specifications in the inventory's `parts` metadata, or collect the platform's detailed module view.",
        ),
        (
            "without_part_identity",
            "Module identity incomplete",
            "Capture the maker and part from the switch's module diagnostics where available, or read the physical label.",
        ),
    ):
        gaps = [capture["unidentified_media_ports"].get(key, 0) for capture in captures]
        if any(gaps):
            lines.append(f"- **{label} ({_gap_count(gaps)}).** {guidance}")
    return [*lines, ""] if lines else []


def _reported_values(
    captures: tuple[dict[str, Any], ...],
    key: str,
    field: str,
    heading: str,
    unit: str = "",
) -> list[str]:
    return _table(
        (heading,),
        [
            {
                (_label(row[field], unit),): row["occupied_ports"]
                for row in capture[key]
                if row[field] is not None
            }
            for capture in captures
        ],
    )


def media_markdown(
    latest: dict[str, Any], *, earlier: dict[str, Any] | None = None
) -> list[str]:
    if not latest["occupied_ports"] and (
        earlier is None or not earlier["occupied_ports"]
    ):
        return []
    captures = (earlier, latest) if earlier is not None else (latest,)
    connections: list[dict[tuple[str, ...], int]] = []
    for capture in captures:
        totals: Counter[tuple[str, ...]] = Counter()
        for row in capture["by_connection"]:
            connection = row["connection"]
            label = _CONNECTION_LABELS.get(
                connection, connection.capitalize() if connection else "—"
            )
            totals[label, _label(row["standard"])] += row["occupied_ports"]
        connections.append(totals)
    identified = [
        f"{sum(counts.values()):,} of {capture['occupied_ports']:,}"
        for counts, capture in zip(connections, captures, strict=True)
    ]
    coverage = (
        f"{identified[0]} earlier · {identified[1]} later"
        if earlier is not None
        else identified[0]
    )
    lines = [
        "## Optics and cabling",
        "",
        f"**Occupied physical ports with identified media** — {coverage}.",
        "",
        *_table(
            ("Installed connection", "Media standard"),
            connections,
            group_order=tuple(_CONNECTION_LABELS.values()),
        ),
    ]
    if any(connections):
        lines += [
            "SR means short reach and LR means long reach. Cable assemblies count once per occupied end.",
            "",
        ]
    lines.extend(_coverage(captures))
    if parts := latest["unidentified_parts"]:
        counts: dict[tuple[str, ...], int] = {
            (row["vendor_name"], row["part_number"]): row["occupied_ports"]
            for row in parts[:_PART_LOOKUPS]
        }
        when = " in the later capture" if earlier is not None else ""
        lines += [
            "<details><summary>Parts to verify first</summary>",
            "",
            f"These {len(counts):,} of {len(parts):,} distinct parts could resolve the media on {sum(counts.values()):,} ports{when}. See the full list in `result.json`.",
            "",
            *_table(("Vendor", "Part"), [counts]),
            "</details>",
            "",
        ]
    cables: list[dict[tuple[str, ...], int]] = [
        {
            (
                _CONNECTION_LABELS[row["assembly_type"]],
                row["vendor_name"] or "—",
                row["part_number"] or "—",
            ): row["occupied_ports"]
            for row in capture["cable_parts"]
        }
        for capture in captures
    ]
    if any(cables):
        lengths = _reported_values(
            captures,
            "by_cable_length",
            "cable_length_m",
            "Reported assembly length",
            "m",
        )
        lines += [
            "<details><summary>Cable assemblies and lengths</summary>",
            "",
            *_table(("Cable assembly", "Vendor", "Part"), cables),
            *(
                lengths
                or [
                    "The saved replies identify these assemblies without giving their lengths. Use the cable label or exact part specification.",
                    "",
                ]
            ),
            "</details>",
            "",
        ]
    reach: list[dict[tuple[str, ...], int]] = [
        {
            (
                _label(row["standard"]),
                _reach_label(row["medium"], row["distance_m"]),
            ): row["occupied_ports"]
            for row in capture["reported_reach"]
        }
        for capture in captures
    ]
    specs = [
        *_reported_values(captures, "by_connector", "connector", "Reported connector"),
        *_reported_values(
            captures, "by_wavelength", "wavelength_nm", "Reported wavelength", "nm"
        ),
        *_table(("Media standard", "Reported reach"), reach),
    ]
    if specs:
        lines += [
            "<details><summary>Reported connectors, wavelengths and module reach</summary>",
            "",
            *specs,
            "</details>",
            "",
        ]
    if any(
        row["connection"] in ("optical_transceiver", "fiber")
        for capture in captures
        for row in capture["by_connection"]
    ):
        lines += [
            "For installed patch-fiber grade, route or length, use cabling records or check the physical path. The module can report the fiber it supports and its rated reach.",
            "",
        ]
    return lines
