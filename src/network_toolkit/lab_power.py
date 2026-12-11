# SPDX-License-Identifier: Apache-2.0
"""Abrupt power loss and recovery of containerlab nodes.

Containerlab stops and starts the switches: RouterOS CHR, Cumulus VX and Cisco
IOL. A Linux node keeps running with its data cables down, so its kernel keeps state
such as bond and neighbour entries and its streams and captures go on.
"""

from __future__ import annotations

import ipaddress
import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from network_toolkit import intent, lab, lab_reboot
from network_toolkit.platforms.mikrotik_routeros import intent as routeros
from network_toolkit.traffic import NS

if TYPE_CHECKING:
    from network_toolkit.client import NetworkaClient

SWITCH_KINDS = frozenset(lab_reboot.GUEST_PLATFORMS)


@dataclass(frozen=True)
class Power:
    """Power off or on one node, an inventory group, or the listed `nodes`.

    `target` is the node or group as written, or the listed nodes joined by commas.
    """

    target: str
    on: bool
    nodes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Layout:
    """The powered nodes, their cable ends, the ends facing them and the RouterOS guest NICs behind those."""

    nodes: tuple[str, ...]
    switches: tuple[str, ...]
    own: tuple[lab.Point, ...]
    far: tuple[lab.Point, ...]
    peers: Mapping[lab.Point, lab.Qemu]

    @property
    def cut(self) -> tuple[lab.Point, ...]:
        """The cable ends Networka takes down itself: those on Linux nodes."""
        return tuple(end for end in self.own if end.node not in self.switches)


@dataclass
class Outage:
    layout: Layout
    opening: int
    before_ns: Mapping[str, int]
    containers: Mapping[str, Any]
    start_pending: bool = False
    links: set[lab.Point] = field(default_factory=set)
    nics: set[lab.Point] = field(default_factory=set)


def ends(
    topology: lab.Lab, nodes: Iterable[str]
) -> tuple[tuple[lab.Point, ...], tuple[lab.Point, ...]]:
    """The cable ends on the powered nodes and the ends that face them from other nodes."""
    powered = set(nodes)
    own, far = [], []
    for left, right in topology.links:
        for end, peer in ((left, right), (right, left)):
            if end.node in powered:
                own.append(end)
                if peer.node not in powered:
                    far.append(peer)
    return tuple(own), tuple(far)


def _need(ok: object, message: str) -> None:
    if not ok:
        raise lab.LabError(message)


def resolve(
    client: NetworkaClient, topology: lab.Lab, action: Power
) -> tuple[str, ...]:
    """The lab nodes of a power action: the listed nodes, a group's members or one node."""
    if action.nodes:
        nodes = action.nodes
    elif action.target in client.groups and action.target not in topology.nodes:
        nodes = tuple(client.config.get_group_members(action.target))
        _need(nodes, f"Power group {action.target!r} has no devices")
    else:
        nodes = (action.target,)
    for node in nodes:
        topology.node(node)
    return nodes


def _nic(topology: lab.Lab, end: lab.Point) -> lab.Qemu:
    qemu = topology.qemu(end)
    if qemu is None:
        msg = f"{end} has no QEMU guest NIC"
        raise lab.LabError(msg)
    _need(
        ipaddress.ip_address(qemu.qmp_host).is_loopback
        and re.fullmatch(r"nic[1-9]\d*", qemu.nic)
        and qemu.tap == f"tap{qemu.nic[3:]}",
        f"{end} does not map to a RouterOS data NIC and loopback QEMU monitor",
    )
    return qemu


def layout(topology: lab.Lab, nodes: Sequence[str]) -> Layout:
    """Discover the data cables of the powered nodes and the RouterOS guest NICs facing them.

    Containerlab stops and starts the switches. A RouterOS guest ignores the
    carrier of its container interface, so the NIC of each RouterOS neighbour
    that faces a powered node is set through its QEMU monitor.
    """
    own, far = ends(topology, nodes)
    for node in nodes:
        _need(
            any(end.node == node for end in own),
            f"{node} has no data cables in the lab",
        )
        _need(
            topology.node(node).kind in SWITCH_KINDS | {"linux"},
            f"{node} is neither a supported switch nor a Linux node",
        )
    peers = {}
    for end in far:
        kind = topology.node(end.node).kind
        if kind == "mikrotik_chr":
            peers[end] = _nic(topology, end)
        else:
            # Their data interfaces are container interfaces that follow carrier.
            _need(
                kind in {"linux", "nvidia_cumulusvx", "cisco_iol"},
                f"{end} is not a supported power-loss neighbour",
            )
    switches = tuple(n for n in nodes if topology.node(n).kind in SWITCH_KINDS)
    return Layout(tuple(nodes), switches, own, far, peers)


def _interface(nic: str) -> str:
    return f"ether{int(nic[3:]) + 1}"


def _command(reply: Mapping[str, Any], execute: str, arguments: dict) -> bool:
    return (
        reply["request"]["execute"] == execute
        and reply["request"]["arguments"] == arguments
        and reply["reply"].get("id") == reply["request"].get("id") == 2
        and "return" in reply["reply"]
    )


def _guest_carrier(evidence: Mapping[str, Any], nic: str) -> bool:
    interface = _interface(nic)
    if routeros.ethernet_by_default_name(interface) in evidence:
        interface = routeros.ethernet_name(evidence, interface)
    return routeros.interface_up(evidence, interface)


def _carrier(
    reading: Mapping[str, Any],
    own: Sequence[lab.Point],
    far: Sequence[lab.Point],
    peers: Mapping[lab.Point, str],
    *,
    up: bool,
) -> bool:
    """Whether every listed cable end and RouterOS neighbour NIC shows carrier `up`.

    A far end stays administratively up; an own end follows the power state.
    """
    flags = reading["flags"]
    if set(flags) != {str(end) for end in (*own, *far)}:
        return False
    for end in (*own, *far):
        found = flags[str(end)]
        if ("LOWER_UP" in found) != up or ("UP" in found) != (up or end in far):
            return False
    guest = reading["carrier"]
    return set(guest) == {str(end) for end in peers} and all(
        _guest_carrier(guest[str(end)], nic) == up for end, nic in peers.items()
    )


def _parallel(calls: Sequence[Callable[[], Any]]) -> list[Any]:
    """Run local commands at once, so every cable of a site changes together."""
    if not calls:
        return []
    with ThreadPoolExecutor(max_workers=len(calls)) as jobs:
        futures = [jobs.submit(call) for call in calls]
        errors = [error for job in futures if (error := job.exception())]
        if errors:
            raise lab.LabError("; ".join(str(error) for error in errors))
        return [job.result() for job in futures]


def _lifecycle_command(
    name: str, nodes: Sequence[str], operation: str
) -> list[str] | None:
    if not nodes:
        return None
    return [
        "containerlab",
        operation,
        "--name",
        name,
        *(part for node in nodes for part in ("--node", node)),
    ]


def _container_cycle(
    before: Mapping[str, Any], stopped: Mapping[str, Any], after: Mapping[str, Any]
) -> bool:
    """The same containers ran, stopped with no process and ran again."""
    return before.keys() == stopped.keys() == after.keys() and all(
        old["id"] == stopped[node]["id"] == after[node]["id"]
        and old["pid"] > 0
        and stopped[node]["pid"] == 0
        and after[node]["pid"] > 0
        for node, old in before.items()
    )


class PowerActions:
    """Stop and start switches with containerlab and take the cables of Linux nodes down."""

    def __init__(
        self,
        client: NetworkaClient,
        session: lab.Session,
        layouts: Mapping[str, Layout],
        options: Mapping[str, Any],
    ) -> None:
        self.client = client
        self.session = session
        self.layouts = layouts
        self.options = options
        self.active: dict[str, Outage] = {}

    def __enter__(self) -> PowerActions:
        return self

    def __exit__(
        self, _kind: object, original: BaseException | None, _traceback: object
    ) -> None:
        with lab.holding_stop_signal(raise_held=original is None):
            errors = []
            for target, outage in self.active.items():
                try:
                    self.restore(outage)
                    self._containers(outage.layout, running=True)
                    if outage.layout.switches:
                        self.client.close()
                    self._observe(outage.layout, up=True)
                    self.session.mark(
                        "power_cleanup", switch=target, nodes=list(outage.layout.nodes)
                    )
                except Exception as error:
                    errors.append(f"{target} power cleanup: {error}")
            self.session.record_restore_errors(errors, original)

    def _link(self, end: lab.Point, *, up: bool) -> None:
        state = "up" if up else "down"
        self.session.lab.run(end.node, "ip", "link", "set", "dev", end.interface, state)

    def _links(self, ends: Iterable[lab.Point], *, up: bool) -> None:
        _parallel([partial(self._link, end, up=up) for end in sorted(ends)])

    def _facing(
        self, plan: Layout, ends: Iterable[lab.Point], *, up: bool
    ) -> dict[str, Any]:
        """Set the guest NICs that face the powered nodes; return the replies in layout order."""
        wanted = set(ends)
        chosen = [end for end in plan.peers if end in wanted]
        replies = _parallel(
            [
                partial(
                    lab.qmp_command,
                    plan.peers[end],
                    "set_link",
                    {"name": plan.peers[end].nic, "up": up},
                )
                for end in chosen
            ]
        )
        return {str(end): reply for end, reply in zip(chosen, replies, strict=True)}

    def _lifecycle(self, plan: Layout, operation: str) -> list[str] | None:
        command = _lifecycle_command(self.session.lab.name, plan.switches, operation)
        if command:
            lab.run(command, timeout=120)
        return command

    def _containers(self, plan: Layout, *, running: bool) -> dict[str, Any]:
        topology = self.session.lab
        found = lab.containers(topology.name) if plan.switches else {}
        containers: dict[str, dict[str, Any]] = {}
        for node in plan.switches:
            container = found.get(node)
            if (
                container is None
                or container.name != topology.node(node).container
                or container.running is not running
            ):
                msg = f"{node} did not show the expected container state in {topology.name}"
                raise lab.LabError(msg)
            containers[node] = {"id": container.id, "pid": container.pid}
        if running:
            self.session.lab = replace(
                topology,
                pids={**topology.pids, **{n: c["pid"] for n, c in containers.items()}},
            )
        return containers

    def _read(self, plan: Layout, own: Sequence[lab.Point]) -> dict[str, Any]:
        return {
            "flags": {
                str(end): self.session.lab.link_state(end)["flags"]
                for end in (*own, *plan.far)
            },
            "carrier": {
                str(end): self._read_carrier(end, nic)
                for end, nic in plan.peers.items()
            },
        }

    def _read_carrier(self, end: lab.Point, nic: lab.Qemu) -> dict[str, Any]:
        default = _interface(nic.nic)
        command = routeros.ethernet_by_default_name(default)
        identity = {command: intent.read(self.client, end.node, command, self.options)}
        name = routeros.ethernet_name(identity, default)
        return {
            **identity,
            **routeros.read_interface(self.client, end.node, name, **self.options),
        }

    def _observe(self, plan: Layout, *, up: bool) -> dict[str, Any]:
        # A stopped switch's cable ends sit in containerlab's parking namespace.
        own = plan.own if up else plan.cut
        peers = {end: nic.nic for end, nic in plan.peers.items()}
        return lab.poll(
            partial(self._read, plan, own),
            lambda reading: _carrier(reading, own, plan.far, peers, up=up),
            f"Data cables did not show carrier {'up' if up else 'down'}",
        )

    def off(self, target: str, number: int) -> None:
        # An earlier power cycle gives a RouterOS neighbour a new QEMU process.
        plan = layout(self.session.lab, self.layouts[target].nodes)
        uptime, before_ns = {}, {}
        for node in plan.switches:
            kind = self.session.lab.node(node).kind
            uptime[node] = lab_reboot.read_uptime(self.client, node, kind, self.options)
            before_ns[node] = lab_reboot.uptime_ns(uptime[node], kind)
            _need(
                before_ns[node] > 0,
                f"Cannot prove a lower uptime after power loss of {node}",
            )
        carrier = self._observe(plan, up=True)
        active = Outage(plan, number, before_ns, self._containers(plan, running=True))
        self.active[target] = active
        self.session.mark(
            "power_off_start",
            switch=target,
            number=number,
            nodes=list(plan.nodes),
            uptime=uptime,
            peers={str(end): nic.nic for end, nic in plan.peers.items()},
            containers=active.containers,
            **carrier,
        )
        # A command may succeed before an interrupt or a transport error reaches us.
        active.start_pending = bool(plan.switches)
        active.links.update(plan.cut)
        active.nics.update(plan.peers)
        command, _, facing = _parallel(
            [
                partial(self._lifecycle, plan, "stop"),
                partial(self._links, plan.cut, up=False),
                partial(self._facing, plan, plan.peers, up=False),
            ]
        )
        self.session.mark(
            "power_off_observed",
            switch=target,
            number=number,
            nodes=list(plan.nodes),
            command=command,
            containers=self._containers(plan, running=False),
            facing=facing,
            **self._observe(plan, up=False),
        )

    def restore(self, active: Outage) -> dict[str, Any]:
        """Always try the start, every cable and every guest NIC, even after one failure."""
        plan = active.layout
        errors = []
        replies: dict[str, Any] = {"command": None, "facing": {}}
        if active.start_pending:
            try:
                replies["command"] = self._lifecycle(plan, "start")
                active.start_pending = False
            except lab.LabError as error:
                errors.append(str(error))
        try:
            self._links(active.links, up=True)
            active.links.clear()
        except lab.LabError as error:
            errors.append(str(error))
        try:
            replies["facing"] = self._facing(plan, active.nics, up=True)
            active.nics.clear()
        except lab.LabError as error:
            errors.append(str(error))
        if errors:
            msg = "; ".join(errors)
            raise lab.LabError(msg)
        return replies

    def on(
        self,
        target: str,
        number: int,
        recovery_deadline_s: float,
        items: list[intent.IntentItem],
    ) -> None:
        active = self.active[target]
        plan = active.layout
        dispatch = self.session.mark(
            "power_on_start",
            switch=target,
            number=number,
            nodes=list(plan.nodes),
            opening=active.opening,
            containers=self._containers(plan, running=False),
        )
        with lab_reboot._deadline(recovery_deadline_s, since_ns=dispatch["mono_ns"]):
            replies = self.restore(active)
            containers = self._containers(plan, running=True)
            _need(
                _container_cycle(active.containers, dispatch["containers"], containers),
                "Containerlab did not restart the same nodes",
            )
            if plan.switches:
                # The SSH sessions to a restarted switch are gone.
                self.client.close()
            self.session.mark(
                "power_on_observed",
                switch=target,
                number=number,
                nodes=list(plan.nodes),
                containers=containers,
                **replies,
                **self._observe(plan, up=True),
            )
            lab_reboot.wait_uptime(
                self.client,
                self.session,
                active.before_ns,
                number,
                dispatch,
                self.options,
                "power",
            )
            lab_reboot.wait_recovered(
                self.client, self.session, target, number, items, self.options, "power"
            )
        del self.active[target]


def _event(
    events: Sequence[Mapping[str, Any]],
    name: str,
    switch: str,
    number: int,
) -> Mapping[str, Any]:
    matches = [
        e
        for e in events
        if e["name"] == name and e.get("switch") == switch and e.get("number") == number
    ]
    _need(
        len(matches) == 1,
        f"Expected one {name} for {switch} at step {number}, found {len(matches)}",
    )
    return matches[0]


def proof(
    folder: Path,
    events: Sequence[Mapping[str, Any]],
    action: Power,
    opening: int,
    closing: int,
    hold_s: float,
    recovery_deadline_s: float,
    items: list[intent.IntentItem],
) -> dict[str, Any]:
    """Prove the container stop and start, loss of carrier, new uptimes and a passing state check."""
    target = action.target
    result: dict[str, Any] = {
        "switch": target,
        "verdict": "error",
        "limit_s": recovery_deadline_s,
    }
    try:
        recorded = [
            _event(events, "power_off_start", target, opening),
            _event(events, "power_off_observed", target, opening),
            _event(events, "power_on_start", target, closing),
            _event(events, "power_on_observed", target, closing),
        ]
        start, stopped, dispatch, powered = recorded
        topology = lab.parse_topology(
            json.loads((folder / lab.TOPOLOGY_DATA).read_text())
        )
        nodes = tuple(start["nodes"])
        own, far = ends(topology, nodes)
        kinds = {node: topology.node(node).kind for node in nodes}
        switches = tuple(node for node in nodes if kinds[node] in SWITCH_KINDS)
        cut = tuple(end for end in own if end.node not in switches)
        peers = {lab.point(p): nic for p, nic in start["peers"].items()}
        # A group is resolved from the inventory, so replay can only check the nodes it names.
        _need(
            all(e["nodes"] == list(nodes) for e in recorded)
            and (
                nodes == action.nodes
                if action.nodes
                else nodes == (target,) or (nodes and target not in topology.nodes)
            )
            and len(set(nodes)) == len(nodes)
            and all(kind in SWITCH_KINDS | {"linux"} for kind in kinds.values())
            and all(any(end.node == node for end in own) for node in nodes),
            "The saved power-loss nodes do not match the test",
        )
        _need(
            set(peers)
            == {end for end in far if topology.node(end.node).kind == "mikrotik_chr"}
            and all(re.fullmatch(r"nic[1-9]\d*", nic) for nic in peers.values()),
            "The saved peer NICs do not cover the RouterOS neighbours",
        )
        _need(
            all(set(e["containers"]) == set(switches) for e in recorded)
            and stopped["containers"] == dispatch["containers"]
            and _container_cycle(
                start["containers"], stopped["containers"], powered["containers"]
            )
            and stopped["command"]
            == _lifecycle_command(topology.name, switches, "stop")
            and powered["command"]
            == _lifecycle_command(topology.name, switches, "start"),
            "The saved containerlab commands and container states do not prove a power cycle",
        )
        _need(
            _carrier(start, own, far, peers, up=True)
            and _carrier(stopped, cut, far, peers, up=False)
            and _carrier(powered, own, far, peers, up=True)
            and all(
                set(e["facing"]) == {str(p) for p in peers}
                and all(
                    _command(e["facing"][str(p)], "set_link", {"name": nic, "up": up})
                    for p, nic in peers.items()
                )
                for e, up in ((stopped, False), (powered, True))
            ),
            "The saved carrier reads do not show every data cable down and back up",
        )
        held = (dispatch["mono_ns"] - stopped["mono_ns"]) / NS
        _need(
            start["mono_ns"]
            <= stopped["mono_ns"]
            <= dispatch["mono_ns"]
            <= powered["mono_ns"]
            and dispatch["opening"] == opening
            and held >= hold_s,
            "The power loss did not hold for the requested interval",
        )
        boots = {}
        for node in switches:
            before = lab_reboot.uptime_ns(start["uptime"][node], kinds[node])
            after, elapsed = lab_reboot.uptime_proof(
                events, before, dispatch, node, closing, "power", kinds[node]
            )
            boots[node] = before, after, elapsed
        checked = lab_reboot.recovery_proof(
            folder, events, target, closing, items, "power"
        )
        recovered = (checked["mono_ns"] - dispatch["mono_ns"]) / NS
        _need(
            all(
                powered["mono_ns"]
                <= dispatch["mono_ns"] + elapsed
                <= checked["mono_ns"]
                for _, _, elapsed in boots.values()
            )
            and checked["verdict"] == "pass"
            and recovered <= recovery_deadline_s,
            "The recorded new boot and lab state did not recover within the deadline",
        )
        ports = [str(end) for end in own]
        if nodes == (target,) and switches == (target,):
            before, after, elapsed = boots[target]
            result.update(
                verdict="pass",
                ports=ports,
                held_s=held,
                before_uptime_s=before / NS,
                after_uptime_s=after / NS,
                elapsed_s=elapsed / NS,
                recovered_s=recovered,
            )
        else:
            result.update(
                verdict="pass",
                nodes=list(nodes),
                ports=ports,
                held_s=held,
                boots={
                    node: {
                        "before_uptime_s": before / NS,
                        "after_uptime_s": after / NS,
                        "elapsed_s": elapsed / NS,
                    }
                    for node, (before, after, elapsed) in boots.items()
                },
                recovered_s=recovered,
            )
    except (
        OSError,
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        lab.LabError,
        intent.IntentError,
    ) as error:
        result["reason"] = str(error)
    return result
