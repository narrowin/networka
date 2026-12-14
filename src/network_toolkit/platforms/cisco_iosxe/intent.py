# SPDX-License-Identifier: Apache-2.0
"""Read and normalize Cisco IOS XE evidence for the intent checks.

IOS XE on IOL has no structured output, so every reply is CLI text read
through one TextFSM template per command, picked by file name (ADR 0031):
the ntc-templates file where ntc's template is good, and Networka's own
strict template where ntc has none or reads wrong values. An own template
only names the lines of a reply and captures their values, and ends each
state in an error, so text it does not know never becomes a row; the ntc
templates do not, so their normalizers apply a reply rule to each value
they read. The normalizers decide everything else: they join wrapped lines
to their row, split tokens, check that a row and the reply are whole, and
cross-check the counts IOS prints. Each template has a row type that names
the values its normalizer reads, so mypy checks every value a normalizer
names.
The normalizers turn the rows into the neutral fields of
`network_toolkit.intent`, or raise `ValueError` when the evidence cannot
decide: an empty reply, `%` error text, a line the template does not know,
no row, a row that does not name the requested object, or a reply that
disagrees with itself, such as a count it gives of its own rows.

IOS names a VLAN's spanning tree and MAC table by VLAN, so the `bridge`
param names one VLAN as `vlan<N>`. Interface names in replies, such as
`Et0/1` and `Po1`, are compared and reported in their full form, such as
`Ethernet0/1` and `Port-channel1`. `check_version` is an IOS XE check.
"""

from __future__ import annotations

import ipaddress
import re
from functools import cache
from importlib.resources import files
from io import StringIO
from typing import TYPE_CHECKING, Annotated, Any, Literal, TypedDict, cast, get_args

import textfsm
from pydantic import Field, StringConstraints

from network_toolkit import intent
from network_toolkit.intent import Check, IntentResult, Reply
from network_toolkit.intent_inputs import (
    LACP_FLAGS,
    BridgePortExpected,
    CheckInputs,
    ExpectedFields,
    GatewayGroupId,
    InterfaceUpInputs,
    IPAddress,
    LacpExpected,
    LacpPartnerMacExpected,
    MacAddress,
    ObjectName,
    PingInputs,
    RouterId,
    RoutingProtocol,
    StpBridgeExpected,
    VersionInputs,
    VlanMembershipInputs,
    full_match_pattern,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from network_toolkit.client import NetworkaClient

VERSION = "show version"
ETHERCHANNEL = "show etherchannel summary"
LACP_INTERNAL = "show lacp internal"
LACP_NEIGHBOR = "show lacp neighbor"
TRUNK = "show interfaces trunk"
STP_SUMMARY = "show spanning-tree summary"
OSPF_PROCESS = "show ip ospf | include Routing Process"
OSPF_NEIGHBOR = "show ip ospf neighbor"

# IOS short interface names and the full names they stand for.
SHORT_NAMES = {
    "Et": "Ethernet",
    "Fa": "FastEthernet",
    "Gi": "GigabitEthernet",
    "Tw": "TwoGigabitEthernet",
    "Fi": "FiveGigabitEthernet",
    "Te": "TenGigabitEthernet",
    "Twe": "TwentyFiveGigE",
    "Fo": "FortyGigabitEthernet",
    "Hu": "HundredGigE",
    "Po": "Port-channel",
    "Vl": "Vlan",
}
_FULL_NAMES = {full.lower(): full for full in SHORT_NAMES.values()}
# IOS spanning-tree modes and the neutral protocol words.
StpMode = Literal["rstp", "mstp", "stp", "none"]
STP_MODES: dict[str, StpMode] = {"rapid-pvst": "rstp", "mst": "mstp", "pvst": "stp"}
StpRole = Literal["root", "designated", "alternate", "backup", "disabled"]
STP_ROLES = frozenset(get_args(StpRole))
STP_STATES = {"forwarding", "blocking", "learning", "listening", "discarding"}
# The spanning-tree detail values a port's edge and guard lines give.
PortFlag = Literal["EDGE", "BPDU_GUARD", "ROOT_GUARD", "LOOP_GUARD"]
_PORT_FLAGS: tuple[PortFlag, ...] = ("EDGE", "BPDU_GUARD", "ROOT_GUARD", "LOOP_GUARD")
LACP_PRIORITY_MIN, LACP_PRIORITY_MAX = 0, 65535
# HSRP states and the neutral gateway group states.
GatewayState = Literal["active", "standby", "other"]
HSRP_PRIORITY_MIN, HSRP_PRIORITY_MAX = 0, 255
HSRP_STATES: dict[str, GatewayState] = {
    "Active": "active",
    "Standby": "standby",
    "Init": "other",
    "Learn": "other",
    "Listen": "other",
    "Speak": "other",
}
# OSPF neighbour states as IOS writes them.
OspfState = Literal[
    "down", "attempt", "init", "2way", "exstart", "exchange", "loading", "full"
]
OSPF_STATES = frozenset(state.upper() for state in get_args(OspfState))
# The `line protocol is down (<detail>)` words that keep carrier.
CARRIER_DOWN = {"notconnect": False, "suspended": True}
NO_PARTNER = "0000.0000.0000"
_ERROR_LINE = re.compile(r"(?m)^\s*%.*$")
# Replies read before or beside their template.
_VLAN_NOT_FOUND = re.compile(r"\s*VLAN id (\d+) not found in current VLAN database\s*")
_STP_NO_INSTANCE = re.compile(
    r"\s*Spanning tree instance\(s\) for vlan (\d+) does not exist\.\s*"
)
_STP_MST = re.compile(r"(?m)^\s*MST\d+ is executing ")
_ADMIN_TAGGING = re.compile(
    r"(?m)^\s*Administrative Native VLAN tagging:\s+(enabled|disabled)\s*$"
)
_OPER_TAGGING = re.compile(r"(?m)^\s*Operational Native VLAN tagging:\s+(\S+)\s*$")
_OSPF_HEADER = re.compile(
    r"Neighbor\s+ID\s+Pri\s+State\s+Dead\s+Time\s+Address\s+Interface\s*"
)
# The `show interfaces trunk` sections the trunk check reads.
_ACTIVE = "Vlans allowed and active in management domain"
_FORWARDING = "Vlans in spanning tree forwarding state and not pruned"


def interface(value: str) -> str:
    """The full IOS name of an interface: `Et0/1` and `ethernet0/1` are `Ethernet0/1`.

    A name whose letters are neither a known short name nor a known full
    name is kept as written.
    """
    match = re.fullmatch(r"([A-Za-z-]+)(\d.*)", value)
    if match is None:
        return value
    prefix, number = match.groups()
    full = SHORT_NAMES.get(prefix) or _FULL_NAMES.get(prefix.lower())
    return value if full is None else f"{full}{number}"


def _interface(value: Any, what: str) -> str:
    return interface(intent.name(value, what))


PORT_CHANNEL = r"(?:Po|[Pp][Oo][Rr][Tt]-[Cc][Hh][Aa][Nn][Nn][Ee][Ll])([0-9]+)"
type PortChannel = Annotated[
    str,
    StringConstraints(pattern=full_match_pattern(PORT_CHANNEL), max_length=64),
    Field(description="A port-channel such as Port-channel1 or Po1"),
]


def channel_group(bond: Any) -> int:
    """The channel-group number of a port-channel such as `Port-channel1` or `Po1`."""
    match = re.fullmatch(PORT_CHANNEL, intent.name(bond, "bond"))
    if match is None:
        msg = f"bond must name a port-channel such as Port-channel1, not {bond!r}"
        raise ValueError(msg)
    return int(match.group(1))


BRIDGE_VLAN = r"vlan([1-9][0-9]{0,2}|[1-3][0-9]{3}|40[0-8][0-9]|409[0-4])"
type VlanBridge = Annotated[
    str,
    StringConstraints(pattern=full_match_pattern(BRIDGE_VLAN)),
    Field(description="One VLAN written as vlan<N>, with N from 1 to 4094"),
]


def bridge_vlan(bridge: Any) -> int:
    """The VLAN a `bridge` param names as `vlan<N>`, as IOS runs STP per VLAN."""
    match = re.fullmatch(BRIDGE_VLAN, intent.name(bridge, "bridge"))
    if match is None:
        msg = f"bridge must name one VLAN as vlan<N> on IOS, such as vlan10, not {bridge!r}"
        raise ValueError(msg)
    return int(match.group(1))


def cisco_mac(mac: str) -> str:
    """`02:00:00:00:00:01` as IOS writes it: `0200.0000.0001`."""
    digits = intent.mac(mac).replace(":", "").lower()
    return ".".join(digits[i : i + 4] for i in range(0, 12, 4))


def colon_mac(mac: str) -> str:
    """`0200.0000.0001` as `02:00:00:00:00:01`."""
    digits = mac.replace(".", "").lower()
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2))


# The commands each reader sends. Params are validated, so they cannot
# change the command.


def interface_show(name: str) -> str:
    return f"show interfaces {_interface(name, 'interface')}"


def switchport_show(port: str) -> str:
    return f"show interfaces {_interface(port, 'port')} switchport"


def vlan_show(vlan: int) -> str:
    return f"show vlan id {intent.vlan_id(vlan)}"


def stp_detail(bridge: str) -> str:
    return f"show spanning-tree vlan {bridge_vlan(bridge)} detail"


def standby_show(interface: str, group: int) -> str:
    return f"show standby {_interface(interface, 'interface')} {intent.gateway_group(group)}"


def mac_show(mac: str) -> str:
    return f"show mac address-table address {cisco_mac(mac)}"


def ping_command(
    dest: str, count: int, interface: str | None = None, vrf: str | None = None
) -> str:
    """`ping [vrf <vrf>] <dest> repeat <count> [source <interface>]`."""
    command = "ping"
    if vrf is not None:
        command += f" vrf {intent.name(vrf, 'vrf')}"
    command += f" {intent.address(dest)} repeat {intent.ping_count(count)}"
    if interface is not None:
        command += f" source {_interface(interface, 'interface')}"
    return command


def log_command(text: str) -> str:
    """`send log <text>`, which IOS logs as `%SYS-7-USERLOG_DEBUG`.

    The text must be printable ASCII without `?`, which asks the IOS CLI for
    help, and must not start with a digit, which `send log` reads as a
    severity.
    """
    if not re.fullmatch(r"[ -~]+", text) or "?" in text or text[0].isdigit():
        msg = f"an IOS log marker must be printable ASCII without '?' and not start with a digit, not {text!r}"
        raise ValueError(msg)
    return f"send log {text}"


def _replies(
    client: NetworkaClient, device: str, commands: tuple[str, ...], run_options: Any
) -> dict[str, Reply]:
    return {c: intent.read(client, device, c, run_options) for c in commands}


def log_marker(
    client: NetworkaClient, device: str, text: str, **run_options: Any
) -> str | None:
    """Write `text` to the device's log with `send log`; return the error, or None.

    The switch needs `logging trap debugging` for the line to reach a collector.
    """
    return intent.read(client, device, log_command(text), run_options)["error"]


def read_version(
    client: NetworkaClient, device: str, **run_options: Any
) -> dict[str, Reply]:
    return _replies(client, device, (VERSION,), run_options)


def read_interface(
    client: NetworkaClient, device: str, interface: str, **run_options: Any
) -> dict[str, Reply]:
    return _replies(client, device, (interface_show(interface),), run_options)


def read_ping(
    client: NetworkaClient,
    device: str,
    dest: str,
    count: int,
    interface: str | None = None,
    vrf: str | None = None,
    **run_options: Any,
) -> dict[str, Reply]:
    command = ping_command(dest, count, interface, vrf)
    return _replies(client, device, (command,), run_options)


def read_bond(
    client: NetworkaClient,
    device: str,
    bond: str,
    member: str | None = None,
    **run_options: Any,
) -> dict[str, Reply]:
    """The EtherChannel summary and both LACP tables; they list every group."""
    channel_group(bond)
    commands = (ETHERCHANNEL, LACP_INTERNAL, LACP_NEIGHBOR)
    return _replies(client, device, commands, run_options)


def read_vlan_membership(
    client: NetworkaClient, device: str, port: str, vlan: int, **run_options: Any
) -> dict[str, Reply]:
    """The port's switchport settings and the trunk table."""
    return _replies(client, device, (switchport_show(port), TRUNK), run_options)


def read_bridge(
    client: NetworkaClient, device: str, bridge: str, **run_options: Any
) -> dict[str, Reply]:
    """The spanning-tree detail of the VLAN that `bridge` names."""
    return _replies(client, device, (stp_detail(bridge),), run_options)


def read_bridge_port(
    client: NetworkaClient, device: str, bridge: str, port: str, **run_options: Any
) -> dict[str, Reply]:
    return read_bridge(client, device, bridge, **run_options)


def read_stp_mode(
    client: NetworkaClient, device: str, bridge: str, **run_options: Any
) -> dict[str, Reply]:
    """The spanning-tree summary and the VLAN that proves the VLAN exists."""
    commands = (STP_SUMMARY, vlan_show(bridge_vlan(bridge)))
    return _replies(client, device, commands, run_options)


def read_host_entry(
    client: NetworkaClient, device: str, bridge: str, mac: str, **run_options: Any
) -> dict[str, Reply]:
    """The MAC table entries of `mac` and the VLAN that proves the VLAN exists."""
    commands = (mac_show(mac), vlan_show(bridge_vlan(bridge)))
    return _replies(client, device, commands, run_options)


def read_gateway_group(
    client: NetworkaClient, device: str, interface: str, group: int, **run_options: Any
) -> dict[str, Reply]:
    """The HSRP group on the interface."""
    return _replies(client, device, (standby_show(interface, group),), run_options)


def read_routing_neighbour(
    client: NetworkaClient,
    device: str,
    protocol: str,
    neighbour: str,
    **run_options: Any,
) -> dict[str, Reply]:
    """The OSPF process lines, which prove OSPF runs, and the neighbour table."""
    intent.routing_protocol(protocol)
    return _replies(client, device, (OSPF_PROCESS, OSPF_NEIGHBOR), run_options)


# TextFSM templates: one per command, picked by file name.

# The ntc-templates files the readers use, read from the installed, exactly
# pinned `ntc_templates` package by file name, never through its index.
NTC_TEMPLATES = (
    "cisco_ios_show_version",
    "cisco_ios_show_interfaces",
    "cisco_ios_show_interfaces_switchport",
    "cisco_ios_show_vlan",
    "cisco_ios_show_standby",
    "cisco_ios_show_ip_ospf_neighbor",
)


@cache
def template(name: str) -> str:
    """The text of a TextFSM template by file name without `.textfsm`.

    A name in `NTC_TEMPLATES`, such as `cisco_ios_show_version`, is read
    from ntc-templates; any other name, such as `ping`, is Networka's own.
    """
    if name in NTC_TEMPLATES:
        path = files("ntc_templates").joinpath("templates", f"{name}.textfsm")
    else:
        path = files("network_toolkit.platforms.cisco_iosxe").joinpath(
            "templates", f"{name}.textfsm"
        )
    return path.read_text(encoding="utf-8")


def template_rows(
    name: str, text: str, *, allow_empty: bool = False
) -> list[dict[str, Any]]:
    """The rows of `text` read through the template `name`.

    Empty text, a `%` error line, and a line the template does not know
    raise `ValueError`, as does text that gives no row, unless
    `allow_empty` accepts that.
    """
    what = name.removeprefix("cisco_ios_")
    if not text.strip():
        msg = f"the {what} reply is empty"
        raise ValueError(msg)
    if error := _ERROR_LINE.search(text):
        msg = f"the device answered with an error: {error.group().strip()}"
        raise ValueError(msg)
    try:
        rows = textfsm.TextFSM(StringIO(template(name))).ParseTextToDicts(text)
    except textfsm.TextFSMError as failure:
        line = str(failure).rpartition("Input Line: ")[2] or str(failure)
        msg = f"the {what} reply has a line its template does not know: {line}"
        raise ValueError(msg) from None
    if not rows and not allow_empty:
        msg = f"the {what} reply gives no row"
        raise ValueError(msg)
    return rows  # type: ignore[no-any-return]


@cache
def _template_values(name: str) -> frozenset[str]:
    return frozenset(textfsm.TextFSM(StringIO(template(name))).header)


class Template[R]:
    """A TextFSM template by file name and the row type its values give.

    The row type is a `TypedDict` of the values a normalizer reads, each a
    string as TextFSM gives it, or a list of strings for a `List` value.
    Nothing checks a row against its type at run time. A row type that
    names a value its template does not have is a `TypeError` on every
    reply, so a misspelled value does not wait for the reply that reaches
    the line that reads it.
    """

    def __init__(self, name: str, row: type[R]) -> None:
        self.name, self.row = name, row

    def rows(self, text: str, *, allow_empty: bool = False) -> list[R]:
        named = set(self.row.__annotations__)
        if unknown := sorted(named - _template_values(self.name)):
            msg = f"the {self.name} template has no value {', '.join(unknown)}"
            raise TypeError(msg)
        return cast("list[R]", template_rows(self.name, text, allow_empty=allow_empty))

    def read(self, evidence: Mapping[str, Any], command: str) -> list[R]:
        return self.rows(intent.reply_output(evidence, command))


class VersionRow(TypedDict):
    VERSION: str
    HOSTNAME: str
    CONFIG_REGISTER: str


class InterfaceRow(TypedDict):
    INTERFACE: str
    LINK_STATUS: str
    PROTOCOL_STATUS: str


class SwitchportRow(TypedDict):
    INTERFACE: str
    SWITCHPORT: str
    MODE: str
    ACCESS_VLAN: str
    NATIVE_VLAN: str
    VOICE_VLAN: str


class VlanRow(TypedDict):
    VLAN_ID: str


class StandbyRow(TypedDict):
    INTERFACE: str
    GROUP: str
    STATE: str
    VIRTUAL_IP: str
    PRIORITY: str
    GROUP_NAME: str


class OspfNeighborRow(TypedDict):
    NEIGHBOR_ID: str
    STATE: str
    INTERFACE: str


class PingRow(TypedDict):
    SENT_QTY: str
    DESTINATION: str
    SUCCESS_QTY: str
    TOTAL: str


class MacRow(TypedDict):
    TABLE: str
    VLAN_ID: str
    DESTINATION_ADDRESS: str
    DESTINATION_PORT: str
    TOTAL: str


class EtherchannelRow(TypedDict):
    GROUPS_IN_USE: str
    GROUP: str
    BUNDLE_NAME: str
    MEMBERS: str


class ChannelGroup(TypedDict):
    """A group row of the EtherChannel summary joined with its wrapped lines."""

    GROUP: str
    BUNDLE_NAME: str
    MEMBERS: list[str]


class LacpRow(TypedDict):
    GROUP: str
    MEMBER_INTERFACE: str
    PORT_STATE: str


class LacpInternalRow(LacpRow):
    STATE: str


class LacpNeighborRow(LacpRow):
    PARTNER_SYSTEM_PRIORITY: str
    PARTNER_SYSTEM_MAC: str


class TrunkRow(TypedDict):
    SECTION: str
    INTERFACE: str
    MODE: str
    VLANS: str


class StpSummaryRow(TypedDict):
    MODE: str
    VLAN_IDS: list[str]
    INSTANCES: str
    UNIT: str


class StpDetailRow(TypedDict):
    VLAN_ID: str
    BRIDGE_PRIORITY: str
    SYSID: str
    BRIDGE_ADDRESS: str
    IS_ROOT: str
    ROOT_PRIORITY: str
    ROOT_ADDRESS: str
    ROOT_PORT: str
    TOPOLOGY_CHANGES: str
    AGING: str
    INTERFACE: str
    PORT_VLAN: str
    PORT_ROLE: str
    PORT_STATE: str
    EDGE: str
    BPDU_GUARD: str
    ROOT_GUARD: str
    LOOP_GUARD: str
    BPDU_SENT: str


class OspfProcessRow(TypedDict):
    """A `Routing Process` line; its normalizer only needs it to be there."""


VERSION_ROWS = Template("cisco_ios_show_version", VersionRow)
INTERFACE_ROWS = Template("cisco_ios_show_interfaces", InterfaceRow)
SWITCHPORT_ROWS = Template("cisco_ios_show_interfaces_switchport", SwitchportRow)
VLAN_ROWS = Template("cisco_ios_show_vlan", VlanRow)
STANDBY_ROWS = Template("cisco_ios_show_standby", StandbyRow)
OSPF_NEIGHBOR_ROWS = Template("cisco_ios_show_ip_ospf_neighbor", OspfNeighborRow)
PING_ROWS = Template("ping", PingRow)
MAC_ROWS = Template("show_mac_address-table_address", MacRow)
ETHERCHANNEL_ROWS = Template("show_etherchannel_summary", EtherchannelRow)
LACP_INTERNAL_ROWS = Template("show_lacp_internal", LacpInternalRow)
LACP_NEIGHBOR_ROWS = Template("show_lacp_neighbor", LacpNeighborRow)
TRUNK_ROWS = Template("show_interfaces_trunk", TrunkRow)
STP_SUMMARY_ROWS = Template("show_spanning-tree_summary", StpSummaryRow)
STP_DETAIL_ROWS = Template("show_spanning-tree_vlan_detail", StpDetailRow)
OSPF_PROCESS_ROWS = Template("show_ip_ospf_routing_process", OspfProcessRow)


def _one[T](values: list[T], what: str) -> T:
    if len(values) != 1:
        msg = f"expected one {what}, found {len(values)}"
        raise ValueError(msg)
    return values[0]


# The highest count IOS prints in a 32-bit counter.
_COUNTER = 2**32 - 1


def _number(text: str, what: str, low: int, high: int) -> int:
    """A decimal number of a reply, from `low` to `high`.

    Only ASCII digits without a leading zero count, at most ten of them, so
    a damaged number is an error with Networka's reason, whatever Python's
    `int()` would make of it or say about it.
    """
    if not re.fullmatch(r"0|[1-9][0-9]{0,9}", text) or not low <= int(text) <= high:
        msg = f"{what} is {text!r}, not a number from {low} to {high} as IOS writes one"
        raise ValueError(msg)
    return int(text)


def _address(text: str, problem: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """`text` as an IP address; `problem` is the reason when it is none."""
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        raise ValueError(problem) from None


def _bridge_id(priority: int, address: str) -> str:
    """Priority and IOS MAC as `0xPPPP.mac` in lower case, as on other platforms."""
    return f"0x{priority:04x}.{colon_mac(address)}"


def _vlan_exists(evidence: Mapping[str, Any], vlan: int) -> None:
    """Raise unless `show vlan id <vlan>` lists the VLAN.

    IOS answers an unknown VLAN with one line, which the ntc template reads
    as no row, so that line is read before the template.
    """
    text = intent.reply_output(evidence, vlan_show(vlan))
    if missing := _VLAN_NOT_FOUND.fullmatch(text):
        if missing.group(1) == str(vlan):
            msg = f"VLAN {vlan} does not exist"
        else:
            msg = f"the show vlan id reply is not for VLAN {vlan}"
        raise ValueError(msg)
    if [row["VLAN_ID"] for row in VLAN_ROWS.rows(text)] != [str(vlan)]:
        msg = f"the show vlan id reply is not for VLAN {vlan}"
        raise ValueError(msg)


# Normalizers.


def version(evidence: Mapping[str, Any]) -> str:
    """The version on the `Cisco IOS Software` line, such as `17.18.2`.

    The ntc template requires no field, so a reply that lost its first
    lines, or names no version, must not read as version `''`: the
    version, the hostname of the uptime line and the configuration
    register must all be there.
    """
    row = _one(VERSION_ROWS.read(evidence, VERSION), "version")
    if not (row["VERSION"] and row["HOSTNAME"] and row["CONFIG_REGISTER"]):
        msg = "the show version reply lacks the version, hostname or configuration register"
        raise ValueError(msg)
    return row["VERSION"]


def interface_up(evidence: Mapping[str, Any], interface: str) -> bool:
    """Whether the interface has carrier.

    `administratively down` and `down` have none. IOL reports a lost carrier
    as `is up, line protocol is down (notconnect)`; a suspended LACP member,
    `line protocol is down (suspended)`, keeps its carrier. An SVI has no
    carrier of its own: its line protocol, followed by `, Autostate Enabled`,
    is the value (IOL-L2 keeps it up even with no forwarding port in the
    VLAN). Another reason for a down line
    protocol, and a status the ntc template reads but Networka does not
    know, such as `reset`, cannot decide.
    """
    name = interface_show(interface).removeprefix("show interfaces ")
    row = _one(INTERFACE_ROWS.read(evidence, interface_show(interface)), name)
    if row["INTERFACE"] != name:
        msg = f"the show interfaces reply is for {row['INTERFACE']}, not {name}"
        raise ValueError(msg)
    link, line = row["LINK_STATUS"], row["PROTOCOL_STATUS"]
    protocol = re.fullmatch(
        r"(up|down)(?: \(([^)]*)\))?(\s*,\s*Autostate\s+(?:Enabled|Disabled))?", line
    )
    if link not in ("up", "down", "administratively down") or protocol is None:
        msg = f"{name} is {link}, line protocol is {line}, which does not tell carrier"
        raise ValueError(msg)
    if link != "up":
        return False
    if protocol.group(1) == "up":
        return True
    if protocol.group(3) is not None:
        return False
    detail = protocol.group(2)
    if detail not in CARRIER_DOWN:
        msg = f"{name} line protocol is down ({detail}), which does not tell carrier"
        raise ValueError(msg)
    return CARRIER_DOWN[detail]


def ping(
    evidence: Mapping[str, Any],
    dest: str,
    count: int,
    interface: str | None = None,
    vrf: str | None = None,
) -> dict[str, Any]:
    """`sent`, `received` and `reachable` from the success line.

    The reply must reach its success line, the `Sending` line must name
    `dest` and `count`, and the success line must count `count` pings.
    """
    command = ping_command(dest, count, interface, vrf)
    row = _one(PING_ROWS.read(evidence, command), "ping summary")
    if not row["TOTAL"]:
        msg = "the ping reply ends before its success line"
        raise ValueError(msg)
    msg = f"the ping reply is not for {dest}"
    if _address(row["DESTINATION"], msg) != ipaddress.ip_address(dest):
        raise ValueError(msg)
    if row["SENT_QTY"] != str(count) or row["TOTAL"] != str(count):
        msg = (
            f"the ping sent {row['SENT_QTY'] or '?'}/{row['TOTAL']} pings, not {count}"
        )
        raise ValueError(msg)
    received = _number(row["SUCCESS_QTY"], "the received count of the ping", 0, count)
    return {"sent": count, "received": received, "reachable": received == count}


def bond_members(evidence: Mapping[str, Any], bond: str) -> list[str]:
    """Every port of the channel group, whatever its flag, in full names.

    The reply must list as many groups as its `Number of channel-groups in
    use` line counts, so a reply that lost a group cannot answer, and its
    last line must end with a member, so a reply cut inside the last group
    line does not read as a group without members.
    """
    group = channel_group(bond)
    text = intent.reply_output(evidence, ETHERCHANNEL)
    rows = ETHERCHANNEL_ROWS.rows(text)
    counted = [row["GROUPS_IN_USE"] for row in rows if row["GROUPS_IN_USE"]]
    if len(counted) != 1:
        msg = (
            f"the show etherchannel summary reply has {len(counted)} "
            "channel-group count lines, not 1"
        )
        raise ValueError(msg)
    groups = _channel_groups(rows)
    if counted[0] != str(len(groups)):
        msg = (
            f"the show etherchannel summary reply lists {len(groups)} channel groups, "
            f"but counts {counted[0]}"
        )
        raise ValueError(msg)
    if not groups:
        msg = "the show etherchannel summary reply lists no channel group"
        raise ValueError(msg)
    if not rows[-1]["MEMBERS"]:
        msg = "the show etherchannel summary reply does not end with a member"
        raise ValueError(msg)
    row = _one(
        [g for g in groups if g["GROUP"] == str(group)], f"channel group {group}"
    )
    if interface(row["BUNDLE_NAME"]) != f"Port-channel{group}":
        msg = f"channel group {group} is {row['BUNDLE_NAME']}, not Port-channel{group}"
        raise ValueError(msg)
    return [interface(member.partition("(")[0]) for member in row["MEMBERS"]]


def _channel_groups(rows: list[EtherchannelRow]) -> list[ChannelGroup]:
    """The group rows of the EtherChannel summary, each with its members.

    `MEMBERS` becomes the list of `port(flags)` tokens of the group line and
    of the wrapped lines below it. A wrapped line before any group line
    cannot be read.
    """
    groups: list[ChannelGroup] = []
    for row in rows:
        if row["GROUP"]:
            groups.append(
                {
                    "GROUP": row["GROUP"],
                    "BUNDLE_NAME": row["BUNDLE_NAME"],
                    "MEMBERS": row["MEMBERS"].split(),
                }
            )
        elif row["MEMBERS"]:
            if not groups:
                msg = "the show etherchannel summary reply has members before any group"
                raise ValueError(msg)
            groups[-1]["MEMBERS"] += row["MEMBERS"].split()
    return groups


def _flags(port_state: str) -> dict[str, bool]:
    """The eight LACP port-state bits, as the Linux normalizer reads them."""
    bits = int(port_state, 16)
    return {name: bool(bits >> i & 1) for i, name in enumerate(LACP_FLAGS)}


def _member_rows[R: LacpRow](rows: list[R], group: str) -> list[R]:
    """The member rows of a channel group in an LACP table.

    The group fills down, so TextFSM also gives a row of the last group
    alone at the end of the table; it names no member.
    """
    return [r for r in rows if r["GROUP"] == group and r["MEMBER_INTERFACE"]]


def lacp_member(evidence: Mapping[str, Any], bond: str, member: str) -> dict:
    """Actor and partner LACP flags and the partner system of one member.

    The actor comes from `show lacp internal`, as the device shows it, also
    for a suspended member. The partner comes from `show lacp neighbor`. A
    member with the zero row `0000.0000.0000` has no partner, and then
    `partner` and `partner_system` are left out as on RouterOS. A member
    whose actor state is `down`, such as a shut port, has no partner
    either: IOS keeps the last partner row of a port it shut. The group
    must be listed in both tables, and the neighbor table must have a row
    for every member the internal table lists in the group, as a member
    that lost its partner keeps a row there.
    """
    group, port = str(channel_group(bond)), _interface(member, "member")
    members = _member_rows(LACP_INTERNAL_ROWS.read(evidence, LACP_INTERNAL), group)
    actor = _one(
        [r for r in members if interface(r["MEMBER_INTERFACE"]) == port],
        f"Port-channel{group} member {port}",
    )
    neighbors = _member_rows(LACP_NEIGHBOR_ROWS.read(evidence, LACP_NEIGHBOR), group)
    listed = {interface(r["MEMBER_INTERFACE"]) for r in neighbors}
    if omitted := sorted({interface(r["MEMBER_INTERFACE"]) for r in members} - listed):
        msg = f"the LACP neighbor table of channel group {group} omits {', '.join(omitted)}"
        raise ValueError(msg)
    partner = _one(
        [r for r in neighbors if interface(r["MEMBER_INTERFACE"]) == port],
        f"LACP neighbor row of {port}",
    )
    state: dict[str, Any] = {"actor": _flags(actor["PORT_STATE"])}
    if partner["PARTNER_SYSTEM_MAC"] != NO_PARTNER and actor["STATE"] != "down":
        state["partner"] = _flags(partner["PORT_STATE"])
        state["partner_system"] = {
            "priority": _number(
                partner["PARTNER_SYSTEM_PRIORITY"],
                f"the partner system priority of {port}",
                LACP_PRIORITY_MIN,
                LACP_PRIORITY_MAX,
            ),
            "mac": colon_mac(partner["PARTNER_SYSTEM_MAC"]),
        }
    return state


def _vlans(text: str) -> set[int]:
    """`1,10,20-22` as the set of VLAN IDs; `none` is the empty set."""
    if text == "none":
        return set()
    found: set[int] = set()
    for part in text.split(","):
        match = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if match is None:
            msg = f"VLAN list {text!r} is not in 1,10,20-22 form"
            raise ValueError(msg)
        low, high = (
            _number(vlan, f"a VLAN of the list {text!r}", 1, 4094)
            for vlan in (match.group(1), match.group(2) or match.group(1))
        )
        found.update(range(low, high + 1))
    return found


def _native_tagging(text: str, name: str) -> str:
    """`enabled` or `disabled` from the switchport reply's native tagging lines.

    The ntc template does not read them, so the reply must have exactly one
    administrative line, and an operational line, where IOS gives one, must
    agree with it.
    """
    administrative = _ADMIN_TAGGING.findall(text)
    if len(administrative) != 1:
        msg = f"the switchport reply of {name} has {len(administrative)} administrative native VLAN tagging lines, not 1"
        raise ValueError(msg)
    if any(oper != administrative[0] for oper in _OPER_TAGGING.findall(text)):
        msg = f"{name} native VLAN tagging is {administrative[0]} but operationally not"
        raise ValueError(msg)
    return str(administrative[0])


def _section(row: TrunkRow) -> str:
    return " ".join(row["SECTION"].split())


def _trunk_ports(rows: list[TrunkRow]) -> list[TrunkRow]:
    """The port rows of the trunk table, each VLAN list joined with its wrapped lines.

    A wrapped line continues the VLAN list of the port line above it in the
    same section. A port line that does not fit its section, and a wrapped
    line without its port line, cannot be read.
    """
    ports: list[TrunkRow] = []
    for row in rows:
        section = _section(row)
        if row["INTERFACE"]:
            if (section == "Mode") != bool(row["MODE"]):
                msg = f"the show interfaces trunk reply has a line for {row['INTERFACE']} that does not fit its {section} section"
                raise ValueError(msg)
            ports.append(row.copy())
        elif row["VLANS"]:
            if not ports or not ports[-1]["VLANS"] or _section(ports[-1]) != section:
                msg = "the show interfaces trunk reply has a wrapped VLAN list without its port"
                raise ValueError(msg)
            ports[-1]["VLANS"] += row["VLANS"]
    return ports


def vlan_membership(evidence: Mapping[str, Any], port: str, vlan: int) -> str:
    """`untagged`, `tagged` or `absent` from the port's operational mode.

    An access port carries its access VLAN untagged. A trunk carries a VLAN
    that is in its allowed and active list, untagged when it is the native
    VLAN and native tagging is off. A bundle member, a port with a voice
    VLAN, and any other operational mode cannot decide. The trunk table
    must end with the port's row in its last section, so a reply cut in
    an earlier list cannot answer.
    """
    name = _interface(port, "port")
    text = intent.reply_output(evidence, switchport_show(port))
    row = _one(SWITCHPORT_ROWS.rows(text), f"switchport {name}")
    if interface(row["INTERFACE"]) != name:
        msg = f"the switchport reply is for {row['INTERFACE']}, not {name}"
        raise ValueError(msg)
    if row["SWITCHPORT"].strip() != "Enabled":
        msg = f"{name} is not a switchport"
        raise ValueError(msg)
    tagging = _native_tagging(text, name)
    mode = row["MODE"].strip()
    if bundle := re.search(r"member of bundle (\S+?)\)", mode):
        msg = f"{name} is a member of {interface(bundle.group(1))}; check the port-channel"
        raise ValueError(msg)
    if not row["VOICE_VLAN"]:
        msg = f"the switchport reply of {name} has no voice VLAN line"
        raise ValueError(msg)
    if row["VOICE_VLAN"] != "none":
        msg = f"{name} has voice VLAN {row['VOICE_VLAN']}, which is not supported"
        raise ValueError(msg)
    if mode == "static access":
        access = _number(row["ACCESS_VLAN"], f"the access VLAN of {name}", 1, 4094)
        return "untagged" if access == vlan else "absent"
    if mode != "trunk":
        msg = f"{name} operational mode is {mode!r}, not static access or trunk"
        raise ValueError(msg)
    trunk = [
        r
        for r in _trunk_ports(TRUNK_ROWS.read(evidence, TRUNK))
        if interface(r["INTERFACE"]) == name
    ]
    active = _one(
        [r for r in trunk if _section(r) == _ACTIVE],
        f"allowed and active VLAN list of {name}",
    )
    _one(
        [r for r in trunk if _section(r) == _FORWARDING],
        f"spanning-tree forwarding VLAN list of {name}",
    )
    if vlan not in _vlans(active["VLANS"]):
        return "absent"
    native = _number(row["NATIVE_VLAN"], f"the native VLAN of {name}", 1, 4094)
    return "untagged" if native == vlan and tagging == "disabled" else "tagged"


def _bridge_ports(rows: list[StpDetailRow]) -> list[StpDetailRow]:
    """The ports of a spanning-tree detail reply, each joined from its block's rows.

    A port's block runs from its port line to its `BPDU: sent` line, and
    each edge and guard line between them is a row of one value. A block
    without its `BPDU: sent` line, where the next port starts or the reply
    ends first, and an edge, guard or `BPDU: sent` line outside a block
    cannot be read.
    """
    ports: list[StpDetailRow] = []
    block: StpDetailRow | None = None
    for row in rows:
        if row["INTERFACE"]:
            if block is not None:
                msg = (
                    f"the spanning-tree reply starts the next port before "
                    f"{block['INTERFACE']}'s BPDU: sent line"
                )
                raise ValueError(msg)
            block = row.copy()
        elif row["BPDU_SENT"] or any(row[flag] for flag in _PORT_FLAGS):
            if block is None:
                msg = (
                    "the spanning-tree reply has an edge, guard or BPDU line "
                    "outside a port's block"
                )
                raise ValueError(msg)
            for flag in _PORT_FLAGS:
                block[flag] = block[flag] or row[flag]
            if row["BPDU_SENT"]:
                ports.append(block)
                block = None
    if block is not None:
        msg = f"the spanning-tree reply ends before {block['INTERFACE']}'s BPDU: sent line"
        raise ValueError(msg)
    return ports


def _stp(
    evidence: Mapping[str, Any], bridge: str
) -> tuple[list[StpDetailRow], list[StpDetailRow]]:
    """The bridge rows and the ports of the VLAN's spanning-tree detail.

    The reply must name the VLAN once, every port must be in it, and every
    port block must be whole, so a reply cut inside a port block answers
    neither for the bridge nor for a port. A bridge row ends on the
    `Timers: ... aging` line, so a row without `AGING` is not one. A VLAN
    without spanning tree and a switch in MST mode get their own error, as
    neither reply holds the VLAN's spanning tree.
    """
    vlan = str(bridge_vlan(bridge))
    text = intent.reply_output(evidence, stp_detail(bridge))
    if missing := _STP_NO_INSTANCE.fullmatch(text):
        if missing.group(1) == vlan:
            msg = f"VLAN {vlan} runs no spanning tree"
        else:
            msg = f"the spanning-tree reply is not for VLAN {vlan}"
        raise ValueError(msg)
    if _STP_MST.search(text):
        msg = "the switch runs MST; stp_bridge and bridge_port read per-VLAN spanning tree"
        raise ValueError(msg)
    rows = STP_DETAIL_ROWS.rows(text)
    named = [r["VLAN_ID"] for r in rows if r["VLAN_ID"]]
    if not named:
        msg = "the spanning-tree reply names no VLAN"
        raise ValueError(msg)
    if set(named) != {vlan}:
        msg = f"the spanning-tree reply is for VLAN {', '.join(sorted(set(named)))}, not VLAN {vlan}"
        raise ValueError(msg)
    if len(named) != 1:
        msg = f"the spanning-tree reply names VLAN {vlan} {len(named)} times"
        raise ValueError(msg)
    if any(r["PORT_VLAN"] not in ("", vlan) for r in rows):
        msg = f"the spanning-tree reply is not only for VLAN {vlan}"
        raise ValueError(msg)
    return [r for r in rows if r["AGING"]], _bridge_ports(rows)


def stp_bridge(evidence: Mapping[str, Any], bridge: str) -> dict:
    """Bridge and root IDs, root flag, root port and topology changes of the VLAN.

    A per-VLAN bridge ID carries the VLAN in its priority, as IOS sends it:
    priority 32768 in VLAN 10 is `0x800a`. `root_port` is `None` on the root.
    A bridge that is not the root must name the root and its root port.
    """
    row = _one(_stp(evidence, bridge)[0], f"spanning-tree bridge of {bridge}")
    if not row["BRIDGE_PRIORITY"] or not row["TOPOLOGY_CHANGES"]:
        msg = f"the spanning-tree reply of {bridge} has no bridge identifier"
        raise ValueError(msg)
    own = _bridge_id(
        _number(row["BRIDGE_PRIORITY"], f"the bridge priority of {bridge}", 0, 61440)
        + _number(row["SYSID"], f"the sysid of {bridge}", 1, 4094),
        row["BRIDGE_ADDRESS"],
    )
    root = bool(row["IS_ROOT"])
    # The root names neither a root nor a root port; any other bridge both.
    if {bool(row["ROOT_PRIORITY"]), bool(row["ROOT_PORT"])} != {not root}:
        msg = f"the spanning-tree reply of {bridge} does not tell the root"
        raise ValueError(msg)
    return {
        "bridge_id": own,
        "root_bridge_id": own
        if root
        else _bridge_id(
            _number(row["ROOT_PRIORITY"], f"the root priority of {bridge}", 0, 65535),
            row["ROOT_ADDRESS"],
        ),
        "root_bridge": root,
        "root_port": None if root else interface(row["ROOT_PORT"]),
        "topology_changes": _number(
            row["TOPOLOGY_CHANGES"],
            f"the topology change count of {bridge}",
            0,
            _COUNTER,
        ),
    }


def bridge_port(evidence: Mapping[str, Any], bridge: str, port: str) -> dict:
    """`forwarding`, `role`, `edge` and the guards of the port in the VLAN's spanning tree.

    `edge` is true for a port in portfast mode. IOS prints a guard line,
    such as `Bpdu guard is enabled`, only for a guard that is on, so a port
    without the line has that guard off.
    """
    name = _interface(port, "port")
    row = _one(
        [p for p in _stp(evidence, bridge)[1] if interface(p["INTERFACE"]) == name],
        f"spanning-tree port {name} in {bridge}",
    )
    role, state = row["PORT_ROLE"], row["PORT_STATE"]
    if role not in STP_ROLES or state not in STP_STATES:
        msg = f"{name} is {role} {state}, not a known role and state"
        raise ValueError(msg)
    return {
        "forwarding": state == "forwarding",
        "role": role,
        "edge": bool(row["EDGE"]),
        "bpdu_guard": bool(row["BPDU_GUARD"]),
        "root_guard": bool(row["ROOT_GUARD"]),
        "loop_guard": bool(row["LOOP_GUARD"]),
    }


def stp_mode(evidence: Mapping[str, Any], bridge: str) -> str:
    """`rstp`, `mstp` or `stp` from the switch mode, `none` without an instance.

    The VLAN must exist. In rapid-PVST and PVST mode a VLAN without a row
    in the summary runs no spanning tree, which IOS also shows for a VLAN
    without an active port. In MST mode every VLAN is in an instance. A
    summary without its mode line or its total line, or whose total line
    counts other VLANs than its rows, cannot answer.
    """
    vlan = bridge_vlan(bridge)
    _vlan_exists(evidence, vlan)
    row = _one(STP_SUMMARY_ROWS.read(evidence, STP_SUMMARY), "mode")
    if not row["MODE"]:
        msg = "the spanning-tree summary has no mode line"
        raise ValueError(msg)
    if not row["INSTANCES"]:
        msg = "the spanning-tree summary ends before its total line"
        raise ValueError(msg)
    if row["UNIT"] == "vlan" and row["INSTANCES"] != str(len(row["VLAN_IDS"])):
        msg = (
            f"the spanning-tree summary counts {row['INSTANCES']} VLANs "
            f"but lists {len(row['VLAN_IDS'])}"
        )
        raise ValueError(msg)
    mode = STP_MODES.get(row["MODE"])
    if mode is None:
        msg = f"spanning-tree mode {row['MODE']!r} is not a known mode"
        raise ValueError(msg)
    listed = {
        _number(each, "a VLAN of the spanning-tree summary", 1, 4094)
        for each in row["VLAN_IDS"]
    }
    return mode if mode == "mstp" or vlan in listed else "none"


def host_entry(evidence: Mapping[str, Any], bridge: str, mac: str) -> str | None:
    """The port the VLAN's MAC table entry for `mac` points to, `None` without one.

    `None` needs the VLAN to exist. An entry for another MAC, entries for
    `mac` only in other VLANs, or entries that disagree, cannot decide. A
    reply with entries must end with their total, and a reply without one
    must reach its column rule.
    """
    vlan = bridge_vlan(bridge)
    text = intent.reply_output(evidence, mac_show(mac))
    rows = MAC_ROWS.rows(text, allow_empty=True)
    entries = [r for r in rows if r["DESTINATION_ADDRESS"]]
    totals = [r["TOTAL"] for r in rows if r["TOTAL"]]
    if (entries or totals) and totals != [str(len(entries))]:
        msg = f"the MAC table reply for {mac} does not end with its total"
        raise ValueError(msg)
    if not any(r["TABLE"] for r in rows):
        msg = f"the MAC table reply for {mac} ends before its column rule"
        raise ValueError(msg)
    if any(r["DESTINATION_ADDRESS"] != cisco_mac(mac) for r in entries):
        msg = f"the MAC table reply is not only for {mac}"
        raise ValueError(msg)
    vlans = [
        _number(r["VLAN_ID"], f"a VLAN of the MAC table reply for {mac}", 1, 4094)
        for r in entries
    ]
    ports = {
        interface(r["DESTINATION_PORT"])
        for r, listed in zip(entries, vlans, strict=True)
        if listed == vlan
    }
    if len(ports) > 1:
        msg = f"MAC table entries for {mac} in VLAN {vlan} disagree: {sorted(ports)}"
        raise ValueError(msg)
    if ports:
        return ports.pop()
    if others := sorted(set(vlans)):
        listed = ", ".join(str(v) for v in others)
        msg = f"the MAC table entry for {mac} is in VLAN {listed}, not VLAN {vlan}"
        raise ValueError(msg)
    _vlan_exists(evidence, vlan)
    return None


def gateway_group(evidence: Mapping[str, Any], interface: str, group: int) -> dict:
    """`state`, `address` and `priority` of the interface's HSRP group.

    The ntc template requires no field and reads each line by its start, so
    the reply must be one group, the one requested, and must reach its
    group name line, which IOS prints after the priority, so a reply cut
    short gives no value. A group the interface does not have gives an
    empty reply, which cannot be told from a lost one.
    """
    name = _interface(interface, "interface")
    command = standby_show(interface, group)
    row = _one(STANDBY_ROWS.read(evidence, command), f"HSRP group {group} on {name}")
    if row["INTERFACE"] != name or row["GROUP"] != str(group):
        msg = f"the show standby reply is for {row['INTERFACE']} group {row['GROUP']}, not {name} group {group}"
        raise ValueError(msg)
    if not row["GROUP_NAME"]:
        msg = (
            f"the show standby reply of {name} group {group} ends before its group name"
        )
        raise ValueError(msg)
    state = HSRP_STATES.get(row["STATE"])
    if state is None:
        msg = f"HSRP state {row['STATE']!r} is not a known state"
        raise ValueError(msg)
    address = _address(
        row["VIRTUAL_IP"],
        f"{name} group {group} has no virtual address: {row['VIRTUAL_IP']!r}",
    )
    if not row["PRIORITY"]:
        msg = f"the show standby reply of {name} group {group} has no priority"
        raise ValueError(msg)
    priority = _number(
        row["PRIORITY"],
        f"the priority of {name} group {group}",
        HSRP_PRIORITY_MIN,
        HSRP_PRIORITY_MAX,
    )
    return {"state": state, "address": str(address), "priority": priority}


def _router_id(row: OspfNeighborRow) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    problem = f"OSPF neighbour ID {row['NEIGHBOR_ID']!r} is not an IP address"
    return _address(row["NEIGHBOR_ID"], problem)


def routing_neighbour(
    evidence: Mapping[str, Any], protocol: str, neighbour: str
) -> dict | None:
    """`up`, `state` and `interface` of the OSPF neighbour, `None` when it is not listed.

    `None` needs an OSPF process line, as IOS prints neither process lines
    nor a neighbour table without OSPF. The ntc template skips lines it does
    not know, so the table must start with its column header and every
    other line must be a neighbour row. `up` is true for `FULL`, and for
    `2WAY` with a `DROTHER`, which is as far as two routers that are neither
    the designated nor the backup router go. A router ID listed twice, as
    over two links, cannot decide.
    """
    intent.routing_protocol(protocol)
    if not intent.reply_output(evidence, OSPF_PROCESS).strip():
        msg = "the show ip ospf reply names no OSPF process"
        raise ValueError(msg)
    OSPF_PROCESS_ROWS.read(evidence, OSPF_PROCESS)
    text = intent.reply_output(evidence, OSPF_NEIGHBOR)
    rows = OSPF_NEIGHBOR_ROWS.rows(text)
    lines = [line for line in text.splitlines() if line.strip()]
    if not _OSPF_HEADER.fullmatch(lines[0]) or len(rows) != len(lines) - 1:
        msg = "the show ip ospf neighbor reply has lines that are not neighbour rows"
        raise ValueError(msg)
    wanted = ipaddress.IPv4Address(intent.router_id(neighbour))
    found = [r for r in rows if _router_id(r) == wanted]
    if not found:
        return None
    row = _one(found, f"OSPF neighbour row of {neighbour}")
    word, _, role = row["STATE"].partition("/")
    if word not in OSPF_STATES:
        msg = f"OSPF state {row['STATE']!r} is not a known state"
        raise ValueError(msg)
    if not re.fullmatch(r"[A-Za-z-]+\d+(/\d+)*(\.\d+)?", row["INTERFACE"]):
        msg = f"OSPF neighbour {neighbour} has interface {row['INTERFACE']!r}"
        raise ValueError(msg)
    return {
        "up": word == "FULL" or (word == "2WAY" and role.strip() == "DROTHER"),
        "state": word.lower(),
        "interface": interface(row["INTERFACE"]),
    }


def check_version(evidence: Mapping[str, Any], expected: str) -> IntentResult:
    """Compare the IOS version, such as `17.18.2`."""
    intent.validate_check("cisco_iosxe", "version", {}, expected)
    return intent.compare(expected, lambda: version(evidence))


class BridgeParams(TypedDict):
    bridge: VlanBridge


class BridgePortParams(BridgeParams):
    port: ObjectName


class IosXeBridgePortExpected(BridgePortExpected, total=False):
    role: Annotated[StpRole, Field(description="The bridge port's spanning-tree role")]
    root_guard: Annotated[bool, Field(description="Whether root guard is on")]
    loop_guard: Annotated[bool, Field(description="Whether loop guard is on")]


class BridgePortInputs(CheckInputs):
    params: BridgePortParams
    expected: ExpectedFields[IosXeBridgePortExpected]


class BondParams(TypedDict):
    bond: PortChannel


class BondMemberParams(BondParams):
    member: ObjectName


class BondMembersInputs(CheckInputs):
    params: BondParams
    expected: Annotated[
        list[str], Field(description="Full interface names, in any order")
    ]


class LacpInputs(CheckInputs):
    params: BondMemberParams
    expected: ExpectedFields[LacpExpected]


class LacpPartnerSystemExpected(LacpPartnerMacExpected, total=False):
    priority: Annotated[
        int,
        Field(
            ge=LACP_PRIORITY_MIN,
            le=LACP_PRIORITY_MAX,
            description="The LACP partner's system priority",
        ),
    ]


class LacpPartnerSystemInputs(CheckInputs):
    params: BondMemberParams
    expected: ExpectedFields[LacpPartnerSystemExpected]


class IosXeStpBridgeExpected(StpBridgeExpected, total=False):
    topology_changes: Annotated[
        int, Field(ge=0, le=_COUNTER, description="Number of topology changes")
    ]


class StpBridgeInputs(CheckInputs):
    params: BridgeParams
    expected: ExpectedFields[IosXeStpBridgeExpected]


class StpModeInputs(CheckInputs):
    params: BridgeParams
    expected: StpMode


class HostEntryParams(BridgeParams):
    mac: MacAddress


class HostEntryInputs(CheckInputs):
    params: HostEntryParams
    expected: Annotated[
        str | None,
        Field(description="The full output interface name, or null for no entry"),
    ]


class GatewayGroupParams(TypedDict):
    interface: ObjectName
    group: GatewayGroupId


class GatewayGroupExpected(TypedDict, total=False):
    state: GatewayState
    address: Annotated[IPAddress, Field(description="The group's virtual address")]
    priority: Annotated[
        int,
        Field(ge=HSRP_PRIORITY_MIN, le=HSRP_PRIORITY_MAX, description="HSRP priority"),
    ]


class GatewayGroupInputs(CheckInputs):
    params: GatewayGroupParams
    expected: ExpectedFields[GatewayGroupExpected]


class RoutingNeighbourParams(TypedDict):
    protocol: RoutingProtocol
    neighbour: RouterId


class RoutingNeighbourExpected(TypedDict, total=False):
    up: Annotated[
        bool, Field(description="Whether the adjacency has reached its steady state")
    ]
    state: OspfState
    interface: Annotated[
        str, Field(description="Full name of the interface to the neighbour")
    ]


class RoutingNeighbourInputs(CheckInputs):
    params: RoutingNeighbourParams
    expected: ExpectedFields[RoutingNeighbourExpected] | None


CHECKS = {
    "bond_members": Check(
        reader="read_bond",
        evaluate=lambda ev, dt, p, e: intent.check_bond_members(ev, dt, p["bond"], e),
        normalizer="bond_members",
        inputs=BondMembersInputs,
        description="Member interfaces of an EtherChannel group, in any order",
        example={
            "device": "switch1",
            "check": "bond_members",
            "params": {"bond": "Port-channel1"},
            "expected": ["Ethernet0/1", "Ethernet0/2"],
        },
        conditions=("The EtherChannel summary must list the named port-channel.",),
    ),
    "bridge_port": Check(
        reader="read_bridge_port",
        evaluate=lambda ev, dt, p, e: intent.check_bridge_port(
            ev, dt, p["bridge"], p["port"], e
        ),
        normalizer="bridge_port",
        inputs=BridgePortInputs,
        description="Spanning-tree state and guards on a port for one VLAN",
        example={
            "device": "switch1",
            "check": "bridge_port",
            "params": {"bridge": "vlan10", "port": "Ethernet0/1"},
            "expected": {"forwarding": True},
        },
        conditions=(
            "The port must have readable per-VLAN spanning-tree state.",
            "This check reads PVST or Rapid PVST, whose state is per VLAN.",
        ),
    ),
    "gateway_group": Check(
        reader="read_gateway_group",
        evaluate=lambda ev, dt, p, e: intent.check_gateway_group(
            ev, dt, p["interface"], p["group"], e
        ),
        normalizer="gateway_group",
        inputs=GatewayGroupInputs,
        description="State, virtual address and priority of an HSRP group on an interface",
        example={
            "device": "switch1",
            "check": "gateway_group",
            "params": {"interface": "Vlan10", "group": 10},
            "expected": {"state": "active", "address": "192.0.2.1", "priority": 150},
        },
        conditions=("The interface must report the specified HSRP group.",),
    ),
    "host_entry": Check(
        reader="read_host_entry",
        evaluate=lambda ev, dt, p, e: intent.check_host_entry(
            ev, dt, p["bridge"], p["mac"], e
        ),
        normalizer="host_entry",
        inputs=HostEntryInputs,
        description="Interface for a MAC address in the VLAN's MAC table",
        example={
            "device": "switch1",
            "check": "host_entry",
            "params": {"bridge": "vlan10", "mac": "02:00:00:11:00:12"},
            "expected": "Ethernet0/1",
        },
        conditions=(
            "The VLAN must exist to verify absence. Entries found only in other VLANs cannot decide.",
        ),
    ),
    "interface_up": Check(
        reader="read_interface",
        evaluate=lambda ev, dt, p, e: intent.check_interface_up(
            ev, dt, p["interface"], expected=e
        ),
        normalizer="interface_up",
        inputs=InterfaceUpInputs,
        description="Carrier on an interface, or line protocol state on a VLAN interface",
        example={
            "device": "switch1",
            "check": "interface_up",
            "params": {"interface": "Ethernet0/1"},
            "expected": True,
        },
        conditions=(
            "The interface must report a recognized link and line protocol state.",
        ),
    ),
    "lacp_actor": Check(
        reader="read_bond",
        evaluate=lambda ev, dt, p, e: intent.check_lacp_actor(
            ev, dt, p["bond"], p["member"], e
        ),
        normalizer="lacp_member",
        inputs=LacpInputs,
        description="Local LACP flags of a port-channel member",
        example={
            "device": "switch1",
            "check": "lacp_actor",
            "params": {"bond": "Port-channel1", "member": "Ethernet0/1"},
            "expected": {"activity": True},
        },
        conditions=(
            "Both LACP tables must list the member. Local flags can be read for a suspended member.",
        ),
    ),
    "lacp_member": Check(
        reader="read_bond",
        evaluate=lambda ev, dt, p, e: intent.check_lacp_member(
            ev, dt, p["bond"], p["member"], e
        ),
        normalizer="lacp_member",
        inputs=LacpInputs,
        description="LACP flags on the local and partner sides of a port-channel member",
        example={
            "device": "switch1",
            "check": "lacp_member",
            "params": {"bond": "Port-channel1", "member": "Ethernet0/1"},
            "expected": {
                "synchronization": True,
                "collecting": True,
                "distributing": True,
            },
        },
        conditions=(
            "The member must have a current LACP partner and report flags for both sides.",
        ),
    ),
    "lacp_partner_system": Check(
        reader="read_bond",
        evaluate=lambda ev, dt, p, e: intent.check_lacp_partner_system(
            ev, dt, p["bond"], p["member"], e
        ),
        normalizer="lacp_member",
        inputs=LacpPartnerSystemInputs,
        description="System priority and MAC address of the LACP partner of a port-channel member",
        example={
            "device": "switch1",
            "check": "lacp_partner_system",
            "params": {"bond": "Port-channel1", "member": "Ethernet0/1"},
            "expected": {"priority": 255, "mac": "02:00:00:11:00:12"},
        },
        conditions=(
            "The member must have a current LACP partner. A shut member's saved partner row cannot decide.",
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
            "device": "switch1",
            "check": "ping",
            "params": {"dest": "192.0.2.1", "count": 3},
            "expected": {"received": 3, "reachable": True},
        },
        conditions=("A source interface and a VRF may be given together.",),
    ),
    "routing_neighbour": Check(
        reader="read_routing_neighbour",
        evaluate=lambda ev, dt, p, e: intent.check_routing_neighbour(
            ev, dt, p["protocol"], p["neighbour"], e
        ),
        normalizer="routing_neighbour",
        inputs=RoutingNeighbourInputs,
        description="Adjacency state and interface of an OSPF neighbour by router ID",
        example={
            "device": "switch1",
            "check": "routing_neighbour",
            "params": {"protocol": "ospf", "neighbour": "10.0.0.1"},
            "expected": {"up": True, "state": "full"},
        },
        conditions=(
            "OSPF must be running. A listed router ID must appear on exactly one interface.",
            "An expected value of null requires a readable neighbour table that lists at least one other router ID and omits the requested ID. An empty table gives error.",
            "The adjacency is up at FULL or when two routers in DROTHER roles reach 2-Way.",
        ),
    ),
    "stp_bridge": Check(
        reader="read_bridge",
        evaluate=lambda ev, dt, p, e: intent.check_stp_bridge(ev, dt, p["bridge"], e),
        normalizer="stp_bridge",
        inputs=StpBridgeInputs,
        description="Spanning-tree root, bridge identifiers and topology changes for one VLAN",
        example={
            "device": "switch1",
            "check": "stp_bridge",
            "params": {"bridge": "vlan10"},
            "expected": {"root_bridge": True, "root_port": None},
        },
        conditions=("The VLAN must have an active PVST or Rapid PVST instance.",),
    ),
    "stp_mode": Check(
        reader="read_stp_mode",
        evaluate=lambda ev, dt, p, e: intent.check_stp_mode(ev, dt, p["bridge"], e),
        normalizer="stp_mode",
        inputs=StpModeInputs,
        description="Spanning-tree protocol mode for one VLAN",
        example={
            "device": "switch1",
            "check": "stp_mode",
            "params": {"bridge": "vlan10"},
            "expected": "rstp",
        },
        conditions=(
            "The VLAN must exist. In MST mode, it reports mstp even without a VLAN row in the summary.",
            "In PVST or Rapid PVST mode, a VLAN missing from the summary reports none.",
        ),
    ),
    "version": Check(
        reader="read_version",
        evaluate=lambda ev, _dt, _p, e: check_version(ev, e),
        inputs=VersionInputs,
        description="Cisco IOS XE release as reported by show version",
        example={"device": "switch1", "check": "version", "expected": "17.18.2"},
    ),
    "vlan_membership": Check(
        reader="read_vlan_membership",
        evaluate=lambda ev, dt, p, e: intent.check_vlan_membership(
            ev, dt, p["port"], p["vlan"], e
        ),
        normalizer="vlan_membership",
        inputs=VlanMembershipInputs,
        description="Effective tagged, untagged or absent membership of a switchport in one VLAN",
        example={
            "device": "switch1",
            "check": "vlan_membership",
            "params": {"port": "Port-channel1", "vlan": 10},
            "expected": "tagged",
        },
        conditions=(
            "For an EtherChannel, check the port-channel rather than a member.",
        ),
    ),
}
intent.claim("cisco_iosxe", CHECKS)
