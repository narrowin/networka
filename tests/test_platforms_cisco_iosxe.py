"""Tests for the Cisco IOS XE intent checks on recorded IOL replies.

The replies are from IOL-L2 17.18.2 (X86_64BI_LINUX_L2-ADVENTERPRISEK9-M) in
the iol-probe lab, read through `intent.read` on 2026-12-11 and trimmed:
sw1 is the spanning-tree root of VLAN 10, Port-channel1 bundles the LACP
bond of a Linux host on Et0/1 and Et0/2, and Port-channel2 is the trunk to
sw2 on Et0/3 and Et1/0. A reply marked "edited" was changed by hand from a
recorded one to show a state that was not recorded.
"""

from unittest.mock import MagicMock

import pytest

from network_toolkit import intent
from network_toolkit.api.run import DeviceCommandResult
from network_toolkit.platforms.cisco_iosxe.intent import (
    ETHERCHANNEL,
    LACP_INTERNAL,
    LACP_NEIGHBOR,
    STP_SUMMARY,
    TRUNK,
    VERSION,
    check_version,
    interface_show,
    log_command,
    log_marker,
    mac_show,
    ping_command,
    stp_detail,
    switchport_show,
    vlan_show,
)

IOS = "cisco_iosxe"

VERSION_TEXT = """\
Cisco IOS Software [IOSXE], Linux Software (X86_64BI_LINUX_L2-ADVENTERPRISEK9-M), Version 17.18.2, RELEASE SOFTWARE (fc3)
Technical Support: http://www.cisco.com/techsupport
Copyright (c) 1986-2025 by Cisco Systems, Inc.
Compiled Fri 19-Dec-25 03:28 by mcpre

ROM: Bootstrap program is Linux

sw1 uptime is 2 minutes
System image file is "unix:/iol/iol.bin"

Linux Unix (i686) processor with 530216K bytes of memory.
8 Ethernet interfaces
1024K bytes of NVRAM.

Configuration register is 0x0"""

INTERFACE_UP = """\
Ethernet0/1 is up, line protocol is up (connected)
  Hardware is Ethernet, address is aabb.cc00.0310 (bia aabb.cc00.0310)
  MTU 1500 bytes, BW 10000 Kbit/sec, DLY 1000 usec,
     reliability 255/255, txload 1/255, rxload 1/255"""
# The host set its end of the cable down: IOL keeps the port up.
INTERFACE_NO_CARRIER = """\
Ethernet0/1 is up, line protocol is down (notconnect)
  Hardware is Ethernet, address is aabb.cc00.0310 (bia aabb.cc00.0310)"""
INTERFACE_SHUTDOWN = """\
Ethernet0/1 is administratively down, line protocol is down (disabled)
  Hardware is Ethernet, address is aabb.cc00.0310 (bia aabb.cc00.0310)"""
# LACP suspended the member; it keeps its carrier.
INTERFACE_SUSPENDED = """\
Ethernet0/1 is up, line protocol is down (suspended)
  Hardware is Ethernet, address is aabb.cc00.0310 (bia aabb.cc00.0310)"""

PING_VRF = """\
Type escape sequence to abort.
Sending 3, 100-byte ICMP Echos to 172.30.160.1, timeout is 2 seconds:
!!!
Success rate is 100 percent (3/3), round-trip min/avg/max = 1/1/1 ms"""
PING_PARTIAL = """\
Type escape sequence to abort.
Sending 3, 100-byte ICMP Echos to 10.0.10.1, timeout is 2 seconds:
.!!
Success rate is 66 percent (2/3), round-trip min/avg/max = 1/1/1 ms"""
PING_SOURCE = """\
Type escape sequence to abort.
Sending 3, 100-byte ICMP Echos to 10.0.10.1, timeout is 2 seconds:
Packet sent with a source address of 10.0.10.11
!!!
Success rate is 100 percent (3/3), round-trip min/avg/max = 1/1/1 ms"""

ETHERCHANNEL_TEXT = """\
Flags:  D - down        P - bundled in port-channel
        I - stand-alone s - suspended
        H - Hot-standby (LACP only)
        R - Layer3      S - Layer2
        U - in use      f - failed to allocate aggregator

        M - not in use, minimum links not met
        u - unsuitable for bundling
        w - waiting to be aggregated
        d - default port

        A - formed by Auto LAG


Number of channel-groups in use: 2
Number of aggregators:           2

Group  Port-channel  Protocol    Ports
------+-------------+-----------+-----------------------------------------------
1      Po1(SU)         LACP        Et0/1(w)        Et0/2(P)
2      Po2(SU)         LACP        Et0/3(P)        Et1/0(P)"""

LACP_HEADER = """\
Flags:  S - Device is requesting Slow LACPDUs
        F - Device is requesting Fast LACPDUs
        A - Device is in Active mode       P - Device is in Passive mode
"""
# The host set Et0/1's cable down: the actor waits and the partner is the zero row.
LACP_INTERNAL_TEXT = (
    LACP_HEADER
    + """
Channel group 1
                                LACP port    Admin     Oper    Port        Port
Port          Flags   State     Priority     Key       Key     Number      State
Et0/1         FA        -       32768        0x1       0x1     0x2         0x4F
Et0/2         FA      bndl      32768        0x1       0x1     0x3         0x3F"""
)
LACP_NEIGHBOR_TEXT = (
    LACP_HEADER
    + """
Channel group 1 neighbors

                     LACP port                      Admin  Oper   Port    Port
Port          Flags  Priority  Dev ID          Age  key    Key    Number  State
Et0/1         SP     0         0000.0000.0000  10s  0x0    0x0    0x0     0x0
Et0/2         FA     255       0200.0000.0001   1s  0x0    0xF    0x2     0x3F"""
)

# sw1 shut Et0/1: the actor is down, and the neighbor table keeps the
# partner's last row.
LACP_INTERNAL_SHUT = LACP_INTERNAL_TEXT.replace(
    "Et0/1         FA        -       32768        0x1       0x1     0x2         0x4F",
    "Et0/1         FA      down      32768        0x1       0x1     0x2         0xF",
)
LACP_NEIGHBOR_SHUT = LACP_NEIGHBOR_TEXT.replace(
    "Et0/1         SP     0         0000.0000.0000  10s  0x0    0x0    0x0     0x0",
    "Et0/1         FP     255       0200.0000.0001  10s  0x0    0xF    0x1     0x36",
)

SWITCHPORT_TAIL = """\
Administrative Native VLAN tagging: disabled
Voice VLAN: none
Administrative private-vlan host-association: none
Operational private-vlan: none
Trunking VLANs Enabled: ALL
Pruning VLANs Enabled: 2-1001

Protected: false
Appliance trust: none"""
SWITCHPORT_ACCESS = f"""\
Name: Po1
Switchport: Enabled
Administrative Mode: static access
Operational Mode: static access
Access Mode VLAN: 10 (VLAN0010)
Trunking Native Mode VLAN: 1 (default)
{SWITCHPORT_TAIL}"""
SWITCHPORT_TRUNK = f"""\
Name: Po2
Switchport: Enabled
Administrative Mode: trunk
Operational Mode: trunk
Administrative Trunking Encapsulation: dot1q
Operational Trunking Encapsulation: dot1q
Negotiation of Trunking: On
Access Mode VLAN: 1 (default)
Trunking Native Mode VLAN: 1 (default)
{SWITCHPORT_TAIL}"""
SWITCHPORT_MEMBER = f"""\
Name: Et0/1
Switchport: Enabled
Administrative Mode: static access
Operational Mode: down (suspended member of bundle Po1)
Access Mode VLAN: 10 (VLAN0010)
Trunking Native Mode VLAN: 1 (default)
{SWITCHPORT_TAIL}"""
TRUNK_TEXT = """\
Port           Mode             Encapsulation  Status        Native vlan
Po2            on               802.1q         trunking      1

Port           Vlans allowed on trunk
Po2            1-4094

Port           Vlans allowed and active in management domain
Po2            1,10

Port           Vlans in spanning tree forwarding state and not pruned
Po2            1,10"""

STP_SUMMARY_TEXT = """\
Switch is in rapid-pvst mode
Root bridge for: VLAN0001, VLAN0010
EtherChannel misconfig guard            is enabled
Extended system ID                      is enabled
Configured Pathcost method used is short

Name                   Blocking Listening Learning Forwarding STP Active
---------------------- -------- --------- -------- ---------- ----------
VLAN0001                     0         0        0          4          4
VLAN0010                     0         0        0          2          2
---------------------- -------- --------- -------- ---------- ----------
2 vlans                      0         0        0          6          6"""
VLAN_10 = """\
VLAN Name                             Status    Ports
---- -------------------------------- --------- -------------------------------
10   VLAN0010                         active    Po1, Po2

VLAN Type  SAID       MTU   Parent RingNo BridgeNo Stp  BrdgMode Trans1 Trans2
---- ----- ---------- ----- ------ ------ -------- ---- -------- ------ ------
10   enet  100010     1500  -      -      -        -    -        0      0

Remote SPAN VLAN
----------------
Disabled

Primary Secondary Type              Ports
------- --------- ----------------- ------------------------------------------"""
VLAN_99 = "VLAN id 99 not found in current VLAN database"

STP_PORT = """
 Port 66 (Port-channel2) of VLAN0010 is {role} forwarding
   Port path cost 56, Port priority 128, Port Identifier 128.66.
   Designated root has priority 32778, address aabb.cc00.0300
   Designated bridge has priority 32778, address aabb.cc00.0300
   Designated port id is 128.66, designated path cost 0
   Timers: message age 0, forward delay 0, hold 0
   Number of transitions to forwarding state: 1
   Link type is point-to-point by default
   BPDU: sent 1348, received 4"""
STP_ROOT = """\
 VLAN0010 is executing the rstp compatible Spanning Tree protocol
  Bridge Identifier has priority 32768, sysid 10, address aabb.cc00.0300
  Configured hello time 2, max age 20, forward delay 15, transmit hold-count 6
  We are the root of the spanning tree
  Topology change flag not set, detected flag not set
  Number of topology changes 2 last change occurred 00:44:54 ago
          from Port-channel2
  Times:  hold 1, topology change 35, notification 2
          hello 2, max age 20, forward delay 15
  Timers: hello 0, topology change 0, notification 0, aging 300

 Port 65 (Port-channel1) of VLAN0010 is designated forwarding
   Port path cost 56, Port priority 128, Port Identifier 128.65.
   Designated root has priority 32778, address aabb.cc00.0300
   Designated bridge has priority 32778, address aabb.cc00.0300
   Designated port id is 128.65, designated path cost 0
   Timers: message age 0, forward delay 0, hold 0
   Number of transitions to forwarding state: 1
   The port is in the portfast mode
   Link type is point-to-point by default
   BPDU: sent 1348, received 0
""" + STP_PORT.format(role="designated")
# sw2 of the same lab.
STP_NOT_ROOT = """\
 VLAN0010 is executing the rstp compatible Spanning Tree protocol
  Bridge Identifier has priority 32768, sysid 10, address aabb.cc00.0400
  Configured hello time 2, max age 20, forward delay 15, transmit hold-count 6
  Current root has priority 32778, address aabb.cc00.0300
  Root port is 66 (Port-channel2), cost of root path is 56
  Topology change flag not set, detected flag not set
  Number of topology changes 1 last change occurred 00:02:45 ago
          from Port-channel2
  Times:  hold 1, topology change 35, notification 2
          hello 2, max age 20, forward delay 15
  Timers: hello 0, topology change 0, notification 0, aging 300
""" + STP_PORT.format(role="root")

MAC_HEADER = """\
          Mac Address Table
-------------------------------------------

Vlan    Mac Address       Type        Ports
----    -----------       --------    -----"""
MAC_FOUND = f"""{MAC_HEADER}
  10    0200.0000.0001    DYNAMIC     Po1
Total Mac Addresses for this criterion: 1"""

HOST = "02:00:00:00:00:01"
REPLIES = {
    VERSION: VERSION_TEXT,
    interface_show("Ethernet0/1"): INTERFACE_UP,
    ping_command("172.30.160.1", 3, vrf="clab-mgmt"): PING_VRF,
    ping_command("10.0.10.1", 3): PING_PARTIAL,
    ping_command("10.0.10.1", 3, "Vlan10"): PING_SOURCE,
    ETHERCHANNEL: ETHERCHANNEL_TEXT,
    LACP_INTERNAL: LACP_INTERNAL_TEXT,
    LACP_NEIGHBOR: LACP_NEIGHBOR_TEXT,
    switchport_show("Port-channel1"): SWITCHPORT_ACCESS,
    switchport_show("Port-channel2"): SWITCHPORT_TRUNK,
    switchport_show("Ethernet0/1"): SWITCHPORT_MEMBER,
    TRUNK: TRUNK_TEXT,
    STP_SUMMARY: STP_SUMMARY_TEXT,
    vlan_show(10): VLAN_10,
    vlan_show(99): VLAN_99,
    stp_detail("vlan10"): STP_ROOT,
    mac_show(HOST): MAC_FOUND,
    mac_show("02:00:00:00:00:ff"): MAC_HEADER,
}


def evidence(**changed: str) -> dict:
    """Every reply, with `changed` replacing the output of a command."""
    replies = REPLIES | changed
    return {c: {"command": c, "output": o, "error": None} for c, o in replies.items()}


STATE = evidence()


def test_version() -> None:
    assert check_version(STATE, "17.18.2").verdict == "pass"
    assert check_version(STATE, "17.18.1").observed == "17.18.2"


@pytest.mark.parametrize(
    ("reply", "carrier"),
    [
        (INTERFACE_UP, True),
        (INTERFACE_NO_CARRIER, False),
        (INTERFACE_SHUTDOWN, False),
        (INTERFACE_SUSPENDED, True),
    ],
)
def test_interface_up(reply: str, carrier: bool) -> None:
    state = evidence(**{interface_show("Ethernet0/1"): reply})
    result = intent.check_interface_up(state, IOS, "Et0/1", expected=carrier)
    assert (result.observed, result.verdict) == (carrier, "pass")


def test_interface_up_of_another_interface_is_error() -> None:
    other = INTERFACE_UP.replace("Ethernet0/1", "Ethernet0/2", 1)
    state = evidence(**{interface_show("Ethernet0/1"): other})
    result = intent.check_interface_up(state, IOS, "Ethernet0/1")
    assert result.reason == (
        "the show interfaces reply is for Ethernet0/2, not Ethernet0/1"
    )


def test_ping() -> None:
    vrf = intent.check_ping(
        STATE, IOS, "172.30.160.1", 3, None, {"reachable": True}, vrf="clab-mgmt"
    )
    assert (vrf.observed, vrf.verdict) == ({"reachable": True}, "pass")
    partial = intent.check_ping(STATE, IOS, "10.0.10.1", 3, None, {"received": 3})
    assert (partial.observed, partial.verdict) == ({"received": 2}, "fail")
    source = intent.check_ping(
        STATE, IOS, "10.0.10.1", 3, "Vlan10", {"reachable": True}
    )
    assert source.verdict == "pass"
    other = evidence(**{ping_command("10.0.10.1", 3): PING_VRF})
    wrong = intent.check_ping(other, IOS, "10.0.10.1", 3, None, {"received": 3})
    assert (wrong.verdict, wrong.reason) == (
        "error",
        "the ping reply is not for 10.0.10.1",
    )


def test_bond_members() -> None:
    result = intent.check_bond_members(
        STATE, IOS, "Port-channel1", ["Ethernet0/2", "Ethernet0/1"]
    )
    assert (result.observed, result.verdict) == (
        ["Ethernet0/1", "Ethernet0/2"],
        "pass",
    )
    missing = intent.check_bond_members(STATE, IOS, "Port-channel3", [])
    assert missing.reason == "expected one channel group 3, found 0"


def test_lacp_member_and_partner_system() -> None:
    scd = {"synchronization": True, "collecting": True, "distributing": True}
    up = intent.check_lacp_member(STATE, IOS, "Po1", "Et0/2", scd)
    assert (up.observed, up.verdict) == ({"actor": scd, "partner": scd}, "pass")
    system = {"priority": 255, "mac": HOST}
    partner = intent.check_lacp_partner_system(
        STATE, IOS, "Port-channel1", "Ethernet0/2", system
    )
    assert partner.verdict == "pass"
    # The zero row of Et0/1 is no partner; its actor shows the device's 0x4F.
    down = intent.check_lacp_member(STATE, IOS, "Port-channel1", "Ethernet0/1", scd)
    assert (down.verdict, down.observed["partner"]) == ("fail", None)
    actor = intent.check_lacp_actor(
        STATE, IOS, "Port-channel1", "Ethernet0/1", {"defaulted": True, **scd}
    )
    assert actor.observed == {
        "defaulted": True,
        "synchronization": True,
        "collecting": False,
        "distributing": False,
    }
    alone = intent.check_lacp_partner_system(
        STATE, IOS, "Port-channel1", "Ethernet0/1", system
    )
    assert (alone.verdict, alone.reason) == ("error", "no LACP partner")
    outside = intent.check_lacp_member(STATE, IOS, "Port-channel1", "Ethernet0/3", scd)
    assert outside.reason == ("expected one Port-channel1 member Ethernet0/3, found 0")


def test_a_shut_member_has_no_partner() -> None:
    state = evidence(
        **{LACP_INTERNAL: LACP_INTERNAL_SHUT, LACP_NEIGHBOR: LACP_NEIGHBOR_SHUT}
    )
    system = {"priority": 255, "mac": HOST}
    alone = intent.check_lacp_partner_system(state, IOS, "Po1", "Et0/1", system)
    assert (alone.verdict, alone.reason) == ("error", "no LACP partner")
    scd = {"synchronization": True, "collecting": True, "distributing": True}
    member = intent.check_lacp_member(state, IOS, "Po1", "Et0/1", scd)
    assert (member.verdict, member.observed) == (
        "fail",
        {
            "actor": {
                "synchronization": True,
                "collecting": False,
                "distributing": False,
            },
            "partner": None,
        },
    )


def test_vlan_membership() -> None:
    def membership(state: dict, port: str, vlan: int) -> intent.IntentResult:
        return intent.check_vlan_membership(state, IOS, port, vlan, "tagged")

    assert membership(STATE, "Port-channel1", 10).observed == "untagged"
    assert membership(STATE, "Port-channel1", 1).observed == "absent"
    assert membership(STATE, "Po2", 10).observed == "tagged"
    assert membership(STATE, "Po2", 1).observed == "untagged"
    assert membership(STATE, "Po2", 20).observed == "absent"
    # Edited: VLAN 10 pruned from the active list of the trunk.
    pruned = evidence(
        **{TRUNK: TRUNK_TEXT.replace("Po2            1,10\n", "Po2            1\n", 1)}
    )
    assert membership(pruned, "Po2", 10).observed == "absent"
    member = membership(STATE, "Ethernet0/1", 10)
    assert member.reason == (
        "Ethernet0/1 is a member of Port-channel1; check the port-channel"
    )
    # Edited: a voice VLAN on the access port.
    voice = SWITCHPORT_ACCESS.replace("Voice VLAN: none", "Voice VLAN: 20 (VLAN0020)")
    phone = membership(evidence(**{switchport_show("Po1"): voice}), "Po1", 10)
    assert phone.reason == "Port-channel1 has voice VLAN 20, which is not supported"


def test_stp_bridge() -> None:
    root = intent.check_stp_bridge(
        STATE, IOS, "vlan10", {"root_bridge": True, "root_port": None}
    )
    assert root.verdict == "pass"
    sw2 = evidence(**{stp_detail("vlan10"): STP_NOT_ROOT})
    expected = {
        "bridge_id": "0x800a.aa:bb:cc:00:04:00",
        "root_bridge_id": "0x800a.aa:bb:cc:00:03:00",
        "root_bridge": False,
        "root_port": "Port-channel2",
        "topology_changes": 1,
    }
    assert intent.check_stp_bridge(sw2, IOS, "vlan10", expected).verdict == "pass"


def test_bridge_port() -> None:
    edge = intent.check_bridge_port(
        STATE, IOS, "vlan10", "Po1", {"role": "designated", "edge": True}
    )
    assert edge.verdict == "pass"
    sw2 = evidence(**{stp_detail("vlan10"): STP_NOT_ROOT})
    root = intent.check_bridge_port(
        sw2, IOS, "vlan10", "Port-channel2", {"forwarding": True, "role": "root"}
    )
    assert root.verdict == "pass"
    missing = intent.check_bridge_port(
        sw2, IOS, "vlan10", "Port-channel1", {"forwarding": True}
    )
    assert missing.reason == (
        "expected one spanning-tree port Port-channel1 in vlan10, found 0"
    )


def test_stp_mode() -> None:
    assert intent.check_stp_mode(STATE, IOS, "vlan10", "rstp").verdict == "pass"
    # Edited: no spanning tree in VLAN 10.
    off = STP_SUMMARY_TEXT.replace(
        "VLAN0010                     0         0        0          2          2\n",
        "",
    )
    result = intent.check_stp_mode(
        evidence(**{STP_SUMMARY: off}), IOS, "vlan10", "rstp"
    )
    assert (result.observed, result.verdict) == ("none", "fail")
    missing = intent.check_stp_mode(STATE, IOS, "vlan99", "none")
    assert (missing.verdict, missing.reason) == ("error", "VLAN 99 does not exist")


def test_host_entry() -> None:
    found = intent.check_host_entry(STATE, IOS, "vlan10", HOST, "Port-channel1")
    assert found.verdict == "pass"
    absent = intent.check_host_entry(STATE, IOS, "vlan10", "02:00:00:00:00:ff", None)
    assert absent.verdict == "pass"
    unproven = intent.check_host_entry(STATE, IOS, "vlan99", "02:00:00:00:00:ff", None)
    assert (unproven.verdict, unproven.reason) == ("error", "VLAN 99 does not exist")
    cut = evidence(**{mac_show(HOST): MAC_FOUND.rpartition("\n")[0]})
    short = intent.check_host_entry(cut, IOS, "vlan10", HOST, "Port-channel1")
    assert short.reason == f"the MAC table reply for {HOST} does not end with its total"


# Each check, the command its template reads, and that command's recorded reply.
CHECKS = [
    ("version", lambda ev: check_version(ev, "17.18.2"), VERSION),
    (
        "interface_up",
        lambda ev: intent.check_interface_up(ev, IOS, "Ethernet0/1"),
        interface_show("Ethernet0/1"),
    ),
    (
        "ping",
        lambda ev: intent.check_ping(
            ev, IOS, "172.30.160.1", 3, None, {"received": 3}, vrf="clab-mgmt"
        ),
        ping_command("172.30.160.1", 3, vrf="clab-mgmt"),
    ),
    (
        "bond_members",
        lambda ev: intent.check_bond_members(
            ev, IOS, "Po1", ["Ethernet0/1", "Ethernet0/2"]
        ),
        ETHERCHANNEL,
    ),
    (
        "lacp_actor",
        lambda ev: intent.check_lacp_actor(ev, IOS, "Po1", "Et0/2", {"activity": True}),
        LACP_INTERNAL,
    ),
    (
        "lacp_partner_system",
        lambda ev: intent.check_lacp_partner_system(
            ev, IOS, "Po1", "Et0/2", {"priority": 255}
        ),
        LACP_NEIGHBOR,
    ),
    (
        "vlan_membership",
        lambda ev: intent.check_vlan_membership(ev, IOS, "Po1", 10, "untagged"),
        switchport_show("Port-channel1"),
    ),
    (
        "vlan_membership trunk",
        lambda ev: intent.check_vlan_membership(ev, IOS, "Po2", 10, "tagged"),
        TRUNK,
    ),
    (
        "stp_bridge",
        lambda ev: intent.check_stp_bridge(ev, IOS, "vlan10", {"root_bridge": True}),
        stp_detail("vlan10"),
    ),
    (
        "stp_mode",
        lambda ev: intent.check_stp_mode(ev, IOS, "vlan10", "rstp"),
        STP_SUMMARY,
    ),
    (
        "stp_mode VLAN",
        lambda ev: intent.check_stp_mode(ev, IOS, "vlan10", "rstp"),
        vlan_show(10),
    ),
    (
        "host_entry",
        lambda ev: intent.check_host_entry(ev, IOS, "vlan10", HOST, "Port-channel1"),
        mac_show(HOST),
    ),
]


@pytest.mark.parametrize(("check", "command"), [(n, c) for n, _, c in CHECKS])
def test_recorded_replies_pass(check: str, command: str) -> None:
    evaluate = next(e for n, e, _ in CHECKS if n == check)
    assert evaluate(STATE).verdict == "pass", command


@pytest.mark.parametrize(
    "kind", ["empty", "invalid input", "cut short", "another command"]
)
@pytest.mark.parametrize(("check", "command"), [(n, c) for n, _, c in CHECKS])
def test_an_unexpected_reply_is_error(check: str, command: str, kind: str) -> None:
    evaluate = next(e for n, e, _ in CHECKS if n == check)
    first = REPLIES[command].splitlines()[0]
    output = {
        "empty": "",
        "invalid input": "              ^\n% Invalid input detected at '^' marker.",
        # The first line, broken off in its middle.
        "cut short": first[: len(first) // 2],
        "another command": PING_VRF if command == VERSION else VERSION_TEXT,
    }[kind]
    result = evaluate(evidence(**{command: output}))
    assert result.verdict == "error", (check, kind, result)


def test_version_and_ping_without_their_closing_line_are_error() -> None:
    version = evidence(**{VERSION: VERSION_TEXT.rpartition("\n")[0]})
    assert check_version(version, "17.18.2").verdict == "error"
    command = ping_command("172.30.160.1", 3, vrf="clab-mgmt")
    ping = evidence(**{command: PING_VRF.rpartition("\n")[0]})
    result = intent.check_ping(
        ping, IOS, "172.30.160.1", 3, None, {"received": 3}, vrf="clab-mgmt"
    )
    assert result.reason == "the ping reply gives no row"


def test_log_marker_sends_the_text_to_the_log() -> None:
    client = MagicMock()
    client.run.side_effect = lambda device, command, **_: MagicMock(
        command_results=[DeviceCommandResult(device, command, "")]
    )
    assert log_marker(client, "dist1", "networka baseline start") is None
    client.run.assert_called_once_with("dist1", "send log networka baseline start")
    for text in ("why?", "7 levels", "line\nbreak"):
        with pytest.raises(ValueError, match="printable ASCII"):
            log_command(text)
