"""Replay of a saved lab run gives the saved result and report byte for byte (ADR 0006)."""

import json
import shutil
import struct
from pathlib import Path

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


@pytest.mark.skipif(
    shutil.which("tshark") is None, reason="replay decodes the captures with TShark"
)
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


@pytest.mark.skipif(
    shutil.which("tshark") is None, reason="replay decodes the captures with TShark"
)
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


@pytest.mark.skipif(
    shutil.which("tshark") is None, reason="replay decodes the captures with TShark"
)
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


@pytest.mark.skipif(
    shutil.which("tshark") is None, reason="replay decodes the captures with TShark"
)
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
    data, offset = source.read_bytes(), 24
    while True:
        second, micros, length, _ = struct.unpack_from("<4I", data, offset)
        request = data[offset + 16 : offset + 16 + length]
        offset += 16 + length
        # An echo request (type 8) over IPv4 with the ICMP identifier of the stream, 1.
        if (
            second == cut_s
            and request[12:14] == b"\x08\x00"
            and request[34:35] == b"\x08"
            and request[38:40] == b"\x00\x01"
        ):
            break
    # The reply swaps the MAC and IP addresses and has type 0. Its ICMP checksum stays
    # that of the request, which TShark decodes all the same.
    reply = request[6:12] + request[:6] + request[12:26]
    reply += request[30:34] + request[26:30] + b"\x00" + request[35:]
    for pcap, frame, later in (
        (destination, request, 100),
        (destination, reply, 200),
        (source, reply, 300),
    ):
        header = struct.pack("<4I", second, micros + later, length, length)
        with pcap.open("ab") as file:
            file.write(header + frame)


@pytest.mark.skipif(
    shutil.which("tshark") is None, reason="replay decodes the captures with TShark"
)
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
