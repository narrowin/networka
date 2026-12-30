# SPDX-License-Identifier: Apache-2.0
"""Device-state intent: neutral checks, intent files, run and replay.

A platform module collects replies through `NetworkaClient.run` and keeps
each one as a `Reply`. Its normalizers turn that evidence into neutral fields,
or raise `ValueError` when the evidence cannot decide. The checks here compare
those fields with the expectation and never see command text, so saved
evidence replays to the same verdict without the device.

Every check and every intent run ends in `pass`, `fail` or `error`. `error`
means the state could not be verified and is never a pass.
"""

from __future__ import annotations

import importlib
import json
import math
import re
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import nullcontext
from contextvars import copy_context
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from threading import TIMEOUT_MAX
from typing import TYPE_CHECKING, Any, Literal, TypedDict, get_args

import yaml
from pydantic import ValidationError

from network_toolkit import intent_wait
from network_toolkit.__about__ import __version__
from network_toolkit.exceptions import NetworkToolkitError
from network_toolkit.intent_inputs import (
    GATEWAY_GROUP_MAX,
    GATEWAY_GROUP_MIN,
    MAC_PATTERN,
    NAME_PATTERN,
    PING_COUNT_MAX,
    PING_COUNT_MIN,
    VLAN_ID_MAX,
    VLAN_ID_MIN,
    RoutingProtocol,
    ip_address,
    ipv4_address,
    schema_node,
)
from network_toolkit.inventory.resolve import select_named_target
from network_toolkit.transport.cancellation import (
    cancellable_operation,
    current_cancel,
)

if TYPE_CHECKING:
    from collections.abc import Collection
    from types import ModuleType

    from network_toolkit.client import NetworkaClient
    from network_toolkit.intent_inputs import CheckInputs

Verdict = Literal["pass", "fail", "error"]

_LINUX_INTENT = "network_toolkit.platforms.linux.intent"
PLATFORMS = {
    "cisco_iosxe": "network_toolkit.platforms.cisco_iosxe.intent",
    "cumulus_linux": _LINUX_INTENT,
    "linux": _LINUX_INTENT,
    "mikrotik_routeros": "network_toolkit.platforms.mikrotik_routeros.intent",
}
# Inventory device types a Cumulus Linux switch may carry.
CUMULUS = frozenset({"cumulus_linux", "linux"})

ROUTING_PROTOCOLS = get_args(RoutingProtocol)


class Reply(TypedDict):
    """One command with its device output or error, as saved for replay."""

    command: str
    output: str | None
    error: str | None


@dataclass(frozen=True, slots=True)
class IntentResult:
    """Expected and observed value with the verdict.

    `error` means the evidence cannot decide the check. `reason` says why.
    """

    expected: Any
    observed: Any
    verdict: Verdict
    reason: str | None = None


class IntentError(NetworkToolkitError):
    """An intent file, its evidence, or an item cannot be used."""


def cumulus(device_type: str) -> bool:
    """Whether a device of this type can be a Cumulus Linux switch."""
    return device_type in CUMULUS


def platform(device_type: str) -> ModuleType:
    """Return the readers and normalizers for a Networka device type."""
    if device_type not in PLATFORMS:
        supported = ", ".join(sorted(PLATFORMS))
        msg = f"no intent checks for platform {device_type!r}; supported: {supported}"
        raise IntentError(msg)
    return importlib.import_module(PLATFORMS[device_type])


def read_commands(
    client: NetworkaClient,
    device: str,
    commands: tuple[str, ...],
    run_options: Mapping[str, Any],
    *,
    batch: Callable[
        [NetworkaClient, str, tuple[str, ...], Mapping[str, Any]], dict[str, Reply]
    ]
    | None = None,
) -> dict[str, Reply]:
    """Fetch only missing commands, even when two batches overlap."""
    options = dict(run_options)
    replies: dict[str, Reply] = options.pop("_intent_replies", {})
    missing = tuple(c for c in dict.fromkeys(commands) if c not in replies)
    if missing and batch:
        replies.update(batch(client, device, missing, options))
    else:
        for command in missing:
            replies[command] = run_command(client, device, command, options)
    return {c: replies[c] for c in commands}


def read(
    client: NetworkaClient, device: str, command: str, run_options: Mapping[str, Any]
) -> Reply:
    """Read one command, sharing its reply with other state checks."""
    return read_commands(client, device, (command,), run_options)[command]


def run_command(
    client: NetworkaClient, device: str, command: str, run_options: Mapping[str, Any]
) -> Reply:
    """Run one command and keep its output or error instead of raising."""
    try:
        result = client.run(device, command, **run_options)
    except NetworkToolkitError as error:
        return {"command": command, "output": None, "error": error.message}
    rows = [row for row in result.command_results if row.device == device]
    if len(rows) != 1:
        msg = f"expected one command result for {device}, got {len(rows)}"
        return {"command": command, "output": None, "error": msg}
    return {"command": command, "output": rows[0].output, "error": rows[0].error}


def reply_output(
    evidence: Mapping[str, Any], key: str, command: str | None = None
) -> str:
    """The output of the reply saved under `key`, which must be for `command`.

    `command` defaults to `key`, as readers key replies by their command.
    """
    reply = evidence.get(key)
    if not isinstance(reply, dict):
        msg = f"no {key} reply in the evidence"
        raise ValueError(msg)
    if "error" not in reply or reply["error"] is not None:
        # Only `error: null` marks a successful read.
        error = reply.get("error", "no error field")
        if not isinstance(error, str) or not error:
            error = f"{key} reply error: {error!r}"
        raise ValueError(error)
    if reply.get("command") != (key if command is None else command):
        msg = f"{key} reply is for a different command"
        raise ValueError(msg)
    output = reply.get("output")
    if not isinstance(output, str):
        msg = f"{key} reply has no output"
        raise ValueError(msg)
    return output


def same(expected: Any, observed: Any) -> bool:
    """Equality that also requires the same type, recursively.

    `True` is not `1` and `110` is not `110.0`.
    """
    if type(expected) is not type(observed):
        return False
    if isinstance(expected, dict):
        keys = {(type(key), key) for key in expected}
        return keys == {(type(key), key) for key in observed} and all(
            same(value, observed[key]) for key, value in expected.items()
        )
    if isinstance(expected, list | tuple):
        return len(expected) == len(observed) and all(
            same(a, b) for a, b in zip(expected, observed, strict=True)
        )
    return bool(expected == observed)


def _unique(pairs: list[tuple[Any, Any]]) -> dict[Any, Any]:
    keys = [key for key, _ in pairs]
    if duplicates := sorted({repr(key) for key in keys if keys.count(key) > 1}):
        msg = f"duplicate keys {', '.join(duplicates)}"
        raise ValueError(msg)
    return dict(pairs)


def _no_constant(name: str) -> Any:
    msg = f"{name} is not a JSON number"
    raise ValueError(msg)


def load_json(text: str) -> Any:
    """`json.loads` that rejects duplicate keys and NaN or Infinity."""
    return json.loads(text, object_pairs_hook=_unique, parse_constant=_no_constant)


class _UniqueKeyLoader(yaml.SafeLoader):
    """A safe YAML loader that rejects duplicate mapping keys."""

    def construct_mapping(self, node: Any, deep: bool = False) -> dict[Any, Any]:  # noqa: FBT001, FBT002 - PyYAML signature
        seen: list[Any] = []
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in seen:
                msg = f"duplicate key {key!r}"
                raise yaml.constructor.ConstructorError(
                    None, None, msg, key_node.start_mark
                )
            seen.append(key)
        return super().construct_mapping(node, deep=deep)


def compare(expected: Any, observe: Callable[[], Any]) -> IntentResult:
    """`pass` when the observed value equals `expected` in value and type.

    A `ValueError` from `observe`, for evidence that cannot decide, is `error`.
    """
    try:
        observed = observe()
    except ValueError as error:
        return IntentResult(expected, None, "error", str(error))
    verdict: Verdict = "pass" if same(expected, observed) else "fail"
    return IntentResult(expected, observed, verdict)


# Names and values that reach device commands.
NAME = re.compile(NAME_PATTERN)
MAC = re.compile(MAC_PATTERN)


def name(value: Any, what: str = "name") -> str:
    """`value` if it is a plain device object name such as `bridge` or `ether4`."""
    if not isinstance(value, str) or not NAME.fullmatch(value):
        msg = f"{what} must be a name of letters, digits, '_', '.', '/' or '-', not {value!r}"
        raise ValueError(msg)
    return value


def address(value: Any) -> str:
    """`value` if it is an IPv4 or IPv6 address, as written."""
    try:
        return ip_address(value if isinstance(value, str) else "")
    except ValueError:
        msg = f"dest must be an IP address, not {value!r}"
        raise ValueError(msg) from None


def ping_count(value: Any) -> int:
    """`value` if it is a whole number of pings from 1 to 100."""
    if type(value) is not int or not PING_COUNT_MIN <= value <= PING_COUNT_MAX:
        msg = f"count must be a whole number from {PING_COUNT_MIN} to {PING_COUNT_MAX}, not {value!r}"
        raise ValueError(msg)
    return int(value)


def mac(value: Any) -> str:
    """`value` if it is a MAC address written as six colon-separated byte pairs."""
    if isinstance(value, int) and not isinstance(value, bool):
        msg = f"mac {value!r} was read as a number; quote it in the intent file"
        raise ValueError(msg)
    if not isinstance(value, str) or not MAC.fullmatch(value):
        msg = f"mac must look like 02:00:00:11:00:12, not {value!r}"
        raise ValueError(msg)
    return value


def vlan_id(value: Any) -> int:
    if type(value) is not int or not VLAN_ID_MIN <= value <= VLAN_ID_MAX:
        msg = f"VLAN ID must be an integer from {VLAN_ID_MIN} to {VLAN_ID_MAX}, got {value!r}"
        raise ValueError(msg)
    return value


def gateway_group(value: Any) -> int:
    """`value` if it is a gateway group number from 0 to 4095, as HSRP version 2 allows."""
    if type(value) is not int or not GATEWAY_GROUP_MIN <= value <= GATEWAY_GROUP_MAX:
        msg = f"group must be a whole number from {GATEWAY_GROUP_MIN} to {GATEWAY_GROUP_MAX}, not {value!r}"
        raise ValueError(msg)
    return int(value)


def routing_protocol(value: Any) -> str:
    """`value` if it is a routing protocol the `routing_neighbour` check reads."""
    if value not in ROUTING_PROTOCOLS:
        msg = f"protocol must be one of {', '.join(ROUTING_PROTOCOLS)}, not {value!r}"
        raise ValueError(msg)
    return str(value)


def router_id(value: Any) -> str:
    """`value` if it is a router ID: an IPv4 address such as `10.0.0.1`."""
    try:
        return ipv4_address(value if isinstance(value, str) else "")
    except ValueError:
        msg = f"neighbour must be a router ID such as 10.0.0.1, not {value!r}"
        raise ValueError(msg) from None


def _checked_normalizer(
    device_type: str, check_name: str, params: dict[str, Any], expected: Any
) -> Callable[..., Any]:
    check = validate_check(device_type, check_name, params, expected)
    if check.normalizer is None:
        msg = f"platform {device_type!r} has no {check_name} normalizer"
        raise IntentError(msg)
    function = getattr(platform(device_type), check.normalizer)
    return function  # type: ignore[no-any-return]


def _pick(state: Mapping[str, Any], fields: Collection[str], what: str) -> dict:
    missing = [name for name in fields if name not in state]
    if missing:
        msg = f"{what} has no {', '.join(missing)}"
        raise ValueError(msg)
    return {name: state[name] for name in fields}


def check_vlan_membership(
    evidence: Mapping[str, Any], device_type: str, port: str, vlan: int, expected: str
) -> IntentResult:
    """Compare the effective egress tagging of a VLAN on a bridge port."""
    normalize = _checked_normalizer(
        device_type, "vlan_membership", {"port": port, "vlan": vlan}, expected
    )
    return compare(expected, lambda: normalize(evidence, port, vlan))


def check_bridge_port(
    evidence: Mapping[str, Any],
    device_type: str,
    bridge: str,
    port: str,
    expected: Mapping[str, Any],
) -> IntentResult:
    """Compare `forwarding`, STP `role`, `edge` and the guards of one bridge port.

    Each platform's `bridge_port` declaration defines the allowed values and
    fields. A guard field is true when that guard is on. Missing evidence for
    a supported field gives `error`.
    """
    normalize = _checked_normalizer(
        device_type, "bridge_port", {"bridge": bridge, "port": port}, expected
    )
    wanted = dict(expected)
    what = f"bridge port {bridge}/{port}"
    return compare(
        wanted, lambda: _pick(normalize(evidence, bridge, port), wanted, what)
    )


def check_bridge_ports(
    evidence: Mapping[str, Any],
    device_type: str,
    bridge: str,
    expected: list[str],
) -> IntentResult:
    """Compare the set of ports of a bridge. Both sides are sorted lists."""
    normalize = _checked_normalizer(
        device_type, "bridge_ports", {"bridge": bridge}, expected
    )
    return compare(sorted(expected), lambda: sorted(normalize(evidence, bridge)))


def check_stp_bridge(
    evidence: Mapping[str, Any],
    device_type: str,
    bridge: str,
    expected: Mapping[str, Any],
) -> IntentResult:
    """Compare spanning-tree bridge state.

    Bridge IDs read `0xPPPP.mac` in lower case. `root_port` is `None` on the
    root bridge. Only the fields named in `expected` are compared.
    """
    normalize = _checked_normalizer(
        device_type, "stp_bridge", {"bridge": bridge}, expected
    )
    wanted = dict(expected)
    what = f"bridge {bridge}"
    return compare(wanted, lambda: _pick(normalize(evidence, bridge), wanted, what))


def check_stp_mode(
    evidence: Mapping[str, Any], device_type: str, bridge: str, expected: str
) -> IntentResult:
    """Compare the spanning-tree protocol of a bridge, `none` when it is off."""
    normalize = _checked_normalizer(
        device_type, "stp_mode", {"bridge": bridge}, expected
    )
    return compare(expected, lambda: normalize(evidence, bridge))


def check_mlag(
    evidence: Mapping[str, Any],
    device_type: str,
    bridge: str,
    expected: Mapping[str, Any],
) -> IntentResult:
    """Compare MLAG peer state: `connected`, `role` and the platform's `state` word.

    `role` is `primary` or `secondary`. Only the fields named in `expected`
    are compared.
    """
    normalize = _checked_normalizer(device_type, "mlag", {"bridge": bridge}, expected)
    wanted = dict(expected)
    what = f"MLAG on {bridge}"
    return compare(wanted, lambda: _pick(normalize(evidence, bridge), wanted, what))


def check_lacp_member(
    evidence: Mapping[str, Any],
    device_type: str,
    bond: str,
    member: str,
    expected: Mapping[str, bool],
) -> IntentResult:
    """Compare LACP state flags of a bond member on both the actor and partner side.

    For example `{"synchronization": True, "collecting": True,
    "distributing": True}`. The result holds `{"actor": ..., "partner": ...}`.
    """
    normalize = _checked_normalizer(
        device_type, "lacp_member", {"bond": bond, "member": member}, expected
    )
    wanted = dict(expected)
    what = f"{bond} member {member}"

    def observe() -> dict[str, dict | None]:
        state = normalize(evidence, bond, member)
        # A member without an LACP partner, such as one that is down, fails.
        partner = state.get("partner")
        return {
            "actor": _pick(state["actor"], wanted, what),
            "partner": None if partner is None else _pick(partner, wanted, what),
        }

    return compare({"actor": wanted, "partner": wanted}, observe)


def check_lacp_actor(
    evidence: Mapping[str, Any],
    device_type: str,
    bond: str,
    member: str,
    expected: Mapping[str, bool],
) -> IntentResult:
    """Compare local LACP flags after the partner has timed out or while active."""
    normalize = _checked_normalizer(
        device_type, "lacp_actor", {"bond": bond, "member": member}, expected
    )
    wanted = dict(expected)
    what = f"{bond} member {member} actor"
    return compare(
        wanted, lambda: _pick(normalize(evidence, bond, member)["actor"], wanted, what)
    )


def check_lacp_partner_system(
    evidence: Mapping[str, Any],
    device_type: str,
    bond: str,
    member: str,
    expected: Mapping[str, Any],
) -> IntentResult:
    """Compare the LACP system `priority` and `mac` a bond member's partner sends.

    MLAG peers must present one system ID, so the partner of every member of
    an MLAG bond reports the same value.
    """
    normalize = _checked_normalizer(
        device_type, "lacp_partner_system", {"bond": bond, "member": member}, expected
    )
    wanted = dict(expected)
    what = f"{bond} member {member} partner"

    def observe() -> dict[str, Any]:
        state = normalize(evidence, bond, member)
        if "partner_system" not in state:
            msg = "no LACP partner"
            raise ValueError(msg)
        return _pick(state["partner_system"], wanted, what)

    return compare(wanted, observe)


def check_bond_members(
    evidence: Mapping[str, Any], device_type: str, bond: str, expected: list[str]
) -> IntentResult:
    """Compare the member ports of a bond. Both sides are sorted lists."""
    normalize = _checked_normalizer(
        device_type, "bond_members", {"bond": bond}, expected
    )
    return compare(sorted(expected), lambda: sorted(normalize(evidence, bond)))


def check_host_entry(
    evidence: Mapping[str, Any],
    device_type: str,
    bridge: str,
    mac: str,
    expected: str | None,
) -> IntentResult:
    """Compare the port a bridge host table entry points to, `None` for no entry."""
    normalize = _checked_normalizer(
        device_type, "host_entry", {"bridge": bridge, "mac": mac}, expected
    )
    return compare(expected, lambda: normalize(evidence, bridge, mac))


def check_interface_up(
    evidence: Mapping[str, Any],
    device_type: str,
    interface: str,
    *,
    expected: bool = True,
) -> IntentResult:
    """Compare whether an interface has carrier."""
    normalize = _checked_normalizer(
        device_type, "interface_up", {"interface": interface}, expected
    )
    return compare(expected, lambda: normalize(evidence, interface))


def check_ping(
    evidence: Mapping[str, Any],
    device_type: str,
    dest: str,
    count: int,
    interface: str | None,
    expected: Mapping[str, Any],
    *,
    vrf: str | None = None,
    interval_ms: int | None = None,
    src_address: str | None = None,
    size: int | None = None,
    do_not_fragment: bool | None = None,
) -> IntentResult:
    """Compare a ping from the device: `received` and `reachable`.

    `reachable` means every ping was answered. Only the fields named in
    `expected` are compared; a loss tolerance is not a field. `interface`,
    `vrf` and the RouterOS ping options are checked against the platform's
    input model before reaching its normalizer.
    """
    extra = {
        key: value
        for key, value in {
            "interval_ms": interval_ms,
            "src_address": src_address,
            "size": size,
            "do_not_fragment": do_not_fragment,
        }.items()
        if value is not None
    }
    params: dict[str, Any] = {"dest": dest, "count": count, **extra}
    if interface is not None:
        params["interface"] = interface
    if vrf is not None:
        params["vrf"] = vrf
    normalize = _checked_normalizer(device_type, "ping", params, expected)
    wanted = dict(expected)
    what = f"ping {dest}"
    return compare(
        wanted,
        lambda: _pick(
            normalize(evidence, dest, count, interface, vrf, **extra), wanted, what
        ),
    )


def check_gateway_group(
    evidence: Mapping[str, Any],
    device_type: str,
    interface: str,
    group: int,
    expected: Mapping[str, Any],
) -> IntentResult:
    """Compare a first-hop gateway group on an interface: `state`, `address`, `priority`.

    `state` is `active` for the device that answers for the virtual
    address, `standby` for the one that takes over, and `other` for any
    other state. `address` is the virtual address. Only the fields named in
    `expected` are compared.
    """
    normalize = _checked_normalizer(
        device_type, "gateway_group", {"interface": interface, "group": group}, expected
    )
    wanted = dict(expected)
    what = f"gateway group {group} on {interface}"
    return compare(
        wanted, lambda: _pick(normalize(evidence, interface, group), wanted, what)
    )


def check_routing_neighbour(
    evidence: Mapping[str, Any],
    device_type: str,
    protocol: str,
    neighbour: str,
    expected: Mapping[str, Any] | None,
) -> IntentResult:
    """Compare a routing protocol neighbour, named by its router ID: `up`, `state`, `interface`.

    `up` is true for `FULL`, and for `2WAY` between two routers that are
    neither DR nor BDR; `state` is the protocol state in lower case.
    A neighbour the device does not list is observed as
    `null`, but only where the evidence shows that the protocol runs, so
    `expected=None` states that the neighbour is gone. Only the fields named
    in `expected` are compared; a listed neighbour against `None` shows all.
    """
    normalize = _checked_normalizer(
        device_type,
        "routing_neighbour",
        {"protocol": protocol, "neighbour": neighbour},
        expected,
    )
    wanted = None if expected is None else dict(expected)
    what = f"{protocol} neighbour {neighbour}"

    def observe() -> dict[str, Any] | None:
        state = normalize(evidence, protocol, neighbour)
        if state is None or wanted is None:
            return state  # type: ignore[no-any-return]
        return _pick(state, wanted, what)

    return compare(wanted, observe)


# Intent files: run every item against the devices, save the evidence, replay it.

ITEM_KEYS = {
    "name",
    "device",
    "check",
    "params",
    "expected",
    "source",
    "control",
    "watch",
    "compare",
}
INTENT_FILE = "intent.yaml"
EVIDENCE_FILE = "evidence.json"
RESULTS_FILE = "results.json"
# The layout of evidence.json that replay reads. Raise it when older evidence
# would be judged differently. Evidence saved without it is 1.
EVIDENCE_FORMAT = 2
WATCH_FORMAT = 3
WATCH_SECONDS = {"type": "number", "minimum": 1e-9, "maximum": TIMEOUT_MAX}


@dataclass(frozen=True, slots=True)
class Check:
    """How to read and evaluate one named check.

    `reader` names a function of the platform module, called with the
    client, the device and the parameters in the input model's declared order.
    `reader_params` selects only the arguments used for a shared reading.
    `normalizer` names the platform normalizer used by a shared comparison.
    """

    inputs: type[CheckInputs]
    reader: str
    evaluate: Callable[[Mapping[str, Any], str, Mapping[str, Any], Any], IntentResult]
    normalizer: str | None = None
    description: str = ""
    example: dict[str, Any] = field(default_factory=dict)
    conditions: tuple[str, ...] = ()
    watchable: bool = False
    unchanged: tuple[str, ...] = ()
    reader_params: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class IntentItem:
    """One item of an intent file. `where` names the file and item for errors."""

    device: str
    check: str
    expected: Any
    params: dict[str, Any] = field(default_factory=dict)
    name: str | None = None
    source: str | None = None
    where: str = field(default="", compare=False)
    watch: dict[str, float] | None = None
    comparison: dict[str, Any] | None = None
    directory: Path = field(default=Path("."), compare=False)
    in_watch: bool = False
    control: str | None = None

    def to_yaml(self) -> dict[str, Any]:
        """The item as written to an intent file."""
        item: dict[str, Any] = {"name": self.name} if self.name is not None else {}
        item |= {"device": self.device, "check": self.check}
        if self.params:
            item["params"] = self.params
        if self.expected or not self.comparison:
            item["expected"] = self.expected
        if self.control is not None:
            item["control"] = self.control
        if self.watch:
            item["watch"] = self.watch
        if self.comparison:
            item["compare"] = self.comparison
        if self.source is not None:
            item["source"] = self.source
        return item


@dataclass(frozen=True, slots=True)
class IntentReport:
    """Results in item order, the overall verdict and the evidence they came from."""

    verdict: Verdict
    results: list[tuple[IntentItem, IntentResult]]
    evidence: dict[str, Any]
    wait: dict[str, Any] | None = None

    def to_json(self) -> dict[str, Any]:
        """The content of `results.json`."""
        items = [
            {
                "name": item.name,
                "source": item.source,
                **({"control": item.control} if item.control is not None else {}),
                "device": item.device,
                "check": item.check,
                "expected": result.expected,
                "observed": result.observed,
                "verdict": result.verdict,
                "reason": result.reason,
            }
            for item, result in self.results
        ]
        return {
            "verdict": self.verdict,
            "items": items,
            **({"wait": self.wait} if self.wait is not None else {}),
        }

    def to_bytes(self) -> bytes:
        """The exact bytes of `results.json`, written by a run and compared by replay."""
        return (json.dumps(self.to_json(), indent=2) + "\n").encode("utf-8")


def claim(platform_name: str, checks: Mapping[str, Check]) -> None:
    """Verify the reader and normalizer of each platform declaration."""
    module = platform(platform_name)
    for check_name, check in checks.items():
        if missing := _missing_implementation(module, check):
            msg = f"{platform_name} check {check_name!r} has no {missing}"
            raise IntentError(msg)


def _missing_implementation(module: ModuleType, check: Check) -> str | None:
    return next(
        (
            name
            for name in (check.reader, check.normalizer)
            if name is not None and not callable(getattr(module, name, None))
        ),
        None,
    )


def checks_for_platform(device_type: str) -> dict[str, Check]:
    """The checks declared by this platform."""
    return dict(platform(device_type).CHECKS)


def check_definition(device_type: str, check: str) -> Check | None:
    """Look up one check in the selected platform's declarations."""
    return checks_for_platform(device_type).get(check)


def validate_intent(intent: Any) -> list[Check]:
    """Validate an intent file or SDK items without inventory."""
    _require_items(intent)
    checks = [
        validate(_numbered_item(item, number)) for number, item in enumerate(intent, 1)
    ]
    _controls(intent)
    return checks


def _controls(items: list[IntentItem]) -> dict[int, int]:
    """Map each dependent to one required check on the same device, in either order."""
    links: dict[int, int] = {}
    for i, item in enumerate(items):
        if item.control is None:
            continue
        location = item.where or f"item {i + 1}"
        matches = [
            j
            for j, other in enumerate(items)
            if other.device == item.device and other.name == item.control
        ]
        if len(matches) != 1:
            msg = f"{location}: expected one control named {item.control!r} on {item.device}, found {len(matches)}"
            raise IntentError(msg)
        (j,) = matches
        if i == j or items[j].control is not None:
            msg = f"{location}: a control cannot refer to itself or another control"
            raise IntentError(msg)
        if item.watch or items[j].watch or item.in_watch or items[j].in_watch:
            msg = f"{location}: a control and its dependent cannot use watch"
            raise IntentError(msg)
        links[i] = j
    return links


def _require_items(intent: Any) -> None:
    if not isinstance(intent, list) or not intent:
        msg = "an intent must be a non-empty list of items"
        raise IntentError(msg)


def _numbered_item(item: Any, number: int) -> IntentItem:
    if not isinstance(item, IntentItem):
        msg = f"item {number}: an intent item must be an IntentItem, not {type(item).__name__}"
        raise IntentError(msg)
    return item if item.where else replace(item, where=f"item {number}")


def validate(item: IntentItem) -> Check:
    """Validate an inventory-free item against one complete platform definition."""
    _validate_common(item)
    definitions = [checks_for_platform(device_type) for device_type in PLATFORMS]
    variants = [checks[item.check] for checks in definitions if item.check in checks]
    if not variants:
        known = {name for checks in definitions for name in checks}
        msg = f"{item.where}: unknown check {item.check!r}; known: {', '.join(sorted(known))}"
        raise IntentError(msg)
    problems = []
    for check in variants:
        try:
            _validate_inputs(check, item)
        except IntentError as error:
            problems.append(error)
        else:
            return check
    raise problems[0]


def _validate_common(item: IntentItem) -> None:
    if not isinstance(item, IntentItem):
        msg = f"an intent item must be an IntentItem, not {type(item).__name__}"
        raise IntentError(msg)
    if type(item.check) is not str or not item.check:
        msg = f"{item.where}: check must be a name"
        raise IntentError(msg)
    if type(item.device) is not str or not item.device:
        msg = f"{item.where}: device must be a name"
        raise IntentError(msg)
    for key in ("name", "source"):
        if (value := getattr(item, key)) is not None and type(value) is not str:
            msg = f"{item.where}: {key} must be a string"
            raise IntentError(msg)
    if item.control is not None and (
        not isinstance(item.control, str) or not item.control.strip()
    ):
        msg = f"{item.where}: control must name a check on the same device"
        raise IntentError(msg)
    if not isinstance(item.params, dict):
        msg = f"{item.where}: params must be a mapping, not {item.params!r}"
        raise IntentError(msg)


def validate_check(
    device_type: str, check: str, params: dict[str, Any], expected: Any
) -> Check:
    """Validate the inputs of a check called directly with already saved replies."""
    return _resolve(IntentItem("", check, expected, params, where=check), device_type)


def _input_problem(inputs: type[CheckInputs], error: ValidationError) -> str:
    details = []
    schema = inputs.model_json_schema()
    definitions = schema.get("$defs", {})
    for problem in error.errors(include_url=False):
        location = problem["loc"]
        path = ".".join(map(str, location))
        if problem["type"] == "string_pattern_mismatch":
            field = schema
            for key in location:
                field = schema_node(
                    field.get("properties", {}).get(key, {}), definitions
                )
            if description := field.get("description"):
                details.append(f"{path}: {description}")
                continue
        if problem["type"] in {"extra_forbidden", "too_short"} and location:
            section = str(location[0])
            fields = _input_fields(schema["properties"][section], definitions)
            if problem["type"] == "extra_forbidden" and len(location) in (2, 3):
                key = f"{section}.{location[-1]}"
                choices = (
                    f"Allowed fields: {', '.join(fields)}."
                    if fields
                    else "No fields are accepted here."
                )
                details.append(f"Unknown field {key}. {choices}")
                continue
            if (
                problem["type"] == "too_short"
                and section == "expected"
                and fields
                and problem.get("input") == {}
            ):
                details.append(
                    f"{section}: select at least one of {', '.join(fields)}."
                )
                continue
        details.append(f"{path}: {problem['msg']}")
    return " ".join(details)


def _input_fields(schema: dict[str, Any], definitions: dict[str, Any]) -> list[str]:
    schema = schema_node(schema, definitions)
    if "anyOf" in schema:
        return list(
            dict.fromkeys(
                field
                for variant in schema["anyOf"]
                for field in _input_fields(variant, definitions)
            )
        )
    return list(schema.get("properties", {}))


def _require_json_values(value: Any, path: str) -> None:
    """Require plain JSON values in the original SDK or YAML inputs."""
    match type(value):
        case t if t is dict:
            for key, child in value.items():
                if type(key) is not str:
                    msg = f"{path}: keys must be plain strings"
                    raise ValueError(msg)
                _require_json_values(child, f"{path}.{key}")
        case t if t is list:
            for index, child in enumerate(value):
                _require_json_values(child, f"{path}[{index}]")
        case t if t is float and math.isfinite(value):
            return
        case t if t in (str, int, bool, type(None)):
            return
        case t:
            msg = f"{path}: use a plain JSON value, not {t.__name__}"
            raise ValueError(msg)


def _validate_inputs(check: Check, item: IntentItem, device_type: str = "") -> None:
    location = item.where
    if device_type and item.device:
        location += f": {item.device} ({device_type}), {item.check}"
    if item.watch is not None or item.comparison is not None or item.in_watch:
        if not check.watchable:
            msg = f"{location}: this check does not support watch or compare"
            raise IntentError(msg)
        if item.watch is not None:
            check_timing(item.watch, location, standalone=True)
        if item.comparison is not None:
            if not check.unchanged:
                msg = f"{location}: this check requires an exact expectation and does not support compare"
                raise IntentError(msg)
            _comparison(item, check)
    try:
        if item.comparison and not item.expected:
            # There is no literal expectation until the reference is resolved.
            try:
                check.inputs.model_validate({"params": item.params})
            except ValidationError as error:
                if any(
                    e["loc"] != ("expected",) or e["type"] != "missing"
                    for e in error.errors()
                ):
                    raise
        else:
            check.inputs.model_validate(
                {"params": item.params, "expected": item.expected}
            )
        # Strict Pydantic fields can still accept subclasses of built-in types.
        # The judge and saved YAML both use the original values.
        _require_json_values(item.params, "params")
        _require_json_values(item.expected, "expected")
    except ValidationError as error:
        msg = f"{location}: {_input_problem(check.inputs, error)}"
        raise IntentError(msg) from None
    except ValueError as error:
        msg = f"{location}: {error}"
        raise IntentError(msg) from None


def load_intent(
    path: str | Path, *, contents: str | None = None, validate_inputs: bool = True
) -> list[IntentItem]:
    """Read and strictly validate an intent file: a YAML list of items.

    Callers resolving inventory can defer the check's input validation to
    that lookup by passing `validate_inputs=False`.
    When supplied, `contents` is parsed with `path` used for diagnostics.
    """
    path = Path(path)
    try:
        if contents is None:
            contents = path.read_text(encoding="utf-8")
        data = yaml.load(contents, Loader=_UniqueKeyLoader)  # noqa: S506 - a SafeLoader subclass
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        msg = f"{path}: cannot read the intent file: {error}"
        raise IntentError(msg) from None
    if not isinstance(data, list) or not data:
        msg = f"{path}: the intent file must be a non-empty list of items"
        raise IntentError(msg)
    items = [
        parse_item(raw, f"{path} item {n}", directory=path.parent)
        for n, raw in enumerate(data, 1)
    ]
    if validate_inputs:
        validate_intent(items)
    return items


def check_timing(raw: Any, where: str, *, standalone: bool) -> None:
    keys = {"interval_s", "max_interval_s"}
    if standalone:
        keys.add("duration_s")
    if (
        not isinstance(raw, dict)
        or set(raw) != keys
        or any(
            type(v) not in (int, float) or not 1e-9 <= v <= TIMEOUT_MAX
            for v in raw.values()
        )
        or raw["interval_s"]
        > min(raw["max_interval_s"], raw.get("duration_s", math.inf))
    ):
        msg = f"{where}: require positive, finite seconds for {sorted(keys)} with interval_s no larger than the other times"
        raise IntentError(msg)


def _comparison(item: IntentItem, check: Check) -> None:
    comp = item.comparison
    if not isinstance(comp, dict) or set(comp) != {"with", "unchanged"}:
        msg = f"{item.where}: compare requires with and unchanged"
        raise IntentError(msg)
    ref = comp["with"]
    if ref != "test_start" and not (
        isinstance(ref, dict)
        and set(ref) == {"run"}
        and isinstance(ref["run"], str)
        and ref["run"].strip()
    ):
        msg = f"{item.where}: compare.with needs a saved run or test_start"
        raise IntentError(msg)
    fields = comp["unchanged"]
    if not (
        isinstance(fields, list)
        and fields
        and all(isinstance(k, str) and k in check.unchanged for k in fields)
        and len(fields) == len(set(fields))
        and isinstance(item.expected, dict)
        and not set(fields).intersection(item.expected)
    ):
        msg = f"{item.where}: compare.unchanged requires unique fields distinct from expected, choose from {list(check.unchanged)}"
        raise IntentError(msg)


def parse_item(
    raw: Any, where: str, *, directory: Path | None = None, step: bool = False
) -> IntentItem:
    """Read common item keys, leaving check inputs for platform validation."""
    if not isinstance(raw, dict):
        msg = f"{where}: an item must be a mapping"
        raise IntentError(msg)
    if isinstance(raw.get("name"), str):
        where += f" ({raw['name']})"
    if unknown := set(raw) - ITEM_KEYS:
        names = sorted(map(repr, unknown))
        msg = f"{where}: unknown keys {', '.join(names)}; allowed: {sorted(ITEM_KEYS)}"
        raise IntentError(msg)
    required = {"device", "check"}
    if "compare" not in raw:
        required.add("expected")
    if missing := required - set(raw):
        msg = f"{where}: missing keys {sorted(missing)}"
        raise IntentError(msg)
    if "control" in raw:
        if directory is None:
            msg = f"{where}: control is only available in standalone intent files"
            raise IntentError(msg)
        if raw["control"] is None:
            msg = f"{where}: control must name a check on the same device"
            raise IntentError(msg)
    if "watch" in raw:
        if directory is None:
            msg = f"{where}: use watch_state on a test or step"
            raise IntentError(msg)
        check_timing(raw["watch"], where, standalone=True)
    if "compare" in raw:
        comp = raw["compare"]
        ref = comp.get("with") if isinstance(comp, dict) else None
        if not (
            (step and ref == "test_start")
            or (directory is not None and isinstance(ref, dict))
        ):
            msg = f"{where}: use a saved run for intent and test_start for step or watch_state checks"
            raise IntentError(msg)
        if "expected" in raw and not raw["expected"]:
            msg = f"{where}: omit expected or select at least one field"
            raise IntentError(msg)
    item = IntentItem(
        raw["device"],
        raw["check"],
        raw.get("expected", {}),
        raw.get("params", {}),
        raw.get("name"),
        raw.get("source"),
        where,
        raw.get("watch"),
        raw.get("compare"),
        directory or Path("."),
        control=raw.get("control"),
    )
    _validate_common(item)
    return item


def _resolve(item: IntentItem, device_type: str) -> Check:
    """The check for this item on this platform, or an error naming the item."""
    try:
        checks = checks_for_platform(device_type)
    except IntentError as error:
        msg = f"{item.where}: device {item.device!r}: {error.message}"
        raise IntentError(msg) from None
    check = checks.get(item.check)
    if check is None:
        choices = ", ".join(sorted(checks))
        location = (
            f"{item.where}: {item.device}: " if item.device else f"{item.where}: "
        )
        msg = f"{location}{device_type} does not support {item.check!r}. Available checks: {choices}."
        raise IntentError(msg)
    _validate_inputs(check, item, device_type)
    return check


def _reading(check: Check, item: IntentItem) -> dict[str, Any]:
    """The key of the one reading an item needs: reader and its arguments.

    Optional params that are not given are left off the end of `args`, so
    the reader gets its defaults and adding an optional param keeps
    existing keys.
    """
    definition = check.inputs.model_fields["params"].annotation
    assert definition is not None
    names = list(
        check.reader_params
        if check.reader_params is not None
        else definition.__annotations__
    )
    while names and names[-1] not in item.params:
        names.pop()
    return {"reader": check.reader, "args": [item.params.get(key) for key in names]}


def _rollup(results: list[IntentResult]) -> Verdict:
    verdicts = {result.verdict for result in results}
    return "fail" if "fail" in verdicts else "error" if "error" in verdicts else "pass"


def _evaluate(item: IntentItem, saved: Any) -> IntentResult:
    """One item from the saved evidence of its device; never raises."""

    def error(reason: str) -> IntentResult:
        return IntentResult(item.expected, None, "error", reason)

    if not isinstance(saved, dict) or not isinstance(saved.get("device_type"), str):
        return error(f"no evidence for device {item.device}")
    try:
        check = _resolve(item, saved["device_type"])
    except IntentError as failure:
        return error(failure.message)
    key = _reading(check, item)
    readings = saved.get("readings")
    if not isinstance(readings, list):
        return error(f"the evidence of {item.device} has no list of readings")
    matching = [
        r
        for r in readings
        if isinstance(r, dict)
        and same(
            key,
            {"reader": r.get("reader"), "args": r.get("args")},
        )
    ]
    if len(matching) == 1 and "error" in matching[0]:
        # A reading whose collection recorded any error decides no item that
        # uses it; a successful reading has no error key.
        failed = matching[0]["error"]
        return error(
            failed
            if isinstance(failed, str) and failed
            else f"reading error: {failed!r}"
        )
    found = [r.get("replies") for r in matching]
    if len(found) != 1 or not isinstance(found[0], dict):
        return error(
            f"expected one {key['reader']} reading of {item.device}, found {len(found)}"
        )
    try:
        if check.unchanged and saved.get("references"):
            return _bridge_result(item, check, found[0], saved["device_type"])
        return check.evaluate(
            found[0], saved["device_type"], item.params, item.expected
        )
    except Exception as failure:  # any failure is this item's error
        return error(f"{type(failure).__name__}: {failure}")


def _bridge_result(
    item: IntentItem, check: Check, replies: Any, device_type: str
) -> IntentResult:
    """A missing field cannot hide a known contradiction in another field."""
    result = check.evaluate(replies, device_type, item.params, item.expected)
    if result.verdict != "error" or len(item.expected) < 2:
        return result
    observed = {}
    failed = False
    for name, value in item.expected.items():
        field_result = check.evaluate(replies, device_type, item.params, {name: value})
        if field_result.verdict != "error":
            observed.update(field_result.observed)
            failed |= field_result.verdict == "fail"
    return IntentResult(
        item.expected, observed or None, "fail" if failed else "error", result.reason
    )


def watch_result(
    item: IntentItem,
    rows: list[dict[str, Any]],
    start: int,
    end: int,
    maximum: float,
    device_type: str,
    interval: float,
    *,
    incomplete: str | None = None,
) -> IntentResult:
    """Judge complete in-window replies and bound both ends of the window."""
    check = _resolve(item, device_type)
    previous = start
    last_start = last_end = None
    longest = reads = 0
    failed = last = recovered = first_failure = None
    missing = incomplete
    for row in rows:
        at, done = row["started_ns"], row["done_ns"]
        if (
            type(at) is not int
            or type(done) is not int
            or done < at
            or (last_end is not None and at < last_end)
            or (last_start is not None and at <= last_start)
        ):
            missing = missing or "invalid or overlapping reading times"
            continue
        last_start, last_end = at, done
        if at < start or done > end:
            continue
        reads += 1
        elapsed = (at - start) / 1e9
        longest = max(longest, at - previous, done - at)
        previous = at
        if row.get("error") or not isinstance(row.get("raw"), dict):
            missing = (
                missing or f"{elapsed:.3f}s: {row.get('error') or 'invalid reading'}"
            )
            continue
        result = (
            _bridge_result(item, check, row["raw"], device_type)
            if check.unchanged
            else check.evaluate(row["raw"], device_type, item.params, item.expected)
        )
        if result.verdict == "error" or (
            result.verdict == "fail" and result.reason and result.observed is not None
        ):
            missing = missing or f"{elapsed:.3f}s: {result.reason}"
        if result.verdict == "error":
            continue
        last = result.observed
        if result.verdict == "fail" and failed is None:
            violation = result.reason if result.observed is None else result.observed
            failed = f"{elapsed:.3f}s: {violation}"
            first_failure = elapsed
        elif failed and recovered is None and result.verdict == "pass":
            recovered = elapsed
    longest = max(longest, end - previous)
    if not reads or end <= start:
        missing = missing or "no complete reading in the watch"
    if longest > maximum * 1e9:
        missing = missing or f"interval or read exceeded {maximum}s"
    seen = {
        "reads": reads,
        "interval_s": interval,
        "max_interval_s": maximum,
        "longest_s": longest / 1e9,
        "last": last,
        **({"first_failure_s": first_failure} if failed else {}),
        **({"recovered_s": recovered} if recovered is not None else {}),
        **({"error": missing} if missing else {}),
    }
    reason = "; ".join(s for s in (failed, missing) if s)
    return IntentResult(
        item.expected,
        seen,
        "fail" if failed else "error" if missing else "pass",
        reason or None,
    )


def with_reference(item: IntentItem, reference: Any, device_type: str) -> IntentItem:
    """Resolve named fields from one matching reading without consulting results."""
    if not item.comparison:
        return item
    if not isinstance(reference, dict) or reference.get("device_type") != device_type:
        msg = f"{item.device}: missing or incompatible {device_type} reference"
        raise IntentError(msg)
    check = _resolve(item, device_type)
    key = _reading(check, item)
    matches = [
        r
        for r in reference["readings"]
        if isinstance(r, dict) and same(key, {k: r.get(k) for k in key})
    ]
    if (
        len(matches) != 1
        or "error" in matches[0]
        or not isinstance(matches[0].get("replies"), dict)
    ):
        msg = f"{item.device}: need one usable {key['reader']} reference"
        raise IntentError(msg)
    normalize = getattr(platform(device_type), check.normalizer or "")
    fields = normalize(matches[0]["replies"], *key["args"])
    original = _pick(fields, item.comparison["unchanged"], f"{item.device} reference")
    resolved = replace(item, expected={**item.expected, **original}, comparison=None)
    _resolve(resolved, device_type)
    return resolved


def _reference(
    item: IntentItem, device_type: str, test_start: Path | None
) -> dict[str, Any]:
    """Validate a saved source before any device access, retaining only this reading."""
    assert item.comparison
    ref = item.comparison["with"]
    if ref == "test_start":
        if test_start is None:
            msg = f"{item.where}: test_start needs a lab test"
            raise IntentError(msg)
        path = test_start
    else:
        path = item.directory / ref["run"]
    try:
        earlier = load_json((path / EVIDENCE_FILE).read_text(encoding="utf-8"))
        if type(earlier.get("format")) is not int or earlier["format"] not in (
            EVIDENCE_FORMAT,
            WATCH_FORMAT,
        ):
            msg = "incompatible intent evidence"
            raise ValueError(msg)
        if ref != "test_start":
            items = load_intent(path / INTENT_FILE, validate_inputs=False)
            candidates = [
                i
                for i in items
                if i.device == item.device
                and i.check == item.check
                and same(i.params, item.params)
            ]
            if len(candidates) != 1 or candidates[0].watch:
                msg = f"expected one single reading for {item.device} {item.check} {item.params}"
                raise ValueError(msg)
        saved = earlier["devices"][item.device]
        with_reference(item, saved, device_type)
        key = _reading(_resolve(item, device_type), item)
        return {
            "device_type": device_type,
            "with": ref,
            "check": item.check,
            "readings": [
                r
                for r in saved["readings"]
                if isinstance(r, dict) and same(key, {k: r.get(k) for k in key})
            ],
        }
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IntentError,
    ) as error:
        msg = f"{item.where}: {item.device} reference {path}: {error}"
        raise IntentError(msg) from None


def _judge_item(item: IntentItem, saved: Any, number: int) -> IntentResult:
    if not item.watch and not item.comparison:
        return _evaluate(item, saved)
    try:
        if item.comparison:
            reference = saved["references"][str(number)]
            if (
                reference["check"] != item.check
                or reference["with"] != item.comparison["with"]
            ):
                msg = "wrong comparison reference"
                raise ValueError(msg)
            item = with_reference(item, reference, saved["device_type"])
        if item.watch:
            watch = saved["watch"]
            key = _reading(_resolve(item, saved["device_type"]), item)
            if (
                not same(key, {k: watch[k] for k in key})
                or watch["timing"] != item.watch
            ):
                msg = "watch parameters do not match"
                raise ValueError(msg)
            rows = watch["rows"]
            complete = watch["complete"] is True and watch["count"] == len(rows)
            return watch_result(
                item,
                rows,
                0,
                int(item.watch["duration_s"] * 1e9),
                item.watch["max_interval_s"],
                saved["device_type"],
                item.watch["interval_s"],
                incomplete=None if complete else "watch stopped early or lost readings",
            )
        return _evaluate(item, saved)
    except (ValueError, TypeError, KeyError, IntentError, AttributeError) as error:
        return IntentResult(item.expected, None, "error", str(error))


def replay_intent(intent: list[IntentItem], evidence: Any) -> IntentReport:
    """Evaluate every item from saved evidence, without devices.

    `evidence` is the content of `evidence.json` written by `run_intent`.
    An unsupported format raises `IntentError`. An item whose device or
    reading is missing or malformed gives `error`.
    """
    _require_items(intent)
    recorded = evidence.get("format", 1) if isinstance(evidence, Mapping) else 1
    if type(recorded) is int and recorded == intent_wait.FORMAT:
        return intent_wait.replay(intent, evidence)
    if type(recorded) is not int or recorded not in (EVIDENCE_FORMAT, WATCH_FORMAT):
        msg = (
            f"the evidence has format {recorded!r}, and this nw judges formats "
            f"{EVIDENCE_FORMAT}, {WATCH_FORMAT} and {intent_wait.FORMAT}. Replay it with the nw that recorded it."
        )
        raise IntentError(msg)
    devices = evidence.get("devices") if isinstance(evidence, Mapping) else None
    if not isinstance(devices, dict):
        msg = "the evidence has no devices"
        raise IntentError(msg)
    results = []
    for number, entry in enumerate(intent, 1):
        item = _numbered_item(entry, number)
        _validate_common(item)
        if (item.comparison or item.watch) and recorded != WATCH_FORMAT:
            msg = f"{item.where}: watch and compare require evidence format {WATCH_FORMAT}"
            raise IntentError(msg)
        results.append((item, _judge_item(item, devices.get(item.device), number)))
    # Read and judge everything first. A failed control remains a required
    # outcome, while an untrustworthy dependent cannot prove a failure.
    for i, j in _controls(intent).items():
        item, result = results[i]
        control = results[j][1]
        if control.verdict != "pass":
            reason = f"control {item.control!r} {control.verdict}"
            if control.reason:
                reason += f": {control.reason}"
            else:
                reason += (
                    f": expected {control.expected!r}, observed {control.observed!r}"
                )
            if result.reason:
                reason += f". Original reading: {result.reason}"
            results[i] = (item, replace(result, verdict="error", reason=reason))
    return IntentReport(_rollup([r for _, r in results]), results, dict(evidence))


def _connection_failure(
    device: str, replies: Mapping[str, Any], *, login_only: bool = False
) -> str | None:
    """The error of a reading whose device refused the connection or login, else `None`.

    `DeviceSession` reports those as "Connection failed for <device>: ..." and
    "Authentication failed for <device>: ...". Another try would cost the same
    wait, and on a device that caps login attempts it adds a failed login.
    """
    prefixes: tuple[str, ...] = (
        f"Authentication failed for {device}:",
        "DeviceAuthError:",
    )
    if not login_only:
        prefixes += (f"Connection failed for {device}:",)
    for reply in replies.values():
        error = reply.get("error") if isinstance(reply, dict) else None
        if isinstance(error, str) and error.startswith(prefixes):
            return error
    return None


def _now() -> str:
    return datetime.now(UTC).isoformat()


def device_platform(client: NetworkaClient, name: str) -> str:
    """Resolve a named inventory device to its platform without reading it."""
    config = client.config
    try:
        kind = select_named_target(config, name)
    except NetworkToolkitError as failure:
        msg = f"device {name!r}: {failure.message}"
        raise IntentError(msg) from None
    if kind == "group":
        msg = f"{name!r} names an inventory group. Choose a device."
        raise IntentError(msg)
    device = (config.devices or {}).get(name)
    if device is None:
        msg = f"Device {name!r} is not in the inventory."
        raise IntentError(msg)
    if "device_type" not in device.model_fields_set or not device.device_type.strip():
        msg = f"Set device_type in the inventory for device {name!r}."
        raise IntentError(msg)
    return device.device_type


def _inventory_plan(
    client: NetworkaClient, items: list[IntentItem]
) -> tuple[list[tuple[IntentItem, str, Check]], list[str]]:
    try:
        _require_items(items)
    except IntentError as error:
        return [], [error.message]
    resolved, problems = [], []
    watches: dict[str, Any] = {}
    for number, entry in enumerate(items, 1):
        try:
            item = _numbered_item(entry, number)
            _validate_common(item)
            try:
                device_type = device_platform(client, item.device)
            except IntentError as error:
                msg = f"{item.where}: {error.message}"
                raise IntentError(msg) from None
            check = _resolve(item, device_type)
            if item.watch:
                plan = (_reading(check, item), item.watch)
                if watches.setdefault(item.device, plan) != plan:
                    msg = f"{item.where}: use one reader, parameter set and watch schedule per device"
                    raise IntentError(msg)
            resolved.append((item, device_type, check))
        except IntentError as error:
            problems.append(error.message)
    if not problems:
        try:
            _controls(items)
        except IntentError as error:
            problems.append(error.message)
    return resolved, problems


def intent_problems(client: NetworkaClient, intent: list[IntentItem]) -> list[str]:
    """Every reason the intent cannot run for this inventory, without device access."""
    resolved, problems = _inventory_plan(client, intent)
    for item, device_type, _check in resolved:
        if item.comparison and item.comparison["with"] != "test_start":
            try:
                _reference(item, device_type, None)
            except IntentError as error:
                problems.append(error.message)
    return problems


def resolve_intent(client: NetworkaClient, intent: list[IntentItem]) -> None:
    """Raise `IntentError`, one line per problem, unless every item can run.

    Reads no device; see `intent_problems`.
    """
    if problems := intent_problems(client, intent):
        raise IntentError("\n".join(problems))


def run_intent(
    client: NetworkaClient,
    intent: list[IntentItem],
    save_dir: str | Path | None = None,
    *,
    parallel: bool = True,
    test_start: Path | None = None,
    capture: tuple[IntentItem, ...] = (),
    wait: intent_wait.WaitPolicy | None = None,
    **run_options: Any,
) -> IntentReport:
    """Collect readings and evaluate them exactly as `replay_intent` does.

    Every item is resolved against the inventory before any device is read.
    Readers on one device share identical state commands within each try.
    Unless `parallel` is false, up to 32 devices are read concurrently.
    Readers on each device remain serial, and interruption cancels native reads.
    A lab can request additional starting readings with capture. Only
    the intent items receive verdicts. A step refers to the resulting
    evidence directory with test_start. A standalone wait repeats the full
    file against fixed references until enough consecutive tries pass.
    With `save_dir`, `intent.yaml` is written from the
    validated items before collecting, and `evidence.json` and `results.json`
    after. `run_options` are passed to `NetworkaClient.run` with the selected
    device.
    """
    resolved, problems = _inventory_plan(client, intent)
    if problems:
        raise IntentError("\n".join(problems))
    if wait is not None:
        if test_start is not None or capture:
            msg = "a wait is only available for standalone intent"
            raise IntentError(msg)
        wait.validate(intent)
    run_options["selected_device"] = True
    plan: dict[str, dict[str, Any]] = {}
    extra, problems = _inventory_plan(client, list(capture)) if capture else ([], [])
    if problems:
        raise IntentError("\n".join(problems))
    for number, (item, device_type, check) in enumerate([*resolved, *extra], 1):
        key = _reading(check, item)
        device = plan.setdefault(
            item.device, {"device_type": device_type, "readings": []}
        )
        if item.watch:
            device["watch"] = {**key, "timing": item.watch}
        elif not any(same(key, {k: r[k] for k in key}) for r in device["readings"]):
            device["readings"].append(key)
        if item.comparison and number <= len(resolved):
            device.setdefault("references", {})[str(number)] = _reference(
                item, device_type, test_start
            )
    folder = Path(save_dir) if save_dir is not None else None
    if folder is not None:
        folder.mkdir(parents=True, exist_ok=True)
        text = yaml.safe_dump([item.to_yaml() for item in intent], sort_keys=False)
        (folder / INTENT_FILE).write_text(text)

    def read_once() -> dict[str, Any]:
        # Keep the selected readings and comparison references fixed between tries.
        devices = plan if wait is None else deepcopy(plan)
        _collect_devices(client, devices, parallel=parallel, run_options=run_options)
        return {
            "format": WATCH_FORMAT
            if any(i.watch or i.comparison for i in intent)
            else EVIDENCE_FORMAT,
            "networka_version": __version__,
            "devices": devices,
        }

    evidence = (
        read_once() if wait is None else intent_wait.collect(intent, wait, read_once)
    )
    report = replay_intent(intent, evidence)
    if folder is not None:
        (folder / EVIDENCE_FILE).write_text(json.dumps(evidence, indent=2) + "\n")
        (folder / RESULTS_FILE).write_bytes(report.to_bytes())
    return report


def _collect_devices(
    client: NetworkaClient,
    plan: dict[str, dict[str, Any]],
    *,
    parallel: bool,
    run_options: Mapping[str, Any],
) -> None:
    """Populate the replies for one whole-file reading."""

    def collect(device_name: str, device: dict[str, Any]) -> None:
        module = platform(device["device_type"])
        # Keep the original reading keys for comparisons and replay. Only the
        # device I/O is shared, never between tries, watch samples or pings.
        state_options = {**run_options, "_intent_replies": {}}
        device["started"] = _now()
        unreachable = None
        watch = device.get("watch")
        for reading in [*device["readings"], *([watch] if watch else [])]:
            cancel = current_cancel()
            if cancel is not None and cancel.cancelled:
                break
            if unreachable is not None:
                # The device refused the connection or login: do not try it again.
                reading["replies"], reading["error"] = {}, unreachable
                continue
            read_with = getattr(module, reading["reader"])
            if watch is not None and reading is watch:
                timing = reading["timing"]
                samples = reading["rows"] = []
                reading["complete"] = False
                start = time.monotonic_ns()
                duration = int(timing["duration_s"] * 1e9)
                interval = max(1, int(timing["interval_s"] * 1e9))
                while (at := time.monotonic_ns() - start) < duration:
                    if cancel is not None and cancel.cancelled:
                        break
                    try:
                        raw = read_with(
                            client, device_name, *reading["args"], **run_options
                        )
                    except Exception as error:
                        raw = {}
                        reading["error"] = str(error)
                    elapsed = time.monotonic_ns() - start
                    samples.append(
                        {
                            "started_ns": at,
                            "done_ns": elapsed,
                            "raw": raw,
                            **(
                                {"error": reading["error"]}
                                if "error" in reading
                                else {}
                            ),
                        }
                    )
                    if not raw or _connection_failure(device_name, raw):
                        break
                    due = min(duration, (elapsed // interval + 1) * interval)
                    while (remaining := (start + due - time.monotonic_ns()) / 1e9) > 0:
                        if cancel is not None and cancel.cancelled:
                            break
                        time.sleep(min(remaining, 0.1))
                else:
                    reading["complete"] = True
                reading["count"] = len(samples)
                continue
            options = run_options if reading["reader"] == "read_ping" else state_options
            try:
                reading["replies"] = read_with(
                    client, device_name, *reading["args"], **options
                )
            except Exception as failure:  # any reader failure is kept as evidence
                reading["replies"] = {}
                reading["error"] = f"{type(failure).__name__}: {failure}"
                unreachable = _connection_failure(device_name, {"reader": reading})
                continue
            unreachable = _connection_failure(device_name, reading["replies"])
        device["finished"] = _now()

    if parallel and plan:
        # A device's readers remain serial on its session. Different devices
        # can be read together so the full state does not add their SSH delays.
        parent = current_cancel()
        with (
            nullcontext(parent) if parent is not None else cancellable_operation()
        ) as cancel:
            executor = ThreadPoolExecutor(max_workers=min(32, len(plan)))
            try:
                futures = [
                    executor.submit(copy_context().run, collect, name, device)
                    for name, device in plan.items()
                ]
                for future in as_completed(futures):
                    future.result()
            except BaseException:
                # In particular, the lab's SIGALRM deadline must interrupt
                # native SSH reads before waiting for the workers to finish.
                cancel.cancel()
                raise
            finally:
                executor.shutdown(wait=True, cancel_futures=True)
    else:
        for device_name, device in plan.items():
            collect(device_name, device)


def replay_directory(folder: str | Path) -> tuple[IntentReport, list[str]]:
    """Judge a directory written by `run_intent` again, without writing to it.

    Judges `intent.yaml` and `evidence.json`, and also names the saved file,
    `results.json`, when the new judgement does not reproduce it byte for byte.
    """
    folder = Path(folder)
    intent = load_intent(folder / INTENT_FILE, validate_inputs=False)
    try:
        evidence = load_json((folder / EVIDENCE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        msg = f"{folder / EVIDENCE_FILE}: cannot read the evidence: {error}"
        raise IntentError(msg) from None
    try:
        report = replay_intent(intent, evidence)
    except IntentError as error:
        msg = f"{folder / EVIDENCE_FILE}: {error.message}"
        raise IntentError(msg) from None
    try:
        saved = (folder / RESULTS_FILE).read_bytes()
    except OSError as error:
        msg = f"{folder / RESULTS_FILE}: cannot read the saved file: {error}"
        raise IntentError(msg) from None
    return report, [] if saved == report.to_bytes() else [RESULTS_FILE]
