# SPDX-License-Identifier: Apache-2.0
"""Read and normalize RouterOS evidence for the intent checks.

Every command is read as native JSON: `:serialize to=json` of the command's
`as-value` result, with `json.no-string-conversion` so that `yes` and `no`
arrive as Booleans and numbers as numbers. The readers keep each command
with its output or error. The normalizers turn that evidence into the
neutral fields of `network_toolkit.intent`, or raise `ValueError` when it
cannot decide. `check_property` and `check_version` are RouterOS-only checks.
"""

from __future__ import annotations

import ipaddress
import math
import operator
import re
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    Literal,
    NotRequired,
    TypedDict,
    get_args,
)

from pydantic import (
    AfterValidator,
    Field,
    FiniteFloat,
    StringConstraints,
    field_validator,
)

from network_toolkit import intent
from network_toolkit.intent import Check, IntentResult, Reply
from network_toolkit.intent_inputs import (
    LACP_FLAGS,
    BridgePortExpected,
    CheckInputs,
    ExpectedFields,
    InterfaceUpInputs,
    IPAddress,
    JsonScalar,
    LacpExpected,
    LacpPartnerMacExpected,
    MacAddress,
    ObjectName,
    PingExpected,
    PingParams,
    StpBridgeExpected,
    VersionInputs,
    VlanMembershipInputs,
    full_match_pattern,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from network_toolkit.client import NetworkaClient

_JSON = ":put [:serialize to=json options=json.no-string-conversion [{}]]"
PORT_STATS = _JSON.format("/interface/bridge/port/print stats as-value")
PORT_MONITOR = _JSON.format("/interface/bridge/port/monitor {port_id} once as-value")
RESOURCE = _JSON.format("/system/resource/print as-value")
INTERFACE_STATS = _JSON.format("/interface/print stats as-value")
UPTIME = ":put [:serialize to=json [:tonsec [/system/resource/get uptime]]]"
REBOOT = ":execute {/system reboot}"
# The `interval` range RouterOS 7.25.3 accepts for `/ping`.
PING_INTERVAL_MIN_MS, PING_INTERVAL_MAX_MS = 10, 5000
# RouterOS size counts the complete IP packet, including the ICMP header.
PING_SIZE_MIN_V4, PING_SIZE_MIN_V6, PING_SIZE_MAX = 28, 48, 65535
# The mlag-state words RouterOS 7.26 reports.
MlagState = Literal[
    "connected",
    "connecting",
    "disconnected",
    "disabled",
    "peer port not running",
]
MLAG_STATES = frozenset(get_args(MlagState))
# RouterOS prints LACP flags in this order, with `-` for a cleared flag.
LACP_LETTERS = "ATGSCDFE"
MENU_PATH = r"(/[a-z0-9-]+)+"
PROPERTY_NAME = r"\.?[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)*"


# The command builders accept only plain names, MAC addresses and menu paths
# and quote names, so a parameter cannot change the command.


def bridge_monitor(bridge: str) -> str:
    bridge = intent.name(bridge, "bridge")
    return _JSON.format(f'/interface/bridge/monitor "{bridge}" once as-value')


def bond_monitor(bond: str) -> str:
    bond = intent.name(bond, "bond")
    return _JSON.format(
        f'/interface/bonding/monitor-slaves bond="{bond}" once=yes as-value'
    )


def ethernet_monitor(interface: str) -> str:
    interface = intent.name(interface, "interface")
    return _JSON.format(f'/interface/ethernet/monitor "{interface}" once as-value')


def host_print(mac: str) -> str:
    return _JSON.format(
        f"/interface/bridge/host/print as-value where mac-address={intent.mac(mac)}"
    )


def bridge_print(bridge: str) -> str:
    bridge = intent.name(bridge, "bridge")
    return _JSON.format(f'/interface/bridge/print as-value where name="{bridge}"')


def menu_print(menu: str) -> str:
    """`print detail as-value` of a menu in slash form, for example `/interface/bridge/port`.

    Without `detail`, RouterOS leaves out properties that have their default value.
    """
    if not isinstance(menu, str) or not re.fullmatch(MENU_PATH, menu):
        msg = f"menu must be a path such as /interface/bridge/port, not {menu!r}"
        raise ValueError(msg)
    return _JSON.format(f"{menu}/print detail as-value")


def read_replies(
    client: NetworkaClient, device: str, *commands: str, **run_options: Any
) -> dict[str, Reply]:
    """Run the commands joined with `;` as one read and keep one reply per command.

    Each command prints one JSON line, so the output is split by line. A read
    error, or a line count that differs from the command count, becomes the
    error of every command sent. `run_options` are passed to `NetworkaClient.run`,
    for example `interactive_creds`.
    """
    return intent.read_commands(
        client, device, commands, run_options, batch=_read_batch
    )


def _read_batch(
    client: NetworkaClient,
    device: str,
    commands: tuple[str, ...],
    run_options: Mapping[str, Any],
) -> dict[str, Reply]:
    joined = intent.run_command(client, device, ";".join(commands), run_options)
    lines = [line.strip() for line in (joined["output"] or "").splitlines()]
    lines = [line for line in lines if line]
    error = joined["error"]
    if error is None and len(lines) != len(commands):
        error = (
            f"the joined read returned {len(lines)} lines for {len(commands)} commands"
        )
    if error is not None:
        return {c: {"command": c, "output": None, "error": error} for c in commands}
    return {
        command: {"command": command, "output": line, "error": None}
        for command, line in zip(commands, lines, strict=True)
    }


def log_marker(
    client: NetworkaClient, device: str, text: str, **run_options: Any
) -> str | None:
    """Write `text` as one info line with topic script to the device's log.

    Returns the error, or None. Quotes, backslashes and dollar signs are
    escaped, so the text cannot change the command.
    """
    quoted = "".join(f"\\{c}" if c in '"\\$' else c for c in text)
    return intent.read(client, device, f':log info "{quoted}"', run_options)["error"]


def reboot(client: NetworkaClient, device: str, **run_options: Any) -> Reply:
    """Dispatch a background reboot once using the existing device session.

    RouterOS asks for confirmation on a foreground reboot.
    """
    return intent.read(client, device, REBOOT, run_options)


def read_bridge(
    client: NetworkaClient, device: str, bridge: str, **run_options: Any
) -> dict[str, Reply]:
    """Bridge print, bridge monitor and port statistics.

    The bridge print names the bridge and gives the `.id` the monitor reply
    must carry. The statistics are a second read, so a failed statistics
    command leaves the bridge monitor usable.
    """
    evidence = read_replies(
        client, device, bridge_print(bridge), bridge_monitor(bridge), **run_options
    )
    if intent._connection_failure(device, evidence):
        return evidence
    evidence["stats"] = read_replies(client, device, PORT_STATS, **run_options)[
        PORT_STATS
    ]
    return evidence


def read_bond(
    client: NetworkaClient,
    device: str,
    bond: str,
    member: str | None = None,
    **run_options: Any,
) -> dict[str, Reply]:
    """The bonding monitor of `bond`; it lists every member, so `member` is not needed."""
    return read_replies(client, device, bond_monitor(bond), **run_options)


def read_host_entry(
    client: NetworkaClient, device: str, bridge: str, mac: str, **run_options: Any
) -> dict[str, Reply]:
    """The host entries of `mac` and the bridge print that proves `bridge` exists."""
    return read_replies(
        client, device, host_print(mac), bridge_print(bridge), **run_options
    )


def read_interface(
    client: NetworkaClient, device: str, interface: str, **run_options: Any
) -> dict[str, Reply]:
    return read_replies(client, device, ethernet_monitor(interface), **run_options)


def read_uptime(
    client: NetworkaClient, device: str, **run_options: Any
) -> dict[str, Reply]:
    return read_replies(client, device, UPTIME, **run_options)


def read_stp_mode(
    client: NetworkaClient, device: str, bridge: str, **run_options: Any
) -> dict[str, Reply]:
    return read_replies(client, device, bridge_print(bridge), **run_options)


VLAN_TABLE = menu_print("/interface/bridge/vlan")


def read_vlan_membership(
    client: NetworkaClient, device: str, port: str, vlan: int, **run_options: Any
) -> dict[str, Reply]:
    return read_replies(client, device, VLAN_TABLE, **run_options)


def _prefix(value: str) -> str:
    """Require a network and prefix length, without an IPv6 scope suffix."""
    if "/" not in value or "%" in value or not value.rsplit("/", 1)[1].isdigit():
        msg = "use an IPv4 or IPv6 network with its prefix length"
        raise ValueError(msg)
    ipaddress.ip_network(value)
    return value


def gateway_print(table: str, prefix: str) -> str:
    """An empty selection proves absence only in a known routing table."""
    table = intent.name(table, "routing table")
    network = ipaddress.ip_network(_prefix(prefix))
    menu = "/ipv6/route" if network.version == 6 else "/ip/route"
    active = _JSON.format(
        f'{menu}/print as-value where routing-table="{table}" and dst-address={network} and active'
    )
    return (
        f':if ([:len [/routing/table/find where name="{table}"]] != 1) '
        'do={:error "unknown routing table"}; ' + active
    )


def read_gateway(
    client: NetworkaClient, device: str, table: str, prefix: str, **run_options: Any
) -> dict[str, Reply]:
    """Read only the selected active route, including an explicit empty result."""
    return read_replies(client, device, gateway_print(table, prefix), **run_options)


def read_print(
    client: NetworkaClient,
    device: str,
    menu: str,
    where: Mapping[str, Any] | None = None,
    name: str | None = None,
    **run_options: Any,
) -> dict[str, Reply]:
    """Read the full menu. Legacy property readings also key on where and name."""
    return read_replies(client, device, menu_print(menu), **run_options)


def read_version(
    client: NetworkaClient, device: str, **run_options: Any
) -> dict[str, Reply]:
    return read_replies(client, device, RESOURCE, **run_options)


def ping_interval_ms(value: Any) -> int:
    """`value` if it is a whole number of milliseconds RouterOS accepts as `interval`."""
    if (
        type(value) is not int
        or not PING_INTERVAL_MIN_MS <= value <= PING_INTERVAL_MAX_MS
    ):
        msg = (
            f"interval_ms must be a whole number from {PING_INTERVAL_MIN_MS} "
            f"to {PING_INTERVAL_MAX_MS}, not {value!r}"
        )
        raise ValueError(msg)
    return int(value)


def _ping_options(
    dest: str, src_address: str | None, size: int | None, do_not_fragment: bool | None
) -> str:
    """Validate the same options for YAML, the SDK and command construction."""
    family = ipaddress.ip_address(intent.address(dest)).version
    options = ""
    if src_address is not None:
        if ipaddress.ip_address(intent.address(src_address)).version != family:
            msg = "src_address and dest must use the same IP version"
            raise ValueError(msg)
        options += f" src-address={src_address}"
    if size is not None:
        minimum = PING_SIZE_MIN_V4 if family == 4 else PING_SIZE_MIN_V6
        if type(size) is not int or not minimum <= size <= PING_SIZE_MAX:
            msg = f"IPv{family} size must be a whole number from {minimum} to {PING_SIZE_MAX}"
            raise ValueError(msg)
        options += f" size={size}"
    if do_not_fragment is not None:
        if family != 4 or type(do_not_fragment) is not bool:
            msg = "do_not_fragment must be a boolean and requires an IPv4 destination"
            raise ValueError(msg)
        if do_not_fragment:
            options += " do-not-fragment"
    return options


def ping_command(
    dest: str,
    count: int,
    interface: str | None = None,
    vrf: str | None = None,
    interval_ms: int | None = None,
    src_address: str | None = None,
    size: int | None = None,
    do_not_fragment: bool | None = None,
) -> str:
    """Build the exact command used to collect and replay one RouterOS ping."""
    command = f"/ping address={intent.address(dest)} count={intent.ping_count(count)}"
    if interface is not None:
        command += f' interface="{intent.name(interface, "interface")}"'
    if vrf is not None:
        command += f' vrf="{intent.name(vrf, "vrf")}"'
    if interval_ms is not None:
        command += f" interval={ping_interval_ms(interval_ms)}ms"
    command += _ping_options(dest, src_address, size, do_not_fragment)
    return _JSON.format(f"{command} as-value")


def read_ping(
    client: NetworkaClient,
    device: str,
    dest: str,
    count: int,
    interface: str | None = None,
    vrf: str | None = None,
    interval_ms: int | None = None,
    src_address: str | None = None,
    size: int | None = None,
    do_not_fragment: bool | None = None,
    **run_options: Any,
) -> dict[str, Reply]:
    """Ping `dest` from the router; RouterOS returns one row per ping."""
    command = ping_command(
        dest, count, interface, vrf, interval_ms, src_address, size, do_not_fragment
    )
    return read_replies(client, device, command, **run_options)


def ping(
    evidence: Mapping[str, Any],
    dest: str,
    count: int,
    interface: str | None = None,
    vrf: str | None = None,
    interval_ms: int | None = None,
    src_address: str | None = None,
    size: int | None = None,
    do_not_fragment: bool | None = None,
) -> dict[str, Any]:
    """`sent`, `received` and `reachable` from the per-ping rows of the reply.

    RouterOS returns one row per ping and no totals. There must be exactly
    `count` rows with `seq` 0 to `count - 1`, and every row that names a
    `host` must name `dest` except for a DF refusal from an intermediate
    IPv4 router. A ping is answered when its row has `ttl` and
    `time` and either no `status` (IPv4) or `status` `echo reply` (IPv6, as
    RouterOS 7.25 marks answered IPv6 pings); any other `status`, such as
    `timeout` or `no route to host`, is a lost ping.
    """
    command = ping_command(
        dest, count, interface, vrf, interval_ms, src_address, size, do_not_fragment
    )
    rows = _rows(evidence, command, "ping")
    seqs = [row.get("seq") for row in rows]
    if seqs != list(range(count)):
        msg = f"the ping of {dest} returned pings {seqs}, not 0 to {count - 1}"
        raise ValueError(msg)
    for row in rows:
        host = row.get("host", dest)
        if host == dest:
            continue
        # The exact command and complete sequence above tie the refusal to
        # this DF ping. No other status may identify an intermediate host.
        if (
            do_not_fragment
            and row.get("status")
            in ("fragmentation needed", "fragmentation needed and DF set")
            and isinstance(host, str)
        ):
            ipaddress.IPv4Address(host)
            continue
        msg = f"the ping reply is not for {dest}"
        raise ValueError(msg)
    received = sum(
        row.get("status", "echo reply") == "echo reply"
        and "ttl" in row
        and "time" in row
        for row in rows
    )
    return {"sent": count, "received": received, "reachable": received == count}


def _rows(evidence: Mapping[str, Any], command: str, what: str) -> list[dict]:
    """The reply saved under `command`, a JSON object or array, as a list of objects."""
    value = intent.load_json(intent.reply_output(evidence, command, command))
    rows = [value] if isinstance(value, dict) else value
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        msg = f"{what} must be a JSON object or an array of objects"
        raise ValueError(msg)
    return rows


def _one(values: list[Any], what: str) -> Any:
    if len(values) != 1:
        msg = f"expected one {what}, found {len(values)}"
        raise ValueError(msg)
    return values[0]


def _field(row: Mapping[str, Any], key: str, kind: type, what: str) -> Any:
    value = row.get(key)
    if not isinstance(value, kind) or (isinstance(value, bool) and kind is not bool):
        msg = f"{what} {key} is missing or is not a JSON {kind.__name__}"
        raise ValueError(msg)
    return value


def _bridge_id(value: str) -> str:
    """`0x1000.52:54:00:E1:0B:01` and `0.02:00:...` as `0xPPPP.mac` in lower case."""
    priority, _, mac = value.partition(".")
    if not re.fullmatch(r"0x[0-9a-fA-F]+|\d+", priority) or not mac:
        msg = f"bridge ID {value!r} is not priority.mac"
        raise ValueError(msg)
    return f"0x{int(priority, 0):04x}.{mac.lower()}"


def _statistics(evidence: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = intent.load_json(intent.reply_output(evidence, "stats", PORT_STATS))
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        msg = "bridge-port statistics must be a JSON array of objects"
        raise ValueError(msg)
    if any(not isinstance(row.get("bridge"), str) or not row["bridge"] for row in rows):
        msg = "a bridge-port statistics row has no bridge"
        raise ValueError(msg)
    return rows


def _port_id(rows: list[dict[str, Any]], bridge: str, interface: str) -> str:
    selected = [
        row
        for row in rows
        if row.get("bridge") == bridge and row.get("interface") == interface
    ]
    if len(selected) != 1:
        msg = f"expected one bridge port {bridge}/{interface}, found {len(selected)}"
        raise ValueError(msg)
    port_id = selected[0].get(".id")
    if not isinstance(port_id, str) or not re.fullmatch(r"\*[0-9A-Fa-f]+", port_id):
        msg = "selected bridge port has no valid .id"
        raise ValueError(msg)
    if sum(row.get(".id") == port_id for row in rows) != 1:
        msg = f"bridge port .id {port_id} is ambiguous"
        raise ValueError(msg)
    return port_id


def read_bridge_port(
    client: NetworkaClient,
    device: str,
    bridge: str,
    interface: str,
    **run_options: Any,
) -> dict[str, Reply]:
    """Read the statistics and monitor replies of one bridge port.

    Read failures are kept in the evidence instead of raised. `run_options`
    are passed to `NetworkaClient.run`, for example `interactive_creds`.
    The monitor reply is absent when the port cannot be selected.
    """
    evidence = {"stats": intent.read(client, device, PORT_STATS, run_options)}
    try:
        port_id = _port_id(_statistics(evidence), bridge, interface)
    except ValueError:
        return evidence
    monitor = PORT_MONITOR.format(port_id=port_id)
    evidence["monitor"] = intent.read(client, device, monitor, run_options)
    return evidence


def bridge_port(evidence: Mapping[str, Any], bridge: str, interface: str) -> dict:
    """`forwarding`, `role`, `edge` and `bpdu_guard` from the evidence of `read_bridge_port`.

    The port is selected by bridge and interface name in the statistics, and
    the monitor reply must carry the same `.id`. `bpdu_guard` is the port's
    `bpdu-guard` in the statistics. RouterOS has no root guard or loop
    guard, so those fields are left out.
    """
    rows = _statistics(evidence)
    port_id = _port_id(rows, bridge, interface)
    command = PORT_MONITOR.format(port_id=port_id)
    port = intent.load_json(intent.reply_output(evidence, "monitor", command))
    if (
        not isinstance(port, dict)
        or port.get(".id") != port_id
        or port.get("interface") != interface
    ):
        msg = "monitor reply does not identify the selected port"
        raise ValueError(msg)
    forwarding = port.get("forwarding")
    if "forwarding" not in port and port.get("status") == "inactive":
        # An inactive port reports only its .id, interface and status.
        forwarding = False
    if not isinstance(forwarding, bool):
        msg = "monitor forwarding is missing or is not a JSON Boolean"
        raise ValueError(msg)
    state: dict[str, Any] = {"forwarding": forwarding}
    role = port.get("role")
    if isinstance(role, str) and role:
        state["role"] = role.removesuffix("-port")
    if isinstance(port.get("edge-port"), bool):
        state["edge"] = port["edge-port"]
    stats = next(row for row in rows if row.get(".id") == port_id)
    if isinstance(stats.get("bpdu-guard"), bool):
        state["bpdu_guard"] = stats["bpdu-guard"]
    return state


def bridge_ports(evidence: Mapping[str, Any], bridge: str) -> list[str]:
    """Interfaces of the bridge in the port statistics.

    The bridge print must show the bridge exists, so an empty list is about
    this bridge and not a failed or missing read.
    """
    _bridge_row(evidence, bridge)
    ports = []
    for row in _statistics(evidence):
        if not isinstance(row.get("bridge"), str):
            msg = "a bridge-port statistics row has no bridge"
            raise ValueError(msg)
        if row["bridge"] == bridge:
            ports.append(_field(row, "interface", str, "bridge port"))
    return ports


def _bridge(evidence: Mapping[str, Any], bridge: str) -> dict[str, Any]:
    """The bridge monitor reply, which must carry the `.id` of the named bridge.

    The monitor does not print the bridge name, so the bridge print row for
    `bridge` gives the `.id` that identifies the reply.
    """
    bridge_id = _field(_bridge_row(evidence, bridge), ".id", str, f"bridge {bridge}")
    row = _one(
        _rows(evidence, bridge_monitor(bridge), "bridge monitor"), f"{bridge} monitor"
    )
    if row.get(".id") != bridge_id:
        msg = f"the bridge monitor reply is not for bridge {bridge}"
        raise ValueError(msg)
    return row


def stp_bridge(evidence: Mapping[str, Any], bridge: str) -> dict:
    """Bridge IDs, root flag, root port and topology changes from the bridge monitor.

    Fields the monitor does not report, as with spanning tree off, are left out.
    """
    row = _bridge(evidence, bridge)
    state: dict[str, Any] = {}
    for field, key in (
        ("bridge_id", "bridge-id"),
        ("root_bridge_id", "root-bridge-id"),
    ):
        if row.get(key):
            state[field] = _bridge_id(_field(row, key, str, bridge))
    if "root-bridge" in row:
        state["root_bridge"] = _field(row, "root-bridge", bool, bridge)
    if row.get("root-port"):
        port = _field(row, "root-port", str, bridge)
        state["root_port"] = None if port == "none" else port
    if "topology-changes" in row:
        state["topology_changes"] = _field(row, "topology-changes", int, bridge)
    return state


def mlag(evidence: Mapping[str, Any], bridge: str) -> dict:
    """`mlag-state` and `mlag-active-role` from the bridge monitor, in lower case."""
    row = _bridge(evidence, bridge)
    value = _field(row, "mlag-state", str, f"the {bridge} monitor").lower()
    if value not in MLAG_STATES:
        msg = f"the {bridge} monitor mlag-state {value!r} is not a known state"
        raise ValueError(msg)
    state = {"state": value, "connected": value == "connected"}
    if row.get("mlag-active-role"):
        state["role"] = _field(row, "mlag-active-role", str, bridge).lower()
    return state


def mlag_fields(evidence: Mapping[str, Any], bridge: str) -> dict[str, Any]:
    """`mlag-state` and `mlag-active-role` from the bridge monitor, as RouterOS wrote them.

    Unlike `mlag`, an unknown state word is kept, so a watch shows it.
    """
    row = _bridge(evidence, bridge)
    return {key: row.get(key) for key in ("mlag-state", "mlag-active-role")}


def interface_packets(evidence: Mapping[str, Any]) -> dict[str, dict[str, int]]:
    """`tx-packet` and `rx-packet` of every interface, by its `name`."""
    found = {}
    for row in _rows(evidence, INTERFACE_STATS, "interface stats"):
        name = _field(row, "name", str, "interface")
        found[name] = {
            "tx_packets": _field(row, "tx-packet", int, name),
            "rx_packets": _field(row, "rx-packet", int, name),
        }
    return found


def _bridge_row(evidence: Mapping[str, Any], bridge: str) -> dict[str, Any]:
    """The one row of the bridge print for `bridge`, which proves it exists."""
    rows = _rows(evidence, bridge_print(bridge), "bridge print")
    if any(row.get("name") != bridge for row in rows):
        msg = f"the bridge print for {bridge} holds another bridge"
        raise ValueError(msg)
    row = _one(rows, f"bridge {bridge}")
    if not isinstance(row.get(".id"), str) or not row[".id"]:
        msg = f"bridge {bridge} has no .id"
        raise ValueError(msg)
    return row


def stp_mode(evidence: Mapping[str, Any], bridge: str) -> str:
    """`protocol-mode` of the bridge."""
    row = _bridge_row(evidence, bridge)
    return _field(row, "protocol-mode", str, f"bridge {bridge}")


def bond_members(evidence: Mapping[str, Any], bond: str) -> list[str]:
    """The `port` of every row of the bonding monitor of `bond`.

    A successful reply proves the bond exists; every row must carry a port.
    """
    rows = _rows(evidence, bond_monitor(bond), f"{bond} monitor")
    if any(not isinstance(r.get("port"), str) or not r["port"] for r in rows):
        msg = f"a {bond} monitor row has no port"
        raise ValueError(msg)
    return [row["port"] for row in rows]


def lacp_member(evidence: Mapping[str, Any], bond: str, member: str) -> dict:
    """Actor and partner LACP flags and the partner system of one bond member.

    RouterOS marks a member that has an LACP partner with `partner: true`.
    Without a partner, `partner` and `partner_system` are left out and only
    the actor flags are returned. The partner MAC is lower-cased.
    """
    rows = _rows(evidence, bond_monitor(bond), f"{bond} monitor")
    if any(not isinstance(r.get("port"), str) for r in rows):
        msg = f"a {bond} monitor row has no port"
        raise ValueError(msg)
    row = _one([r for r in rows if r["port"] == member], f"{bond} member {member}")
    partner = row.get("partner", False)
    if not isinstance(partner, bool):
        msg = f"{member} partner is not a JSON Boolean"
        raise ValueError(msg)
    sides = (
        (("actor", "flags"), ("partner", "partner-flags"))
        if partner
        else (("actor", "flags"),)
    )
    state: dict[str, Any] = {}
    for side, key in sides:
        flags = _field(row, key, str, member)
        if len(flags) != len(LACP_LETTERS) or any(
            flag not in (letter, "-")
            for flag, letter in zip(flags, LACP_LETTERS, strict=True)
        ):
            msg = f"{member} {key} {flags!r} is not in {LACP_LETTERS} form"
            raise ValueError(msg)
        state[side] = {
            name: flag != "-" for name, flag in zip(LACP_FLAGS, flags, strict=True)
        }
    if partner:
        state["partner_system"] = {
            "priority": _field(row, "partner-sys-priority", int, member),
            "mac": _field(row, "partner-sys-id", str, member).lower(),
        }
    return state


def host_entry(evidence: Mapping[str, Any], bridge: str, mac: str) -> str | None:
    """`on-interface` of the host entry for `mac` on `bridge`, `None` without one.

    `None` needs the bridge print to show the bridge exists. A row for another
    MAC or another bridge, or a row without `mac-address`, `bridge` or
    `on-interface`, cannot decide and raises.
    """
    _bridge_row(evidence, bridge)
    ports = set()
    for row in _rows(evidence, host_print(mac), "bridge host print"):
        found = _field(row, "mac-address", str, "host entry")
        if found.lower() != mac.lower():
            msg = f"the reply is not for {mac}: it holds {found}"
            raise ValueError(msg)
        on = _field(row, "bridge", str, f"host entry {found}")
        if on != bridge:
            msg = f"the host entry for {mac} is on bridge {on}, not {bridge}"
            raise ValueError(msg)
        ports.add(_field(row, "on-interface", str, mac))
    if len(ports) > 1:
        msg = f"host entries for {mac} on {bridge} disagree: {sorted(ports)}"
        raise ValueError(msg)
    return ports.pop() if ports else None


def ethernet_by_default_name(default_name: str) -> str:
    default_name = intent.name(default_name, "default Ethernet name")
    return _JSON.format(
        f'/interface/ethernet/print detail as-value where default-name="{default_name}"'
    )


def ethernet_name(evidence: Mapping[str, Any], default_name: str) -> str:
    rows = _rows(evidence, ethernet_by_default_name(default_name), "Ethernet identity")
    row = _one(rows, f"Ethernet interface with default name {default_name}")
    if row.get("default-name") != default_name:
        msg = f"Ethernet identity reply is not for {default_name}"
        raise ValueError(msg)
    return _field(row, "name", str, default_name)


def interface_up(evidence: Mapping[str, Any], interface: str) -> bool:
    """`status` of the Ethernet monitor: `link-ok` is up, `no-link` is down."""
    rows = _rows(evidence, ethernet_monitor(interface), "Ethernet monitor")
    row = _one(rows, f"monitor of {interface}")
    if row.get("name") != interface:
        msg = f"the Ethernet monitor reply is not for {interface}: name is {row.get('name')!r}"
        raise ValueError(msg)
    status = _field(row, "status", str, interface)
    if status not in ("link-ok", "no-link"):
        msg = f"{interface} status is {status!r}"
        raise ValueError(msg)
    return status == "link-ok"


def uptime_ns(evidence: Mapping[str, Any]) -> int:
    """Uptime in nanoseconds from the `UPTIME` command."""
    value = intent.load_json(intent.reply_output(evidence, UPTIME, UPTIME))
    if not isinstance(value, int) or isinstance(value, bool):
        msg = "uptime is not a JSON number"
        raise ValueError(msg)
    return value


def vlan_membership(evidence: Mapping[str, Any], port: str, vlan: int) -> str:
    seen = False
    modes = set()
    for row in _rows(evidence, VLAN_TABLE, "bridge VLAN table"):
        if _field(row, "disabled", bool, "VLAN row"):
            continue
        ids = _field(row, "vlan-ids", list, "VLAN row")
        if not ids or not all(
            isinstance(tag, str) and tag.isascii() and tag.isdecimal() for tag in ids
        ):
            msg = "invalid VLAN IDs in bridge VLAN table"
            raise ValueError(msg)
        vlans = [intent.vlan_id(int(tag)) for tag in ids]
        for mode in ("tagged", "untagged"):
            members = _field(row, f"current-{mode}", list, "VLAN row")
            if not all(isinstance(member, str) for member in members):
                msg = f"invalid current-{mode} in bridge VLAN table"
                raise ValueError(msg)
            if port in members:
                seen = True
                if vlan in vlans:
                    modes.add(mode)
    if not seen:
        msg = f"{port} has no effective VLAN entries"
        raise ValueError(msg)
    return ", ".join(sorted(modes)) or "absent"


def check_active_gateway(
    evidence: Mapping[str, Any],
    table: str,
    prefix: str,
    expected: str,
) -> IntentResult:
    """Require one active next hop. Only a successful empty lookup proves withdrawal."""
    command = gateway_print(table, prefix)
    scope = f"{prefix} in {table}"
    try:
        raw = intent.reply_output(evidence, command)
        if raw == "unknown routing table":
            msg = f"unknown routing table {table}"
            raise ValueError(msg)
        rows = intent.load_json(raw)
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            msg = f"expected a list of active routes to {scope}"
            raise ValueError(msg)
        if not rows:
            return IntentResult(expected, None, "fail", f"no active route to {scope}")
        row = _one(rows, f"active route to {scope}")
        if (
            row.get("active") is not True
            or row.get("disabled", False) is not False
            or row.get("inactive", False) is not False
            or row.get("ecmp", False) is not False
            or row.get("routing-table") != table
            or row.get("dst-address") != str(ipaddress.ip_network(prefix))
        ):
            msg = f"reply does not identify the active route to {scope}"
            raise ValueError(msg)
        gateway = _field(row, "gateway", str, scope)
        if not gateway.strip():
            msg = f"empty gateway for {scope}"
            raise ValueError(msg)
    except ValueError as error:
        return IntentResult(expected, None, "error", str(error))
    return intent.compare(expected, lambda: gateway)


def property_rows(evidence: Mapping[str, Any], menu: str) -> list[dict]:
    """Return the complete native menu reply, before any item selection."""
    return _rows(evidence, menu_print(menu), f"{menu} print")


def vrrp_role(evidence: Mapping[str, Any], interface: str) -> str:
    """Return the role reported for one configured VRRP interface."""
    rows = property_rows(evidence, "/interface/vrrp")
    row = _one([r for r in rows if r.get("name") == interface], f"VRRP {interface}")
    roles = []
    for role in ("master", "backup"):
        flag = row.get(role, False)
        if not isinstance(flag, bool):
            msg = f"VRRP {interface} {role} is not a JSON Boolean"
            raise ValueError(msg)
        if flag:
            roles.append(role)
    if len(roles) > 1:
        msg = f"VRRP {interface} reports both master and backup"
        raise ValueError(msg)
    return roles[0] if roles else "neither master nor backup"


def _matches(row: Mapping[str, Any], where: Mapping[str, Any]) -> bool:
    return all(
        key in row and intent.same(value, row[key]) for key, value in where.items()
    )


def _selected_rows(
    evidence: Mapping[str, Any], menu: str, where: Mapping[str, Any]
) -> list[dict]:
    """Require positive evidence for the selector before accepting a zero count."""
    rows = property_rows(evidence, menu)
    if not rows:
        msg = f"empty {menu} reply cannot establish the selector fields"
        raise ValueError(msg)
    for key, value in where.items():
        if any(key not in row for row in rows):
            msg = f"{menu} lacks selector field {key} on one or more rows"
            raise ValueError(msg)
        if not any(type(row[key]) is type(value) for row in rows):
            msg = f"{menu} has no {key} of type {type(value).__name__}"
            raise ValueError(msg)
        if key in {"vrf", "routing-table"} and not any(
            intent.same(value, row[key]) for row in rows
        ):
            msg = f"{menu} does not establish {key}={value}"
            raise ValueError(msg)
    return [row for row in rows if _matches(row, where)]


def duration_ns(value: Any, field: str) -> int:
    """Compare RouterOS durations in nanoseconds, without a wall clock."""
    match = re.fullmatch(
        r"(?:(\d+)w)?(?:(\d+)d)?(\d+):([0-5]\d):([0-5]\d)(?:\.(\d{1,9}))?",
        value if isinstance(value, str) else "",
    )
    if not match:
        msg = f"unrecognized RouterOS {field} {value!r}"
        raise ValueError(msg)
    weeks, days, hours, minutes, seconds = (int(n or 0) for n in match.groups()[:5])
    whole = (((weeks * 7 + days) * 24 + hours) * 60 + minutes) * 60 + seconds
    return whole * 1_000_000_000 + int((match[6] or "").ljust(9, "0"))


_LIMITS = {
    "below": operator.lt,
    "at_most": operator.le,
    "above": operator.gt,
    "at_least": operator.ge,
}
_UNITS_NS = {
    "ns": 1,
    "us": 1_000,
    "ms": 1_000_000,
    "s": 1_000_000_000,
    "m": 60_000_000_000,
    "h": 3_600_000_000_000,
    "d": 86_400_000_000_000,
    "w": 604_800_000_000_000,
}
_DURATION_LIMIT = full_match_pattern(r"([0-9]{1,18})(" + "|".join(_UNITS_NS) + ")")


def check_property_limit(
    evidence: Mapping[str, Any], params: Mapping[str, Any], expected: bool
) -> IntentResult:
    """Apply one typed limit to each selected row. A proven mismatch wins."""
    menu, name = params["menu"], params["name"]
    bound = next(k for k in _LIMITS if k in params)
    limit = params[bound]
    duration = isinstance(limit, str)
    if duration:
        match = _DURATION_LIMIT.fullmatch(limit)
        assert match is not None  # Validated by PropertyDurationInputs.
        limit = int(match[1]) * _UNITS_NS[match[2]]
    try:
        rows = _selected_rows(evidence, menu, params["where"])
    except ValueError as error:
        return IntentResult(expected, None, "error", str(error))
    if not rows:
        return IntentResult(expected, None, "error", f"no matching rows in {menu}")
    problem = None
    for index, row in enumerate(rows, 1):
        location = f"{menu} selected row {index}"
        if name not in row:
            problem = f"{location} lacks {name}"
            continue
        raw = row[name]
        value: int | float
        if duration:
            try:
                value = duration_ns(raw, name)
            except ValueError as error:
                problem = f"{location}: {error}"
                continue
        elif type(raw) is int or (type(raw) is float and math.isfinite(raw)):
            value = raw
        else:
            problem = f"{location} needs a finite number for {name}, got {raw!r}"
            continue
        observed = _LIMITS[bound](value, limit)
        if observed != expected:
            return IntentResult(
                expected,
                observed,
                "fail",
                f"{location} has {name}={raw!r} ({bound} {params[bound]})",
            )
    if problem:
        return IntentResult(expected, None, "error", problem)
    return IntentResult(expected, expected, "pass")


def check_property_all(
    evidence: Mapping[str, Any],
    menu: str,
    where: Mapping[str, Any],
    name: str,
    expected: Any,
) -> IntentResult:
    """Require at least one selected row. A known mismatch still counts if another field is missing."""
    try:
        rows = _selected_rows(evidence, menu, where)
    except ValueError as error:
        return IntentResult(expected, None, "error", str(error))
    if not rows:
        return IntentResult(expected, None, "error", f"no matching rows in {menu}")
    for index, row in enumerate(rows, 1):
        if name in row and not intent.same(expected, row[name]):
            return IntentResult(
                expected,
                row[name],
                "fail",
                f"{menu} selected row {index} has {name}={row[name]!r}",
            )
    if any(name not in row for row in rows):
        return IntentResult(
            expected, None, "error", f"missing {name} on a selected {menu} row"
        )
    return IntentResult(expected, rows[0][name], "pass")


def check_property(
    evidence: Mapping[str, Any],
    menu: str,
    where: Mapping[str, Any],
    name: str,
    expected: Any,
) -> IntentResult:
    """Compare one property of a menu entry; an absent property is `error`.

    `menu` is the path in slash form, for example `/interface/bridge/port`,
    as read by `read_print`. `where` selects one entry by its JSON values,
    for example `{"interface": "ether4"}`. Values compare
    exactly as RouterOS returns them: for example `edge` is the string
    `"yes"` or `"auto"`, `bpdu-guard` a Boolean, `pvid` a number, and
    `vlan-ids` an array of strings.
    """
    intent.validate_check(
        "mikrotik_routeros",
        "property",
        {"menu": menu, "where": where, "name": name},
        expected,
    )

    def observe() -> Any:
        rows = property_rows(evidence, menu)
        found = " ".join(f"{key}={value}" for key, value in where.items())
        selected = [r for r in rows if _matches(r, where)]
        row = _one(selected, f"entry with {found}")
        if name not in row:
            msg = f"the entry with {found} has no property {name}"
            raise ValueError(msg)
        return row[name]

    return intent.compare(expected, observe)


def check_version(evidence: Mapping[str, Any], expected: str) -> IntentResult:
    """Compare the `version` of the system resource, without the channel."""
    intent.validate_check("mikrotik_routeros", "version", {}, expected)

    def observe() -> str:
        row = _one(_rows(evidence, RESOURCE, "system resource"), "system resource")
        words = _field(row, "version", str, "system resource").split()
        if not words:
            msg = "system resource version is empty"
            raise ValueError(msg)
        return words[0]

    return intent.compare(expected, observe)


class BridgeParams(TypedDict):
    bridge: ObjectName


class BridgePortParams(BridgeParams):
    port: ObjectName


class RouterOsBridgePortExpected(BridgePortExpected, total=False):
    role: Annotated[str, Field(description="The bridge port's spanning-tree role")]


class BridgePortInputs(CheckInputs):
    params: BridgePortParams
    expected: ExpectedFields[RouterOsBridgePortExpected]


class BridgePortsInputs(CheckInputs):
    params: BridgeParams
    expected: list[str]


class RouterOsStpBridgeExpected(StpBridgeExpected, total=False):
    topology_changes: Annotated[int, Field(description="Number of topology changes")]


class StpBridgeInputs(CheckInputs):
    params: BridgeParams
    expected: ExpectedFields[RouterOsStpBridgeExpected]


class StpModeInputs(CheckInputs):
    params: BridgeParams
    expected: Annotated[
        str, Field(description="The bridge protocol mode, such as rstp or none")
    ]


class MlagExpected(TypedDict, total=False):
    connected: Annotated[
        bool, Field(description="Whether the MLAG peers are connected")
    ]
    role: Annotated[
        str, Field(description="The device's active role, such as primary or secondary")
    ]
    state: MlagState


class MlagInputs(CheckInputs):
    params: BridgeParams
    expected: ExpectedFields[MlagExpected]


class BondParams(TypedDict):
    bond: ObjectName


class BondMemberParams(BondParams):
    member: ObjectName


class BondMembersInputs(CheckInputs):
    params: BondParams
    expected: list[str]


class LacpInputs(CheckInputs):
    params: BondMemberParams
    expected: ExpectedFields[LacpExpected]


class LacpPartnerSystemExpected(LacpPartnerMacExpected, total=False):
    priority: Annotated[int, Field(description="The LACP partner's system priority")]


class LacpPartnerSystemInputs(CheckInputs):
    params: BondMemberParams
    expected: ExpectedFields[LacpPartnerSystemExpected]


class HostEntryParams(BridgeParams):
    mac: MacAddress


class HostEntryInputs(CheckInputs):
    params: HostEntryParams
    expected: Annotated[
        str | None, Field(description="The output interface, or null for no entry")
    ]


type PropertyName = Annotated[
    str, StringConstraints(pattern=full_match_pattern(PROPERTY_NAME))
]


class RouterosPingParams(PingParams):
    interval_ms: NotRequired[
        Annotated[
            int,
            Field(
                ge=PING_INTERVAL_MIN_MS,
                le=PING_INTERVAL_MAX_MS,
                description="Milliseconds between echo requests; RouterOS sends one per second without it",
            ),
        ]
    ]
    src_address: NotRequired[
        Annotated[
            IPAddress, Field(description="Source address in the same IP family as dest")
        ]
    ]
    size: NotRequired[
        Annotated[
            int,
            Field(
                ge=PING_SIZE_MIN_V4,
                le=PING_SIZE_MAX,
                description="IP packet size in bytes, including headers. Minimum 28 for IPv4 and 48 for IPv6",
            ),
        ]
    ]
    do_not_fragment: NotRequired[
        Annotated[bool, Field(description="Set the IPv4 Don't Fragment flag")]
    ]


class RouterosPingInputs(CheckInputs):
    params: RouterosPingParams
    expected: ExpectedFields[PingExpected]

    @field_validator("params")
    @classmethod
    def check_options(cls, params: RouterosPingParams) -> RouterosPingParams:
        _ping_options(
            params["dest"],
            params.get("src_address"),
            params.get("size"),
            params.get("do_not_fragment"),
        )
        return params


class GatewayParams(TypedDict):
    table: Annotated[ObjectName, Field(description="Routing table name")]
    prefix: Annotated[
        str,
        Field(
            description="Exact IPv4 or IPv6 network with prefix length",
            pattern=r"^[0-9a-fA-F:.]+/[0-9]+$",
        ),
        AfterValidator(_prefix),
    ]


class ActiveGatewayInputs(CheckInputs):
    params: GatewayParams
    expected: Annotated[
        str,
        StringConstraints(pattern=r"\S"),
        Field(description="Exact RouterOS gateway, including any @table suffix"),
    ]


class PropertySelection(TypedDict):
    menu: Annotated[
        str,
        StringConstraints(pattern=full_match_pattern(MENU_PATH)),
        Field(description="A menu path such as /interface/bridge/port"),
    ]
    where: Annotated[
        dict[PropertyName, str | int | bool],
        Field(
            min_length=1,
            description="Exact field values selecting menu entries. Dots in names are literal",
        ),
    ]


class PropertyParams(PropertySelection):
    name: Annotated[
        PropertyName, Field(description="Property to compare on each selected entry")
    ]


class LimitParams[T](PropertyParams):
    below: NotRequired[T]
    at_most: NotRequired[T]
    above: NotRequired[T]
    at_least: NotRequired[T]


def _one_limit(params: dict[str, Any]) -> dict[str, Any]:
    if len(_LIMITS.keys() & params.keys()) != 1:
        msg = f"choose exactly one of {', '.join(_LIMITS)}"
        raise ValueError(msg)
    return params


type LimitedProperty[T] = Annotated[
    LimitParams[T],
    AfterValidator(_one_limit),
    Field(json_schema_extra={"oneOf": [{"required": [key]} for key in _LIMITS]}),
]


class PropertyNumberInputs(CheckInputs):
    params: LimitedProperty[int | FiniteFloat]
    expected: bool


class PropertyDurationInputs(CheckInputs):
    params: LimitedProperty[Annotated[str, StringConstraints(pattern=_DURATION_LIMIT)]]
    expected: bool


class PropertyInputs(CheckInputs):
    params: PropertyParams
    expected: JsonScalar | list[JsonScalar]


class PropertyCountInputs(CheckInputs):
    params: PropertySelection
    expected: Annotated[
        int, Field(ge=0, description="Exact number of matching entries")
    ]


CHECKS = {
    "active_gateway": Check(
        inputs=ActiveGatewayInputs,
        reader="read_gateway",
        watchable=True,
        evaluate=lambda ev, _dt, p, e: check_active_gateway(
            ev, p["table"], p["prefix"], e
        ),
        description="Active gateway for one prefix in a routing table",
        example={
            "device": "switch1",
            "check": "active_gateway",
            "params": {"table": "watch-lab", "prefix": "2001:db8:51::/64"},
            "expected": "2001:db8:100::2",
        },
        conditions=(
            "A different gateway or no active route fails. An unknown table, ambiguous selection or unusable reply gives ERROR.",
        ),
    ),
    "bond_members": Check(
        reader="read_bond",
        evaluate=lambda ev, dt, p, e: intent.check_bond_members(ev, dt, p["bond"], e),
        normalizer="bond_members",
        inputs=BondMembersInputs,
        description="Member interfaces listed by the bonding monitor, in any order",
        example={
            "device": "switch1",
            "check": "bond_members",
            "params": {"bond": "peer-bond"},
            "expected": ["ether2", "ether3"],
        },
        conditions=("The bonding monitor must return a readable list of members.",),
    ),
    "bridge_port": Check(
        reader="read_bridge_port",
        evaluate=lambda ev, dt, p, e: intent.check_bridge_port(
            ev, dt, p["bridge"], p["port"], e
        ),
        normalizer="bridge_port",
        inputs=BridgePortInputs,
        description="Spanning-tree state and BPDU guard on a bridge port",
        example={
            "device": "switch1",
            "check": "bridge_port",
            "params": {"bridge": "bridge", "port": "ether1"},
            "expected": {"forwarding": True},
        },
        conditions=(
            "An inactive port may omit its role and edge state.",
            "BPDU guard depends on the bridge port statistics reply.",
        ),
    ),
    "bridge_ports": Check(
        reader="read_bridge",
        evaluate=lambda ev, dt, p, e: intent.check_bridge_ports(ev, dt, p["bridge"], e),
        normalizer="bridge_ports",
        inputs=BridgePortsInputs,
        description="All interfaces of a bridge, in any order",
        example={
            "device": "switch1",
            "check": "bridge_ports",
            "params": {"bridge": "bridge"},
            "expected": ["ether1", "peer-bond"],
        },
        conditions=(
            "The bridge must exist. An empty list asserts that it has no interfaces.",
        ),
    ),
    "host_entry": Check(
        reader="read_host_entry",
        evaluate=lambda ev, dt, p, e: intent.check_host_entry(
            ev, dt, p["bridge"], p["mac"], e
        ),
        normalizer="host_entry",
        inputs=HostEntryInputs,
        description="Interface for a MAC address in the bridge host table",
        example={
            "device": "switch1",
            "check": "host_entry",
            "params": {"bridge": "bridge", "mac": "02:00:00:11:00:12"},
            "expected": "ether1",
        },
        conditions=(
            "The bridge must exist. Conflicting entries for the MAC cannot decide.",
        ),
    ),
    "interface_up": Check(
        reader="read_interface",
        evaluate=lambda ev, dt, p, e: intent.check_interface_up(
            ev, dt, p["interface"], expected=e
        ),
        normalizer="interface_up",
        inputs=InterfaceUpInputs,
        description="Carrier on an Ethernet interface",
        example={
            "device": "switch1",
            "check": "interface_up",
            "params": {"interface": "ether2"},
            "expected": True,
        },
        conditions=(
            "The Ethernet monitor must report link-ok or no-link for the interface.",
        ),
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
            "device": "switch1",
            "check": "lacp_actor",
            "params": {"bond": "peer-bond", "member": "ether2"},
            "expected": {"activity": True},
        },
        conditions=("The bonding monitor must report the member's local LACP flags.",),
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
            "device": "switch1",
            "check": "lacp_member",
            "params": {"bond": "peer-bond", "member": "ether2"},
            "expected": {
                "synchronization": True,
                "collecting": True,
                "distributing": True,
            },
        },
        conditions=(
            "The bonding monitor must report an LACP partner and flags for both sides.",
        ),
    ),
    "lacp_partner_system": Check(
        reader="read_bond",
        evaluate=lambda ev, dt, p, e: intent.check_lacp_partner_system(
            ev, dt, p["bond"], p["member"], e
        ),
        normalizer="lacp_member",
        inputs=LacpPartnerSystemInputs,
        description="System priority and MAC address of the LACP partner of a bond member",
        example={
            "device": "switch1",
            "check": "lacp_partner_system",
            "params": {"bond": "peer-bond", "member": "ether2"},
            "expected": {"priority": 65535, "mac": "02:00:00:11:00:12"},
        },
        conditions=(
            "The bonding monitor must report an LACP partner and its system ID.",
        ),
    ),
    "mlag": Check(
        watchable=True,
        unchanged=("role",),
        reader="read_bridge",
        evaluate=lambda ev, dt, p, e: intent.check_mlag(ev, dt, p["bridge"], e),
        normalizer="mlag",
        inputs=MlagInputs,
        description="MLAG state and active role of a bridge",
        example={
            "device": "switch1",
            "check": "mlag",
            "params": {"bridge": "bridge"},
            "expected": {"connected": True, "role": "primary"},
        },
        conditions=(
            "The bridge monitor may omit the active role when MLAG is disconnected.",
        ),
    ),
    "ping": Check(
        reader="read_ping",
        evaluate=lambda ev, dt, p, e: intent.check_ping(
            ev,
            dt,
            p["dest"],
            p["count"],
            p.get("interface"),
            e,
            vrf=p.get("vrf"),
            interval_ms=p.get("interval_ms"),
            src_address=p.get("src_address"),
            size=p.get("size"),
            do_not_fragment=p.get("do_not_fragment"),
        ),
        normalizer="ping",
        inputs=RouterosPingInputs,
        description="Replies to a fixed number of pings from the device",
        example={
            "device": "switch1",
            "check": "ping",
            "params": {"dest": "192.0.2.1", "count": 3, "interval_ms": 200},
            "expected": {"received": 3, "reachable": True},
        },
        conditions=(
            "RouterOS must report one result per ping.",
            "Without interval_ms, RouterOS sends one echo request per second.",
            "src_address must match the destination family. size includes the IP header. do_not_fragment is IPv4 only.",
        ),
    ),
    "property": Check(
        reader="read_print",
        evaluate=lambda ev, _dt, p, e: check_property(
            ev, p["menu"], p["where"], p["name"], e
        ),
        inputs=PropertyInputs,
        description="Exact value of one property of a RouterOS menu entry",
        example={
            "device": "switch1",
            "check": "property",
            "params": {
                "menu": "/interface/bridge/port",
                "where": {"interface": "ether2"},
                "name": "pvid",
            },
            "expected": 10,
        },
        conditions=(
            "The selection must match exactly one entry and that entry must report the property.",
        ),
    ),
    "property_number": Check(
        reader="read_print",
        reader_params=("menu",),
        evaluate=lambda ev, _dt, p, e: check_property_limit(ev, p, e),
        inputs=PropertyNumberInputs,
        description="Check one numeric limit on every matching RouterOS entry",
        example={
            "device": "router1",
            "check": "property_number",
            "params": {
                "menu": "/interface",
                "where": {"name": "ether1"},
                "name": "actual-mtu",
                "at_least": 1500,
            },
            "expected": True,
        },
        conditions=(
            "Choose one of below, at_most, above or at_least. Each selected row must give the expected Boolean. No matching rows give ERROR.",
        ),
    ),
    "property_duration": Check(
        reader="read_print",
        reader_params=("menu",),
        evaluate=lambda ev, _dt, p, e: check_property_limit(ev, p, e),
        inputs=PropertyDurationInputs,
        description="Check one duration limit on every matching RouterOS entry",
        example={
            "device": "router1",
            "check": "property_duration",
            "params": {
                "menu": "/interface/wireguard/peers",
                "where": {"disabled": False},
                "name": "last-handshake",
                "below": "3m",
            },
            "expected": True,
        },
        conditions=(
            "Choose one of below, at_most, above or at_least with a unit (ns, us, ms, s, m, h, d, w). No rows or an unreadable duration gives ERROR unless a row proves a mismatch.",
        ),
    ),
    "property_count": Check(
        reader="read_print",
        reader_params=("menu",),
        evaluate=lambda ev, _dt, p, e: intent.compare(
            e, lambda: len(_selected_rows(ev, p["menu"], p["where"]))
        ),
        inputs=PropertyCountInputs,
        description="Exact number of RouterOS menu entries matching a selector",
        example={
            "device": "router1",
            "check": "property_count",
            "params": {"menu": "/routing/bfd/session", "where": {"state": "down"}},
            "expected": 0,
        },
        conditions=(
            "An empty menu, missing selector field or unknown routing table gives ERROR.",
        ),
    ),
    "property_all": Check(
        reader="read_print",
        reader_params=("menu",),
        evaluate=lambda ev, _dt, p, e: check_property_all(
            ev, p["menu"], p["where"], p["name"], e
        ),
        inputs=PropertyInputs,
        description="Exact value of one property on every matching RouterOS entry",
        example={
            "device": "router1",
            "check": "property_all",
            "params": {
                "menu": "/routing/bfd/session",
                "where": {"vrf": "swa"},
                "name": "state",
            },
            "expected": "up",
        },
        conditions=("No matching rows give ERROR. Any confirmed mismatch gives FAIL.",),
    ),
    "stp_bridge": Check(
        watchable=True,
        unchanged=("root_bridge_id", "root_port"),
        reader="read_bridge",
        evaluate=lambda ev, dt, p, e: intent.check_stp_bridge(ev, dt, p["bridge"], e),
        normalizer="stp_bridge",
        inputs=StpBridgeInputs,
        description="Spanning-tree root, bridge identifiers and topology changes",
        example={
            "device": "switch1",
            "check": "stp_bridge",
            "params": {"bridge": "bridge"},
            "expected": {"root_bridge": True, "root_port": None},
        },
        conditions=(
            "The bridge monitor may omit fields when spanning tree is disabled.",
        ),
    ),
    "stp_mode": Check(
        reader="read_stp_mode",
        evaluate=lambda ev, dt, p, e: intent.check_stp_mode(ev, dt, p["bridge"], e),
        normalizer="stp_mode",
        inputs=StpModeInputs,
        description="Configured spanning-tree protocol mode of a bridge",
        example={
            "device": "switch1",
            "check": "stp_mode",
            "params": {"bridge": "bridge"},
            "expected": "rstp",
        },
        conditions=("The bridge must exist and report its protocol mode.",),
    ),
    "version": Check(
        reader="read_version",
        evaluate=lambda ev, _dt, _p, e: check_version(ev, e),
        inputs=VersionInputs,
        description="RouterOS release as reported by the system resource",
        example={"device": "switch1", "check": "version", "expected": "7.26beta7"},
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
            "device": "switch1",
            "check": "vlan_membership",
            "params": {"port": "peer-bond", "vlan": 10},
            "expected": "tagged",
        },
        conditions=("The port must have readable effective VLAN entries.",),
    ),
}
intent.claim("mikrotik_routeros", CHECKS)
