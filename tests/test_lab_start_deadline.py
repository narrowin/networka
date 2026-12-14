"""A missed start deadline is FAIL when the devices showed a wrong state, else ERROR."""

import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from network_toolkit import intent, lab, labtest
from network_toolkit.intent import IntentItem, IntentReport, IntentResult
from network_toolkit.platforms.mikrotik_routeros.intent import RESOURCE

MLAG = IntentItem(device="dc2-core1", check="mlag", expected={"connected": True})

TEST = """name: baseline
purpose: Forward between the two hosts.
lab: lab.yaml
steps:
  - name: Steady traffic
    action: {observe: true}
    hold_s: 1
    max_outage_s: {host1-to-host2: 0}
    expected: Every ping arrives.
"""

LAB = """start_deadline_s: 120
streams:
  - {name: host1-to-host2, from: host1:eth1, to: host2:eth1}
state:
  - name: Both switches run 7.26.
    checks:
      - {device: switch1, check: version, expected: "7.26"}
      - {device: switch2, check: version, expected: "7.26"}
switch_log: syslog/switches.log
"""


def _start(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run: Any) -> list[dict]:
    monkeypatch.setattr(intent, "run_intent", run)
    marks: list[dict] = []
    session = SimpleNamespace(
        directory=tmp_path,
        lab=SimpleNamespace(name="lab"),
        mark=lambda name, **data: marks.append({"name": name, **data}),
    )
    test = SimpleNamespace(start_deadline_s=0.2)
    with pytest.raises(lab.LabError) as error:
        labtest._pass_before_start(None, session, test, [MLAG], {})  # type: ignore[arg-type]
    assert str(error.value) == (
        "The lab state checks did not pass within the 0.2 s start deadline"
    )
    return marks


def test_a_missed_deadline_is_recorded_for_the_judge(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    parallel: list[bool] = []

    def run(*_args: Any, **kwargs: Any) -> IntentReport:
        parallel.append(kwargs["parallel"])
        result = IntentResult({"connected": True}, {"connected": False}, "fail")
        return IntentReport("fail", [(MLAG, result)], {})

    marks = _start(monkeypatch, tmp_path, run)

    assert marks[0]["name"] == "start_state_checked"
    assert marks[-1] == {"name": "start_deadline_missed", "deadline_s": 0.2}
    assert parallel and all(parallel)


def test_a_try_that_never_finished_still_records_the_miss(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def run(*_args: Any, **_kwargs: Any) -> IntentReport:
        time.sleep(5)
        raise AssertionError

    marks = _start(monkeypatch, tmp_path, run)

    assert [m["name"] for m in marks] == ["start_deadline_missed"]


def _reading(version: str | None, error: str | None = None) -> dict[str, Any]:
    output = None if version is None else json.dumps({"version": version})
    reply = {"command": RESOURCE, "output": output, "error": error}
    return {"reader": "read_version", "args": [], "replies": {RESOURCE: reply}}


def _folder(
    tmp_path: Path, tries: list[dict[str, dict]], *, missed: bool = True
) -> Path:
    """Evidence of a run that stopped in its start tries, one reading per device."""
    (tmp_path / "test.yaml").write_text(TEST)
    (tmp_path / "lab.yaml").write_text(LAB)
    started = {"test": "baseline", "lab": "lab", "format": labtest.EVIDENCE_FORMAT}
    events = [{"name": "test_started", "epoch_ns": 1, "mono_ns": 1, **started}]
    for number, readings in enumerate(tries, 1):
        devices = {
            device: {"device_type": "mikrotik_routeros", "readings": [reading]}
            for device, reading in readings.items()
        }
        folder = tmp_path / "recovery" / "0" / str(number)
        folder.mkdir(parents=True)
        (folder / intent.EVIDENCE_FILE).write_text(
            json.dumps({"format": intent.EVIDENCE_FORMAT, "devices": devices})
        )
        events.append(
            {
                "name": "start_state_checked",
                "epoch_ns": 1 + number,
                "mono_ns": 1 + number,
                "switch": "lab",
                "number": 0,
                "try_number": number,
                "verdict": "fail",
            }
        )
    if missed:
        events.append(
            {
                "name": "start_deadline_missed",
                "epoch_ns": 9,
                "mono_ns": 9,
                "deadline_s": 120,
            }
        )
    reason = "The lab state checks did not pass within the 120 s start deadline"
    events.append(
        {"name": "run_error", "epoch_ns": 10, "mono_ns": 10, "reason": reason}
    )
    (tmp_path / labtest.EVENTS_FILE).write_text(
        "".join(json.dumps(e) + "\n" for e in events)
    )
    return tmp_path


def test_a_wrong_device_state_at_the_deadline_is_fail(tmp_path: Path) -> None:
    folder = _folder(
        tmp_path,
        [
            {"switch1": _reading("7.25"), "switch2": _reading("7.26")},
            {"switch1": _reading("7.26"), "switch2": _reading("7.25")},
        ],
    )

    result = labtest.evaluate(folder)

    assert result["verdict"] == "fail"
    assert result["reasons"][0] == (
        "The devices showed a state other than the expected one on try 2, the last "
        'before the 120 s start deadline: switch2 version: expected "7.26", '
        'observed "7.25".'
    )
    start = result["state"]["start"]
    assert (start["try_number"], start["verdict"]) == (2, "fail")
    assert [c["observed"] for c in start["state_checks"][0]["checks"]] == [
        "7.26",
        "7.25",
    ]
    report = labtest.report(folder, result)
    assert report.startswith("# FAIL — baseline")
    assert "start deadline of 120 s passed" in report


def test_the_switch_log_window_never_started(tmp_path: Path) -> None:
    folder = _folder(tmp_path, [{"switch1": _reading("7.25")}])

    result = labtest.evaluate(folder)

    assert result["switch_log"] == {
        "file": "syslog/switches.log",
        "saved": False,
        "started": False,
    }
    assert (
        "The run stopped before the switch log window started, so the log rules "
        "are not judged." in result["reasons"]
    )
    assert not any("was not saved" in reason for reason in result["reasons"])


def test_a_device_that_answered_with_an_error_keeps_error(tmp_path: Path) -> None:
    failed = _reading(None, "Connection failed for switch2: timed out")
    folder = _folder(tmp_path, [{"switch1": _reading("7.25"), "switch2": failed}])

    result = labtest.evaluate(folder)

    assert result["verdict"] == "error"
    assert result["state"]["start"]["verdict"] == "error"
    assert result["reasons"][0].startswith(
        "On try 1, the last before the 120 s start deadline, these checks did not "
        'pass, and not all of them show the device\'s state: switch1 version: expected "7.26"'
    )


def test_a_missed_deadline_without_a_finished_try_keeps_error(tmp_path: Path) -> None:
    result = labtest.evaluate(_folder(tmp_path, []))

    assert result["verdict"] == "error"
    assert result["reasons"][0] == (
        "No try of the lab state checks finished within the 120 s start deadline."
    )


def test_a_run_stopped_for_another_reason_keeps_error(tmp_path: Path) -> None:
    folder = _folder(tmp_path, [{"switch1": _reading("7.25")}], missed=False)

    result = labtest.evaluate(folder)

    assert result["verdict"] == "error"
    assert "start" not in result["state"]
