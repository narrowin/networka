"""Tests for the Cisco IOS XE intent checks on recorded IOL replies.

The replies are in `ios_replies`. A reply marked "edited" was changed by
hand from a recorded one to show a state that was not recorded.
"""

from unittest.mock import MagicMock

import pytest
from ios_replies import (
    HOST,
    INTERFACE_NO_CARRIER,
    INTERFACE_SHUTDOWN,
    INTERFACE_SUSPENDED,
    INTERFACE_UP,
    LACP_INTERNAL_SHUT,
    LACP_NEIGHBOR_SHUT,
    MAC_FOUND,
    PING_VRF,
    REPLIES,
    STP_NOT_ROOT,
    STP_SUMMARY_TEXT,
    SWITCHPORT_ACCESS,
    TRUNK_TEXT,
    VERSION_TEXT,
)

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


def test_host_entry_in_another_vlan_is_error() -> None:
    # Edited: the host learned in VLAN 20 only.
    moved = MAC_FOUND.replace("  10    0200.0000.0001", "  20    0200.0000.0001")
    state = evidence(**{mac_show(HOST): moved})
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
