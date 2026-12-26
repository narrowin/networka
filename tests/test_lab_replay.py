"""Replay of a saved lab run gives the saved result and report byte for byte (ADR 0006)."""

import json
import shutil
from pathlib import Path

import pytest

from network_toolkit import intent, labtest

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
