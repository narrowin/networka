# SPDX-License-Identifier: Apache-2.0
"""Read and normalize Linux bonding evidence for the intent checks.

The evidence is the iproute2 JSON of the bond and its members from the
Linux bonding driver, which Cumulus Linux also uses. `check_bond_member` is
a Linux-only check of the driver's own view of a member.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Annotated, Any, NotRequired, TypedDict

from pydantic import AfterValidator, Field, StringConstraints

from network_toolkit import intent
from network_toolkit.intent import Check, IntentResult, Reply
from network_toolkit.intent_inputs import (
    LACP_FLAGS,
    CheckInputs,
    ExpectedFields,
    LacpExpected,
    LacpPartnerMacExpected,
    PingExpected,
    PingTargetParams,
    VlanId,
    VlanMembership,
    full_match_pattern,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from network_toolkit.client import NetworkaClient

MEMBER_FIELDS = ("carrier", "eligible")
# Synchronization, collecting and distributing in the LACP port state.
_IN_USE = 0x38
_MII = {"UP": True, "DOWN": False}

LINUX_NAME = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}"
type LinuxName = Annotated[
    str,
    StringConstraints(pattern=full_match_pattern(LINUX_NAME)),
    Field(description="Linux interface name without '/'"),
]


def _linux_name(value: Any, what: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(LINUX_NAME, value):
        msg = f"{what} must be a Linux interface name without '/', not {value!r}"
        raise ValueError(msg)
    return value


def bond_link(bond: str) -> str:
    """The read of the bond itself; `bond` must be a plain interface name."""
    return f"ip -j -d link show dev {_linux_name(bond, 'bond')}"


def bond_slaves(bond: str) -> str:
    """The read of every member of the bond, with its bonding details."""
    return f"ip -j -d link show master {_linux_name(bond, 'bond')}"


def read_bond(
    client: NetworkaClient,
    device: str,
    bond: str,
    member: str | None = None,
    **run_options: Any,
) -> dict[str, Reply]:
    """The bond and all its members; the member read lists every member."""
    return {
        command: intent.read(client, device, command, run_options)
        for command in (bond_link(bond), bond_slaves(bond))
    }


VLAN_TABLE = "bridge -j vlan show"


def read_vlan_membership(
    client: NetworkaClient, device: str, port: str, vlan: int, **run_options: Any
) -> dict[str, Reply]:
    return {VLAN_TABLE: intent.read(client, device, VLAN_TABLE, run_options)}


def vlan_membership(evidence: Mapping[str, Any], port: str, vlan: int) -> str:
    row = _one(
        [r for r in _rows(evidence, VLAN_TABLE) if r.get("ifname") == port],
        f"VLAN table row for {port}",
    )
    entries = row.get("vlans")
    if not isinstance(entries, list) or not entries:
        msg = f"{port} has no effective VLAN entries"
        raise ValueError(msg)
    modes = set()
    for entry in entries:
        if not isinstance(entry, dict):
            msg = f"{port} has an invalid VLAN entry"
            raise ValueError(msg)
        tag = intent.vlan_id(entry.get("vlan"))
        flags = entry.get("flags", [])
        if not isinstance(flags, list) or not all(
            isinstance(flag, str) for flag in flags
        ):
            msg = f"{port} has invalid VLAN flags"
            raise ValueError(msg)
        if tag == vlan:
            modes.add("untagged" if "Egress Untagged" in flags else "tagged")
    return ", ".join(sorted(modes)) or "absent"


def _one(values: list[Any], what: str) -> Any:
    if len(values) != 1:
        msg = f"expected one {what}, found {len(values)}"
        raise ValueError(msg)
    return values[0]


def _rows(evidence: Mapping[str, Any], command: str) -> list[dict]:
    rows = intent.load_json(intent.reply_output(evidence, command))
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        msg = f"the reply to {command} is not a JSON array of objects"
        raise ValueError(msg)
    return rows


def _interface_link(interface: str) -> str:
    return f"ip -j link show dev {_linux_name(interface, 'interface')}"


def read_interface(
    client: NetworkaClient, device: str, interface: str, **run_options: Any
) -> dict[str, Reply]:
    command = _interface_link(interface)
    return {command: intent.read(client, device, command, run_options)}


def interface_up(evidence: Mapping[str, Any], interface: str) -> bool:
    row = _one(_rows(evidence, _interface_link(interface)), f"link for {interface}")
    flags = row.get("flags")
    if (
        row.get("ifname") != interface
        or not isinstance(flags, list)
        or not all(isinstance(flag, str) for flag in flags)
    ):
        msg = f"{interface} has no usable link flags"
        raise ValueError(msg)
    return "LOWER_UP" in flags


def _int(data: Mapping[str, Any], key: str, what: str) -> int:
    value = data.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        msg = f"{what} {key} is missing or is not a JSON number"
        raise ValueError(msg)
    return value


def _bond(evidence: Mapping[str, Any], bond: str) -> dict[str, Any]:
    """The `info_data` of the bond's own row, which must name the bond."""
    row = _one(_rows(evidence, bond_link(bond)), f"link row for {bond}")
    linkinfo = row.get("linkinfo")
    if row.get("ifname") != bond:
        msg = f"the link row names {row.get('ifname')!r}, not {bond}"
        raise ValueError(msg)
    if not isinstance(linkinfo, dict) or linkinfo.get("info_kind") != "bond":
        msg = f"{bond} is not a bond"
        raise ValueError(msg)
    data = linkinfo.get("info_data")
    if not isinstance(data, dict) or not isinstance(data.get("mode"), str):
        msg = f"{bond} has no bond mode"
        raise ValueError(msg)
    return data


def _slaves(evidence: Mapping[str, Any], bond: str) -> list[dict]:
    """The member rows; each must name itself and the bond as its master."""
    rows = _rows(evidence, bond_slaves(bond))
    for row in rows:
        if not isinstance(row.get("ifname"), str) or row.get("master") != bond:
            msg = f"a member row does not name its port and master {bond}"
            raise ValueError(msg)
    return rows


def _member(evidence: Mapping[str, Any], bond: str, member: str) -> dict[str, Any]:
    data = _bond(evidence, bond)
    if data["mode"] != "802.3ad":
        msg = f"{bond} is not an 802.3ad (LACP) bond"
        raise ValueError(msg)
    rows = [r for r in _slaves(evidence, bond) if r["ifname"] == member]
    row = _one(rows, f"member row for {member}")
    linkinfo = row.get("linkinfo")
    slave = linkinfo.get("info_slave_data") if isinstance(linkinfo, dict) else None
    if not isinstance(slave, dict):
        msg = f"{member} has no bonding details"
        raise ValueError(msg)
    mii = slave.get("mii_status")
    if mii not in _MII:
        msg = f"{member} mii_status is {mii!r}, not UP or DOWN"
        raise ValueError(msg)
    states = [
        _int(slave, f"ad_{side}_oper_port_state", member)
        for side in ("actor", "partner")
    ]
    if any(not 0 <= state <= 255 for state in states):
        msg = f"{member} port state is not a byte: {states}"
        raise ValueError(msg)
    info = data.get("ad_info")
    return {
        "states": states,
        "carrier": _MII[mii],
        "aggregator": _int(slave, "ad_aggregator_id", member),
        "active": info if isinstance(info, dict) else None,
    }


def bond_files(bond: str) -> str:
    """One read of the bonding driver's report and each member's carrier and counters.

    `grep -H` puts the file path before every line, so each line names its
    member. The per-member partner system is only in this text report, as
    the iproute2 JSON gives the partner of the active aggregator alone.
    """
    bond = _linux_name(bond, "bond")
    lower = f"/sys/class/net/{bond}/lower_*"
    return (
        f"grep -H '' /proc/net/bonding/{bond} {lower}/carrier "
        f"{lower}/statistics/tx_packets {lower}/statistics/rx_packets"
    )


def bond_report(evidence: Mapping[str, Any], bond: str) -> dict[str, dict[str, Any]]:
    """Per member: `carrier`, `aggregator`, `eligible`, `partner_system` and counters.

    `eligible` means what it means for `check_bond_member`: the member is in
    the active aggregator and its actor and partner port states are both
    synchronized, collecting and distributing. A value the reply lacks, such
    as the carrier of an administratively down member, is None.
    """
    command = bond_files(bond)
    report = f"/proc/net/bonding/{bond}:"
    lower = f"/sys/class/net/{bond}/lower_"
    members: dict[str, dict[str, Any]] = {}
    active: int | None = None
    member: dict[str, Any] | None = None
    side = ""
    for line in intent.reply_output(evidence, command).splitlines():
        if line.startswith(lower):
            path, _, value = line[len(lower) :].partition(":")
            name, _, field = path.partition("/")
            field = field.removeprefix("statistics/")
            target = members.setdefault(name, {})
            target[field] = int(value) if value.strip().isdecimal() else None
            continue
        if not line.startswith(report):
            continue
        key, _, value = line[len(report) :].strip().partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "slave interface":
            member = members.setdefault(value, {})
            side = ""
        elif member is None:
            if key == "aggregator id":
                active = int(value)
        elif key == "aggregator id":
            member["aggregator"] = int(value)
        elif key.startswith("details "):
            side = key.split()[1]
        elif side and key in ("system mac address", "port state"):
            member[f"{side} {key}"] = value
    if not members or member is None:
        msg = f"the {bond} report lists no member"
        raise ValueError(msg)
    found = {}
    for name, fields in sorted(members.items()):
        states = [fields.get(f"{side} port state") for side in ("actor", "partner")]
        carrier = fields.get("carrier")
        eligible = None
        if active is not None and states[0] is not None and states[1] is not None:
            eligible = fields.get("aggregator") == active and all(
                int(state) & _IN_USE == _IN_USE for state in (states[0], states[1])
            )
        found[name] = {
            "carrier": None if carrier is None else carrier == 1,
            "aggregator": fields.get("aggregator"),
            "eligible": eligible,
            "partner_system": fields.get("partner system mac address"),
            "tx_packets": fields.get("tx_packets"),
            "rx_packets": fields.get("rx_packets"),
        }
    return found


def bond_members(evidence: Mapping[str, Any], bond: str) -> list[str]:
    """The `ifname` of every member row; the bond's own row proves it exists."""
    _bond(evidence, bond)
    return [row["ifname"] for row in _slaves(evidence, bond)]


def lacp_member(evidence: Mapping[str, Any], bond: str, member: str) -> dict:
    """Actor and partner LACP port-state bits and the partner system of one member.

    The bits are the numeric `ad_actor_oper_port_state` and
    `ad_partner_oper_port_state`, which older iproute2 also prints. The JSON
    has no partner system priority and only the partner MAC of the active
    aggregator, so `partner_system` holds only `mac`, and only for a member
    in the active aggregator.
    """
    found = _member(evidence, bond, member)
    sides = dict(zip(("actor", "partner"), found["states"], strict=True))
    state: dict[str, Any] = {
        side: {name: bool(bits >> index & 1) for index, name in enumerate(LACP_FLAGS)}
        for side, bits in sides.items()
    }
    active = found["active"]
    state["partner_system"] = {}
    if active is not None and found["aggregator"] == _int(
        active, "aggregator", f"{bond} ad_info"
    ):
        mac = active.get("partner_mac")
        if not isinstance(mac, str):
            msg = f"{bond} ad_info has no partner_mac"
            raise ValueError(msg)
        state["partner_system"]["mac"] = mac.lower()
    return state


def check_bond_member(
    evidence: Mapping[str, Any],
    bond: str,
    member: str,
    expected: Mapping[str, bool],
) -> IntentResult:
    """Compare the bonding driver's `carrier` (`mii_status`) and `eligible` of a member.

    `eligible` means the member is in the active aggregator and both its actor
    and partner port state are synchronized, collecting and distributing.
    """
    intent.validate_check(
        "linux", "bond_member", {"bond": bond, "member": member}, expected
    )

    def observe() -> dict[str, bool]:
        found = _member(evidence, bond, member)
        active = found["active"]
        if active is None and "eligible" in expected:
            msg = f"{bond} has no active aggregator"
            raise ValueError(msg)
        state = {"carrier": found["carrier"]}
        if active is not None:
            state["eligible"] = found["aggregator"] == _int(
                active, "aggregator", f"{bond} ad_info"
            ) and all(bits & _IN_USE == _IN_USE for bits in found["states"])
        return {name: state[name] for name in expected}

    return intent.compare(dict(expected), observe)


PING_BINDINGS = ("interface", "vrf")


def _ping_device[P: Mapping[str, Any]](params: P) -> P:
    """iputils binds to one device: an interface or a VRF, not both."""
    if all(params.get(field) is not None for field in PING_BINDINGS):
        msg = "ping takes interface or vrf on Linux, not both"
        raise ValueError(msg)
    return params


def ping_command(
    dest: str, count: int, interface: str | None = None, vrf: str | None = None
) -> str:
    """`ping -n -c <count> -W 1 [-I <interface or vrf>] <dest>`, validated.

    iputils binds to a VRF through its device, so a VRF is given with `-I`.
    """
    _ping_device({"interface": interface, "vrf": vrf})
    parts = ["ping", "-n", "-c", str(intent.ping_count(count)), "-W", "1"]
    for value, what in ((interface, "interface"), (vrf, "vrf")):
        if value is not None:
            parts += ["-I", _linux_name(value, what)]
    return " ".join([*parts, intent.address(dest)])


def read_ping(
    client: NetworkaClient,
    device: str,
    dest: str,
    count: int,
    interface: str | None = None,
    vrf: str | None = None,
    **run_options: Any,
) -> dict[str, Reply]:
    """Ping `dest` from the device. Ping has no JSON output, so this is text."""
    command = ping_command(dest, count, interface, vrf)
    return {command: intent.read(client, device, command, run_options)}


def ping(
    evidence: Mapping[str, Any],
    dest: str,
    count: int,
    interface: str | None = None,
    vrf: str | None = None,
) -> dict[str, Any]:
    """`sent`, `received` and `reachable` from the iputils summary line.

    The `PING <dest>` header and the `--- <dest> ping statistics ---` line
    identify the reply, the header names the interface or VRF device when
    one was given, and the number sent must be `count`. A reply that is only
    `ping: connect: Network is unreachable` means no route to `dest`: none of
    the `count` pings is answered. A "Destination Host Unreachable" reply
    carries the statistics line and is read from it.
    """
    text = intent.reply_output(evidence, ping_command(dest, count, interface, vrf))
    interface = interface if interface is not None else vrf
    if text.strip() == "ping: connect: Network is unreachable":
        return {"sent": count, "received": 0, "reachable": False}
    header = _one(
        re.findall(rf"(?m)^PING {re.escape(dest)} \(.*$", text), f"PING {dest} header"
    )
    _one(
        re.findall(rf"(?m)^--- {re.escape(dest)} ping statistics ---$", text),
        f"{dest} ping statistics",
    )
    if interface is not None and f" {interface}:" not in header:
        msg = f"the ping header does not name interface {interface}: {header}"
        raise ValueError(msg)
    sent, received = _one(
        re.findall(r"(?m)^(\d+) packets transmitted, (\d+) received", text),
        "ping summary line",
    )
    if int(sent) != count:
        msg = f"the ping sent {sent} pings, not {count}"
        raise ValueError(msg)
    return {
        "sent": int(sent),
        "received": int(received),
        "reachable": int(received) == int(sent),
    }


class BondParams(TypedDict):
    bond: LinuxName


class BondMemberParams(BondParams):
    member: LinuxName


class BondMemberExpected(TypedDict, total=False):
    carrier: Annotated[
        bool, Field(description="Whether the bonding driver sees carrier")
    ]
    eligible: Annotated[
        bool,
        Field(
            description="Whether the member can carry traffic in the active aggregator"
        ),
    ]


class BondMemberInputs(CheckInputs):
    params: BondMemberParams
    expected: ExpectedFields[BondMemberExpected]


class BondMembersInputs(CheckInputs):
    params: BondParams
    expected: list[str]


class LacpInputs(CheckInputs):
    params: BondMemberParams
    expected: ExpectedFields[LacpExpected]


class LacpPartnerSystemInputs(CheckInputs):
    params: BondMemberParams
    expected: ExpectedFields[LacpPartnerMacExpected]


class InterfaceParams(TypedDict):
    interface: LinuxName


class InterfaceUpInputs(CheckInputs):
    params: InterfaceParams
    expected: bool


class PingParams(PingTargetParams):
    interface: NotRequired[LinuxName]
    vrf: NotRequired[LinuxName]


class PingInputs(CheckInputs):
    params: Annotated[
        PingParams,
        AfterValidator(_ping_device),
        Field(json_schema_extra={"not": {"required": list(PING_BINDINGS)}}),
    ]
    expected: ExpectedFields[PingExpected]


class VlanMembershipParams(TypedDict):
    port: LinuxName
    vlan: VlanId


class VlanMembershipInputs(CheckInputs):
    params: VlanMembershipParams
    expected: VlanMembership


CHECKS = {
    "bond_member": Check(
        reader="read_bond",
        evaluate=lambda ev, _dt, p, e: check_bond_member(ev, p["bond"], p["member"], e),
        inputs=BondMemberInputs,
        description="Carrier and traffic eligibility of a member as seen by the bonding driver",
        example={
            "device": "server1",
            "check": "bond_member",
            "params": {"bond": "bond0", "member": "eth2"},
            "expected": {"carrier": True, "eligible": True},
        },
        conditions=(
            "The member must belong to an 802.3ad bond.",
            "Checking eligibility requires the active aggregator and LACP flags on both sides.",
        ),
    ),
    "bond_members": Check(
        reader="read_bond",
        evaluate=lambda ev, dt, p, e: intent.check_bond_members(ev, dt, p["bond"], e),
        normalizer="bond_members",
        inputs=BondMembersInputs,
        description="All member interfaces of a bond, in any order",
        example={
            "device": "server1",
            "check": "bond_members",
            "params": {"bond": "bond0"},
            "expected": ["eth1", "eth2"],
        },
        conditions=(
            "The bond must exist. An empty list asserts that it has no members.",
        ),
    ),
    "interface_up": Check(
        reader="read_interface",
        evaluate=lambda ev, dt, p, e: intent.check_interface_up(
            ev, dt, p["interface"], expected=e
        ),
        normalizer="interface_up",
        inputs=InterfaceUpInputs,
        description="Carrier on an interface, using its LOWER_UP flag",
        example={
            "device": "server1",
            "check": "interface_up",
            "params": {"interface": "eth2"},
            "expected": True,
        },
        conditions=("The interface must exist and report link flags.",),
    ),
    "lacp_actor": Check(
        reader="read_bond",
        evaluate=lambda ev, dt, p, e: intent.check_lacp_actor(
            ev, dt, p["bond"], p["member"], e
        ),
        normalizer="lacp_member",
        inputs=LacpInputs,
        description="Local LACP flags of a bond member",
        example={
            "device": "server1",
            "check": "lacp_actor",
            "params": {"bond": "bond0", "member": "eth2"},
            "expected": {"activity": True},
        },
        conditions=(
            "The member must belong to an 802.3ad bond and report LACP flags.",
        ),
    ),
    "lacp_member": Check(
        reader="read_bond",
        evaluate=lambda ev, dt, p, e: intent.check_lacp_member(
            ev, dt, p["bond"], p["member"], e
        ),
        normalizer="lacp_member",
        inputs=LacpInputs,
        description="LACP flags on the local and partner sides of a bond member",
        example={
            "device": "server1",
            "check": "lacp_member",
            "params": {"bond": "bond0", "member": "eth2"},
            "expected": {
                "synchronization": True,
                "collecting": True,
                "distributing": True,
            },
        },
        conditions=(
            "The member must belong to an 802.3ad bond and report LACP flags for both sides.",
        ),
    ),
    "lacp_partner_system": Check(
        reader="read_bond",
        evaluate=lambda ev, dt, p, e: intent.check_lacp_partner_system(
            ev, dt, p["bond"], p["member"], e
        ),
        normalizer="lacp_member",
        inputs=LacpPartnerSystemInputs,
        description="MAC address of the LACP partner of a bond member",
        example={
            "device": "server1",
            "check": "lacp_partner_system",
            "params": {"bond": "bond0", "member": "eth2"},
            "expected": {"mac": "02:00:00:11:00:12"},
        },
        conditions=(
            "The member must be in the active aggregator, which reports the partner MAC.",
        ),
    ),
    "ping": Check(
        reader="read_ping",
        evaluate=lambda ev, dt, p, e: intent.check_ping(
            ev, dt, p["dest"], p["count"], p.get("interface"), e, vrf=p.get("vrf")
        ),
        normalizer="ping",
        inputs=PingInputs,
        description="Replies to a fixed number of pings from the device",
        example={
            "device": "server1",
            "check": "ping",
            "params": {"dest": "192.0.2.1", "count": 3},
            "expected": {"received": 3, "reachable": True},
        },
        conditions=("An interface or a VRF can bind the ping. Choose at most one.",),
    ),
    "vlan_membership": Check(
        reader="read_vlan_membership",
        evaluate=lambda ev, dt, p, e: intent.check_vlan_membership(
            ev, dt, p["port"], p["vlan"], e
        ),
        normalizer="vlan_membership",
        inputs=VlanMembershipInputs,
        description="Effective tagged, untagged or absent membership of a port in one VLAN",
        example={
            "device": "server1",
            "check": "vlan_membership",
            "params": {"port": "eth2", "vlan": 10},
            "expected": "tagged",
        },
        conditions=("The port must have readable effective VLAN entries.",),
    ),
}
intent.claim("linux", CHECKS)
