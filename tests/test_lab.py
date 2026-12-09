"""Tests for the containerlab lab access that need no lab."""

import json
import socket
import threading
from pathlib import Path
from typing import Any

import pytest

from network_toolkit import lab, lab_reboot

# A cut of the topology-data.json that containerlab 0.83 wrote for the Small MLAG lab.
TOPOLOGY = {
    "name": "mlag-small",
    "type": "clab",
    "nodes": {
        "dc1-core-mlag1": {
            "shortname": "dc1-core-mlag1",
            "longname": "clab-mlag-small-dc1-core-mlag1",
            "kind": "mikrotik_chr",
            "mgmt-ipv4-address": "172.30.215.11",
        },
        "dc1-traffic-host1": {
            "shortname": "dc1-traffic-host1",
            "longname": "clab-mlag-small-dc1-traffic-host1",
            "kind": "linux",
            "mgmt-ipv4-address": "172.30.215.16",
        },
    },
    "links": [
        {
            "endpoints": {
                "a": {
                    "node": "dc1-core-mlag1",
                    "interface": "eth2",
                    "mac": "aa:c1:ab:e7:ae:37",
                    "peer": "z",
                },
                "z": {
                    "node": "dc1-traffic-host1",
                    "interface": "eth1",
                    "mac": "aa:c1:ab:6d:26:54",
                    "peer": "a",
                },
            }
        }
    ],
}

# Arguments of the CHR's QEMU process in the Small lab, shortened.
QEMU_ARGS = [
    "/usr/bin/qemu-system-aarch64",
    "-qmp",
    "tcp:127.0.0.1:5001,server,nowait",
    "-qmp",
    "tcp:127.0.0.1:5002,server,nowait",
    "-netdev",
    "tap,id=mgmt,ifname=tap0,script=no,downscript=no",
    "-device",
    "virtio-net,netdev=mgmt,mac=52:54:00:da:0b:00",
    "-netdev",
    "tap,id=d2,ifname=tap2,script=no,downscript=no",
    "-device",
    "virtio-net,id=nic2,netdev=d2,mac=52:54:00:da:0b:02,speed=10000,duplex=full",
]


def test_parse_topology_reads_nodes_and_links() -> None:
    parsed = lab.parse_topology(TOPOLOGY)
    assert parsed.name == "mlag-small"
    assert parsed.nodes["dc1-traffic-host1"] == lab.Node(
        "dc1-traffic-host1",
        "linux",
        "clab-mlag-small-dc1-traffic-host1",
        "172.30.215.16",
    )
    end = lab.point("dc1-traffic-host1:eth1")
    assert parsed.peer(end) == lab.Point("dc1-core-mlag1", "eth2")
    assert str(parsed.peer(parsed.peer(end))) == "dc1-traffic-host1:eth1"


def test_peer_of_a_point_outside_the_cables_fails() -> None:
    parsed = lab.parse_topology(TOPOLOGY)
    with pytest.raises(lab.LabError, match="not a cable end"):
        parsed.peer(lab.point("dc1-traffic-host1:bond0"))


def test_parse_topology_without_nodes_fails() -> None:
    with pytest.raises(lab.LabError, match="lacks the expected field 'nodes'"):
        lab.parse_topology({"name": "x"})


def test_point_needs_node_and_interface() -> None:
    with pytest.raises(lab.LabError, match="node:interface"):
        lab.point("dc1-traffic-host1")


def test_qemu_layout_maps_taps_to_nics_and_finds_the_monitor() -> None:
    netdevs, devices, qmp = lab.qemu_layout(QEMU_ARGS)
    assert netdevs == {"mgmt": "tap0", "d2": "tap2"}
    assert devices == {"d2": "nic2"}
    assert qmp == ("127.0.0.1", 5001)


def test_held_monitor_gives_replies_and_events_until_the_connection_is_lost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lab, "enter_namespace", lambda _pid: None)
    server = socket.create_server(("127.0.0.1", 0))

    def qemu() -> None:
        connection, _ = server.accept()
        with connection, connection.makefile("rwb") as stream:

            def send(message: dict[str, Any]) -> None:
                stream.write((json.dumps(message) + "\n").encode())
                stream.flush()

            send({"QMP": {"version": {}, "capabilities": []}})
            send({"return": {}, "id": json.loads(stream.readline())["id"]})
            asked = json.loads(stream.readline())
            send({"event": "RESET", "data": {"guest": True}})
            send({"return": [{"name": asked["arguments"]["name"]}], "id": asked["id"]})

    threading.Thread(target=qemu, daemon=True).start()
    monitor = lab.Monitor(lab.Qemu(1, "nic2", "tap2", *server.getsockname()))
    try:
        reply = monitor.command("query-rx-filter", {"name": "nic2"})

        assert reply["reply"] == {"return": [{"name": "nic2"}], "id": 2}
        assert reply["request"]["id"] == 2
        assert monitor.event() == {"event": "RESET", "data": {"guest": True}}
        with pytest.raises(lab.LabError, match="closed the connection"):
            monitor.event()
        assert monitor.serves(lab.Qemu(1, "nic3", "tap3", *server.getsockname()))
    finally:
        monitor.close()
        server.close()


CABLE = "dc1-core-mlag1:eth2"
FAR = "dc1-traffic-host1:eth1"


def qmp_reply(ident: int, command: str, **arguments: Any) -> dict[str, Any]:
    return {
        "request": {"execute": command, "arguments": arguments, "id": ident},
        "reply": {"return": {}, "id": ident},
    }


def cable_change(at: int, state: str, ident: int) -> list[dict[str, Any]]:
    up = state == "up"
    return [
        {
            "name": "cable_applied",
            "mono_ns": at,
            "point": CABLE,
            "state": state,
            "qmp": {CABLE: qmp_reply(ident, "set_link", name="nic2", up=up)},
            "errors": [],
        },
        {
            "name": "cable_observed",
            "mono_ns": at + 1,
            "point": CABLE,
            "state": state,
            "far": [FAR],
            "confirmed": True,
        },
    ]


def reboot_events(*, up_at: int = 150) -> list[dict[str, Any]]:
    """One reboot of dc1-core-mlag1 whose cable follows the guest's reset and port start."""
    own = {"switch": "dc1-core-mlag1", "number": 2}
    return [
        {"name": "reboot_start", "mono_ns": 0, **own},
        {"name": "reboot_command", "mono_ns": 10, **own},
        {
            "name": "reboot_reset",
            "mono_ns": 20,
            "cables": [CABLE],
            "qemu": {"event": "RESET"},
            **own,
        },
        {
            "name": "reboot_ports_watched",
            "mono_ns": 30,
            "qmp": {CABLE: qmp_reply(3, "query-rx-filter", name="nic2")},
            **own,
        },
        *cable_change(40, "down", 4),
        {
            "name": "reboot_port_started",
            "mono_ns": 140,
            "point": CABLE,
            "qemu": {"event": "NIC_RX_FILTER_CHANGED", "data": {"name": "nic2"}},
            **own,
        },
        *cable_change(up_at, "up", 5),
    ]


def cables_proof(folder: Path, events: list[dict[str, Any]]) -> dict[str, Any]:
    (folder / lab.TOPOLOGY_DATA).write_text(json.dumps(TOPOLOGY))
    return lab_reboot.cables_proof(folder, events, "dc1-core-mlag1", 2, events[0], 200)


def test_cables_proof_gives_the_reset_and_each_port_start(tmp_path: Path) -> None:
    proof = cables_proof(tmp_path, reboot_events())

    assert proof["reset_s"] == 20e-9
    assert proof["down_s"] == 41e-9
    assert proof["ports"] == [
        {
            "cable": CABLE,
            "nic": "nic2",
            "down_s": 41e-9,
            "started_s": 140e-9,
            "up_s": 151e-9,
        }
    ]


def test_cables_proof_refuses_a_cable_up_before_its_port_started(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError, match=f"one up change of {CABLE}"):
        cables_proof(tmp_path, reboot_events(up_at=100))


def test_cables_proof_refuses_a_port_start_of_another_nic(tmp_path: Path) -> None:
    events = reboot_events()
    events[6]["qemu"]["data"]["name"] = "nic3"

    with pytest.raises(ValueError, match="not that of its guest NIC nic2"):
        cables_proof(tmp_path, events)


def test_cables_proof_still_proves_a_run_that_followed_the_ssh_greeting(
    tmp_path: Path,
) -> None:
    own = {"switch": "dc1-core-mlag1", "number": 2}
    events = [
        {"name": "reboot_start", "mono_ns": 0, **own},
        {"name": "reboot_command", "mono_ns": 10, **own},
        {
            "name": "reboot_silent",
            "mono_ns": 20,
            "tried_mono_ns": 15,
            "cables": [CABLE],
            **own,
        },
        *cable_change(40, "down", 2),
        {
            "name": "reboot_answering",
            "mono_ns": 140,
            "tried_mono_ns": 100,
            "connected_mono_ns": 120,
            "greeting_mono_ns": 130,
            **own,
        },
        *cable_change(150, "up", 2),
    ]

    assert cables_proof(tmp_path, events) == {
        "cables": [CABLE],
        "silent_s": 20e-9,
        "down_s": 41e-9,
        "answering_s": 140e-9,
        "up_s": 151e-9,
        "opened_s": 100e-9,
        "connected_s": 120e-9,
        "greeting_s": 130e-9,
    }
