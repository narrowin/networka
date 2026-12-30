"""Replay of a saved lab run gives the saved result and report byte for byte (ADR 0006)."""

import json
import shutil
import struct
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from network_toolkit import intent, lab_summary, labtest

RUNS = Path(__file__).parent / "fixtures" / "lab-runs"
# A cable-delay run of the Small MLAG lab, saved on 2026-11-27 and kept unchanged.
RUN = RUNS / "cable-delay"

# Two runs that show the frame-rate check, saved on 2026-12-26 with RouterOS 7.26rc4.
# Their lab files are in https://github.com/narrowin/mikrotik-mlag-testsuite, commit 2a81c245:
# - shared-mac: the lab tests/small-shared-mac and its test shared-mac. One MAC on two
#   MLAG bonds starts a storm of sync frames (EtherType 0x88B5) on the peer link. The
#   storm loses pings in the quiet window, so the run stops before its step.
# - healthy-peer-link: the lab tests/small with the lab.yaml and test.yaml of this fixture,
#   which add the frame_rate entry and a baseline test to it.
# Both ran on copies of these labs, named plsup-shared-mac and plsup-healthy.
# Only the captures differ from the runs. The two peer port captures of shared-mac keep the
# first 64 bytes of each frame, for size. The captures of healthy-peer-link leave out the
# MNDP, CDP and LLDP frames, which carry the software ID of the switches.
#
# cable-cut: a run that cuts both access uplink cables on purpose, saved on 2026-12-29 with
# RouterOS 7.26rc4. Its lab tests/medium-rstp and its test access-uplink-loss are in the
# same repository, commit 47c9c05e. The run held the last cable step for 6 s instead of 50 s.
# This copy leaves out the MNDP, CDP and LLDP frames and, for size, the MLAG state samples
# with their entries in test.yaml and events.jsonl. Its result.json and report.md come from
# judging this copy again, as the run is older than the row for a deliberate interruption.
#
# Five more runs of 2026-12-29 with RouterOS 7.26rc4, each cut to what its judges read. All
# leave out other watches, checks, streams and captures, and frames that no judge of the copy
# reads, also the MNDP, CDP and LLDP frames. Some ping logs, state checks and recovery tries
# are left out as well. result.json and report.md come from judging the copies again. The lab
# files are in the same repository, with small changes for the run such as shorter holds:
# commit 5b96f182 for paused-guest and vrrp-backup-reboot, commit 47c9c05e for the others.
# - paused-guest: tests/two-pair, freeze-a-primary. The pause of switch-a1 passes; the run is
#   fail, as the stream through it stopped for 20 s. The path checks, which had no complete
#   capture, are left out. Of topology-data.json only the names, kinds and links stay.
# - shared-mac-burst: tests/small-shared-mac-bystanders, duplicate-burst-secondary-long-silent.
#   The run was fail for a storm on the peer link, as in shared-mac. This copy passes, as it
#   leaves out the peer link.
# - vrrp-backup-reboot: tests/small-rstp-vrrp, backup-reboot. The run was fail, as the virtual
#   address lost 3 pings. This copy passes, as it leaves out that stream. It keeps every
#   eighth host-entry sample, with interval_s and the sample counts changed to match.
# - transport-streams: tests/small-l34, baseline. It keeps the transport frames of the step and
#   of 0.5 s on either side.
# - flooded-frames: tests/two-pair, reboot-a-secondary. Flood frames came back to their sender.

NEEDS_TSHARK = pytest.mark.skipif(
    shutil.which("tshark") is None, reason="replay decodes the captures with TShark"
)
PAUSE = "Pause the MLAG primary of pair A"
BURST = "Both hosts send the shared MAC through the MLAG secondary"
REBOOT = "Reboot the VRRP backup"
PORT = (41004).to_bytes(2, "big")  # The port of host1 in both transport streams.


def _copy(name: str, tmp_path: Path) -> Path:
    return shutil.copytree(RUNS / name, tmp_path / name)


def _raise_limit(folder: Path, limit: str) -> None:
    """Raise this limit of 5 s in the test to 60 s."""
    test = folder / labtest.TEST_FILE
    text = test.read_text()
    assert text.count(limit) == 1
    test.write_text(text.replace(limit, limit.removesuffix("5") + "60"))


def _frames(pcap: Path) -> list[tuple[int, bytes]]:
    """Each frame of a capture with its time in epoch µs."""
    data, offset, frames = pcap.read_bytes(), 24, []
    while offset < len(data):
        second, micros, length, _ = struct.unpack_from("<4I", data, offset)
        offset += 16
        frames.append((second * 1_000_000 + micros, data[offset : offset + length]))
        offset += length
    return frames


def _save_frames(pcap: Path, frames: list[tuple[int, bytes]]) -> None:
    """Write whole frames back in time order, behind the file header of the capture."""
    data = pcap.read_bytes()[:24]
    for time_us, frame in sorted(frames, key=lambda item: item[0]):
        stamp = divmod(time_us, 1_000_000)
        data += struct.pack("<4I", *stamp, len(frame), len(frame)) + frame
    pcap.write_bytes(data)


def _change_events(folder: Path, change: Callable[[dict[str, Any]], None]) -> None:
    """Let `change` edit each event of the run in place."""
    path = folder / labtest.EVENTS_FILE
    events = [json.loads(line) for line in path.read_text().splitlines()]
    for event in events:
        change(event)
    path.write_text("".join(f"{json.dumps(event)}\n" for event in events))


@NEEDS_TSHARK
def test_replay_gives_the_saved_result_and_report(tmp_path: Path) -> None:
    folder = shutil.copytree(RUN, tmp_path / "cable-delay")
    with pytest.raises(labtest.LabTestError, match="the evidence has format 3"):
        labtest.replay(folder)

    # This run's items still have the same meaning. Exercise the current judge
    # against its recorded replies and captures in the temporary copy.
    events = folder / labtest.EVENTS_FILE
    first, rest = events.read_text().split("\n", 1)
    started = json.loads(first)
    started["format"] = labtest.EVIDENCE_FORMAT
    events.write_text(f"{json.dumps(started)}\n{rest}")

    with pytest.raises(labtest.LabTestError, match="the evidence has format 1"):
        labtest.replay(folder)

    for path in folder.rglob(intent.EVIDENCE_FILE):
        evidence = json.loads(path.read_text())
        evidence["format"] = intent.EVIDENCE_FORMAT
        path.write_text(json.dumps(evidence))

    result, differs = labtest.replay(folder)

    assert differs == []
    assert result["verdict"] == "pass"
    assert all("control" not in step for step in result["steps"])


@pytest.mark.parametrize(
    ("control", "message"),
    [
        (None, "must be text"),
        ("missing", "must name a ping stream"),
        ("meter", "must name a ping stream"),
        ("host1-to-host2", "needs another ping stream"),
    ],
)
def test_a_control_requires_two_ping_streams(
    tmp_path: Path, control: str | None, message: str
) -> None:
    # One ping stream and one transport stream give two limits but only one ping path.
    source = RUNS / "healthy-peer-link"
    lab = yaml.safe_load((source / labtest.LAB_FILE).read_text())
    lab["streams"] = lab["streams"][:1]
    lab["transport_streams"] = [
        {
            "name": "meter",
            "protocol": "udp",
            "from": "host2:bond0",
            "to": "host3:bond0",
            "from_port": 41061,
            "to_port": 41000,
        }
    ]
    test = yaml.safe_load((source / labtest.TEST_FILE).read_text())
    [step] = test["steps"]
    step["max_outage_s"] = {"host1-to-host2": 0, "meter": 0}
    step["control"] = control
    (tmp_path / labtest.LAB_FILE).write_text(yaml.safe_dump(lab))
    (tmp_path / labtest.TEST_FILE).write_text(yaml.safe_dump(test))

    with pytest.raises(labtest.LabTestError, match=f"step 1: control: .*{message}"):
        labtest.load_test(tmp_path / labtest.TEST_FILE, tmp_path / labtest.LAB_FILE)


@NEEDS_TSHARK
@pytest.mark.parametrize(
    ("dropped", "frame_limit", "expected"),
    [(False, 300, "pass"), (True, 300, "error"), (True, 47, "fail")],
)
def test_replay_and_summary_with_a_control(
    tmp_path: Path, dropped: bool, frame_limit: int, expected: str
) -> None:
    folder = shutil.copytree(RUNS / "healthy-peer-link", tmp_path / "baseline")
    test = folder / labtest.TEST_FILE
    data = yaml.safe_load(test.read_text())
    data["steps"][0]["control"] = "host1-to-host2"
    test.write_text(yaml.safe_dump(data))
    if dropped:
        # No ping was lost, but this capture can no longer establish that fact.
        log = folder / "captures" / "host1-bond0.log"
        log.write_text(log.read_text().replace("0 packets dropped", "1 packet dropped"))
    # Both ends recorded 48 sync frames, independently of the ping captures.
    lab = folder / labtest.LAB_FILE
    data = yaml.safe_load(lab.read_text())
    data["frame_rate"][0]["max_frames"] = frame_limit
    lab.write_text(yaml.safe_dump(data))

    result = labtest.evaluate(folder)
    report = labtest.report(folder, result)
    (folder / labtest.RESULT_FILE).write_bytes(labtest.result_bytes(result))
    (folder / labtest.REPORT_FILE).write_text(report)
    replayed, differs = labtest.replay(folder)

    assert differs == []
    assert replayed["verdict"] == expected
    assert replayed["frame_rate"][0]["verdict"] == (
        "fail" if frame_limit < 48 else "pass"
    )
    [step] = replayed["steps"]
    assert step["control"]["verdict"] == ("error" if dropped else "pass")
    assert "control host1-to-host2" in report
    verdict, _, worst = lab_summary._test(folder)
    assert verdict == expected
    if dropped:
        assert "host1:bond0" in step["control"]["reason"]
        assert step["control"]["reason"] in report
        assert step["streams"]["host2-to-host3"]["diagnostic_only"]
        assert step["verdict"] == "error"
        assert worst is None
    else:
        assert worst is not None
        assert (worst.source, worst.destination) != ("host1", "host2")


@NEEDS_TSHARK
@pytest.mark.parametrize(
    ("name", "verdict", "highest"),
    [("shared-mac", "fail", [2225, 2224]), ("healthy-peer-link", "pass", [48, 48])],
)
def test_replay_judges_the_sync_frames_on_the_peer_link(
    tmp_path: Path, name: str, verdict: str, highest: list[int]
) -> None:
    folder = shutil.copytree(RUNS / name, tmp_path / name)

    result, differs = labtest.replay(folder)

    assert differs == []
    assert result["verdict"] == verdict
    [check] = result["frame_rate"]
    assert check["verdict"] == verdict
    assert [row["highest_window"] for row in check["points"]] == highest
    reasons = [r for r in result["reasons"] if "Frame-rate check peer-link-sync" in r]
    assert len(reasons) == (verdict == "fail")


@NEEDS_TSHARK
def test_a_deliberate_cable_cut_passes_without_a_verdict_of_its_own(
    tmp_path: Path,
) -> None:
    folder = shutil.copytree(RUNS / "cable-cut", tmp_path / "cable-cut")

    result, differs = labtest.replay(folder)

    assert differs == []
    assert result["verdict"] == "pass"
    steps = {step["name"]: step for step in result["steps"]}
    cut = steps["Disconnect the secondary access uplink cable"]["streams"]
    assert {name: (row["sent"], row["delivered"]) for name, row in cut.items()} == {
        "host1-to-host2": (58, 0),
        "host2-to-host1": (57, 0),
        "host1-via-switch1-to-host2": (57, 0),
        "host1-via-switch2-to-host2": (58, 0),
    }
    back = "Reconnect the secondary access uplink cable"
    for row in cut.values():
        assert row["verdict"] is None
        assert row["recovery_step"] == back
    for row in steps[back]["streams"].values():
        assert row["verdict"] == "pass"
        assert 1 < row["lower_s"] < row["upper_s"] < row["limit_s"]


def _deliver_a_ping_during_the_cut(captures: Path) -> None:
    """Complete one lost ping of host1-to-host2 in the captures of both hosts."""
    cut_s = 1798544695  # The cable was down from 1798544692.35 to 1798544698.36.
    source, destination = captures / "host1-eth1.pcap", captures / "host2-bond0.pcap"
    # An echo request (type 8) over IPv4 with the ICMP identifier of the stream, 1.
    time_us, request = next(
        (time_us, frame)
        for time_us, frame in _frames(source)
        if time_us // 1_000_000 == cut_s
        and frame[12:14] == b"\x08\x00"
        and frame[34:35] == b"\x08"
        and frame[38:40] == b"\x00\x01"
    )
    # The reply swaps the MAC and IP addresses and has type 0. Its ICMP checksum stays
    # that of the request, which TShark decodes all the same.
    reply = request[6:12] + request[:6] + request[12:26]
    reply += request[30:34] + request[26:30] + b"\x00" + request[35:]
    arrived = [(time_us + 100, request), (time_us + 200, reply)]
    _save_frames(destination, _frames(destination) + arrived)
    _save_frames(source, [*_frames(source), (time_us + 300, reply)])


@NEEDS_TSHARK
def test_a_ping_through_a_cut_cable_gives_an_error(tmp_path: Path) -> None:
    folder = shutil.copytree(RUNS / "cable-cut", tmp_path / "cable-cut")
    _deliver_a_ping_during_the_cut(folder / "captures")

    result, differs = labtest.replay(folder)

    assert differs == [labtest.RESULT_FILE, labtest.REPORT_FILE]
    assert result["verdict"] == "error"
    back = "Reconnect the secondary access uplink cable"
    reading = result["cable_restoration"][back]["streams"]
    assert {name: row["delivered"] for name, row in reading.items()} == {
        "host1-to-host2": 1,
        "host2-to-host1": 0,
        "host1-via-switch1-to-host2": 0,
        "host1-via-switch2-to-host2": 0,
    }
    steps = {step["name"]: step for step in result["steps"]}
    cut = steps["Disconnect the secondary access uplink cable"]["streams"]
    assert {name: row["verdict"] for name, row in cut.items()} == {
        "host1-to-host2": "error",
        "host2-to-host1": None,
        "host1-via-switch1-to-host2": None,
        "host1-via-switch2-to-host2": None,
    }
    assert "did not show an interruption" in cut["host1-to-host2"]["reason"]


@NEEDS_TSHARK
def test_a_guest_pause_counts_what_the_cables_bring(tmp_path: Path) -> None:
    folder = _copy("paused-guest", tmp_path)

    result, differs = labtest.replay(folder)

    assert differs == []
    assert result["verdict"] == "fail"  # The stream stopped for longer than its limit.
    pause = result["guest_pauses"][PAUSE]
    assert pause["verdict"] == "pass"
    assert pause["held_s"] == pytest.approx(20.011, abs=0.001)
    # The TAPs, which a paused QEMU does not read, counted only 2 of the 371 packets.
    assert pause["packets_toward_paused_guest"] == 371
    assert pause["packets_from_resumed_guest"] == 795
    assert pause["recovered_s"] == pytest.approx(9.652, abs=0.001)


@NEEDS_TSHARK
@pytest.mark.parametrize(
    ("case", "verdict", "reason"),
    [
        ("unchanged", "pass", None),
        ("no packet arrives", "error", "brought no packet toward the paused guest"),
        ("guest still sends", "error", "packets from the guest while QEMU was paused"),
    ],
)
def test_a_guest_pause_without_evidence_gives_an_error(
    tmp_path: Path, case: str, verdict: str, reason: str | None
) -> None:
    """Change only counters read at the end of the pause, just before the resume.

    A limit of 60 s for the stream leaves the verdict of the run to the pause.
    """
    folder = _copy("paused-guest", tmp_path)
    _raise_limit(folder, "&failover-limit 5")
    opened: dict[str, Any] = {}

    def change(event: dict[str, Any]) -> None:
        if event["name"] == "guest_pause_observed":
            opened.update(event["interfaces"])
        elif event["name"] == "guest_resume_start":
            closed = event["interfaces"]
            if case == "guest still sends":
                closed["switch-a1:tap1"]["rx_packets"] += 1
            elif case == "no packet arrives":
                for cable in ("switch-a1:eth1", "switch-a1:eth2", "switch-a1:eth3"):
                    closed[cable]["rx_packets"] = opened[cable]["rx_packets"]

    _change_events(folder, change)

    result, _ = labtest.replay(folder)

    pause = result["guest_pauses"][PAUSE]
    assert result["verdict"] == pause["verdict"] == verdict
    if reason:
        assert reason in pause["reason"]


@NEEDS_TSHARK
def test_a_burst_from_a_shared_mac_arrives_once_and_then_stays_silent(
    tmp_path: Path,
) -> None:
    folder = _copy("shared-mac-burst", tmp_path)

    result, differs = labtest.replay(folder)

    assert differs == []
    assert result["verdict"] == "pass"
    sent = result["distribution"][BURST]
    assert (sent["verdict"], sent["lost"], sent["duplicates"]) == ("pass", 0, 0)
    [group] = sent["groups"]
    assert [(m["point"], m["flows"], m["packets"]) for m in group["members"]] == [
        ("switch1:eth3", 0, 0),
        ("switch2:eth3", 175, 1400),
    ]
    burst, *silent = [
        {row["point"]: row["frames"] for row in step["frame_counts"]}
        for step in result["steps"]
        if "frame_counts" in step
    ]
    points = ["switch1:eth2", "switch1:eth3", "switch2:eth2", "switch2:eth3"]
    assert burst == dict(zip(points, (1, 1, 148, 1400), strict=True))
    assert silent == [dict.fromkeys(points, 0)] * 3


@NEEDS_TSHARK
@pytest.mark.parametrize(
    ("copies", "verdict", "reason"),
    [
        ({"host3-bond0": 0}, "fail", "The receiver did not capture every packet"),
        ({"switch2-eth3": 0, "switch1-eth3": 1}, "fail", "used more than one member"),
        ({"host2-shared-mac": 0}, "error", "Source captures do not prove every UDP"),
    ],
)
def test_a_burst_with_a_lost_or_diverted_datagram_does_not_pass(
    tmp_path: Path, copies: dict[str, int], verdict: str, reason: str
) -> None:
    """Leave this many copies of the last datagram of the burst in each capture."""
    folder = _copy("shared-mac-burst", tmp_path)
    captures = folder / "captures"
    # The datagrams of the burst are UDP (17) to port 47000.
    time_us, datagram = next(
        (time_us, frame)
        for time_us, frame in reversed(_frames(captures / "host3-bond0.pcap"))
        if frame[23] == 17 and frame[36:38] == (47000).to_bytes(2, "big")
    )
    for name, count in copies.items():
        pcap = captures / f"{name}.pcap"
        # The end of the payload names the datagram: its marker, flow and round.
        others = [item for item in _frames(pcap) if item[1][-11:] != datagram[-11:]]
        _save_frames(pcap, others + [(time_us, datagram)] * count)

    result, _ = labtest.replay(folder)

    assert result["verdict"] == verdict
    assert result["distribution"][BURST]["verdict"] == verdict
    assert reason in result["distribution"][BURST]["reason"]


@NEEDS_TSHARK
def test_one_frame_from_the_shared_mac_in_a_silent_step_fails(tmp_path: Path) -> None:
    """Copy a ping of host1 to the cable of host2, 2 s into a silent step.

    A datagram of the burst would fail the distribution check as well, which counts
    them in the whole capture.
    """
    folder = _copy("shared-mac-burst", tmp_path)
    silent = "Both shared MAC senders are silent, next 120 s"
    [start_us] = [
        event["epoch_ns"] // 1_000
        for event in map(
            json.loads, (folder / labtest.EVENTS_FILE).read_text().splitlines()
        )
        if event.get("step") == silent
    ]
    ping = next(
        frame
        for _, frame in _frames(folder / "captures" / "switch2-eth2.pcap")
        if frame[6:12] == bytes.fromhex("020000000001")
    )
    pcap = folder / "captures" / "switch2-eth3.pcap"
    _save_frames(pcap, [*_frames(pcap), (start_us + 2_000_000, ping)])

    result, _ = labtest.replay(folder)

    assert result["verdict"] == "fail"
    assert result["distribution"][BURST]["verdict"] == "pass"
    [step] = [step for step in result["steps"] if step["verdict"] != "pass"]
    assert step["name"] == silent
    [row] = [row for row in step["frame_counts"] if row["verdict"] != "pass"]
    assert (row["point"], row["frames"]) == ("switch2:eth3", 1)
    assert row["reason"] == "above the maximum of 0"


@NEEDS_TSHARK
def test_a_router_reboot_keeps_the_virtual_mac_on_its_port(tmp_path: Path) -> None:
    folder = _copy("vrrp-backup-reboot", tmp_path)

    result, differs = labtest.replay(folder)

    assert differs == []
    assert result["verdict"] == "pass"
    reboot = result["reboots"][REBOOT]
    assert reboot["verdict"] == "pass"
    assert (reboot["before_uptime_s"], reboot["after_uptime_s"]) == (64, 12)
    assert reboot["elapsed_s"] == pytest.approx(18.921, abs=0.001)
    assert reboot["recovered_s"] == pytest.approx(35.135, abs=0.001)
    assert result["host_watch"]["verdict"] == "pass"
    for device, steady in (("switch1", 2), ("switch2", 3)):
        reading = result["host_watch"]["devices"][device]
        assert list(reading["samples_per_step"].values()) == [steady, 11, 30, 8]
        [entry] = reading["entries"].values()
        assert [change["port"] for change in entry["changes"]] == ["bond-vrrp-primary"]


@NEEDS_TSHARK
@pytest.mark.parametrize(
    ("step", "first"), [(REBOOT, 5), ("After the backup rejoins", 16)]
)
def test_a_virtual_mac_on_another_port_fails(
    tmp_path: Path, step: str, first: int
) -> None:
    """Three samples of switch2 in a row give the port of the VRRP backup."""
    folder = _copy("vrrp-backup-reboot", tmp_path)
    path = folder / "host-entries" / "switch2.jsonl"
    rows = path.read_text().splitlines(keepends=True)
    for n in range(first, first + 3):
        rows[n] = rows[n].replace("bond-vrrp-primary", "bond-vrrp-backup")
    path.write_text("".join(rows))

    result, _ = labtest.replay(folder)

    assert result["verdict"] == "fail"
    watch = result["host_watch"]
    assert watch["verdict"] == "fail"
    assert watch["reason"] == (
        "switch2 learned 00:00:5e:00:01:14 away from bond-vrrp-primary"
    )
    [entry] = watch["devices"]["switch2"]["entries"].values()
    wrong = {name: row["unexpected"] for name, row in entry["steps"].items()}
    assert wrong == {name: 3 if name == step else 0 for name in wrong}
    assert result["reboots"][REBOOT]["verdict"] == "pass"


@NEEDS_TSHARK
@pytest.mark.parametrize("uptime_s", [83, 30])
def test_a_router_without_a_new_boot_gives_an_error(
    tmp_path: Path, uptime_s: int
) -> None:
    """The second uptime comes 19 s after the first of 64 s.

    83 s is a router that kept running. 30 s is lower than before, but longer than the
    time since the command.
    """
    folder = _copy("vrrp-backup-reboot", tmp_path)

    def change(event: dict[str, Any]) -> None:
        if event["name"] == "reboot_uptime":
            [reply] = event["uptime"].values()
            reply["output"] = f"{uptime_s}000000000"

    _change_events(folder, change)

    result, _ = labtest.replay(folder)

    assert result["verdict"] == "error"
    reboot = result["reboots"][REBOOT]
    assert reboot["verdict"] == "error"
    assert reboot["reason"] == "The recorded uptime does not prove a new boot."
    assert result["host_watch"]["verdict"] == "pass"


@NEEDS_TSHARK
def test_transport_streams_arrive_and_cross_their_cable(tmp_path: Path) -> None:
    folder = _copy("transport-streams", tmp_path)

    result, differs = labtest.replay(folder)

    assert differs == []
    assert result["verdict"] == "pass"
    paths = result["transport_path"]["Baseline"]["streams"]
    # Sent in the step, and the datagrams or bytes seen at both stream ends in it.
    for name, direction, sent, matched in (
        ("host1-host2-udp-via-switch1", "forward", 100, 100),
        ("host1-host2-udp-via-switch1", "reverse", 100, 99),
        ("host1-host2-tcp-via-switch1", "forward", 99, 25344),
        ("host1-host2-tcp-via-switch1", "reverse", 100, 25344),
    ):
        stream = result["transport"][name]
        window = stream["directions"][direction]["windows"]["Baseline"]
        assert stream["verdict"] == window["verdict"] == "pass"
        assert (window["sent"], window["delivered"]) == (sent, sent)
        row = paths[name]["directions"][direction]
        assert row["matched"] == matched
        assert [point["seen"] for point in row["points"]] == [matched, matched]


def _lose_a_datagram(folder: Path) -> None:
    """Host2 never gets datagram 120 of host1.

    The judge of the stream reads the worker records, the path check the captures.
    """
    log = folder / "transport" / "host1-host2-udp-via-switch1-to.jsonl"
    events = [json.loads(line) for line in log.read_text().splitlines()]
    [lost] = [e for e in events if (e["event"], e.get("sequence")) == ("received", 120)]
    events.remove(lost)
    rows = [{**event, "ordinal": n} for n, event in enumerate(events)]
    log.write_text("".join(f"{json.dumps(row)}\n" for row in rows))
    # A UDP payload starts with the identity of the stream and the datagram number.
    start = bytes.fromhex(lost["identity"]) + struct.pack("!Q", 120)
    for name in ("host2-eth1", "host2-bond0"):
        pcap = folder / "captures" / f"{name}.pcap"
        frames = _frames(pcap)
        kept = [f for f in frames if f[1][34:36] != PORT or f[1][42:66] != start]
        assert len(kept) == len(frames) - 1
        _save_frames(pcap, kept)


def _move_tcp_off_the_cable(folder: Path) -> None:
    """No TCP segment (IP protocol 6) of host1 reaches host2 on the cable to switch1."""
    pcap = folder / "captures" / "host2-eth1.pcap"
    kept = [f for f in _frames(pcap) if (f[1][23], f[1][34:36]) != (6, PORT)]
    _save_frames(pcap, kept)


@NEEDS_TSHARK
@pytest.mark.parametrize(
    ("change", "udp", "path", "reason"),
    [
        (_lose_a_datagram, "fail", "pass", "1 datagram lost"),
        (
            _move_tcp_off_the_cable,
            "pass",
            "fail",
            "tcp-via-switch1 forward: 0 of 25344 TCP payload bytes at host2:eth1",
        ),
    ],
)
def test_a_lost_datagram_or_a_stream_off_its_cable_fails(
    tmp_path: Path, change: Callable[[Path], None], udp: str, path: str, reason: str
) -> None:
    folder = _copy("transport-streams", tmp_path)
    change(folder)

    result, _ = labtest.replay(folder)

    assert result["verdict"] == "fail"
    assert reason in result["reasons"][0]
    stream = result["transport"]["host1-host2-udp-via-switch1"]
    window = stream["directions"]["forward"]["windows"]["Baseline"]
    assert stream["verdict"] == udp
    assert (window["sent"], window["delivered"]) == (100, 99 if udp == "fail" else 100)
    assert result["transport"]["host1-host2-tcp-via-switch1"]["verdict"] == "pass"
    assert result["transport_path"]["Baseline"]["verdict"] == path


@NEEDS_TSHARK
def test_flood_frames_that_return_to_their_sender_fail(tmp_path: Path) -> None:
    folder = _copy("flooded-frames", tmp_path)

    result, differs = labtest.replay(folder)

    assert differs == []
    assert result["verdict"] == "fail"
    flood, delivery = result["flood"], result["flood_delivery"]
    assert flood["verdict"] == "fail"
    assert "seen more than once across the sender's bond members" in flood["reason"]
    returned = [[98, 99, 100, 101, 661, 662], [92, 98, 99, 100, 101, 662, 663]]
    assert [row["sender_returns"] for row in flood["frames"]] == returned
    assert [row["sent"] for row in flood["frames"]] == [1044, 1046]
    # The delivery only measures: returned and doubled frames leave it pass.
    assert delivery["verdict"] == "pass"
    rows = delivery["steps"]["Reboot switch-a2"]
    assert [[r["sequence"] for r in row["sender_returns"]] for row in rows] == returned
    assert [[r["sequence"] for r in row["receiver_duplicates"]] for row in rows] == [
        [98, 99, 100, 101, 629, 630, 656],
        [92, 98, 99, 100, 101, 631, 657],
    ]
    assert [row["receiver_missing"] for row in rows] == [[], []]


def _drop_flood_frames(
    folder: Path, names: list[str], first_s: int = 0, last_s: int = 2**32
) -> None:
    """Drop the flood frames (ICMP identifiers 4 and 5) of this time from the captures."""
    for name in names:
        pcap = folder / "captures" / f"{name}.pcap"
        kept = [
            (time_us, frame)
            for time_us, frame in _frames(pcap)
            if frame[38:40] not in (b"\x00\x04", b"\x00\x05")
            or not first_s <= time_us // 1_000_000 < last_s
        ]
        _save_frames(pcap, kept)


def _without_returns(tmp_path: Path) -> Path:
    """The run flooded-frames as if no flood frame had come back to host2.

    All flood frames left through host2:eth1, so those at host2:eth2 are the returns. A
    limit of 60 s for the stream that stopped for 57 s leaves the verdict to the flood.
    """
    folder = _copy("flooded-frames", tmp_path)
    _drop_flood_frames(folder, ["host2-eth2", "host2-eth2.in"])
    _raise_limit(folder, "host1-via-secondaries-to-host2: 5")
    return folder


@NEEDS_TSHARK
def test_the_flood_check_judges_returns_and_the_quiet_window(tmp_path: Path) -> None:
    folder = _without_returns(tmp_path)

    result, _ = labtest.replay(folder)

    assert result["verdict"] == result["flood"]["verdict"] == "pass"

    # Host1 gets no flood frame for 1 s of the quiet window.
    lost_s = 1798543807, 1798543808
    _drop_flood_frames(folder, ["host1-bond0", "host1-bond0.in"], *lost_s)

    result, _ = labtest.replay(folder)

    assert result["verdict"] == result["flood"]["verdict"] == "fail"
    assert "of the quiet window did not appear once" in result["flood"]["reason"]


@NEEDS_TSHARK
def test_the_flood_delivery_measures_lost_frames_and_needs_a_sound_capture(
    tmp_path: Path,
) -> None:
    folder = _without_returns(tmp_path)
    # Host1 gets no flood frame for 3 s of the reboot step.
    lost_s = 1798543885, 1798543888
    _drop_flood_frames(folder, ["host1-bond0", "host1-bond0.in"], *lost_s)

    result, _ = labtest.replay(folder)

    # Lost frames are measured, not judged.
    assert result["verdict"] == result["flood_delivery"]["verdict"] == "pass"
    rows = result["flood_delivery"]["steps"]["Reboot switch-a2"]
    assert [[r["sequence"] for r in row["receiver_missing"]] for row in rows] == [
        list(range(753, 781)),
        list(range(754, 782)),
    ]

    log = folder / "captures" / "host1-bond0.in.log"
    log.write_text(log.read_text().replace("0 packets dropped", "3 packets dropped"))

    result, _ = labtest.replay(folder)

    delivery = result["flood_delivery"]
    assert result["verdict"] == delivery["verdict"] == "error"
    assert "dropped packets" in delivery["captures"]["host1:bond0 (in)"]


def test_a_marker_matches_in_the_routeros_and_ios_log_forms() -> None:
    marker = "networka baseline start"
    ios = "%SYS-7-USERLOG_DEBUG: Message from tty2(user id: admin): "
    lines = labtest.parse_log(
        "2026-12-11T10:00:00+00:00 switch1 script,info networka baseline start\n"
        # The collector's line form, as recorded from IOL-L2 17.18.2.
        f"2026-12-11T10:00:01.494784+00:00 dist1 132: dist1: *Dec 11 10:00:01.488: "
        f"{ios}{marker}\n"
        f"2026-12-11T10:00:02+00:00 dist2 {ios}{marker}\n"
        f"2026-12-11T10:00:03+00:00 dist1 {ios}{marker} again\n"
        f"2026-12-11T10:00:04+00:00 dist1 %SYS-5-CONFIG_I: {marker}\n"
    )

    assert [line.is_marker(marker) for line in lines] == [
        True,
        True,
        True,
        False,
        False,
    ]
