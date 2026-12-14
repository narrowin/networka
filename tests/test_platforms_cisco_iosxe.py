"""Tests for the Cisco IOS XE intent checks on recorded IOL replies.

The replies are in `ios_replies`, each recorded on IOL-L2 17.18.2.
"""

from collections.abc import Callable
from unittest.mock import MagicMock

import pytest
from ios_replies import (
    ETHERCHANNEL_TEXT,
    HOST,
    INTERFACE_ET02,
    INTERFACE_NO_CARRIER,
    INTERFACE_SHUTDOWN,
    INTERFACE_SUSPENDED,
    INTERFACE_SVI,
    INTERFACE_SVI_DOWN,
    INTERFACE_UP,
    LACP_INTERNAL_SHUT,
    LACP_NEIGHBOR_SHUT,
    LACP_NEIGHBOR_TEXT,
    MAC_FOUND,
    MAC_HEADER,
    MAC_IN_VLAN_20,
    OSPF_NEIGHBOR_TEXT,
    PING_VRF,
    REPLIES,
    STANDBY_ACTIVE,
    STANDBY_INIT,
    STP_ALTERNATE,
    STP_GUARDS,
    STP_MST,
    STP_NO_INSTANCE,
    STP_NOT_ROOT,
    STP_PVST,
    STP_ROOT,
    STP_ROOT_GUARD,
    STP_SUMMARY_MST,
    STP_SUMMARY_NO_VLAN10,
    STP_SUMMARY_TEXT,
    SWITCHPORT_TRUNK,
    SWITCHPORT_TRUNK_ET,
    SWITCHPORT_VOICE,
    TRUNK_BLOCKED,
    TRUNK_NOT_ACTIVE,
    TRUNK_TEXT,
    VERSION_TEXT,
    VLAN_10,
    VLAN_10_NO_STP,
)

from network_toolkit import intent
from network_toolkit.api.run import DeviceCommandResult
from network_toolkit.platforms.cisco_iosxe.intent import (
    ETHERCHANNEL,
    LACP_INTERNAL,
    LACP_NEIGHBOR,
    NTC_TEMPLATES,
    OSPF_NEIGHBOR,
    OSPF_PROCESS,
    STP_SUMMARY,
    TRUNK,
    VERSION,
    check_version,
    interface_show,
    log_command,
    log_marker,
    mac_show,
    ping_command,
    standby_show,
    stp_detail,
    switchport_show,
    template,
    template_rows,
    vlan_show,
)

IOS = "cisco_iosxe"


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


@pytest.mark.parametrize(
    ("reply", "up"), [(INTERFACE_SVI, True), (INTERFACE_SVI_DOWN, False)]
)
def test_interface_up_of_an_svi_follows_its_line_protocol(reply: str, up: bool) -> None:
    state = evidence(**{interface_show("Vlan10"): reply})
    result = intent.check_interface_up(state, IOS, "Vlan10", expected=up)
    assert (result.observed, result.verdict) == (up, "pass")


def test_interface_up_of_another_interface_is_error() -> None:
    state = evidence(**{interface_show("Ethernet0/1"): INTERFACE_ET02})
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
    # iol-rare r1: VLAN 30 is allowed but not created, VLAN 40 is suspended;
    # neither is in the allowed and active list.
    trunk = switchport_show("Et0/2")
    active = evidence(**{trunk: SWITCHPORT_TRUNK_ET, TRUNK: TRUNK_NOT_ACTIVE})
    assert membership(active, "Et0/2", 10).observed == "tagged"
    assert membership(active, "Et0/2", 30).observed == "absent"
    assert membership(active, "Et0/2", 40).observed == "absent"
    # iol-rare r2: spanning tree blocks Et0/2, yet VLAN 10 is allowed and active.
    blocked = evidence(**{trunk: SWITCHPORT_TRUNK_ET, TRUNK: TRUNK_BLOCKED})
    assert membership(blocked, "Et0/2", 10).observed == "tagged"
    member = membership(STATE, "Ethernet0/1", 10)
    assert member.reason == (
        "Ethernet0/1 is a member of Port-channel1; check the port-channel"
    )
    # iol-rare r3: an access port in VLAN 10 with voice VLAN 20.
    voice = evidence(**{switchport_show("Et0/3"): SWITCHPORT_VOICE})
    phone = membership(voice, "Et0/3", 10)
    assert phone.reason == "Ethernet0/3 has voice VLAN 20, which is not supported"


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


NO_GUARD = {"bpdu_guard": False, "root_guard": False, "loop_guard": False}


@pytest.mark.parametrize(
    ("reply", "port", "expected"),
    [
        # CVD acc1: the host port has PortFast and BPDU guard.
        (STP_GUARDS, "Et1/1", NO_GUARD | {"edge": True, "bpdu_guard": True}),
        # CVD acc1: the uplinks have loop guard.
        (STP_GUARDS, "Po1", NO_GUARD | {"role": "root", "loop_guard": True}),
        (STP_GUARDS, "Po2", NO_GUARD | {"loop_guard": True}),
        # CVD dist1: the downlink has root guard.
        (STP_ROOT_GUARD, "Po1", NO_GUARD | {"root_guard": True}),
        # iol-probe sw1: a PortFast port without a guard prints no guard line.
        (STP_ROOT, "Po1", NO_GUARD | {"edge": True}),
    ],
)
def test_bridge_port_guards(reply: str, port: str, expected: dict) -> None:
    state = evidence(**{stp_detail("vlan10"): reply})
    result = intent.check_bridge_port(state, IOS, "vlan10", port, expected)
    assert (result.observed, result.verdict) == (expected, "pass")


def test_a_guard_line_without_its_port_end_is_error() -> None:
    # Cut after the guard line, before the port's `BPDU: sent` line.
    reply = (
        STP_GUARDS.partition("   Bpdu guard is enabled")[0] + "   Bpdu guard is enabled"
    )
    state = evidence(**{stp_detail("vlan10"): reply})
    result = intent.check_bridge_port(
        state, IOS, "vlan10", "Et1/1", {"bpdu_guard": True}
    )
    assert result.reason == (
        "the spanning-tree reply ends before Ethernet1/1's BPDU: sent line"
    )


@pytest.mark.parametrize(
    ("command", "reply", "expected"),
    [
        (
            standby_show("Vlan10", 10),
            STANDBY_ACTIVE,
            {"state": "active", "address": "10.77.10.1", "priority": 150},
        ),
        (
            standby_show("Vlan20", 20),
            None,
            {"state": "standby", "address": "10.77.20.1", "priority": 100},
        ),
        # `Init (interface down)` right after boot.
        (standby_show("Vlan10", 10), STANDBY_INIT, {"state": "other", "priority": 150}),
    ],
)
def test_gateway_group(command: str, reply: str | None, expected: dict) -> None:
    state = STATE if reply is None else evidence(**{command: reply})
    interface, group = command.split()[2:]
    result = intent.check_gateway_group(state, IOS, interface, int(group), expected)
    assert (result.observed, result.verdict) == (expected, "pass")


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        # IOS answers a group the SVI does not have with nothing.
        ("", "the show_standby reply is empty"),
        (
            STANDBY_ACTIVE.replace("Group 10", "Group 11"),
            "the show standby reply is for Vlan10 group 11, not Vlan10 group 10",
        ),
        # Cut before the group name line, which follows the priority.
        (
            STANDBY_ACTIVE.partition("  Group name")[0],
            "the show standby reply of Vlan10 group 10 ends before its group name",
        ),
        (
            STANDBY_ACTIVE + "\n" + STANDBY_ACTIVE,
            "expected one HSRP group 10 on Vlan10, found 2",
        ),
    ],
)
def test_a_gateway_group_reply_that_does_not_decide_is_error(
    reply: str, reason: str
) -> None:
    state = evidence(**{standby_show("Vlan10", 10): reply})
    result = intent.check_gateway_group(state, IOS, "Vlan10", 10, {"state": "active"})
    assert (result.verdict, result.reason) == ("error", reason)


def test_a_gateway_group_on_a_switch_without_the_interface_is_error() -> None:
    # CVD core1 has no Vlan10: IOS refuses the command.
    command = standby_show("Vlan10", 10)
    refused = f"Command failed on core1: {command}: ^\n% Invalid input detected at '^' marker."
    state = {command: {"command": command, "output": None, "error": refused}}
    result = intent.check_gateway_group(state, IOS, "Vlan10", 10, {"state": "active"})
    assert (result.verdict, result.reason) == ("error", refused)


@pytest.mark.parametrize(
    ("call", "message"),
    [
        (
            lambda: intent.check_gateway_group(
                STATE, IOS, "Vlan10", 10, {"state": "master"}
            ),
            r"gateway_group: expected\.state: Input should be 'active', 'standby' or 'other'",
        ),
        (
            lambda: intent.check_routing_neighbour(
                STATE, IOS, "ospf", "10.77.254.1", {"state": "up"}
            ),
            r"routing_neighbour: expected\.state: Input should be 'down', 'attempt'",
        ),
        (
            lambda: intent.check_vlan_membership(
                STATE, IOS, "Ethernet0/1", 10, "trunk"
            ),
            "vlan_membership: expected: Input should be 'tagged', 'untagged' or 'absent'",
        ),
    ],
)
def test_a_direct_check_call_refuses_an_expected_value_an_intent_file_refuses(
    call: Callable[[], object], message: str
) -> None:
    with pytest.raises(intent.IntentError, match=message):
        call()


def test_routing_neighbour() -> None:
    full = {"up": True, "state": "full", "interface": "Ethernet1/1"}
    result = intent.check_routing_neighbour(STATE, IOS, "ospf", "10.77.254.1", full)
    assert (result.observed, result.verdict) == (full, "pass")
    # The process line proves OSPF runs, so an unlisted neighbour is null.
    absent = intent.check_routing_neighbour(
        STATE, IOS, "ospf", "10.77.254.9", {"up": True}
    )
    assert (absent.observed, absent.verdict) == (None, "fail")
    # expected null states that the neighbour is gone.
    gone = intent.check_routing_neighbour(STATE, IOS, "ospf", "10.77.254.9", None)
    assert (gone.observed, gone.verdict) == (None, "pass")
    listed = intent.check_routing_neighbour(STATE, IOS, "ospf", "10.77.254.1", None)
    assert (listed.observed, listed.verdict) == (full, "fail")
    # 2WAY between two routers that are neither DR nor BDR is as far as they go.
    drother = OSPF_NEIGHBOR_TEXT.replace("FULL/  -       ", "2WAY/DROTHER    ", 1)
    two_way = intent.check_routing_neighbour(
        evidence(**{OSPF_NEIGHBOR: drother}),
        IOS,
        "ospf",
        "10.77.254.3",
        {"up": True, "state": "2way"},
    )
    assert two_way.verdict == "pass"


@pytest.mark.parametrize(
    ("changed", "reason"),
    [
        # CVD acc1 runs no OSPF: IOS answers both commands with nothing.
        (
            {OSPF_PROCESS: "", OSPF_NEIGHBOR: ""},
            "the show ip ospf reply names no OSPF process",
        ),
        # OSPF runs, but the table is empty, as a lost reply would be.
        ({OSPF_NEIGHBOR: ""}, "the show_ip_ospf_neighbor reply is empty"),
        # The ntc template skips a line it does not know; the guard does not.
        (
            {
                OSPF_NEIGHBOR: OSPF_NEIGHBOR_TEXT
                + "\n*Dec 11 14:00:00.000: %OSPF-5-ADJCHG"
            },
            "the show ip ospf neighbor reply has lines that are not neighbour rows",
        ),
        (
            {
                OSPF_NEIGHBOR: OSPF_NEIGHBOR_TEXT.replace(
                    "00:00:02    10.77.255.5", "00:00:0"
                )
            },
            "the show ip ospf neighbor reply has lines that are not neighbour rows",
        ),
        (
            {OSPF_NEIGHBOR: OSPF_NEIGHBOR_TEXT.partition("\n")[2]},
            "the show ip ospf neighbor reply has lines that are not neighbour rows",
        ),
        (
            {OSPF_NEIGHBOR: OSPF_NEIGHBOR_TEXT.replace("10.77.254.1 ", "10.77.254.3 ")},
            "expected one OSPF neighbour row of 10.77.254.3, found 2",
        ),
    ],
)
def test_a_routing_neighbour_reply_that_does_not_decide_is_error(
    changed: dict, reason: str
) -> None:
    result = intent.check_routing_neighbour(
        evidence(**changed), IOS, "ospf", "10.77.254.3", {"up": True}
    )
    assert (result.verdict, result.reason) == ("error", reason)


def test_stp_mode() -> None:
    assert intent.check_stp_mode(STATE, IOS, "vlan10", "rstp").verdict == "pass"
    # iol-rare r3: `no spanning-tree vlan 10`, and VLAN 10 exists.
    off = evidence(
        **{STP_SUMMARY: STP_SUMMARY_NO_VLAN10, vlan_show(10): VLAN_10_NO_STP}
    )
    result = intent.check_stp_mode(off, IOS, "vlan10", "rstp")
    assert (result.observed, result.verdict) == ("none", "fail")
    # iol-rare r4: MST mode; every VLAN is in an instance.
    mst = intent.check_stp_mode(
        evidence(**{STP_SUMMARY: STP_SUMMARY_MST}), IOS, "vlan10", "mstp"
    )
    assert (mst.observed, mst.verdict) == ("mstp", "pass")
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


def test_host_entry_in_another_vlan_is_error() -> None:
    # iol-rare r3: a static entry for the host in VLAN 20 only.
    state = evidence(**{mac_show(HOST): MAC_IN_VLAN_20})
    result = intent.check_host_entry(state, IOS, "vlan10", HOST, None)
    assert (result.verdict, result.reason) == (
        "error",
        f"the MAC table entry for {HOST} is in VLAN 20, not VLAN 10",
    )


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
    (
        "bridge_port guards",
        lambda ev: intent.check_bridge_port(ev, IOS, "vlan10", "Po1", NO_GUARD),
        stp_detail("vlan10"),
    ),
    (
        "gateway_group",
        lambda ev: intent.check_gateway_group(
            ev, IOS, "Vlan10", 10, {"state": "active", "address": "10.77.10.1"}
        ),
        standby_show("Vlan10", 10),
    ),
    (
        "routing_neighbour",
        lambda ev: intent.check_routing_neighbour(
            ev, IOS, "ospf", "10.77.254.1", {"up": True}
        ),
        OSPF_NEIGHBOR,
    ),
    (
        "routing_neighbour process",
        lambda ev: intent.check_routing_neighbour(
            ev, IOS, "ospf", "10.77.254.1", {"up": True}
        ),
        OSPF_PROCESS,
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
    assert result.reason == "the ping reply ends before its success line"


def without(text: str, line: str) -> str:
    """`text` with the one line that starts with `line` deleted."""
    lines = text.splitlines()
    found = [n for n, each in enumerate(lines) if each.startswith(line)]
    assert len(found) == 1, (line, found)
    del lines[found[0]]
    return "\n".join(lines)


def test_ntc_templates_load_by_file_name_from_the_package() -> None:
    for name in NTC_TEMPLATES:
        assert template(name).startswith("Value "), name
    row = template_rows("cisco_ios_show_version", VERSION_TEXT)[0]
    assert (row["VERSION"], row["HOSTNAME"]) == ("17.18.2", "sw1")


def test_a_version_reply_without_its_first_line_is_error() -> None:
    # The ntc template has no required value: without the first line it
    # still reads hostname and register, with version ''.
    state = evidence(**{VERSION: VERSION_TEXT.partition("\n")[2]})
    result = check_version(state, "17.18.2")
    assert (result.verdict, result.reason) == (
        "error",
        "the show version reply lacks the version, hostname or configuration register",
    )


def test_an_interface_status_networka_does_not_know_is_error() -> None:
    # The ntc template reads any status; `is reset` must not mean no carrier.
    reply = INTERFACE_UP.replace("is up, line", "is reset, line", 1)
    state = evidence(**{interface_show("Ethernet0/1"): reply})
    result = intent.check_interface_up(state, IOS, "Ethernet0/1", expected=False)
    assert result.reason == (
        "Ethernet0/1 is reset, line protocol is up (connected), "
        "which does not tell carrier"
    )


def test_a_ping_whose_success_line_counts_fewer_pings_is_error() -> None:
    # A ping cut short: ntc's template has no total and would read 0 received.
    command = ping_command("172.30.160.1", 3, vrf="clab-mgmt")
    reply = PING_VRF.replace("100 percent (3/3)", "0 percent (0/1)")
    result = intent.check_ping(
        evidence(**{command: reply}),
        IOS,
        "172.30.160.1",
        3,
        None,
        {"reachable": True},
        vrf="clab-mgmt",
    )
    assert result.reason == "the ping sent 3/1 pings, not 3"


def test_an_etherchannel_reply_without_a_counted_group_is_error() -> None:
    # Cut at the line boundary before group 2; the reply counts 2 groups.
    state = evidence(**{ETHERCHANNEL: ETHERCHANNEL_TEXT.rpartition("\n")[0]})
    result = intent.check_bond_members(
        state, IOS, "Po1", ["Ethernet0/1", "Ethernet0/2"]
    )
    assert result.reason == (
        "the show etherchannel summary reply lists 1 channel groups, but counts 2"
    )


def test_an_etherchannel_member_cut_in_its_token_is_error() -> None:
    state = evidence(**{ETHERCHANNEL: ETHERCHANNEL_TEXT[:-2]})
    result = intent.check_bond_members(state, IOS, "Po1", ["Ethernet0/1"])
    assert result.reason == (
        "the show_etherchannel_summary reply has a line its template does not know: "
        "2      Po2(SU)         LACP        Et0/3(P)        Et1/0("
    )


def test_a_wrapped_member_line_belongs_to_the_group_above() -> None:
    wrapped = ETHERCHANNEL_TEXT.replace(
        "Et0/2(P)\n", "Et0/2(P)\n                                   Et1/1(P)\n"
    )
    result = intent.check_bond_members(
        evidence(**{ETHERCHANNEL: wrapped}),
        IOS,
        "Po1",
        ["Ethernet0/1", "Ethernet0/2", "Ethernet1/1"],
    )
    assert result.verdict == "pass"
    first = wrapped.index("1      Po1")
    orphan = wrapped[:first] + "             Et1/2(P)\n" + wrapped[first:]
    lost = intent.check_bond_members(
        evidence(**{ETHERCHANNEL: orphan}), IOS, "Po1", ["Ethernet0/1"]
    )
    assert lost.reason == (
        "the show etherchannel summary reply has members before any group"
    )


def test_a_member_the_neighbor_table_omits_is_error() -> None:
    # Cut before Et0/2's row: Et0/1 keeps its zero row, Et0/2 has none.
    state = evidence(**{LACP_NEIGHBOR: LACP_NEIGHBOR_TEXT.rpartition("\n")[0]})
    scd = {"synchronization": True}
    for member in ("Et0/1", "Et0/2"):
        result = intent.check_lacp_member(state, IOS, "Po1", member, scd)
        assert result.reason == (
            "the LACP neighbor table of channel group 1 omits Ethernet0/2"
        )


def test_native_vlan_tagging_must_be_read_from_one_agreeing_line() -> None:
    port = switchport_show("Port-channel2")
    tagged = SWITCHPORT_TRUNK.replace("tagging: disabled", "tagging: enabled")
    native = intent.check_vlan_membership(
        evidence(**{port: tagged}), IOS, "Po2", 1, "untagged"
    )
    assert (native.observed, native.verdict) == ("tagged", "fail")
    # The upstream ethertype form: an operational line that disagrees.
    disagree = SWITCHPORT_TRUNK.replace(
        "Voice VLAN:", "Operational Native VLAN tagging: enabled\nVoice VLAN:"
    )
    result = intent.check_vlan_membership(
        evidence(**{port: disagree}), IOS, "Po2", 1, "untagged"
    )
    assert result.reason == (
        "Port-channel2 native VLAN tagging is disabled but operationally not"
    )
    lost = without(SWITCHPORT_TRUNK, "Administrative Native VLAN tagging")
    missing = intent.check_vlan_membership(
        evidence(**{port: lost}), IOS, "Po2", 1, "untagged"
    )
    assert missing.reason == (
        "the switchport reply of Port-channel2 has 0 administrative native VLAN "
        "tagging lines, not 1"
    )


@pytest.mark.parametrize(
    "reply",
    [
        # Cut at the line boundary before the forwarding section.
        TRUNK_TEXT.rpartition("\n\nPort")[0],
        # Cut inside the active list: `1,10` reads as `1`.
        TRUNK_TEXT[: TRUNK_TEXT.index("1,10") + 1],
    ],
)
def test_a_trunk_reply_without_the_forwarding_section_is_error(reply: str) -> None:
    result = intent.check_vlan_membership(
        evidence(**{TRUNK: reply}), IOS, "Po2", 10, "tagged"
    )
    assert result.reason == (
        "expected one spanning-tree forwarding VLAN list of Port-channel2, found 0"
    )


def test_a_wrapped_vlan_list_belongs_to_the_port_above() -> None:
    domain = "management domain\nPo2            1,10"
    wrapped = TRUNK_TEXT.replace(
        domain, "management domain\nPo2            1,\n               10"
    )
    result = intent.check_vlan_membership(
        evidence(**{TRUNK: wrapped}), IOS, "Po2", 10, "tagged"
    )
    assert result.verdict == "pass"
    # Without its heading, the allowed list reads as a line of the Mode table.
    lost = without(TRUNK_TEXT, "Port           Vlans allowed on trunk")
    result = intent.check_vlan_membership(
        evidence(**{TRUNK: lost}), IOS, "Po2", 10, "tagged"
    )
    assert result.reason == (
        "the show interfaces trunk reply has a line for Po2 that does not fit "
        "its Mode section"
    )


def test_a_vlan_not_found_reply_for_another_vlan_is_error() -> None:
    other = evidence(
        **{vlan_show(99): "\nVLAN id 98 not found in current VLAN database\n"}
    )
    result = intent.check_host_entry(other, IOS, "vlan99", "02:00:00:00:00:ff", None)
    assert result.reason == "the show vlan id reply is not for VLAN 99"
    listed = evidence(**{vlan_show(99): VLAN_10})
    wrong = intent.check_stp_mode(listed, IOS, "vlan99", "none")
    assert wrong.reason == "the show vlan id reply is not for VLAN 99"


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        # Cut before the total line: the VLAN 10 row lost reads as no instance.
        (
            STP_SUMMARY_TEXT.split("\nVLAN0010")[0],
            "the spanning-tree summary ends before its total line",
        ),
        (
            without(STP_SUMMARY_TEXT, "VLAN0010"),
            "the spanning-tree summary counts 2 VLANs but lists 1",
        ),
    ],
)
def test_a_summary_that_lost_a_vlan_row_is_error(reply: str, reason: str) -> None:
    result = intent.check_stp_mode(
        evidence(**{STP_SUMMARY: reply}), IOS, "vlan10", "rstp"
    )
    assert (result.verdict, result.reason) == ("error", reason)


def test_a_bridge_without_its_root_port_line_is_error() -> None:
    reply = without(STP_NOT_ROOT, "  Root port is")
    result = intent.check_stp_bridge(
        evidence(**{stp_detail("vlan10"): reply}), IOS, "vlan10", {"root_bridge": False}
    )
    assert result.reason == "the spanning-tree reply of vlan10 does not tell the root"


def test_pvst_detail() -> None:
    # iol-rare r5: PVST has no transmit hold-count, which the old template rejected.
    state = evidence(**{stp_detail("vlan10"): STP_PVST})
    bridge = intent.check_stp_bridge(state, IOS, "vlan10", {"root_bridge": True})
    assert (bridge.verdict, bridge.observed) == ("pass", {"root_bridge": True})
    port = intent.check_bridge_port(state, IOS, "vlan10", "Et0/1", {"edge": False})
    assert port.verdict == "pass"


def test_an_alternate_port_does_not_forward() -> None:
    state = evidence(**{stp_detail("vlan10"): STP_ALTERNATE})
    expected = {"forwarding": False, "role": "alternate", "edge": False}
    result = intent.check_bridge_port(state, IOS, "vlan10", "Ethernet0/2", expected)
    assert (result.observed, result.verdict) == (expected, "pass")
    host = intent.check_bridge_port(state, IOS, "vlan10", "Po1", {"edge": True})
    assert host.verdict == "pass"


def test_an_edge_port_whose_block_was_cut_is_error() -> None:
    # Cut inside the portfast port's block, before its portfast line.
    reply = STP_ROOT[: STP_ROOT.index("   The port is in the portfast mode")]
    result = intent.check_bridge_port(
        evidence(**{stp_detail("vlan10"): reply}), IOS, "vlan10", "Po1", {"edge": True}
    )
    assert result.reason == (
        "the spanning-tree reply ends before Port-channel1's BPDU: sent line"
    )


@pytest.mark.parametrize("port", ["Po1", "Po2"])
def test_a_port_block_without_its_bpdu_line_is_error(port: str) -> None:
    # Po1's block lost its `BPDU: sent` line; its portfast line is not Po2's.
    reply = without(STP_ROOT, "   BPDU: sent 1348, received 0")
    result = intent.check_bridge_port(
        evidence(**{stp_detail("vlan10"): reply}), IOS, "vlan10", port, {"edge": False}
    )
    assert result.reason == (
        "the spanning-tree reply starts the next port before Port-channel1's "
        "BPDU: sent line"
    )


def test_a_bpdu_line_outside_a_port_block_is_error() -> None:
    doubled = STP_ROOT.replace(
        "   BPDU: sent 1348, received 0",
        "   BPDU: sent 1348, received 0\n   BPDU: sent 1348, received 0",
    )
    result = intent.check_bridge_port(
        evidence(**{stp_detail("vlan10"): doubled}),
        IOS,
        "vlan10",
        "Po1",
        {"edge": True},
    )
    assert result.reason == (
        "the spanning-tree reply has an edge, guard or BPDU line outside a port's block"
    )


def test_a_detail_reply_without_its_vlan_line_is_error() -> None:
    state = evidence(**{stp_detail("vlan10"): STP_ROOT.partition("\n")[2]})
    bridge = intent.check_stp_bridge(state, IOS, "vlan10", {"root_bridge": True})
    port = intent.check_bridge_port(state, IOS, "vlan10", "Po1", {"edge": True})
    reason = "the spanning-tree reply names no VLAN"
    assert (bridge.reason, port.reason) == (reason, reason)


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (
            STP_NO_INSTANCE.replace("vlan 20", "vlan 10"),
            "VLAN 10 runs no spanning tree",
        ),
        (STP_NO_INSTANCE, "the spanning-tree reply is not for VLAN 10"),
        (
            STP_MST,
            "the switch runs MST; stp_bridge and bridge_port read per-VLAN spanning tree",
        ),
    ],
)
def test_a_vlan_without_its_own_spanning_tree_is_error(reply: str, reason: str) -> None:
    state = evidence(**{stp_detail("vlan10"): reply})
    bridge = intent.check_stp_bridge(state, IOS, "vlan10", {"root_bridge": True})
    port = intent.check_bridge_port(state, IOS, "vlan10", "Et0/1", {"edge": False})
    assert (bridge.reason, port.reason) == (reason, reason)


@pytest.mark.parametrize(
    "reply",
    [
        # Cut after the title: the old template read it as no entry.
        MAC_HEADER.split("\n\n")[0],
        # The reply lost its title line.
        MAC_FOUND.partition("\n")[2],
        # The total counts another number of entries.
        MAC_FOUND.replace("criterion: 1", "criterion: 2"),
    ],
)
def test_a_mac_reply_that_does_not_prove_its_entries_is_error(reply: str) -> None:
    state = evidence(**{mac_show(HOST): reply})
    result = intent.check_host_entry(state, IOS, "vlan10", HOST, None)
    assert result.verdict == "error", result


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


@pytest.mark.parametrize(
    ("check", "params", "expected", "problem"),
    [
        (
            "gateway_group",
            {"interface": "Vlan10", "group": 4096},
            {"state": "active"},
            r"params\.group: Input should be less than or equal to 4095",
        ),
        (
            "gateway_group",
            {"interface": "Vlan10", "group": 10},
            {"state": "master"},
            r"expected\.state: Input should be 'active', 'standby' or 'other'",
        ),
        (
            "routing_neighbour",
            {"protocol": "bgp", "neighbour": "10.0.0.1"},
            {"up": True},
            r"params\.protocol: Input should be 'ospf'",
        ),
        (
            "routing_neighbour",
            {"protocol": "ospf", "neighbour": "dist1"},
            {"up": True},
            r"params\.neighbour: .*must be an IPv4 router ID",
        ),
        (
            "routing_neighbour",
            {"protocol": "ospf", "neighbour": "10.0.0.1"},
            {"state": "FULL"},
            r"expected\.state: Input should be 'down', 'attempt'",
        ),
        (
            "routing_neighbour",
            {"protocol": "ospf", "neighbour": "10.0.0.1"},
            {},
            "expected: select at least one of up, state, interface",
        ),
    ],
)
def test_gateway_and_routing_items_are_validated(
    check: str, params: dict, expected: object, problem: str
) -> None:
    item = intent.IntentItem("dist1", check, expected, params, where="item 1")
    with pytest.raises(intent.IntentError, match=problem):
        intent.validate(item)
