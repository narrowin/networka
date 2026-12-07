"""A missed start deadline names the state checks that still failed, and where."""

import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from network_toolkit import intent, lab, labtest
from network_toolkit.intent import IntentItem, IntentReport, IntentResult

MLAG = IntentItem(device="dc2-core1", check="mlag", expected={"connected": True})
STP = IntentItem(device="dc1-core1", check="stp", expected={"enabled": False})


def _report(*results: tuple[IntentItem, IntentResult]) -> IntentReport:
    verdict = "pass" if all(r.verdict == "pass" for _, r in results) else "fail"
    return IntentReport(verdict=verdict, results=list(results), evidence={})


def _start(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run: Any) -> str:
    monkeypatch.setattr(intent, "run_intent", run)
    session = SimpleNamespace(
        directory=tmp_path, lab=SimpleNamespace(name="lab"), mark=lambda *_a, **_k: {}
    )
    test = SimpleNamespace(start_deadline_s=0.2)
    with pytest.raises(lab.LabError) as error:
        labtest._pass_before_start(None, session, test, [MLAG, STP], {})  # type: ignore[arg-type]
    return str(error.value)


def test_the_error_names_the_failing_check_and_its_device(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def run(*_args: Any, **_kwargs: Any) -> IntentReport:
        return _report(
            (MLAG, IntentResult({"connected": True}, {"connected": False}, "fail")),
            (STP, IntentResult({"enabled": False}, {"enabled": False}, "pass")),
        )

    message = _start(monkeypatch, tmp_path, run)

    assert message == (
        "The lab state checks did not pass within the 0.2 s start deadline; "
        "still failing on try 1: dc2-core1 mlag: "
        "expected {'connected': True}, observed {'connected': False}"
    )


def test_an_undecided_check_gives_its_reason(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def run(*_args: Any, **_kwargs: Any) -> IntentReport:
        reason = "DeviceConnectionError: timed out"
        return _report((MLAG, IntentResult({"connected": True}, None, "error", reason)))

    message = _start(monkeypatch, tmp_path, run)

    assert message.endswith(
        "still failing on try 1: dc2-core1 mlag: DeviceConnectionError: timed out"
    )


def test_a_try_that_never_finished_is_named(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def run(*_args: Any, **_kwargs: Any) -> IntentReport:
        time.sleep(5)
        raise AssertionError

    message = _start(monkeypatch, tmp_path, run)

    assert message == (
        "The lab state checks did not pass within the 0.2 s start deadline; "
        "no try of the checks finished"
    )


def test_the_start_check_reads_the_devices_in_parallel(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    parallel: list[bool] = []

    def run(*_args: Any, **kwargs: Any) -> IntentReport:
        parallel.append(kwargs["parallel"])
        return _report(
            (MLAG, IntentResult({"connected": True}, {"connected": False}, "fail"))
        )

    _start(monkeypatch, tmp_path, run)

    assert parallel and all(parallel)
