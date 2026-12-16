# SPDX-License-Identifier: Apache-2.0
"""Compare ranked optics findings from two saved inventories."""

from collections import defaultdict
from datetime import datetime
from typing import Any

from network_toolkit.api.optics_comparison import (
    READING_TIME_BASES,
    same_installed_module,
)
from network_toolkit.api.optics_findings import finding_order
from network_toolkit.api.optics_models import Endpoint

_FAULT_FLAGS = {"rx_los", "tx_los", "tx_fault"}
_POWER_REASONS = {"optical-limit-crossed", "optical-warning-crossed"}
_COUNTER_FIELDS = (
    "name",
    "native_name",
    "direction",
    "lane",
    "queue",
    "scope",
    "unit",
    "layer",
)


def _same_physical_port(module: dict[str, Any]) -> bool:
    before, after = module.get("before") or {}, module.get("after") or {}
    return before.get("mapping") == after.get("mapping") == "physical"


def _at(evidence: dict[str, Any]) -> datetime | None:
    at = evidence.get("at")
    if isinstance(at, str) and evidence.get("time_basis") in READING_TIME_BASES:
        return datetime.fromisoformat(at)
    return None


def _later(before: dict[str, Any] | None, after: dict[str, Any] | None) -> bool:
    if not before or not after:
        return False
    left, right = _at(before), _at(after)
    return (
        left is not None
        and right is not None
        and left < right
        and before["time_basis"] == after["time_basis"]
    )


def _signal_flags(
    view: dict[str, Any], finding: dict[str, Any]
) -> dict[tuple[str, str], dict[str, Any]]:
    return {
        (flag["name"], flag["scope"]): flag
        for flag in (view.get("module") or {}).get("flags", [])
        if flag["name"] in _FAULT_FLAGS
        and flag["name"].startswith(finding["direction"])
        and flag["lane"] == finding["lane"]
        and flag["semantics"] == "current"
    }


def _signal_sources(
    view: dict[str, Any], finding: dict[str, Any]
) -> list[dict[str, Any]]:
    if finding["reason"] == "optical-signal-fault":
        return [
            flag["evidence"]
            for flag in _signal_flags(view, finding).values()
            if flag["value"] is True
        ]
    if finding["counters"]:
        return [counter["after_evidence"] for counter in finding["counters"]]
    if finding["optical"]:
        return [finding["optical"]["evidence"]]
    return finding["evidence"]


def _limit_matches(old: dict[str, Any], new: dict[str, Any]) -> bool:
    reading_fields = {"source", "rate_evidence", "reading_time_basis"}
    if {k: v for k, v in old.items() if k not in reading_fields} != {
        k: v for k, v in new.items() if k not in reading_fields
    }:
        return False
    if old.get("device_threshold"):
        return True
    return old.get("source") == new.get("source")


def _power_clear(
    finding: dict[str, Any],
    view: dict[str, Any],
    power_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    optical = finding["optical"]
    original = optical["evidence"]
    limit = optical["limit"]
    kind = limit["kind"]
    for power in view["power"]:
        later_limit = power["limit_details"].get(kind)
        if (
            power["direction"] != finding["direction"]
            or power["lane"] != finding["lane"]
            or power["crossings"]
            or not later_limit
            or not _limit_matches(limit, later_limit)
        ):
            continue
        evidence = power["evidence"]
        if any(
            row["before_evidence"] == original
            and row["after_evidence"] == evidence
            and row["direction"] == power["direction"]
            and row.get("lane") == power["lane"]
            and row.get("interface") == power["interface"]
            and row["basis"] == power["power_basis"]
            and row["before"] == optical["value"]
            and row["after"] == power["dbm"]
            for row in power_rows
        ):
            return [evidence]
    return []


def _counter_signature(counter: dict[str, Any]) -> tuple[Any, ...]:
    evidence = counter["after_evidence"]
    return (
        evidence.get("command"),
        evidence.get("time_basis"),
        *(counter[field] for field in _COUNTER_FIELDS),
    )


def _counter_continues(counter: dict[str, Any], row: dict[str, Any]) -> bool:
    old_source = counter["after_evidence"]
    return (
        row["before_evidence"] == old_source
        and row["before"] == counter["after"]
        and _later(old_source, row["after_evidence"])
    )


def _counter_clear(
    finding: dict[str, Any], counters: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    matching: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    for row in counters:
        if row.get("interface") != finding["endpoint"]["port"]:
            continue
        delta = row["delta"]
        if delta == 0 or (isinstance(delta, list) and delta and not any(delta)):
            matching[_counter_signature(row)].append(row)
    sources = []
    for counter in finding["counters"]:
        match = next(
            (
                row
                for row in matching[_counter_signature(counter)]
                if _counter_continues(counter, row)
            ),
            None,
        )
        if match is None:
            return []
        sources.extend([match["before_evidence"], match["after_evidence"]])
    return sources


def _flags_clear(
    finding: dict[str, Any],
    before_view: dict[str, Any],
    after_view: dict[str, Any],
) -> list[dict[str, Any]]:
    before = _signal_flags(before_view, finding)
    after = _signal_flags(after_view, finding)
    if any(flag["value"] is True for flag in after.values()):
        return []
    sources = []
    for key, flag in before.items():
        if flag["value"] is not True:
            continue
        later_flag = after.get(key)
        if (
            later_flag is None
            or later_flag["value"] is not False
            or not _later(flag["evidence"], later_flag["evidence"])
        ):
            return []
        sources.append(later_flag["evidence"])
    return sources


def _persistent_sources(
    before: dict[str, Any],
    after: dict[str, Any],
    before_view: dict[str, Any],
    after_view: dict[str, Any],
    power: list[dict[str, Any]],
    counters: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if before["reason"] == "carrier-down":
        first, last = before_view["carrier_evidence"], after_view["carrier_evidence"]
        return [last] if _later(first, last) else []
    if before["reason"] == "optical-signal-fault":
        old, new = _signal_flags(before_view, before), _signal_flags(after_view, after)
        return [
            new[key]["evidence"]
            for key in sorted(old.keys() & new.keys())
            if old[key]["value"] is True
            and new[key]["value"] is True
            and _later(old[key]["evidence"], new[key]["evidence"])
        ]
    if before["counters"]:
        latest = {
            (_counter_signature(counter), counter["after_evidence"]["source"])
            for counter in after["counters"]
        }
        return [
            row["after_evidence"]
            for row in counters
            if row.get("interface") == before["endpoint"]["port"]
            and (_counter_signature(row), row["after_evidence"]["source"]) in latest
            and any(
                _counter_signature(counter) == _counter_signature(row)
                and _counter_continues(counter, row)
                for counter in before["counters"]
            )
        ]
    first, last = before["optical"], after["optical"]
    if not first or not last or not _limit_matches(first["limit"], last["limit"]):
        return []
    return [
        row["after_evidence"]
        for row in power
        if row["before_evidence"] == first["evidence"]
        and row["after_evidence"] == last["evidence"]
        and row["direction"] == before["direction"]
        and row.get("lane") == before["lane"]
    ]


def _recovery(
    finding: dict[str, Any],
    before_view: dict[str, Any],
    after_view: dict[str, Any],
    module: dict[str, Any],
    power: list[dict[str, Any]],
    counters: list[dict[str, Any]],
) -> tuple[str, str, list[dict[str, Any]]]:
    if not after_view or before_view["cage"] != after_view["cage"]:
        return "not-reassessed", "No later reading from the same endpoint.", []
    if not _same_physical_port(module):
        return (
            "not-reassessed",
            "No confirmed physical port mapping across both inventories.",
            [],
        )
    reason = finding["reason"]
    if reason == "carrier-down":
        later = after_view["carrier_evidence"]
        if (
            after_view["carrier"] is True
            and later
            and _later(before_view["carrier_evidence"], later)
        ):
            return "recovered", "A later reading confirmed carrier up.", [later]
        return "not-reassessed", "No comparable later reading confirmed carrier up.", []
    if not same_installed_module(module):
        return "not-reassessed", "Module continuity remains unconfirmed.", []
    if reason == "optical-signal-fault":
        evidence = _flags_clear(finding, before_view, after_view)
        if evidence:
            return (
                "recovered",
                "Later readings showed the same signal flags clear.",
                evidence,
            )
        return (
            "not-reassessed",
            "No later reading established that the signal flags cleared.",
            [],
        )
    if finding["counters"]:
        evidence = _counter_clear(finding, counters)
        if not evidence:
            return (
                "not-reassessed",
                "No compatible later interval showed the affected counters flat.",
                [],
            )
        if finding["optical"]:
            power_evidence = _power_clear(finding, after_view, power)
            if not power_evidence:
                return (
                    "not-reassessed",
                    "The affected counters stayed flat. Optical recovery remains unconfirmed.",
                    evidence,
                )
            return (
                "recovered",
                "The affected counters stayed flat and the power crossed back within the limit.",
                [
                    *evidence,
                    *power_evidence,
                ],
            )
        return (
            "recovered",
            "The affected counters stayed flat in a later comparable interval.",
            evidence,
        )
    if reason in _POWER_REASONS:
        evidence = _power_clear(finding, after_view, power)
        if evidence:
            return (
                "recovered",
                "A comparable later power reading was within the applicable limit.",
                evidence,
            )
        return (
            "not-reassessed",
            "No later power reading established recovery under the applicable limit.",
            [],
        )
    return "not-reassessed", "No comparable later evidence established recovery.", []


def _endpoint(finding: dict[str, Any]) -> Endpoint:
    info = finding["endpoint"]
    return info["device"], info["port"]


def _key(finding: dict[str, Any]) -> tuple[str, str, str, str | None, str]:
    return (
        *_endpoint(finding),
        finding["direction"],
        finding["lane"],
        finding["reason"],
    )


def _transition(
    status: str,
    reason: str,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    evidence: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    unique: list[dict[str, Any]] = []
    for source in evidence or []:
        if source not in unique:
            unique.append(source)
    return {
        "status": status,
        "reason": reason,
        "before": before,
        "after": after,
        "evidence": unique,
    }


def _comparable_by_port(
    rows: list[dict[str, Any]],
) -> dict[Endpoint, list[dict[str, Any]]]:
    by_port: dict[Endpoint, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row["status"] == "comparable":
            by_port[row["device"], row["port"]].append(row)
    return by_port


def compare_findings(
    before_views: dict[Endpoint, dict[str, Any]],
    after_views: dict[Endpoint, dict[str, Any]],
    before_findings: list[dict[str, Any]],
    after_findings: list[dict[str, Any]],
    comparison: dict[str, Any],
) -> list[dict[str, Any]]:
    """Correlate ranked findings and verify recovery from later readings."""
    modules = {(row["device"], row["port"]): row for row in comparison["modules"]}
    power = _comparable_by_port(comparison["power"])
    counters = _comparable_by_port(comparison["counters"])
    after_by_key = {_key(finding): finding for finding in after_findings}
    results = []
    for before in before_findings:
        endpoint = _endpoint(before)
        before_view = before_views.get(endpoint, {})
        after_view = after_views.get(endpoint, {})
        if not before_view:
            results.append(
                _transition(
                    "not-reassessed",
                    "The earlier finding has no confirmed physical port.",
                    before,
                    None,
                )
            )
            continue
        port = (endpoint[0], before_view["cage"])
        module = modules.get(port, {})
        key = _key(before)
        after = after_by_key.get(key)
        carrier = before["reason"] == "carrier-down"
        if after is not None and (
            after_view.get("cage") != before_view["cage"]
            or (
                not carrier
                and module.get("status") in {"installed", "removed", "replaced"}
            )
        ):
            after = None
        if after is not None:
            del after_by_key[key]
            same_endpoint = _same_physical_port(module)
            same_signal = carrier or same_installed_module(module)
            evidence = (
                _persistent_sources(
                    before,
                    after,
                    before_view,
                    after_view,
                    power.get(port, []),
                    counters.get(port, []),
                )
                if same_endpoint and same_signal
                else []
            )
            if evidence:
                results.append(
                    _transition(
                        "persistent",
                        "The later inventory ranked the same signal.",
                        before,
                        after,
                        evidence,
                    )
                )
            else:
                reason = (
                    "Module continuity remains unconfirmed."
                    if same_endpoint and not same_signal
                    else "The later finding lacks compatible evidence for the earlier signal."
                )
                results.append(
                    _transition(
                        "not-reassessed",
                        reason,
                        before,
                        after,
                    )
                )
            continue
        status, reason, evidence = _recovery(
            before,
            before_view,
            after_view,
            module,
            power.get(port, []),
            counters.get(port, []),
        )
        results.append(_transition(status, reason, before, None, evidence))
    cutoff = comparison["before"]["last_at"]
    boundary = datetime.fromisoformat(cutoff) if cutoff else None
    for after in after_by_key.values():
        view = after_views.get(_endpoint(after), {})
        evidence = _signal_sources(view, after)
        later = boundary is not None and any(
            (at := _at(item)) is not None and at > boundary for item in evidence
        )
        results.append(
            _transition(
                "new" if later else "not-reassessed",
                "First ranked in the later inventory."
                if later
                else "The finding's evidence does not establish a reading after the earlier inventory.",
                None,
                after,
                evidence,
            )
        )
    return sorted(results, key=lambda row: finding_order(row["after"] or row["before"]))
