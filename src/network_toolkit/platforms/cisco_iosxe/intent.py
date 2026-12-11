# SPDX-License-Identifier: Apache-2.0
"""Read and normalize Cisco IOS XE evidence for the intent checks.

IOS XE on IOL has no structured output, so every reply is CLI text read
through Networka's own strict TextFSM template for its command (ADR 0031).
A template ends each state in an error, so text it does not know never
becomes a row. The normalizers turn the rows into the neutral fields of
`network_toolkit.intent`, or raise `ValueError` when the evidence cannot
decide: an empty reply, `%` error text, a line the template does not know,
no row, or a row that does not name the requested object.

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
from typing import TYPE_CHECKING, Any

import textfsm

from network_toolkit import intent
from network_toolkit.intent import Check, IntentResult, Reply

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from network_toolkit.client import NetworkaClient

VERSION = "show version"
ETHERCHANNEL = "show etherchannel summary"
LACP_INTERNAL = "show lacp internal"
LACP_NEIGHBOR = "show lacp neighbor"
TRUNK = "show interfaces trunk"
STP_SUMMARY = "show spanning-tree summary"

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
STP_MODES = {"rapid-pvst": "rstp", "mst": "mstp", "pvst": "stp"}
STP_ROLES = {"root", "designated", "alternate", "backup", "disabled"}
STP_STATES = {"forwarding", "blocking", "learning", "listening", "discarding"}
# The `line protocol is down (<detail>)` words that keep carrier.
CARRIER_DOWN = {"notconnect": False, "suspended": True}
NO_PARTNER = "0000.0000.0000"
_ERROR_LINE = re.compile(r"(?m)^\s*%.*$")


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


def channel_group(bond: Any) -> int:
    """The channel-group number of a port-channel such as `Port-channel1` or `Po1`."""
    match = re.fullmatch(r"Port-channel(\d+)", _interface(bond, "bond"))
    if match is None:
        msg = f"bond must name a port-channel such as Port-channel1, not {bond!r}"
        raise ValueError(msg)
    return int(match.group(1))


def bridge_vlan(bridge: Any) -> int:
    """The VLAN a `bridge` param names as `vlan<N>`, as IOS runs STP per VLAN."""
    match = re.fullmatch(r"vlan([1-9]\d{0,3})", intent.name(bridge, "bridge"))
    if match is None:
        msg = f"bridge must name one VLAN as vlan<N> on IOS, such as vlan10, not {bridge!r}"
        raise ValueError(msg)
    return intent.vlan_id(int(match.group(1)))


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


# TextFSM templates: one strict template per command.


@cache
def template(name: str) -> str:
    """The text of a packaged TextFSM template, such as `show_version`."""
    path = files("network_toolkit.platforms.cisco_iosxe").joinpath(
        "templates", f"{name}.textfsm"
    )
    return path.read_text(encoding="utf-8")


def template_rows(name: str, text: str) -> list[dict[str, Any]]:
    """The rows of `text` read through the template `name`.

    Empty text, a `%` error line, and a line the template does not know
    raise `ValueError`, as does text that gives no row.
    """
    if not text.strip():
        msg = f"the {name} reply is empty"
        raise ValueError(msg)
    if error := _ERROR_LINE.search(text):
        msg = f"the device answered with an error: {error.group().strip()}"
        raise ValueError(msg)
    try:
        rows = textfsm.TextFSM(StringIO(template(name))).ParseTextToDicts(text)
    except textfsm.TextFSMError as failure:
        line = str(failure).rpartition("Input Line: ")[2] or str(failure)
        msg = f"the {name} reply has a line its template does not know: {line}"
        raise ValueError(msg) from None
    if not rows:
        msg = f"the {name} reply gives no row"
        raise ValueError(msg)
    return rows  # type: ignore[no-any-return]


def _rows(evidence: Mapping[str, Any], command: str, name: str) -> list[dict]:
    return template_rows(name, intent.reply_output(evidence, command))


def _one(values: list[Any], what: str) -> Any:
    if len(values) != 1:
        msg = f"expected one {what}, found {len(values)}"
        raise ValueError(msg)
    return values[0]


def _bridge_id(priority: int, address: str) -> str:
    """Priority and IOS MAC as `0xPPPP.mac` in lower case, as on other platforms."""
    return f"0x{priority:04x}.{colon_mac(address)}"


def _vlan_exists(evidence: Mapping[str, Any], vlan: int) -> None:
    """Raise unless `show vlan id <vlan>` lists the VLAN."""
    rows = _rows(evidence, vlan_show(vlan), "show_vlan_id")
    if any(row["MISSING"] == str(vlan) for row in rows):
        msg = f"VLAN {vlan} does not exist"
        raise ValueError(msg)
    if [row["VLAN"] for row in rows] != [str(vlan)]:
        msg = f"the show vlan id reply is not for VLAN {vlan}"
        raise ValueError(msg)


# Normalizers.


def version(evidence: Mapping[str, Any]) -> str:
    """The version on the `Cisco IOS Software` line, such as `17.18.2`."""
    return str(_one(_rows(evidence, VERSION, "show_version"), "version")["VERSION"])


def interface_up(evidence: Mapping[str, Any], interface: str) -> bool:
    """Whether the interface has carrier.

    `administratively down` and `down` have none. IOL reports a lost carrier
    as `is up, line protocol is down (notconnect)`; a suspended LACP member,
    `line protocol is down (suspended)`, keeps its carrier. Another reason
    for a down line protocol cannot decide.
    """
    name = interface_show(interface).removeprefix("show interfaces ")
    row = _one(_rows(evidence, interface_show(interface), "show_interfaces"), name)
    if row["INTERFACE"] != name:
        msg = f"the show interfaces reply is for {row['INTERFACE']}, not {name}"
        raise ValueError(msg)
    if row["LINK_STATUS"] != "up":
        return False
    if row["PROTOCOL_STATUS"] == "up":
        return True
    detail = row["PROTOCOL_DETAIL"]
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

    The `Sending` line must name `dest` and `count`, and the success line
    must count `count` pings.
    """
    command = ping_command(dest, count, interface, vrf)
    row = _one(_rows(evidence, command, "ping"), "ping summary")
    if not row["DEST"] or ipaddress.ip_address(row["DEST"]) != ipaddress.ip_address(
        dest
    ):
        msg = f"the ping reply is not for {dest}"
        raise ValueError(msg)
    if int(row["SENT"] or -1) != count or int(row["TOTAL"]) != count:
        msg = f"the ping sent {row['SENT'] or '?'}/{row['TOTAL']} pings, not {count}"
        raise ValueError(msg)
    received = int(row["RECEIVED"])
    return {"sent": count, "received": received, "reachable": received == count}


def _members(row: Mapping[str, Any]) -> list[tuple[str, str]]:
    """The `(port, flags)` pairs of a group line, such as `Et0/1(P)`."""
    text = " ".join(row["PORTS"]).split()
    pairs = [re.fullmatch(r"(\S+?)\((\w+)\)", token) for token in text]
    if not all(pairs):
        msg = f"channel group {row['GROUP']} has a port not in port(flags) form"
        raise ValueError(msg)
    return [(interface(m.group(1)), m.group(2)) for m in pairs if m]


def bond_members(evidence: Mapping[str, Any], bond: str) -> list[str]:
    """Every port of the channel group, whatever its flag, in full names."""
    group = channel_group(bond)
    rows = _rows(evidence, ETHERCHANNEL, "show_etherchannel_summary")
    row = _one([r for r in rows if r["GROUP"] == str(group)], f"channel group {group}")
    if interface(row["BUNDLE"]) != f"Port-channel{group}":
        msg = f"channel group {group} is {row['BUNDLE']}, not Port-channel{group}"
        raise ValueError(msg)
    return [port for port, _ in _members(row)]


def _flags(port_state: str) -> dict[str, bool]:
    """The eight LACP port-state bits, as the Linux normalizer reads them."""
    bits = int(port_state, 16)
    return {name: bool(bits >> i & 1) for i, name in enumerate(intent.LACP_FLAGS)}


def lacp_member(evidence: Mapping[str, Any], bond: str, member: str) -> dict:
    """Actor and partner LACP flags and the partner system of one member.

    The actor comes from `show lacp internal`, as the device shows it, also
    for a suspended member. The partner comes from `show lacp neighbor`;
    a member without a row there, or with the zero row
    `0000.0000.0000`, has no partner, and then `partner` and
    `partner_system` are left out as on RouterOS. A member whose actor
    state is `down`, such as a shut port, has no partner either: IOS keeps
    the last partner row of a port it shut. The group must be listed in
    both tables.
    """
    group, port = str(channel_group(bond)), _interface(member, "member")
    actor = _one(
        [
            r
            for r in _rows(evidence, LACP_INTERNAL, "show_lacp_internal")
            if r["GROUP"] == group and interface(r["PORT"]) == port
        ],
        f"Port-channel{group} member {port}",
    )
    neighbors = [
        r
        for r in _rows(evidence, LACP_NEIGHBOR, "show_lacp_neighbor")
        if r["GROUP"] == group
    ]
    if not neighbors:
        msg = f"the LACP neighbor table does not list channel group {group}"
        raise ValueError(msg)
    state: dict[str, Any] = {"actor": _flags(actor["PORT_STATE"])}
    partners = [r for r in neighbors if r["PORT"] and interface(r["PORT"]) == port]
    if len(partners) > 1:
        msg = f"the LACP neighbor table lists {port} {len(partners)} times"
        raise ValueError(msg)
    if (
        partners
        and partners[0]["SYSTEM_MAC"] != NO_PARTNER
        and actor["STATE"] != "down"
    ):
        partner = partners[0]
        state["partner"] = _flags(partner["PORT_STATE"])
        state["partner_system"] = {
            "priority": int(partner["SYSTEM_PRIORITY"]),
            "mac": colon_mac(partner["SYSTEM_MAC"]),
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
        low, high = int(match.group(1)), int(match.group(2) or match.group(1))
        found.update(range(intent.vlan_id(low), intent.vlan_id(high) + 1))
    return found


def vlan_membership(evidence: Mapping[str, Any], port: str, vlan: int) -> str:
    """`untagged`, `tagged` or `absent` from the port's operational mode.

    An access port carries its access VLAN untagged. A trunk carries a VLAN
    that is in its allowed and active list, untagged when it is the native
    VLAN and native tagging is off. A bundle member, a port with a voice
    VLAN, and any other operational mode cannot decide.
    """
    name = _interface(port, "port")
    rows = _rows(evidence, switchport_show(port), "show_interfaces_switchport")
    row = _one(rows, f"switchport {name}")
    if interface(row["INTERFACE"]) != name:
        msg = f"the switchport reply is for {row['INTERFACE']}, not {name}"
        raise ValueError(msg)
    if row["SWITCHPORT"] != "Enabled":
        msg = f"{name} is not a switchport"
        raise ValueError(msg)
    mode = row["OPER_MODE"]
    if bundle := re.search(r"member of bundle (\S+?)\)", mode):
        msg = f"{name} is a member of {interface(bundle.group(1))}; check the port-channel"
        raise ValueError(msg)
    if row["VOICE_VLAN"] != "none":
        msg = f"{name} has voice VLAN {row['VOICE_VLAN']}, which is not supported"
        raise ValueError(msg)
    if mode == "static access":
        return "untagged" if row["ACCESS_VLAN"] == str(vlan) else "absent"
    if mode != "trunk":
        msg = f"{name} operational mode is {mode!r}, not static access or trunk"
        raise ValueError(msg)
    trunk = [
        r
        for r in _rows(evidence, TRUNK, "show_interfaces_trunk")
        if interface(r["PORT"]) == name
    ]
    active = _one(
        [r for r in trunk if r["SECTION"].startswith("Vlans allowed and active")],
        f"allowed and active VLAN list of {name}",
    )
    if vlan not in _vlans("".join(active["VLANS"])):
        return "absent"
    native = row["NATIVE_VLAN"] == str(vlan) and row["NATIVE_TAGGING"] == "disabled"
    return "untagged" if native else "tagged"


def _stp(evidence: Mapping[str, Any], bridge: str) -> list[dict]:
    """The spanning-tree detail rows of the VLAN; every row must be for it."""
    vlan = str(bridge_vlan(bridge))
    rows = _rows(evidence, stp_detail(bridge), "show_spanning-tree_vlan_detail")
    if any(r["VLAN"] != vlan or r["PORT_VLAN"] not in ("", vlan) for r in rows):
        msg = f"the spanning-tree reply is not only for VLAN {vlan}"
        raise ValueError(msg)
    return rows


def stp_bridge(evidence: Mapping[str, Any], bridge: str) -> dict:
    """Bridge and root IDs, root flag, root port and topology changes of the VLAN.

    A per-VLAN bridge ID carries the VLAN in its priority, as IOS sends it:
    priority 32768 in VLAN 10 is `0x800a`. `root_port` is `None` on the root.
    """
    row = _stp(evidence, bridge)[0]
    if not row["BRIDGE_PRIORITY"] or not row["TOPOLOGY_CHANGES"]:
        msg = f"the spanning-tree reply of {bridge} has no bridge identifier"
        raise ValueError(msg)
    own = _bridge_id(
        int(row["BRIDGE_PRIORITY"]) + int(row["SYSID"]), row["BRIDGE_ADDRESS"]
    )
    root = bool(row["IS_ROOT"])
    if root == bool(row["ROOT_PRIORITY"] or row["ROOT_PORT"]):
        msg = f"the spanning-tree reply of {bridge} does not tell the root"
        raise ValueError(msg)
    return {
        "bridge_id": own,
        "root_bridge_id": own
        if root
        else _bridge_id(int(row["ROOT_PRIORITY"]), row["ROOT_ADDRESS"]),
        "root_bridge": root,
        "root_port": None if root else interface(row["ROOT_PORT"]),
        "topology_changes": int(row["TOPOLOGY_CHANGES"]),
    }


def bridge_port(evidence: Mapping[str, Any], bridge: str, port: str) -> dict:
    """`forwarding`, `role` and `edge` of the port in the VLAN's spanning tree.

    `edge` is true for a port in portfast mode.
    """
    name = _interface(port, "port")
    row = _one(
        [
            r
            for r in _stp(evidence, bridge)
            if r["PORT"] and interface(r["PORT"]) == name
        ],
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
    }


def stp_mode(evidence: Mapping[str, Any], bridge: str) -> str:
    """`rstp`, `mstp` or `stp` from the switch mode, `none` without an instance.

    The VLAN must exist. In rapid-PVST and PVST mode a VLAN without a row
    in the summary runs no spanning tree, which IOS also shows for a VLAN
    without an active port. In MST mode every VLAN is in an instance.
    """
    vlan = bridge_vlan(bridge)
    _vlan_exists(evidence, vlan)
    row = _one(_rows(evidence, STP_SUMMARY, "show_spanning-tree_summary"), "mode")
    mode = STP_MODES.get(row["MODE"])
    if mode is None:
        msg = f"spanning-tree mode {row['MODE']!r} is not a known mode"
        raise ValueError(msg)
    return mode if mode == "mstp" or str(vlan) in row["VLANS"] else "none"


def host_entry(evidence: Mapping[str, Any], bridge: str, mac: str) -> str | None:
    """The port the VLAN's MAC table entry for `mac` points to, `None` without one.

    `None` needs the VLAN to exist. An entry for another MAC, entries for
    `mac` only in other VLANs, or entries that disagree, cannot decide; a
    reply with entries must end with their total.
    """
    vlan = bridge_vlan(bridge)
    rows = _rows(evidence, mac_show(mac), "show_mac_address-table_address")
    entries = [r for r in rows if r["MAC"]]
    totals = [int(r["TOTAL"]) for r in rows if r["TOTAL"]]
    if entries and totals != [len(entries)]:
        msg = f"the MAC table reply for {mac} does not end with its total"
        raise ValueError(msg)
    if any(r["MAC"] != cisco_mac(mac) for r in entries):
        msg = f"the MAC table reply is not only for {mac}"
        raise ValueError(msg)
    ports = {interface(r["PORT"]) for r in entries if r["VLAN"] == str(vlan)}
    if len(ports) > 1:
        msg = f"MAC table entries for {mac} in VLAN {vlan} disagree: {sorted(ports)}"
        raise ValueError(msg)
    if ports:
        return ports.pop()
    if others := sorted({int(r["VLAN"]) for r in entries}):
        listed = ", ".join(str(v) for v in others)
        msg = f"the MAC table entry for {mac} is in VLAN {listed}, not VLAN {vlan}"
        raise ValueError(msg)
    _vlan_exists(evidence, vlan)
    return None


def check_version(evidence: Mapping[str, Any], expected: str) -> IntentResult:
    """Compare the IOS version, such as `17.18.2`."""
    intent.expect(CHECKS["version"].expected, expected, "version")
    return intent.compare(expected, lambda: version(evidence))


def _rule(check: Callable[[Any], Any], key: str) -> Callable[[Mapping], None]:
    def rule(params: Mapping[str, Any]) -> None:
        check(params[key])

    return rule


# Param rules IOS checks before any device is read, keyed by check name.
PARAM_RULES = {
    "stp_bridge": _rule(bridge_vlan, "bridge"),
    "stp_mode": _rule(bridge_vlan, "bridge"),
    "bridge_port": _rule(bridge_vlan, "bridge"),
    "host_entry": _rule(bridge_vlan, "bridge"),
    "bond_members": _rule(channel_group, "bond"),
    "lacp_member": _rule(channel_group, "bond"),
    "lacp_actor": _rule(channel_group, "bond"),
    "lacp_partner_system": _rule(channel_group, "bond"),
}

# IOS XE checks an intent file can name.
CHECKS = {
    "version": Check(
        (),
        "read_version",
        lambda ev, _dt, _p, e: check_version(ev, e),
        expected=(str,),
    ),
}
intent.claim("cisco_iosxe", CHECKS)
