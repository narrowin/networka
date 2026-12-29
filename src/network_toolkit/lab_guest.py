# SPDX-License-Identifier: Apache-2.0
"""Pause a RouterOS CHR guest while its containerlab data cables keep carrier."""

from __future__ import annotations

import json
import select
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from network_toolkit import intent, lab, lab_power, lab_reboot
from network_toolkit.traffic import NS

if TYPE_CHECKING:
    from network_toolkit.client import NetworkaClient

MIN_HOLD_S = 1
MAX_HOLD_S = 120
# The controller allows time to read the paused guest's local interfaces.
RESUME_GRACE_S = 5


@dataclass(frozen=True)
class Pause:
    switch: str
    resume: bool = False


def _need(condition: object, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def _command(reply: Mapping[str, Any], name: str) -> bool:
    request = reply["request"]
    answer = reply["reply"]
    return (
        request["execute"] == name
        and request["arguments"] == {}
        and request["id"] == answer["id"]
        and "return" in answer
        and 0 < reply["started_ns"] <= reply["done_ns"]
    )


def _status(reply: Mapping[str, Any], status: str) -> bool:
    return (
        _command(reply, "query-status")
        and reply["reply"]["return"]["status"] == status
        and reply["reply"]["return"]["running"] is (status == "running")
    )


def _resume_anew(qemu: lab.Qemu) -> dict[str, Any]:
    """Resume the guest over a new monitor connection."""
    resumed = lab.qmp_command(qemu, "cont", {})
    running = lab.qmp_command(qemu, "query-status", {})
    _need(_status(running, "running"), "QEMU did not return to running.")
    return {"resume": resumed, "running": running}


def _resume(qemu: lab.Qemu, monitor: lab.Monitor) -> dict[str, Any]:
    try:
        resumed = monitor.command("cont", {})
        running = monitor.command("query-status", {})
    except lab.LabError:
        # A lost monitor must not leave the guest paused. A reconnect loses the
        # event sequence, which invalidates the action evidence.
        monitor.close()
        return {**_resume_anew(qemu), "events": []}
    events = []
    while not monitor.events.empty():
        events.append(monitor.event())
    _need(_status(running, "running"), "QEMU did not return to running.")
    return {"resume": resumed, "running": running, "events": events}


def _controller(qemu: lab.Qemu, hold_s: float) -> None:
    """Own the monitor and resume on request, pipe closure or the hold deadline."""
    monitor = lab.Monitor(qemu)
    try:
        before = monitor.command("query-status", {})
        _need(_status(before, "running"), "The QEMU guest is not running.")
        print(json.dumps({"ready": before}), flush=True)
        if sys.stdin.readline().strip() != "pause":
            return
        deadline = time.monotonic() + hold_s + RESUME_GRACE_S
        reason = "cleanup"
        try:
            stopped = monitor.command("stop", {})
            paused = monitor.command("query-status", {})
            _need(_status(paused, "paused"), "QEMU did not enter the paused state.")
            print(json.dumps({"stop": stopped, "paused": paused}), flush=True)
            waiting, _, _ = select.select(
                [sys.stdin], [], [], max(0.0, deadline - time.monotonic())
            )
            if not waiting:
                reason = "deadline"
            elif sys.stdin.readline().strip() == "resume":
                reason = "requested"
        finally:
            with lab.holding_stop_signal(raise_held=False):
                result = _resume(qemu, monitor)
            print(json.dumps({**result, "reason": reason}), flush=True)
    finally:
        monitor.close()


def _metrics(topology: lab.Lab, end: lab.Point) -> dict[str, Any]:
    raw = json.loads(
        topology.run(end.node, "ip", "-j", "-s", "link", "show", "dev", end.interface)
    )[0]
    root = Path(f"/proc/{topology.pids[end.node]}/root/sys/class/net")
    if raw["ifname"] != end.interface:
        msg = f"{end} does not match the interface returned by ip."
        raise lab.LabError(msg)
    stats = raw["stats64"]
    return {
        "ifindex": raw["ifindex"],
        "flags": raw["flags"],
        "carrier_changes": int((root / raw["ifname"] / "carrier_changes").read_text()),
        "rx_packets": stats["rx"]["packets"],
        "tx_packets": stats["tx"]["packets"],
    }


def _read(topology: lab.Lab, points: Sequence[lab.Point]) -> dict[str, Any]:
    with ThreadPoolExecutor(max_workers=len(points)) as pool:
        return {
            str(end): state
            for end, state in zip(
                points,
                pool.map(lambda end: _metrics(topology, end), points),
                strict=True,
            )
        }


def _carrier(readings: Sequence[Mapping[str, Any]]) -> bool:
    before = readings[0]
    return all(
        current.keys() == before.keys()
        and all(
            {"UP", "LOWER_UP"} <= set(state["flags"])
            and state["ifindex"] == before[end]["ifindex"] > 0
            and state["carrier_changes"] == before[end]["carrier_changes"] >= 0
            for end, state in current.items()
        )
        for current in readings
    )


def _reply(controller: subprocess.Popen[str]) -> dict[str, Any]:
    assert controller.stdout is not None
    line = controller.stdout.readline()
    if not line:
        msg = "The guest pause controller stopped without a reply."
        raise lab.LabError(msg)
    reply: dict[str, Any] = json.loads(line)
    if "error" in reply:
        raise lab.LabError(reply["error"])
    return reply


class GuestActions:
    """Run guest pauses and close the controller's pipe on every exit path."""

    def __init__(
        self, client: NetworkaClient, session: lab.Session, options: Mapping[str, Any]
    ) -> None:
        self.client, self.session, self.options = client, session, options
        self.controller: subprocess.Popen[str] | None = None
        # Set once a pause is requested: the guest to resume if its controller fails.
        self.qemu: lab.Qemu | None = None
        self.switch = ""
        self.number = 0
        self.points: tuple[lab.Point, ...] = ()

    def __enter__(self) -> GuestActions:
        return self

    def __exit__(
        self, _kind: object, original: BaseException | None, _traceback: object
    ) -> None:
        if self.controller is None:
            return
        with lab.holding_stop_signal(raise_held=original is None):
            errors: list[str] = []
            try:
                resume = self._end_pause(errors)
                self.session.mark(
                    "guest_pause_cleanup",
                    switch=self.switch,
                    number=self.number,
                    resume=resume,
                )
            except Exception as error:
                errors.append(f"{self.switch} guest pause cleanup: {error}")
            self.session.record_restore_errors(errors, original)

    def _end_pause(self, errors: list[str]) -> dict[str, Any] | None:
        """Let the controller resume the guest, or resume it from here."""
        try:
            replies = self._close()
        except Exception as error:
            if self.qemu is None:
                raise
            try:
                resume = _resume_anew(self.qemu)
            except Exception as failure:
                msg = f"{error} The guest may still be paused: {failure}"
                raise lab.LabError(msg) from failure
            errors.append(
                f"{self.switch} guest pause cleanup: {error} Networka resumed the guest itself."
            )
            return resume
        return next((reply for reply in replies if "running" in reply), None)

    def _close(self) -> list[dict[str, Any]]:
        controller, self.controller = self.controller, None
        assert controller is not None
        assert controller.stdin is not None and controller.stdout is not None
        with suppress(BrokenPipeError):
            controller.stdin.close()
        controller.stdin = None
        # Drain the reply pipe while the controller resumes. A signal can
        # interrupt the test before it reads any of the controller's replies.
        try:
            output, _ = controller.communicate(timeout=4 * lab.QMP_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            # Free the QEMU monitor, which serves one client at a time.
            controller.kill()
            output, _ = controller.communicate()
        if controller.returncode:
            msg = f"The guest pause controller exited with status {controller.returncode}."
            raise lab.LabError(msg)
        return [json.loads(line) for line in output.splitlines()]

    def _uptime(self, switch: str) -> dict[str, Any]:
        return lab_reboot.read_uptime(self.client, switch, "mikrotik_chr", self.options)

    def pause(self, switch: str, number: int, hold_s: float) -> None:
        topology = self.session.lab
        own, far = lab_power.ends(topology, [switch])
        if not own:
            msg = f"{switch} has no data cables in the lab."
            raise lab.LabError(msg)
        nics = {end: lab_power._nic(topology, end) for end in own}
        qemu = next(iter(nics.values()))
        taps = {str(end): nic.tap for end, nic in nics.items()}
        if len(set(taps.values())) != len(own) or any(
            (nic.pid, nic.qmp_host, nic.qmp_port)
            != (qemu.pid, qemu.qmp_host, qemu.qmp_port)
            for nic in nics.values()
        ):
            msg = f"{switch} does not map every data cable to one distinct NIC of the same QEMU guest."
            raise lab.LabError(msg)
        self.switch, self.number = switch, number
        self.points = (*own, *far, *(lab.Point(switch, tap) for tap in taps.values()))
        uptime = self._uptime(switch)
        lab_reboot.uptime_ns(uptime, "mikrotik_chr")
        before = _read(topology, self.points)
        if not _carrier([before]):
            msg = f"{switch} data cables and QEMU TAP interfaces must have carrier before pausing."
            raise lab.LabError(msg)
        # Its own session and its parent's pipe closure keep recovery independent
        # of signals delivered to Networka or its process group.
        self.controller = controller = subprocess.Popen(
            [sys.executable, "-m", __name__, json.dumps(asdict(qemu)), str(hold_s)],
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            start_new_session=True,
        )
        ready = _reply(controller)["ready"]
        self.session.mark(
            "guest_pause_start",
            switch=switch,
            number=number,
            uptime=uptime,
            interfaces=before,
            taps=taps,
            qemu_pid=qemu.pid,
            running=ready,
        )
        assert controller.stdin is not None
        self.qemu = qemu
        controller.stdin.write("pause\n")
        controller.stdin.flush()
        paused = _reply(controller)
        self.session.mark(
            "guest_pause_observed",
            switch=switch,
            number=number,
            interfaces=_read(topology, self.points),
            **paused,
        )

    def resume(
        self, number: int, deadline_s: float, items: list[intent.IntentItem]
    ) -> None:
        switch = self.switch
        assert self.controller is not None
        controller = self.controller
        assert controller.stdin is not None
        before = _read(self.session.lab, self.points)
        dispatch = self.session.mark(
            "guest_resume_start", switch=switch, number=number, interfaces=before
        )
        with lab_reboot._deadline(deadline_s, "Guest recovery", dispatch["mono_ns"]):
            # An early resume or a dead controller has closed the pipe already.
            # The waiting reply, or its absence, then gives the reason.
            with suppress(BrokenPipeError):
                controller.stdin.write("resume\n")
                controller.stdin.flush()
            reply = _reply(controller)
            self._close()
            self.session.mark(
                "guest_resume_observed", switch=switch, number=number, **reply
            )
            if reply["reason"] != "requested":
                msg = (
                    f"{switch} resumed before the requested action: {reply['reason']}."
                )
                raise lab.LabError(msg)
            lab_reboot.wait_recovered(
                self.client,
                self.session,
                switch,
                number,
                items,
                self.options,
                "guest_resume",
            )
            self.session.mark(
                "guest_resume_verified",
                switch=switch,
                number=number,
                qemu_pid=lab.qemu_process(self.session.lab.pids[switch]),
                uptime=self._uptime(switch),
                interfaces=_read(self.session.lab, self.points),
            )


def proof(
    folder: Path,
    events: Sequence[Mapping[str, Any]],
    switch: str,
    opening: int,
    restoring: int,
    hold_s: float,
    deadline_s: float,
    items: list[intent.IntentItem],
) -> dict[str, Any]:
    """Judge the paused interval, carrier, guest traffic and recovery from saved evidence."""
    result: dict[str, Any] = {"switch": switch, "verdict": "error"}
    try:
        marks = {
            event: [
                e
                for e in events
                if e["name"] == event
                and e.get("switch") == switch
                and e.get("number") == number
            ]
            for event, number in (
                ("guest_pause_start", opening),
                ("guest_pause_observed", opening),
                ("guest_resume_start", restoring),
                ("guest_resume_observed", restoring),
                ("guest_resume_verified", restoring),
            )
        }
        _need(
            all(len(found) == 1 for found in marks.values()),
            "Guest pause or recovery evidence is incomplete.",
        )
        start, paused, end, resumed, verified = (found[0] for found in marks.values())
        topology = lab.parse_topology(
            json.loads((folder / lab.TOPOLOGY_DATA).read_text())
        )
        _need(
            topology.node(switch).kind == "mikrotik_chr",
            "The recorded node is not a RouterOS CHR.",
        )
        own, far = lab_power.ends(topology, [switch])
        taps = start["taps"]
        _need(
            own
            and set(taps) == {str(point) for point in own}
            and len(set(taps.values())) == len(own)
            and all(
                name.startswith("tap") and name[3:].isdigit() for name in taps.values()
            ),
            "The saved TAP mapping does not cover the guest's data cables.",
        )
        tap_points = [str(lab.Point(switch, name)) for name in taps.values()]
        points = {*(str(point) for point in (*own, *far)), *tap_points}
        readings = [m["interfaces"] for m in (start, paused, end, verified)]
        _need(
            readings[0].keys() == points and _carrier(readings),
            "A data cable or TAP lost carrier or was replaced during the guest pause.",
        )
        _need(
            _status(start["running"], "running")
            and _command(paused["stop"], "stop")
            and _status(paused["paused"], "paused")
            and _command(resumed["resume"], "cont")
            and _status(resumed["running"], "running")
            and resumed["reason"] == "requested",
            "QEMU did not report a requested running, paused and running sequence.",
        )
        milestones = [
            start["epoch_ns"],
            paused["stop"]["started_ns"],
            paused["stop"]["done_ns"],
            paused["paused"]["started_ns"],
            paused["paused"]["done_ns"],
            paused["epoch_ns"],
            end["epoch_ns"],
            resumed["resume"]["started_ns"],
            resumed["resume"]["done_ns"],
            resumed["running"]["started_ns"],
            resumed["running"]["done_ns"],
            resumed["epoch_ns"],
            verified["epoch_ns"],
        ]
        _need(
            milestones == sorted(milestones),
            "The QEMU and carrier readings are out of order.",
        )
        names = [
            e["event"]
            for e in resumed["events"]
            if e["event"] in {"STOP", "RESUME", "RESET"}
        ]
        _need(
            names == ["STOP", "RESUME"],
            "QEMU did not show one STOP and one RESUME without a reset.",
        )
        held = resumed["resume"]["started_ns"] - paused["stop"]["done_ns"]
        _need(
            round(hold_s * NS) <= held <= round((hold_s + RESUME_GRACE_S) * NS),
            "The guest pause was outside its requested hold and controller deadline.",
        )
        _, opened, closed, after = readings
        _need(
            all(
                opened[point]["rx_packets"] == closed[point]["rx_packets"]
                and opened[point]["tx_packets"] <= closed[point]["tx_packets"]
                and closed[point]["rx_packets"] <= after[point]["rx_packets"]
                for point in tap_points
            ),
            "A TAP recorded packets from the guest while QEMU was paused, or a counter reset.",
        )
        # A paused QEMU stops reading its TAPs, so their own counters stand still.
        # The switch's cable interfaces keep counting what arrives for the guest.
        toward = sum(
            closed[p]["rx_packets"] - opened[p]["rx_packets"] for p in map(str, own)
        )
        from_guest = sum(
            after[p]["rx_packets"] - closed[p]["rx_packets"] for p in tap_points
        )
        _need(
            toward > 0,
            "The data cables brought no packet toward the paused guest.",
        )
        _need(
            from_guest > 0,
            "The TAP interfaces counted no packet from the resumed guest.",
        )
        before_uptime = lab_reboot.uptime_ns(start["uptime"], "mikrotik_chr")
        after_uptime = lab_reboot.uptime_ns(verified["uptime"], "mikrotik_chr")
        elapsed = verified["mono_ns"] - end["mono_ns"]
        _need(
            start["qemu_pid"] == verified["qemu_pid"] > 0
            and after_uptime >= before_uptime
            and after_uptime > elapsed,
            "The RouterOS uptime and QEMU process did not establish continuity after the guest resumed.",
        )
        recovered = lab_reboot.recovery_proof(
            folder, events, switch, restoring, items, "guest_resume"
        )
        _need(
            recovered["verdict"] == "pass"
            and resumed["mono_ns"] <= recovered["mono_ns"] <= verified["mono_ns"]
            and 0 <= elapsed <= round(deadline_s * NS),
            "The guest did not pass the recovery state checks within the recovery deadline.",
        )
        result.update(
            verdict="pass",
            held_s=held / NS,
            cables=len(own),
            packets_toward_paused_guest=toward,
            packets_from_resumed_guest=from_guest,
            uptime_before_s=before_uptime / NS,
            uptime_after_s=after_uptime / NS,
            recovered_s=(recovered["mono_ns"] - end["mono_ns"]) / NS,
        )
    except (
        intent.IntentError,
        lab.LabError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
    ) as error:
        result["reason"] = str(error)
    return result


if __name__ == "__main__":
    try:
        with lab.stop_on_signals():
            _controller(lab.Qemu(**json.loads(sys.argv[1])), float(sys.argv[2]))
    except (Exception, lab.Stopped) as error:
        with suppress(BrokenPipeError):
            print(json.dumps({"error": str(error)}), flush=True)
        sys.exit(1)
