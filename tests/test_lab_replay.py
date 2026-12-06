"""Replay of one saved lab run gives the saved result and report byte for byte (ADR 0006)."""

import shutil
from pathlib import Path

import pytest

from network_toolkit import labtest

# A cable-delay run of the Small MLAG lab, saved on 2026-11-27 and kept unchanged.
RUN = Path(__file__).parent / "fixtures" / "lab-runs" / "cable-delay"


@pytest.mark.skipif(
    shutil.which("tshark") is None, reason="replay decodes the captures with TShark"
)
def test_replay_gives_the_saved_result_and_report(tmp_path: Path) -> None:
    folder = shutil.copytree(RUN, tmp_path / "cable-delay")

    result, same = labtest.replay(folder)

    assert same
    assert result["verdict"] == "pass"
    assert (folder / labtest.REPORT_FILE).read_bytes() == (
        RUN / labtest.REPORT_FILE
    ).read_bytes()
