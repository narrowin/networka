"""A step whose valid pings already prove an outage above its limit fails (ADR 0027)."""

from typing import Any

import pytest

from network_toolkit import labtest, traffic

STEP = "One-way cable loss"

# The host1-to-host2 outage of the cable-packet-loss run of 2026-11-28, round 2:
# the sender kept its pace for 22.4 s of lost pings, then paused until the cutoff.
OUTAGE = {
    "lost": 216,
    "lower_s": 22.409,
    "upper_s": None,
    "begins_s": 3.86837,
    "ends_s": 26.27737,
    "windows": [STEP],
}
PAUSE_AFTER = {"from_s": 26.27737, "to_s": 43.907027, "gap_s": 17.629657}


def test_a_pause_after_the_last_lost_ping_keeps_the_lower_bound() -> None:
    above = labtest._outage_above_limit([OUTAGE], [PAUSE_AFTER], STEP, 4.0)

    assert above == {"lost": 216, "lower_s": 22.409, "upper_s": None}


def test_a_pause_inside_the_outage_proves_nothing() -> None:
    inside = {"from_s": 5.0, "to_s": 10.0, "gap_s": 5.0}

    assert labtest._outage_above_limit([OUTAGE], [inside], STEP, 4.0) is None


def test_a_lower_bound_within_the_limit_proves_nothing() -> None:
    assert labtest._outage_above_limit([OUTAGE], [PAUSE_AFTER], STEP, 30.0) is None


def test_an_outage_of_another_step_proves_nothing() -> None:
    assert labtest._outage_above_limit([OUTAGE], [], "Cable loss cleared", 4.0) is None


def _stopped(stream_verdict: str, *, valid: bool) -> dict[str, Any]:
    return {
        "state": {},
        "validity": [{"check": "capture is complete", "ok": valid}],
        "steps": [{"streams": {"host1-to-host2": {"verdict": stream_verdict}}}],
    }


def test_a_stopped_run_fails_on_a_proven_outage() -> None:
    result = _stopped("fail", valid=True)

    assert labtest._test_verdict(["error", "fail"], result, untried=True) == "fail"


def test_a_stopped_run_with_invalid_evidence_stays_error() -> None:
    result = _stopped("fail", valid=False)

    assert labtest._test_verdict(["error", "fail"], result, untried=True) == "error"


def test_a_stopped_run_without_a_proven_outage_stays_error() -> None:
    result = _stopped("error", valid=True)

    assert labtest._test_verdict(["error"], result, untried=True) == "error"


@pytest.mark.parametrize(
    ("control_limit", "duplicates", "expected"),
    [
        (0.3, 0, "fail"),  # The control meets its limit. The measured outage counts.
        (0.0, 0, "error"),  # Neither outage proves a failure.
        (0.2, 0, "error"),  # The control bounds straddle its limit.
        (0.0, 1, "error"),  # Exactly the allowed duplicate count.
        (0.0, 2, "fail"),  # Independent of both outages.
    ],
)
def test_a_control_validates_only_outages_even_if_the_run_stops(
    control_limit: float, duplicates: int, expected: str
) -> None:
    result = _stopped("fail", valid=True)
    streams = result["steps"][0]["streams"]
    path = streams["host1-to-host2"]
    path.update(OUTAGE, reason="above 4 s", duplicates=duplicates, duplicate_limit=1)
    outage = {"lost": 2, "lower_s": 0.1, "upper_s": 0.3}
    verdict, reason = traffic.judge(outage, control_limit)
    streams["host2-to-host3"] = {
        **outage,
        "verdict": verdict,
        "reason": reason,
        "duplicates": 0,
    }

    control = labtest._ping_verdicts("host2-to-host3", streams, {})

    assert control is not None
    assert control["verdict"] == ("pass" if control_limit == 0.3 else "error")
    assert control["reason"] == reason
    assert path["lost"] == OUTAGE["lost"]
    assert path["lower_s"] == OUTAGE["lower_s"]
    if control_limit < 0.3:
        assert all(stream["diagnostic_only"] for stream in streams.values())
        assert streams["host2-to-host3"]["verdict"] == "error"
    if duplicates > 1:
        assert "2 duplicated pings" in path["reason"]
    parts = [stream["verdict"] for stream in streams.values()]
    assert labtest._test_verdict(parts, result, untried=False) == expected
    assert labtest._test_verdict(parts, result, untried=True) == expected
