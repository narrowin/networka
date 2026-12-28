"""Tests for the vendor-neutral intent checks and the Linux bonding normalizer."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from ios_replies import REPLIES as IOS_REPLIES
from typer.testing import CliRunner

from network_toolkit import intent, intent_compare, intent_wait
from network_toolkit.api.run import DeviceCommandResult
from network_toolkit.cli import app
from network_toolkit.config import DeviceConfig, NetworkConfig
from network_toolkit.exceptions import NetworkToolkitError
from network_toolkit.platforms.linux.intent import (
    bond_link,
    bond_slaves,
    check_bond_member,
)
from network_toolkit.platforms.linux.intent import ping_command as lx_ping_command
from network_toolkit.platforms.mikrotik_routeros import intent as ros


def _bond_evidence(mode: str, info: dict | None, members: list) -> dict:
    """Replies of `ip -j -d link show` for bond0 and its members.

    The values are from iproute2 6.15 JSON read on two 802.3ad bonds over veth
    pairs, cut down to the fields the normalizers read.
    """
    data = {"mode": mode} | ({} if info is None else {"ad_info": info})
    bond = [{"ifname": "bond0", "linkinfo": {"info_kind": "bond", "info_data": data}}]
    rows = [
        {
            "ifname": name,
            "master": "bond0",
            "linkinfo": {
                "info_slave_kind": "bond",
                "info_slave_data": {"mii_status": mii}
                | (
                    {}
                    if aggregator is None
                    else {
                        "ad_aggregator_id": aggregator,
                        "ad_actor_oper_port_state": actor,
                        "ad_partner_oper_port_state": partner,
                    }
                ),
            },
        }
        for name, mii, aggregator, actor, partner in members
    ]
    return {
        command: {"command": command, "output": json.dumps(value), "error": None}
        for command, value in ((bond_link("bond0"), bond), (bond_slaves("bond0"), rows))
    }


# eth2 of a bond whose peer set eth2 down.
EVIDENCE = _bond_evidence(
    "802.3ad",
    {"aggregator": 1, "partner_mac": "BE:37:7E:E0:AD:FE"},
    [("eth1", "UP", 1, 63, 63), ("eth2", "DOWN", 1, 15, 55)],
)


def test_platform_lookup_names_supported_platforms() -> None:
    with pytest.raises(
        NetworkToolkitError,
        match="supported: cisco_iosxe, cumulus_linux, linux, mikrotik_routeros",
    ):
        intent.platform("cisco_ios")


def test_linux_lacp_member_and_partner_system() -> None:
    scd = {"synchronization": True, "collecting": True, "distributing": True}
    result = intent.check_lacp_member(EVIDENCE, "linux", "bond0", "eth2", scd)
    assert result.verdict == "fail"
    assert result.observed["partner"] == {
        "synchronization": False,
        "collecting": True,
        "distributing": True,
    }
    system = {"mac": "be:37:7e:e0:ad:fe"}
    assert intent.check_lacp_partner_system(
        EVIDENCE, "linux", "bond0", "eth2", system
    ).verdict == ("pass")
    with pytest.raises(
        intent.IntentError,
        match=r"Unknown field expected\.priority\. Allowed fields: mac\.",
    ):
        intent.check_lacp_partner_system(
            EVIDENCE, "linux", "bond0", "eth2", {"priority": 65535}
        )


def test_linux_bond_member() -> None:
    expected = {"carrier": True, "eligible": True}
    result = check_bond_member(EVIDENCE, "bond0", "eth2", expected)
    assert result.observed == {"carrier": False, "eligible": False}
    assert check_bond_member(EVIDENCE, "bond0", "eth1", expected).verdict == "pass"
    missing = check_bond_member(EVIDENCE, "bond0", "eth3", expected)
    assert missing.reason == "expected one member row for eth3, found 0"


INTENT = """
- name: p1 MLAG primary
  device: r1
  check: mlag
  params: {bridge: bridge}
  expected: {connected: true, role: primary}
- device: r1
  check: lacp_member
  params: {bond: client2, member: ether4}
  expected: {synchronization: true, collecting: true, distributing: true}
- device: r1
  check: stp_bridge
  params: {bridge: bridge}
  expected: {root_bridge: true}
- device: r1
  check: version
  expected: 7.26beta7
"""


def _routeros_client(overrides: dict[str, str] | None = None) -> MagicMock:
    replies = {
        ros.bridge_monitor(
            "bridge"
        ): '{".id":"*A","mlag-state":"connected","mlag-active-role":"primary","root-bridge":true}',
        ros.bridge_print("bridge"): '[{".id":"*A","name":"bridge"}]',
        ros.PORT_STATS: "[]",
        ros.bond_monitor("client2"): (
            '[{"port":"ether4","flags":"ATGSCD--","partner-sys-id":"02:00:00:11:00:12",'
            '"partner-sys-priority":65535,"partner-flags":"ATGSCD--","partner":true}]'
        ),
        ros.RESOURCE: '{"version":"7.26beta7 (testing)"}',
        **(overrides or {}),
    }
    client = MagicMock()
    client.config = NetworkConfig(
        devices={"r1": DeviceConfig(host="192.0.2.1", device_type="mikrotik_routeros")}
    )
    client.run.side_effect = lambda device, command, **_: MagicMock(
        command_results=[
            DeviceCommandResult(
                device, command, "\n".join(replies[c] for c in command.split(";"))
            )
        ]
    )
    return client


def test_run_intent_saves_evidence_that_replays_to_the_same_results(
    tmp_path: Path,
) -> None:
    source = tmp_path / "intent.yaml"
    source.write_text(INTENT)
    items = intent.load_intent(source)
    live = intent.run_intent(_routeros_client(), items, tmp_path / "out")
    replayed, differs = intent.replay_directory(tmp_path / "out")
    assert live.verdict == "pass"
    assert differs == []
    assert [r for _, r in live.results] == [r for _, r in replayed.results]
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == [
        "evidence.json",
        "intent.yaml",
        "results.json",
    ]
    evidence = json.loads((tmp_path / "out" / "evidence.json").read_text())
    readings = evidence["devices"]["r1"]["readings"]
    assert [r["reader"] for r in readings] == [
        "read_bridge",
        "read_bond",
        "read_version",
    ]
    results = json.loads((tmp_path / "out" / "results.json").read_text())
    assert results["verdict"] == "pass"
    assert results["items"][0]["name"] == "p1 MLAG primary"
    result = CliRunner().invoke(app, ["intent", "replay", str(tmp_path / "out")])
    assert result.exit_code == 0
    assert "Intent verdict: pass" in result.output


def test_load_intent_names_file_and_item(tmp_path: Path) -> None:
    source = tmp_path / "bad.yaml"
    source.write_text("- {device: r1, check: mlg, params: {}, expected: 1}\n")
    with pytest.raises(
        intent.IntentError, match=r"bad.yaml item 1: unknown check 'mlg'"
    ):
        intent.load_intent(source)
    source.write_text(
        "- {device: r1, check: bond_member, params: {bond: b, member: m}, expected: {carrier: true}}\n"
    )
    with pytest.raises(
        intent.IntentError,
        match=r"bad\.yaml item 1: r1: mikrotik_routeros does not support 'bond_member'",
    ):
        intent.run_intent(_routeros_client(), intent.load_intent(source))
    for line, message in (
        (
            "check: host_entry, params: {bridge: bridge, mac: 1}, expected: x",
            r"params\.mac: .*quote it",
        ),
        (
            "check: mlag, params: {bridge: 'br;x'}, expected: {connected: true}",
            r"params\.bridge: String should match pattern",
        ),
        (
            "check: mlag, params: {bridge: b}, expected: {connected: 1}",
            r"expected\.connected: Input should be a valid boolean",
        ),
    ):
        source.write_text(f"- {{device: r1, {line}}}\n")
        with pytest.raises(intent.IntentError, match=message):
            intent.load_intent(source)


def test_replay_of_malformed_evidence_is_error_and_exit_2(tmp_path: Path) -> None:
    (tmp_path / "intent.yaml").write_text(INTENT)
    evidence = {
        "format": intent.EVIDENCE_FORMAT,
        "devices": {"r1": {"device_type": "mikrotik_routeros", "readings": None}},
    }
    (tmp_path / "evidence.json").write_text(json.dumps(evidence))
    report = intent.replay_intent(
        intent.load_intent(tmp_path / "intent.yaml"), evidence
    )
    assert report.verdict == "error"
    assert intent.same(True, True) and not intent.same(True, 1)
    assert not intent.same({"a": [False]}, {"a": [0]})
    result = CliRunner().invoke(app, ["intent", "replay", str(tmp_path / "missing")])
    assert result.exit_code == 2
    assert "Traceback" not in result.output


PING_TEXT = """PING 10.0.0.1 (10.0.0.1) 56(84) bytes of data.
64 bytes from 10.0.0.1: icmp_seq=1 ttl=64 time=0.051 ms
64 bytes from 10.0.0.1: icmp_seq=3 ttl=64 time=0.058 ms

--- 10.0.0.1 ping statistics ---
3 packets transmitted, 2 received, 33.3333% packet loss, time 2042ms
rtt min/avg/max/mdev = 0.051/0.054/0.058/0.003 ms
"""


def test_linux_ping() -> None:
    command = lx_ping_command("10.0.0.1", 3)
    evidence = {command: {"command": command, "output": PING_TEXT, "error": None}}
    result = intent.check_ping(
        evidence, "linux", "10.0.0.1", 3, None, {"reachable": True}
    )
    assert (result.observed, result.verdict) == ({"reachable": False}, "fail")
    other = lx_ping_command("10.0.0.2", 3)
    wrong = {other: {"command": other, "output": PING_TEXT, "error": None}}
    assert intent.check_ping(
        wrong, "linux", "10.0.0.2", 3, None, {"received": 2}
    ).verdict == ("error")


def test_linux_bond_members() -> None:
    result = intent.check_bond_members(EVIDENCE, "linux", "bond0", ["eth1"])
    assert (result.observed, result.verdict) == (["eth1", "eth2"], "fail")
    other = json.loads(EVIDENCE[bond_slaves("bond0")]["output"])
    other[0]["master"] = "bond1"
    wrong = EVIDENCE | {
        bond_slaves("bond0"): EVIDENCE[bond_slaves("bond0")]
        | {"output": json.dumps(other)}
    }
    assert intent.check_bond_members(wrong, "linux", "bond0", []).reason == (
        "a member row does not name its port and master bond0"
    )


def test_linux_partner_gone_and_not_lacp() -> None:
    # The peer's bond0 was deleted: eth1 left the active aggregator 1.
    gone = _bond_evidence(
        "802.3ad",
        {"aggregator": 1, "partner_mac": "00:00:00:00:00:00"},
        [("eth1", "UP", 2, 71, 0), ("eth2", "UP", 1, 79, 0)],
    )
    scd = {"synchronization": True}
    result = intent.check_lacp_member(gone, "linux", "bond0", "eth2", scd)
    assert (result.verdict, result.observed["partner"]) == (
        "fail",
        {"synchronization": False},
    )
    mac = {"mac": "be:37:7e:e0:ad:fe"}
    assert intent.check_lacp_partner_system(
        gone, "linux", "bond0", "eth2", mac
    ).observed == {"mac": "00:00:00:00:00:00"}
    outside = intent.check_lacp_partner_system(gone, "linux", "bond0", "eth1", mac)
    assert (outside.verdict, outside.reason) == (
        "error",
        "bond0 member eth1 partner has no mac",
    )
    backup = _bond_evidence("active-backup", None, [("eth1", "UP", None, 0, 0)])
    assert intent.check_lacp_member(backup, "linux", "bond0", "eth1", scd).reason == (
        "bond0 is not an 802.3ad (LACP) bond"
    )
    assert intent.check_bond_members(backup, "linux", "bond0", ["eth1"]).verdict == (
        "pass"
    )


IOS_INTENT = """
- name: dist1 runs 17.18.2
  device: sw1
  check: version
  expected: 17.18.2
- device: sw1
  check: bond_members
  params: {bond: Port-channel1}
  expected: [Ethernet0/1, Ethernet0/2]
- device: sw1
  check: lacp_member
  params: {bond: Po1, member: Et0/2}
  expected: {synchronization: true, collecting: true, distributing: true}
- device: sw1
  check: lacp_partner_system
  params: {bond: Port-channel1, member: Ethernet0/2}
  expected: {mac: "02:00:00:00:00:01"}
- device: sw1
  check: stp_bridge
  params: {bridge: vlan10}
  expected: {root_bridge: true}
"""


def _ios_client() -> MagicMock:
    """A client that answers with replies of IOL-L2 17.18.2, as the platform tests do."""
    client = MagicMock()
    client.config = NetworkConfig(
        devices={"sw1": DeviceConfig(host="192.0.2.11", device_type="cisco_iosxe")}
    )
    client.run.side_effect = lambda device, command, **_: MagicMock(
        command_results=[DeviceCommandResult(device, command, IOS_REPLIES[command])]
    )
    return client


def test_ios_run_replays_to_the_same_results(tmp_path: Path) -> None:
    source = tmp_path / "intent.yaml"
    source.write_text(IOS_INTENT)
    live = intent.run_intent(
        _ios_client(), intent.load_intent(source), tmp_path / "out"
    )
    replayed, differs = intent.replay_directory(tmp_path / "out")

    assert live.verdict == "pass"
    assert differs == []
    assert [r for _, r in live.results] == [r for _, r in replayed.results]
    evidence = json.loads((tmp_path / "out" / "evidence.json").read_text())
    readings = evidence["devices"]["sw1"]["readings"]
    assert [r["reader"] for r in readings] == [
        "read_version",
        "read_bond",
        "read_bond",
        "read_bond",
        "read_bridge",
    ]
    result = CliRunner().invoke(app, ["intent", "replay", str(tmp_path / "out")])
    assert result.exit_code == 0
    assert "Intent verdict: pass" in result.output


def test_ios_params_are_checked_before_a_device_is_read(tmp_path: Path) -> None:
    source = tmp_path / "intent.yaml"
    for line, message in (
        (
            "check: stp_mode, params: {bridge: bridge}, expected: rstp",
            r"stp_mode: params\.bridge: One VLAN written as vlan<N>, with N from 1 to 4094",
        ),
        (
            "check: bond_members, params: {bond: Ethernet0/1}, expected: []",
            r"bond_members: params\.bond: A port-channel such as Port-channel1 or Po1",
        ),
        (
            "check: mlag, params: {bridge: vlan10}, expected: {connected: true}",
            "cisco_iosxe does not support 'mlag'",
        ),
    ):
        source.write_text(f"- {{device: sw1, {line}}}\n")
        client = _ios_client()
        with pytest.raises(intent.IntentError, match=message):
            intent.run_intent(client, intent.load_intent(source, validate_inputs=False))
        client.run.assert_not_called()


_VERSION = "- {device: r1, check: version, expected: '7.26'}\n"


@pytest.mark.parametrize(
    ("versions", "deadline", "verdict", "completed", "consecutive"),
    [
        (["7.25", "7.26", "7.26"], 3, "fail", 3, 2),
        (["7.25", "7.26"], 3, "error", 2, 1),
        (["7.25", "7.26", "7.26", None], 4, "error", 3, 0),
        (["7.25", None, "7.26", "7.26"], 4, "error", 3, 2),
        (["7.25", "7.26", "7.26", "7.26"], 3.5, "error", 3, 0),
    ],
)
def test_wait_deadline_replays_only_usable_reads(
    tmp_path: Path,
    versions: list[str | None],
    deadline: float,
    verdict: str,
    completed: int,
    consecutive: int,
) -> None:
    source = tmp_path / "intent.yaml"
    source.write_text(_VERSION)
    items = intent.load_intent(source)
    # Use recorded replies and fixed offsets so the deadline never depends on CI speed.
    tries = []
    for index, version in enumerate(versions):
        output = json.dumps({"version": version} if version else {})
        reading = intent.run_intent(_routeros_client({ros.RESOURCE: output}), items)
        tries.append(
            {
                "started_ns": index * 1_000_000_000,
                "done_ns": (index + 1) * 1_000_000_000,
                "evidence": reading.evidence,
            }
        )
    report = intent.replay_intent(
        items,
        {
            "format": intent_wait.FORMAT,
            "policy": {"deadline_s": deadline, "interval_s": 1, "consecutive": 3},
            "finish": "deadline",
            "elapsed_ns": int(max(deadline, len(tries)) * 1_000_000_000),
            "count": len(tries),
            "tries": tries,
        },
    )
    assert report.verdict == verdict
    assert report.wait["completed"] == completed
    assert report.wait["consecutive"] == consecutive
    assert report.wait["last_failed_try"] == 1


def test_wait_restarts_after_failure_and_unreadable_reply(tmp_path: Path) -> None:
    source = tmp_path / "intent.yaml"
    source.write_text(_VERSION)
    client = _routeros_client()
    versions = ["7.26", "7.25", "7.26", "7.26", None, "7.26", "7.26", "7.26"]
    client.run.side_effect = [
        _routeros_client({ros.RESOURCE: json.dumps({"version": v} if v else {})}).run(
            "r1", ros.RESOURCE
        )
        for v in versions
    ]
    folder = tmp_path / "recovered"
    report = intent.run_intent(
        client,
        intent.load_intent(source),
        folder,
        wait=intent_wait.WaitPolicy(10, 0.001, 3),
    )
    assert report.verdict == "pass"
    assert report.wait["consecutive"] == 3
    assert report.wait["tries"] == client.run.call_count == 8
    assert report.wait["last_failed_try"] == 2
    assert report.wait["last_failures"][0]["observed"] == "7.25"
    replayed, differs = intent.replay_directory(folder)
    assert not differs
    assert replayed.wait == report.wait


def test_wait_never_retries_a_rejected_login(tmp_path: Path) -> None:
    source = tmp_path / "intent.yaml"
    source.write_text(INTENT)
    client = _routeros_client()
    client.run.side_effect = None
    client.run.return_value.command_results = [
        DeviceCommandResult("r1", "read", None, "Authentication failed for r1: denied")
    ]
    folder = tmp_path / "denied"
    with patch("network_toolkit.commands.intent.NetworkaClient") as factory:
        factory.return_value.__enter__.return_value = client
        result = CliRunner().invoke(
            app,
            [
                "intent",
                "run",
                str(source),
                "--save",
                str(folder),
                "--until-pass",
                "2",
                "--interval",
                "0.01",
            ],
        )
    client.run.assert_called_once()
    assert result.exit_code == 2
    assert "wait stopped after a rejected login" in result.output
    replayed, differs = intent.replay_directory(folder)
    assert not differs
    assert replayed.evidence["finish"] == "login_rejected"
    assert replayed.verdict == "error"


_BFD_ITEM = """
- name: sessions
  device: r1
  check: property
  params: {menu: /routing/bfd/session, where: {remote-address: 192.0.2.2}, name: state}
  expected: up
"""
_PEER_CONTROL = """  control: peer
- name: peer
  device: r1
  check: mlag
  params: {bridge: bridge}
  expected: {connected: true, role: primary}
"""
_BFD_PLAN = """
tables:
  - device: r1
    item: sessions
    key: [vrf, remote-address]
    add: [{vrf: red, remote-address: 192.0.2.4}]
    remove: [{vrf: red, remote-address: 192.0.2.2}]
    unchanged: [state]
    nondecreasing: [uptime]
"""
_REMOVED = {"vrf": "red", "remote-address": "192.0.2.2", "state": "up"}
_ADDED = {"vrf": "red", "remote-address": "192.0.2.4", "state": "up"}
_RETAINED = {
    "vrf": "red",
    "remote-address": "192.0.2.3",
    "state": "up",
    "uptime": "23:59:59.9",
}


def _save_sessions(
    folder: Path, rows: list[dict], *, peer: str | None = None
) -> intent.IntentReport:
    source = folder.with_suffix(".yaml")
    source.write_text(_BFD_ITEM + (_PEER_CONTROL if peer is not None else ""))
    replies = {ros.menu_print("/routing/bfd/session"): json.dumps(rows)}
    if peer is not None:
        replies[ros.bridge_monitor("bridge")] = peer
    client = _routeros_client(replies)
    return intent.run_intent(client, intent.load_intent(source), folder)


def test_compare_replays_exact_changes_even_when_the_selected_peer_is_gone(
    tmp_path: Path,
) -> None:
    before, after = tmp_path / "before", tmp_path / "after"
    _save_sessions(before, [_REMOVED, _RETAINED])
    _save_sessions(after, [_RETAINED | {"uptime": "1d00:00:00"}, _ADDED])
    plan = tmp_path / "change.yaml"
    plan.write_text(_BFD_PLAN)
    saved = tmp_path / "compared"
    runner = CliRunner()
    result = runner.invoke(
        app,
        [
            "intent",
            "compare",
            str(before),
            str(after),
            "--plan",
            str(plan),
            "--save",
            str(saved),
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    report = json.loads(result.output)
    assert report["before"]["verdict"] == "pass"
    assert report["after"]["verdict"] == "error"
    assert report["verdict"] == "pass"
    table = report["tables"][0]
    assert table["added"] == [{"vrf": "red", "remote-address": "192.0.2.4"}]
    assert table["removed"] == [{"vrf": "red", "remote-address": "192.0.2.2"}]
    before.rename(tmp_path / "old")
    after.rename(tmp_path / "new")
    plan.unlink()
    assert intent_compare.replay(saved) == report
    replay = ["intent", "replay", str(saved)]
    assert runner.invoke(app, replay).exit_code == 0
    (saved / "results.json").write_text("{}")
    assert runner.invoke(app, replay).exit_code == 2


@pytest.mark.parametrize(
    ("rows", "verdict", "reason"),
    [
        ([_RETAINED], "fail", "missing addition"),
        ([_RETAINED, _REMOVED, _ADDED], "fail", "missing removal"),
        ([_ADDED], "fail", "unexpected removal"),
        ([_RETAINED, _ADDED, _ADDED | {"vrf": "blue"}], "fail", "unexpected addition"),
        ([_RETAINED | {"state": "down"}, _ADDED], "fail", "state changed"),
        ([_RETAINED | {"uptime": "23:59:59.89"}, _ADDED], "fail", "uptime changed"),
        (
            [_RETAINED | {"uptime": "unknown"}, _ADDED],
            "error",
            "unrecognized RouterOS uptime",
        ),
        ([_RETAINED | {"uptime": None}, _ADDED], "error", "missing uptime"),
        ([_RETAINED, _ADDED, _ADDED], "error", "duplicate row key"),
        ([_RETAINED, {"vrf": "red"}], "error", "missing or invalid key field"),
    ],
)
def test_compare_checks_all_menu_rows(
    tmp_path: Path, rows: list[dict], verdict: str, reason: str
) -> None:
    before, after = tmp_path / "before", tmp_path / "after"
    _save_sessions(before, [_REMOVED, _RETAINED])
    _save_sessions(after, rows)
    plan = tmp_path / "change.yaml"
    plan.write_text(_BFD_PLAN)
    report = intent_compare.compare(before, after, plan)
    assert report["verdict"] == verdict
    table = report["tables"][0]
    reasons = table["failures"] if verdict == "fail" else table["errors"]
    assert any(reason in message for message in reasons)


@pytest.mark.parametrize(
    ("role", "state", "control", "dependent", "overall"),
    [
        ("primary", "up", "pass", "pass", "pass"),
        ("primary", "down", "pass", "fail", "fail"),
        ("secondary", "up", "fail", "error", "fail"),
        (None, "up", "error", "error", "error"),
        (None, "down", "error", "error", "error"),
    ],
)
def test_control_governs_both_replay_and_table_selection(
    tmp_path: Path,
    role: str | None,
    state: str,
    control: str,
    dependent: str,
    overall: str,
) -> None:
    before, after = tmp_path / "before", tmp_path / "after"
    monitor = {".id": "*A", "mlag-state": "connected", "mlag-active-role": role}
    report = _save_sessions(
        before,
        [_REMOVED | {"state": state}, _RETAINED],
        peer=json.dumps(monitor if role else {}),
    )
    assert report.verdict == overall
    replayed, differs = intent.replay_directory(before)
    assert not differs
    service, peer = replayed.to_json()["items"]
    assert service["observed"] == state
    assert service["control"] == "peer"
    assert service["verdict"] == dependent
    assert peer["verdict"] == control
    _save_sessions(after, [_ADDED, _RETAINED])
    plan = tmp_path / "plan.yaml"
    plan.write_text(_BFD_PLAN)
    if control == "pass":
        assert intent_compare.compare(before, after, plan)["verdict"] == "pass"
    else:
        assert f"control 'peer' {control}" in service["reason"]
        with pytest.raises(ValueError, match="control 'peer' did not pass"):
            intent_compare.compare(before, after, plan)


@pytest.mark.parametrize(
    ("control", "others"),
    [
        ("link", []),
        ("link", [("r2", "link", None)]),
        ("link", [("r1", "link", None), ("r1", "link", None)]),
        ("service", []),
        ("link", [("r1", "link", "service")]),
    ],
)
def test_invalid_control_is_rejected_before_reading(control: str, others: list) -> None:
    client = _routeros_client()
    client.config.devices["r2"] = DeviceConfig(
        host="192.0.2.2", device_type="mikrotik_routeros"
    )
    items = [
        intent.IntentItem(device, "version", "7.26", name=label, control=ref)
        for device, label, ref in [("r1", "service", control), *others]
    ]
    with pytest.raises(intent.IntentError, match="control"):
        intent.run_intent(client, items)
    client.run.assert_not_called()


def test_duration_item_selects_the_whole_saved_table(tmp_path: Path) -> None:
    rows = [_RETAINED, _ADDED | {"uptime": "00:00:30"}]
    command = ros.menu_print("/routing/bfd/session")
    folder = tmp_path / "sessions"
    item = intent.IntentItem(
        "r1",
        "property_duration",
        True,
        {
            "menu": "/routing/bfd/session",
            "where": {"remote-address": "192.0.2.4"},
            "name": "uptime",
            "below": "1m",
        },
        name="new-peer",
    )
    report = intent.run_intent(
        _routeros_client({command: json.dumps(rows)}), [item], folder
    )
    assert report.verdict == "pass"
    plan = tmp_path / "plan.yaml"
    plan.write_text(
        "tables: [{device: r1, item: new-peer, key: [vrf, remote-address]}]"
    )
    result = intent_compare.compare(folder, folder, plan)
    assert result["verdict"] == "pass"
    assert result["tables"][0]["before"] == 2
