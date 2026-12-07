"""A step whose valid pings already prove an outage above its limit fails (ADR 0027)."""

from typing import Any

from network_toolkit import labtest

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
