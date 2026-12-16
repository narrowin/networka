# SPDX-License-Identifier: Apache-2.0
"""Rank directional findings from optical power, counter and service evidence."""

from collections import defaultdict
from datetime import datetime
from typing import Any

_FRAME_ERRORS = {
    "rx-fcs-error",
    "tx-fcs-error",
    "rx-crc-errors",
    "rx-align-error",
    "rx-frame-errors",
    "rx-jabber",
    "rx-fragment",
}
_UNCORRECTABLE = {"rs-fec-uncorrected", "fc-fec-uncorrected", "effective-errors"}
_OTHER_ERRORS = {
    "rx-errors",
    "tx-errors",
    "rx-error-events",
    "rx-length-error",
    "rx-length-errors",
    "symbol-errors",
}
_DISCARDS = {
    "rx-dropped",
    "HwIfInDiscards",
    "SoftInDiscards",
    "rx-drop",
    "rx-drop-packet",
}
_COUNTER_CATEGORIES = {
    name: category
    for category, names in (
        ("frame-errors", _FRAME_ERRORS),
        ("uncorrectable-errors", _UNCORRECTABLE),
        ("interface-errors", _OTHER_ERRORS),
        ("discards", _DISCARDS),
    )
    for name in names
}


def counter_category(name: str) -> str | None:
    """Identify a normalized counter that contributes to optics findings."""
    return _COUNTER_CATEGORIES.get(name)


def priority_rank(priority: str) -> int:
    return {"High": 1, "Medium": 2, "Low": 3}[priority]


def finding_order(finding: dict[str, Any]) -> tuple[Any, ...]:
    return (
        priority_rank(finding["priority"]),
        -finding["evidence_strength"],
        finding["endpoint"]["device"],
        finding["endpoint"]["port"],
        finding["lane"] or "",
        finding["direction"],
        finding["reason"],
    )


def _finding(
    endpoint: dict[str, Any],
    priority: str,
    strength: int,
    reason: str,
    direction: str,
    next_check: str,
    *,
    evidence: list[dict[str, Any]],
    lane: str | None = None,
    counters: list[dict[str, Any]] | None = None,
    optical: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    module = endpoint["module"]
    classification = endpoint.get("classification") or {}
    identity = {
        name: value
        for name, value in (
            ("vendor_name", module.get("maker")),
            ("part_number", module.get("part")),
            ("serial_number", module.get("serial")),
            ("form_factor", module.get("form_factor") or module.get("identifier")),
            ("revision", module.get("revision")),
            ("standard", classification.get("standard")),
        )
        if value
    }
    if identity:
        identity["evidence"] = endpoint.get("module_evidence")
    return {
        "priority": priority,
        "evidence_strength": strength,
        "reason": reason,
        "endpoint": {"device": endpoint["device"], "port": endpoint["port"]},
        "module_identity": identity or None,
        "direction": direction,
        "lane": lane,
        "next_check": next_check,
        "counters": counters or [],
        "optical": optical,
        "evidence": [
            item for index, item in enumerate(evidence) if item not in evidence[:index]
        ],
        "context": context or {},
    }


def _increased(delta: int | list[int]) -> bool:
    return any(delta) if isinstance(delta, list) else delta > 0


def _counter_change(change: dict[str, Any], interval: dict[str, Any]) -> dict[str, Any]:
    return {
        **change,
        "layer": interval["layer"],
        "seconds": interval["seconds"],
        "before_evidence": interval["before"],
        "after_evidence": interval["after"],
    }


def _counter_sources(counters: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        counter[key]
        for counter in counters
        for key in ("before_evidence", "after_evidence")
    ]


def _latest_intervals(endpoint: dict[str, Any]) -> list[dict[str, Any]]:
    series: dict[tuple[str, str, str], dict[str, Any]] = {}
    for interval in endpoint["intervals"] + endpoint.get("phy_intervals", []):
        # The newest result of a series may be unusable or belong to an earlier module.
        key = (interval["series"], interval["layer"], interval["after"]["time_basis"])
        series.setdefault(key, interval)
    current = endpoint["current_occupancy"]
    return [
        interval
        for interval in series.values()
        if interval["status"] == "comparable" and interval["occupancy"] == current
    ]


def _optical(power: dict[str, Any], kind: str) -> dict[str, Any]:
    limit = power["limit_details"][kind]
    margin = power["dbm"] - limit["value"]
    if kind.startswith("high-"):
        margin = -margin
    return {
        "value": power["dbm"],
        "unit": "dBm",
        "basis": power["power_basis"],
        "margin": round(margin, 3),
        "margin_unit": "dB",
        "limit": limit,
        "evidence": power["evidence"],
    }


def _power_evidence(power: dict[str, Any]) -> list[dict[str, Any]]:
    limit = power["limit"]["source"]
    sources = [
        power["evidence"],
        limit if isinstance(limit, dict) else {"source": limit},
    ]
    if rate := power["limit"].get("rate_evidence"):
        sources.append(rate)
    return sources


def _crossing(power: dict[str, Any]) -> str | None:
    return next(
        (
            kind
            for kind in (
                "receiver-sensitivity",
                "low-alarm",
                "high-alarm",
                "low-warning",
                "high-warning",
            )
            if kind in power["crossings"]
        ),
        None,
    )


def _counter_findings(
    endpoint: dict[str, Any],
    latest: list[dict[str, Any]],
    absorbed: set[tuple[str, str | None]],
) -> list[dict[str, Any]]:
    strong: dict[tuple[str, str | None], list[dict[str, Any]]] = defaultdict(list)
    generic: dict[tuple[str, str | None], list[dict[str, Any]]] = defaultdict(list)
    for interval in latest:
        for change in interval["changes"]:
            if not _increased(change["delta"]):
                continue
            key = (change["direction"], change["lane"])
            if change["name"] in _FRAME_ERRORS or change["name"] in _UNCORRECTABLE:
                strong[key].append(_counter_change(change, interval))
            elif change["name"] in _OTHER_ERRORS:
                generic[key].append(_counter_change(change, interval))
    findings = []
    for (direction, lane), counters in strong.items():
        power = next(
            (
                _optical(reading, kind)
                for reading in endpoint.get("power", [])
                if direction == "rx"
                and reading["direction"] == direction
                and reading["lane"] == lane
                and (kind := _crossing(reading))
                and (kind.startswith("low-") or kind == "receiver-sensitivity")
            ),
            None,
        )
        if power is not None:
            absorbed.add((direction, lane))
        reason = (
            "rx-fcs-or-crc-increased"
            if any(c["name"] in ("rx-fcs-error", "rx-crc-errors") for c in counters)
            else "frame-errors-increased"
            if any(c["name"] in _FRAME_ERRORS for c in counters)
            else "uncorrectable-errors-increased"
        )
        evidence = _counter_sources(counters)
        if power is not None:
            evidence.extend(_power_evidence(power))
            next_check = "Inspect the fiber connections at this receiver. Check transmit power at the far end if it is known, then take another pair of error-counter readings."
        elif direction == "rx":
            next_check = "Check the receive path at this port and its far end. Take another pair of readings to see whether errors keep increasing."
        else:
            next_check = "Confirm the error increase and inspect the affected interface and verified peer."
        findings.append(
            _finding(
                endpoint,
                "High",
                4 if power is not None else 3,
                reason,
                direction,
                next_check,
                evidence=evidence,
                lane=lane,
                counters=counters,
                optical=power,
            )
        )
    for (direction, lane), counters in generic.items():
        if (direction, lane) not in strong:
            findings.append(
                _finding(
                    endpoint,
                    "Medium",
                    2,
                    "interface-errors-increased",
                    direction,
                    "Check the individual error counters and compare another interval.",
                    evidence=_counter_sources(counters),
                    lane=lane,
                    counters=counters,
                )
            )
    return findings


def _discard_finding(endpoint: dict[str, Any]) -> dict[str, Any] | None:
    intervals: dict[tuple[datetime, datetime], list[dict[str, Any]]] = {}
    for interval in endpoint["intervals"]:
        if (
            interval["status"] != "comparable"
            or interval["occupancy"] != endpoint["current_occupancy"]
        ):
            continue
        changes = [
            _counter_change(change, interval)
            for change in interval["changes"]
            if change["name"] in _DISCARDS and _increased(change["delta"])
        ]
        if changes:
            key = (
                datetime.fromisoformat(interval["before"]["at"]),
                datetime.fromisoformat(interval["after"]["at"]),
            )
            bucket = intervals.setdefault(key, [])
            bucket.extend(change for change in changes if change not in bucket)
    windows = []
    previous_end = None
    for (start, end), changes in sorted(
        intervals.items(), key=lambda item: (item[0][1], item[0][0])
    ):
        if previous_end is None or previous_end <= start:
            windows.append(changes)
            previous_end = end
    if len(windows) < 2:
        return None
    counters = [change for changes in windows for change in changes]
    return _finding(
        endpoint,
        "Medium",
        3,
        "repeated-ingress-discards",
        "rx",
        "Check the switch's discard reasons and queue counters for the affected port. Check whether the drops coincide with traffic loss on the service.",
        evidence=_counter_sources(counters),
        counters=counters,
        context={"cause": "unresolved", "service_impact": "unknown"},
    )


def _power_findings(
    endpoint: dict[str, Any],
    latest: list[dict[str, Any]],
    absorbed: set[tuple[str, str | None]],
) -> list[dict[str, Any]]:
    frame_changes = [
        _counter_change(change, interval)
        for interval in latest
        for change in interval["changes"]
        if change["name"] in _FRAME_ERRORS or change["name"] in _UNCORRECTABLE
    ]
    flat = bool(frame_changes) and not any(
        _increased(change["delta"]) for change in frame_changes
    )
    findings = []
    for reading in endpoint.get("power", []):
        direction, lane = reading["direction"], reading["lane"]
        if (direction, lane) in absorbed or not (kind := _crossing(reading)):
            continue
        power = _optical(reading, kind)
        warning = kind.endswith("warning")
        operating = endpoint["carrier"] is True
        findings.append(
            _finding(
                endpoint,
                "Medium" if operating else "Low",
                2 if operating and flat else 1,
                "optical-warning-crossed" if warning else "optical-limit-crossed",
                direction,
                "Repeat the power reading and verify the threshold and peer mapping for this direction.",
                evidence=[
                    *_power_evidence(power),
                    *(_counter_sources(frame_changes) if flat else []),
                ],
                lane=lane,
                optical=power,
                context={
                    "carrier": endpoint["carrier"],
                    "frame_errors_flat": flat if frame_changes else None,
                },
            )
        )
    return findings


def endpoint_findings(
    endpoint: dict[str, Any], *, expected_up: bool | None
) -> list[dict[str, Any]]:
    if endpoint["scope"] == "missing":
        return []
    findings = []
    carrier = endpoint["carrier"]
    module = endpoint["module"]
    if carrier is False and expected_up is True:
        findings.append(
            _finding(
                endpoint,
                "High",
                3,
                "carrier-down",
                "link",
                "Confirm service state and check carrier at both verified endpoints.",
                evidence=[endpoint["carrier_evidence"]],
                context={"expected_up": True},
            )
        )
    if module.get("present") and not (carrier is False and expected_up is not None):
        faults: dict[tuple[str, str | None], list[dict[str, Any]]] = defaultdict(list)
        for flag in module.get("flags", []):
            if (
                flag["value"]
                and flag["semantics"] == "current"
                and flag["name"] in ("rx_los", "tx_fault", "tx_los")
            ):
                faults[flag["name"][:2], flag["lane"]].append(flag["evidence"])
        for (direction, lane), evidence in faults.items():
            if endpoint["carrier_evidence"] is not None:
                evidence.append(endpoint["carrier_evidence"])
            findings.append(
                _finding(
                    endpoint,
                    "Medium" if carrier is True else "Low",
                    1,
                    "optical-signal-fault",
                    direction,
                    "Look up the port's service assignment. If it should be up, check the far-end port and the fiber connection."
                    if expected_up is None and carrier is False
                    else "Confirm the live fault flag and inspect the path in the affected direction.",
                    evidence=evidence,
                    lane=lane,
                    context={"carrier": carrier, "expected_up": expected_up},
                )
            )
    absorbed: set[tuple[str, str | None]] = set()
    latest = _latest_intervals(endpoint)
    findings.extend(_counter_findings(endpoint, latest, absorbed))
    if finding := _discard_finding(endpoint):
        findings.append(finding)
    findings.extend(_power_findings(endpoint, latest, absorbed))
    return sorted(findings, key=finding_order)
