"""Replay of one saved lab run gives the saved result and report byte for byte (ADR 0006)."""

import json
import shutil
from pathlib import Path

import pytest

from network_toolkit import intent, labtest

# A cable-delay run of the Small MLAG lab, saved on 2026-11-27 and kept unchanged.
RUN = Path(__file__).parent / "fixtures" / "lab-runs" / "cable-delay"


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
