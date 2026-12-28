# SPDX-License-Identifier: Apache-2.0
"""Wait for consecutive whole-file intent passes and judge saved tries."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from threading import TIMEOUT_MAX, Timer
from typing import TYPE_CHECKING, Any

from network_toolkit import intent
from network_toolkit.__about__ import __version__
from network_toolkit.transport.cancellation import cancellable_operation

if TYPE_CHECKING:
    from collections.abc import Callable

FORMAT = 4
_NS = 1_000_000_000


@dataclass(frozen=True, slots=True)
class WaitPolicy:
    """Seconds from the first start, time between starts, required passes."""

    deadline_s: float
    interval_s: float = 1
    consecutive: int = 1

    def validate(self, items: list[intent.IntentItem]) -> None:
        if any(
            type(v) not in (int, float) or not 1e-9 <= v <= TIMEOUT_MAX
            for v in (self.deadline_s, self.interval_s)
        ):
            msg = "--until-pass and --interval require finite positive seconds"
            raise intent.IntentError(msg)
        if type(self.consecutive) is not int or self.consecutive < 1:
            msg = "--consecutive requires a positive whole number"
            raise intent.IntentError(msg)
        if (self.consecutive - 1) * self.interval_ns >= self.deadline_ns:
            msg = "the requested consecutive reads cannot start within --until-pass"
            raise intent.IntentError(msg)
        if any(item.watch is not None or item.in_watch for item in items):
            msg = "cannot use --until-pass with watch"
            raise intent.IntentError(msg)

    @property
    def interval_ns(self) -> int:
        return int(self.interval_s * _NS)

    @property
    def deadline_ns(self) -> int:
        return int(self.deadline_s * _NS)


def _rejected_login(evidence: dict[str, Any]) -> bool:
    """Do not turn a rejected password into a series of login attempts."""
    return any(
        intent._connection_failure(
            device, {"reader": reading, **reading.get("replies", {})}, login_only=True
        )
        for device, saved in evidence["devices"].items()
        for reading in saved["readings"]
    )


def collect(
    items: list[intent.IntentItem],
    policy: WaitPolicy,
    read_once: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """Collect fresh replies for each try, keeping the deadline across devices."""
    tries: list[dict[str, Any]] = []
    start = time.monotonic_ns()
    deadline = start + policy.deadline_ns
    due = start
    finish = "deadline"
    streak = 0
    with cancellable_operation(deadline=deadline / _NS) as cancel:
        timer = Timer(policy.deadline_s, cancel.cancel)
        timer.daemon = True
        timer.start()
        try:
            while True:
                delay = min(due, deadline) - time.monotonic_ns()
                if delay > 0:
                    cancel.wait(delay / _NS)
                at = time.monotonic_ns()
                if at >= deadline or cancel.cancelled:
                    break
                evidence = read_once()
                done = time.monotonic_ns()
                tries.append(
                    {
                        "started_ns": at - start,
                        "done_ns": done - start,
                        "evidence": evidence,
                    }
                )
                if _rejected_login(evidence):
                    finish = "login_rejected"
                    break
                if done > deadline:
                    break
                verdict = intent.replay_intent(items, evidence).verdict
                streak = streak + 1 if verdict == "pass" else 0
                if streak == policy.consecutive:
                    finish = "passed"
                    break
                # Do not overlap or issue catch-up reads when a device is slow.
                elapsed = time.monotonic_ns() - at
                due = at + (elapsed // policy.interval_ns + 1) * policy.interval_ns
        except KeyboardInterrupt:
            cancel.cancel()
            finish = "cancelled"
        finally:
            timer.cancel()
    return {
        "format": FORMAT,
        "networka_version": __version__,
        "policy": asdict(policy),
        "tries": tries,
        "count": len(tries),
        "finish": finish,
        "elapsed_ns": time.monotonic_ns() - start,
    }


def replay(
    items: list[intent.IntentItem], evidence: dict[str, Any]
) -> intent.IntentReport:
    """Recompute the streak from recorded times and replies, never the clock."""
    try:
        if set(evidence["policy"]) != {"deadline_s", "interval_s", "consecutive"}:
            msg = "missing or unknown wait setting"
            raise ValueError(msg)
        policy = WaitPolicy(**evidence["policy"])
        policy.validate(items)
        tries = evidence["tries"]
        finish = evidence["finish"]
        elapsed = evidence["elapsed_ns"]
        if (
            not isinstance(tries, list)
            or type(evidence["count"]) is not int
            or len(tries) != evidence["count"]
            or type(elapsed) is not int
            or elapsed < 0
            or finish not in ("passed", "deadline", "cancelled", "login_rejected")
            or (finish == "deadline" and elapsed < policy.deadline_ns)
        ):
            msg = "incomplete wait or invalid finish time"
            raise ValueError(msg)
        streak = possible = completed = 0
        rejected = False
        uncertain = False
        last: intent.IntentReport | None = None
        last_failed: dict[str, Any] = {}
        previous_start = -policy.interval_ns
        previous_end = 0
        for number, record in enumerate(tries, 1):
            started = record["started_ns"]
            done = record["done_ns"]
            reading = record["evidence"]
            if (
                type(started) is not int
                or type(done) is not int
                or started < previous_start + policy.interval_ns
                or started >= policy.deadline_ns
                or not previous_end <= started <= done <= elapsed
                or rejected
                or streak >= policy.consecutive
                or reading["format"]
                not in (intent.EVIDENCE_FORMAT, intent.WATCH_FORMAT)
            ):
                msg = f"invalid intent try {number}"
                raise ValueError(msg)
            previous_start, previous_end = started, done
            rejected = _rejected_login(reading)
            report = intent.replay_intent(items, reading)
            # A late try cannot prove a pass or failure before the deadline.
            verdict = "error" if done > policy.deadline_ns else report.verdict
            if done <= policy.deadline_ns:
                last = report
                if verdict != "error":
                    completed += 1
                if verdict == "fail":
                    last_failed = {
                        "last_failed_try": number,
                        "last_failures": [
                            item
                            for item in report.to_json()["items"]
                            if item["verdict"] == "fail"
                        ],
                    }
            streak = streak + 1 if verdict == "pass" else 0
            # Could replacing an unreadable try by a pass change the outcome?
            possible = 0 if verdict == "fail" else possible + 1
            uncertain |= possible >= policy.consecutive and streak < policy.consecutive
        if (finish == "login_rejected") != rejected or (
            (finish == "passed") != (streak == policy.consecutive)
        ):
            msg = "saved wait finish does not match the readings"
            raise ValueError(msg)
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        msg = f"invalid wait evidence: {error}"
        raise intent.IntentError(msg) from None

    outcome: intent.Verdict
    if finish == "passed":
        outcome, reason = "pass", "required consecutive reads passed"
    elif finish == "login_rejected":
        outcome, reason = "error", "wait stopped after a rejected login"
    elif finish == "cancelled":
        outcome, reason = "error", "wait cancelled"
    elif uncertain or completed < policy.consecutive or not last_failed:
        outcome, reason = "error", "deadline expired without enough usable readings"
    else:
        outcome, reason = (
            "fail",
            "deadline expired before the required consecutive passes",
        )
    summary = {
        "reason": reason,
        "tries": len(tries),
        "completed": completed,
        "consecutive": streak,
        "required": policy.consecutive,
        "elapsed_s": elapsed / _NS,
        **last_failed,
    }
    return intent.IntentReport(outcome, last.results if last else [], evidence, summary)
