# SPDX-License-Identifier: Apache-2.0
"""Lab tests: a test file, its run in a containerlab lab, the verdict and replay.

A lab file holds what all tests of one lab share: the state checks, the
ping streams and the file the switch logs arrive in. A test file names its lab
file and holds ordered steps. A step sets one cable down or up, holds for a
time, limits the outage of every stream and can carry log rules. A run
checks the state, starts captures and streams, checks a quiet window, runs the
steps, checks the state again and stops.

The verdict is computed from the saved evidence only. `replay` therefore
computes the same `result.json` and `report.md` again without the lab.
"""

from __future__ import annotations

import html
import ipaddress
import json
import math
import os
import re
import subprocess
import time
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, NoReturn

import yaml

from network_toolkit import (
    intent,
    lab,
    lab_distribution,
    lab_faults,
    lab_flood,
    lab_frame_counts,
    lab_frames,
    lab_guest,
    lab_ingress,
    lab_mobile,
    lab_mtu,
    lab_paths,
    lab_power,
    lab_reboot,
    lab_transport,
    lab_transport_paths,
    lab_watch,
    traffic,
)
from network_toolkit.exceptions import NetworkToolkitError
from network_toolkit.intent import IntentItem, Verdict

if TYPE_CHECKING:
    from network_toolkit.client import NetworkaClient

TEST_FILE = "test.yaml"
LAB_FILE = "lab.yaml"
EVENTS_FILE = "events.jsonl"
# The layout of the evidence this judge reads, recorded in the test_started event.
# Raise it when older evidence would be judged differently. A run saved without it is 1.
EVIDENCE_FORMAT = 4
STATE_WATCH_FORMAT = 5
SYSLOG_FILE = "syslog.log"
RESULT_FILE = "result.json"
REPORT_FILE = "report.md"
NS = traffic.NS
# ARP and the first ping take milliseconds, so a stream without a reply after 5 s has no path.
FIRST_REPLY_S = 5.0
# The last pings of a step still get their reply within the late reply limit, plus one interval for the last ping.
SETTLE_S = (traffic.LATE_REPLY_NS + traffic.INTERVAL_NS) / NS
# The two clocks of the lab host drift microseconds apart in a test, so 50 ms means the wall clock was stepped.
CLOCK_LIMIT_NS = lab.CLOCK_LIMIT_NS
# UDP on the management bridge arrives within milliseconds, so 1 s is ample for the end markers.
MARKER_WAIT_S = 1.0
# Check the collector twice per ping interval to see late switch messages promptly.
LOG_POLL_S = traffic.INTERVAL_NS / (2 * NS)
QUIET = lab_watch.QUIET
CLOSING = "after the steps"
# The event that names the frame-rate points a run did not capture.
FRAME_RATE_EVENT = "frame_rate_points"
# Where a frame-rate window starts when the captures ran before the quiet window.
BEFORE_QUIET = "before the quiet window"
EVERY = "every"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

TEST_FIELDS = (
    ("name", "purpose", "lab", "steps"),
    (
        "source",
        "log",
        "flood",
        "watch_host_entries",
        "watch_mlag_state",
        "watch_state",
        "watch_host_bonds",
        "watch_vrrp",
    ),
)
LAB_FIELDS = (
    ("state", "streams"),
    ("switch_log", "start_deadline_s", "transport_streams", "frame_rate"),
)
STREAM_FIELDS = (("name", "from", "to"), ())
STEP_FIELDS = (
    ("name", "hold_s", "max_outage_s", "expected"),
    (
        "cable",
        "state",
        "action",
        "recovery_deadline_s",
        "log",
        "check_state",
        "watch_state",
        "distribution",
        "path",
        "mtu",
        "max_duplicates",
        "control",
        "transport_path",
        "frame_counts",
        "outage_after_cable_up",
        "max_rejoin_outage_s",
    ),
)
LOG_FIELDS = ((), ("must", "must_not"))
RULE_FIELDS = (("switch", "text"), ())
STATE_CHECK_FIELDS = (("name", "checks"), ("source",))
CABLE_STATES = ("down", "up")
REBOOT_CABLES = "down"
IMPAIR_DIRECTIONS = ("out", "in", "both")
IMPAIR_MAX_LOSS = 100
IMPAIR_LOSS_DECIMALS = 2
RECOVERY_ACTION_FIELDS = {
    "reboot": (("reboot",), ("cables",)),
    "power_on": (("power_on",), ()),
    "resume_guest": (("resume_guest",), ()),
}
TRAFFIC_ACTION_FIELDS = {
    "impair": (
        ("impair",),
        ("direction", "loss_percent", "delay_ms", "jitter_ms", "delay_stream"),
    ),
    "cut_ping": (("cut_ping", "at"), ()),
    "silence_lacp": (("silence_lacp", "bond"), ()),
}
CLEAR_ACTION_FIELDS = {kind: ((kind, "clear"), ()) for kind in TRAFFIC_ACTION_FIELDS}
ACTION_FIELDS = {
    "observe": (("observe",), ()),
    "power_off": (("power_off",), ()),
    "pause_guest": (("pause_guest",), ()),
    **RECOVERY_ACTION_FIELDS,
    **TRAFFIC_ACTION_FIELDS,
}


class LabTestError(NetworkToolkitError):
    """A test file, a lab file or saved evidence cannot be used."""


@dataclass(frozen=True)
class StreamSpec:
    """A stream to a destination point, or with `address` to that fixed IPv4 address."""

    name: str
    ident: int
    source: str
    destination: str
    address: str | None = None


@dataclass(frozen=True)
class Rule:
    """A log rule: `text` must or must not appear in the log of `switch`."""

    kind: str
    switch: str
    text: str


@dataclass(frozen=True)
class Cable:
    cable: str
    state: str


@dataclass(frozen=True)
class Reboot:
    switch: str
    recovery_deadline_s: float
    cables_down: bool = False


@dataclass(frozen=True)
class Observe:
    """Hold and measure with the current lab state."""


Action = (
    Cable
    | Reboot
    | lab_faults.TrafficFault
    | Observe
    | lab_power.Power
    | lab_guest.Pause
    | lab_mobile.Action
)


@dataclass(frozen=True)
class Step:
    name: str
    action: Action
    hold_s: float
    limits: tuple[tuple[str, float], ...]
    expected: str
    log: tuple[Rule, ...]
    recovery_deadline_s: float = 0
    state_checks: tuple[StateCheck, ...] = ()
    distribution: lab_distribution.Distribution | None = None
    path: tuple[lab_paths.StreamPath, ...] = ()
    # The duplicate limits the step names; a stream it does not name allows none.
    duplicate_limits: tuple[tuple[str, int], ...] = ()
    mtu: tuple[lab_mtu.Path, ...] = ()
    # One limit per transport stream, for both of its directions.
    transport_limits: tuple[tuple[str, float], ...] = ()
    control: str | None = None
    transport_path: tuple[lab_transport_paths.TransportPath, ...] = ()
    frame_counts: tuple[lab_frame_counts.Count, ...] = ()
    outage_after_cable_up: tuple[str, ...] = ()
    rejoin_limits: tuple[tuple[str, float], ...] = ()


@dataclass(frozen=True)
class StateCheck:
    name: str
    source: str | None
    checks: tuple[IntentItem, ...]


@dataclass(frozen=True)
class StateWatch:
    state: StateCheck
    reader: lab_watch.StateSpec
    max_interval_s: float
    step: str | None


@dataclass(frozen=True)
class LabTest:
    """A validated test file with its lab file."""

    path: Path
    text: str
    name: str
    purpose: str
    source: str | None
    lab_text: str
    state_checks: tuple[StateCheck, ...]
    streams: tuple[StreamSpec, ...]
    switch_log: str | None
    log: tuple[Rule, ...]
    steps: tuple[Step, ...]
    flood: lab_flood.Flood | None = None
    watch: lab_watch.Spec | None = None
    mlag_watch: lab_watch.MlagSpec | None = None
    bond_watch: lab_watch.BondSpec | None = None
    start_deadline_s: float = 0
    transport: tuple[lab_transport.Spec, ...] = ()
    state_watch: StateWatch | None = None
    frame_rate: tuple[lab_frames.Check, ...] = ()
    vrrp_watch: lab_watch.VrrpSpec | None = None

    def diagnostic_watches(self) -> list[lab_watch.StateSpec | lab_watch.BondSpec]:
        """Diagnostic readers and any whole-test watch not already covered."""
        watches: list[lab_watch.StateSpec | lab_watch.BondSpec] = [
            w for w in (self.mlag_watch, self.bond_watch, self.vrrp_watch) if w
        ]
        if (
            self.state_watch
            and self.state_watch.step is None
            and self.state_watch.reader is not self.mlag_watch
        ):
            watches.append(self.state_watch.reader)
        return watches

    def items(self) -> list[IntentItem]:
        """The state items checked before and after the test, in file order."""
        return [item for s in self.state_checks for item in s.checks]

    def all_items(self) -> list[IntentItem]:
        """Every state item in the lab file and the steps, in file order."""
        return [
            *self.items(),
            *(self.state_watch.state.checks if self.state_watch else ()),
            *(
                item
                for step in self.steps
                for state_check in step.state_checks
                for item in state_check.checks
            ),
        ]

    def ends(self) -> set[str]:
        """The capture points of every stream: both ends, or the source for a fixed address."""
        return {s.source for s in self.streams} | {
            s.destination for s in self.streams if s.address is None
        }


@dataclass(frozen=True)
class LogLine:
    """One line of the switch log: receive time, sending switch and text."""

    epoch_ns: int
    switch: str
    text: str
    raw: str

    def is_marker(self, text: str) -> bool:
        return is_marker_text(self.text, text)


# The line IOS logs for `send log <text>`, after any sequence number and time.
IOS_USER_LOG = re.compile(
    r"(?:.*\s)?%SYS-7-USERLOG_DEBUG: Message from \S+\(user id: [^)]*\): (?P<text>.*)"
)


def is_marker_text(message: str, text: str) -> bool:
    """Whether a switch log message is the marker `text`.

    RouterOS logs the marker as the text or as `script,info <text>`. IOS logs
    `send log <text>` as `%SYS-7-USERLOG_DEBUG: Message from tty2(user id:
    admin): <text>`, after its sequence number, hostname and time, as in
    `132: dist1: *Dec 11 10:10:50.488: %SYS-7-...`.
    """
    if message in (text, f"script,info {text}"):
        return True
    ios = IOS_USER_LOG.fullmatch(message)
    return ios is not None and ios["text"] == text


def _fail(where: str, text: str) -> NoReturn:
    msg = f"{where}: {text}"
    raise LabTestError(msg)


def _fields(raw: Any, where: str, fields: tuple[tuple[str, ...], ...]) -> dict:
    required, optional = fields
    if not isinstance(raw, dict):
        _fail(where, "must be a mapping")
    if unknown := set(raw) - {*required, *optional}:
        allowed = ", ".join((*required, *optional))
        _fail(where, f"unknown field {', '.join(sorted(unknown))}; allowed: {allowed}")
    if missing := [key for key in required if key not in raw]:
        _fail(where, f"missing field {', '.join(missing)}")
    return raw


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail(where, "must be text")
    return value


def _list(value: Any, where: str) -> list:
    if not isinstance(value, list) or not value:
        _fail(where, "must be a non-empty list")
    return value


def _seconds(value: Any, where: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or value < 0
    ):
        _fail(where, "must be a number of seconds, 0 or more")
    return float(value)


def _pings(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        _fail(where, "must be a whole number of pings, 0 or more")
    return value


def _point(value: Any, where: str) -> str:
    try:
        return str(lab.point(_text(value, where)))
    except lab.LabError as error:
        _fail(where, error.message)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        msg = f"{path}: cannot read the file: {error}"
        raise LabTestError(msg) from None


def _read_yaml(path: Path) -> Any:
    return _parse_yaml(_read_text(path), path)


def _parse_yaml(text: str, path: Path) -> Any:
    try:
        return yaml.load(text, Loader=intent._UniqueKeyLoader)  # noqa: S506 - a SafeLoader subclass
    except yaml.YAMLError as error:
        msg = f"{path}: cannot read the file: {error}"
        raise LabTestError(msg) from None


# `${NAME}` and `${NAME:-default}` as in containerlab topology files; other `$` text stays.
_VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def _expand(text: str, path: Path, environ: Mapping[str, str]) -> str:
    """Replace each `${NAME}` in a test or lab file with its value in `environ`.

    `${NAME:-default}` takes the default when NAME is unset or empty. An unset
    NAME without a default is an error naming the variable, the file and the line.
    """

    def value(match: re.Match[str]) -> str:
        name, default = match.group(1), match.group(2)
        if default is not None:
            return environ.get(name) or default
        if name not in environ:
            line = text.count("\n", 0, match.start()) + 1
            _fail(
                f"{path}: line {line}",
                f"the environment variable {name} is not set; "
                f"set it or write ${{{name}:-default}}",
            )
        return environ[name]

    return _VARIABLE.sub(value, text)


def _optional_text(raw: Mapping[str, Any], key: str, where: str) -> str | None:
    value = raw.get(key)
    return None if value is None else _text(value, f"{where}: {key}")


def _state_checks(
    raw: Any, where: str, *, step: bool = False
) -> tuple[StateCheck, ...]:
    """The state of a lab file: a list of state checks, each with its intent checks."""
    state_checks = []
    for n, entry in enumerate(_list(raw, where), 1):
        at = f"{where} {n}"
        _fields(entry, at, STATE_CHECK_FIELDS)
        text = _text(entry["name"], f"{at}: name")
        source = _optional_text(entry, "source", at)
        try:
            checks = tuple(
                intent.parse_item(item, f"{at}: check {m}", step=step)
                for m, item in enumerate(_list(entry["checks"], f"{at}: checks"), 1)
            )
        except intent.IntentError as error:
            raise LabTestError(error.message) from None
        state_checks.append(StateCheck(text, source, checks))
    return tuple(state_checks)


def _streams(raw: Any, where: str) -> tuple[StreamSpec, ...]:
    """The streams of a lab file; the ICMP identifier is the position in the file."""
    streams: list[StreamSpec] = []
    for n, entry in enumerate(_list(raw, where), 1):
        at = f"{where} {n}"
        _fields(entry, at, STREAM_FIELDS)
        name = _text(entry["name"], f"{at}: name")
        if not NAME.fullmatch(name):
            _fail(f"{at}: name", "must be letters, digits, dots, dashes or underscores")
        if name in (s.name for s in streams):
            _fail(f"{at}: name", f"stream {name} is listed twice")
        source = _point(entry["from"], f"{at}: from")
        to = _text(entry["to"], f"{at}: to")
        if ":" in to:
            streams.append(StreamSpec(name, n, source, _point(to, f"{at}: to"), None))
            continue
        try:
            address = ipaddress.IPv4Address(to)
        except ValueError:
            _fail(f"{at}: to", "must be node:interface or an IPv4 address")
        if address.is_unspecified or address.is_multicast or address.is_loopback:
            _fail(f"{at}: to", "must be a unicast IPv4 address of a lab device")
        streams.append(StreamSpec(name, n, source, str(address), str(address)))
    return tuple(streams)


def _rules(raw: Any, where: str) -> tuple[Rule, ...]:
    _fields(raw, where, LOG_FIELDS)
    if not raw:
        _fail(where, "needs must or must_not")
    rules = []
    for kind in LOG_FIELDS[1]:
        for n, entry in enumerate(
            _list(raw[kind], f"{where}: {kind}") if kind in raw else [], 1
        ):
            at = f"{where}: {kind} {n}"
            _fields(entry, at, RULE_FIELDS)
            rules.append(
                Rule(
                    kind,
                    _text(entry["switch"], f"{at}: switch"),
                    _text(entry["text"], f"{at}: text"),
                )
            )
    return tuple(rules)


def _switch_log(raw: Mapping[str, Any], where: str) -> str | None:
    value = _optional_text(raw, "switch_log", where)
    if value is not None:
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts:
            _fail(
                f"{where}: switch_log",
                "must be a path inside the containerlab lab folder",
            )
    return value


def _action(entry: Mapping[str, Any], where: str, deadline: float) -> Action:
    if "action" not in entry:
        if "recovery_deadline_s" in entry or entry.get("state") not in CABLE_STATES:
            _fail(where, "a cable action needs a state of down or up")
        return Cable(_point(entry.get("cable"), f"{where}: cable"), entry["state"])
    if "cable" in entry or "state" in entry:
        _fail(where, "choose one action or cable")
    at = f"{where}: action"
    action = entry["action"]
    if not isinstance(action, dict):
        _fail(at, "must be a mapping")
    kinds = ACTION_FIELDS.keys() | lab_mobile.ACTION_FIELDS.keys()
    keys = set(action) & kinds
    if len(keys) != 1:
        _fail(at, f"choose exactly one of {', '.join(sorted(kinds))}")
    [kind] = keys
    if kind in lab_mobile.ACTION_FIELDS:
        if "recovery_deadline_s" in entry:
            _fail(where, "a mobile action takes no recovery_deadline_s")
        try:
            return lab_mobile.parse(action, at)
        except lab.LabError as error:
            raise LabTestError(error.message) from None
    if kind in ("power_off", "power_on"):
        _fields(action, at, ACTION_FIELDS[kind])
        on = kind in RECOVERY_ACTION_FIELDS
        if on and not deadline:
            _fail(where, "power_on needs a positive recovery_deadline_s")
        if not on and "recovery_deadline_s" in entry:
            _fail(where, "recovery_deadline_s belongs to power_on")
        if not isinstance(action[kind], list):
            return lab_power.Power(_text(action[kind], f"{at}: {kind}"), on)
        nodes = tuple(
            _text(node, f"{at}: {kind} {n}")
            for n, node in enumerate(_list(action[kind], f"{at}: {kind}"), 1)
        )
        if len(set(nodes)) != len(nodes):
            _fail(f"{at}: {kind}", "lists a node twice")
        return lab_power.Power(", ".join(nodes), on, nodes)
    if kind in ("pause_guest", "resume_guest"):
        _fields(action, at, ACTION_FIELDS[kind])
        resume = kind == "resume_guest"
        if resume and not deadline:
            _fail(where, "resume_guest needs a positive recovery_deadline_s")
        if not resume and "recovery_deadline_s" in entry:
            _fail(where, "recovery_deadline_s belongs to resume_guest")
        return lab_guest.Pause(_text(action[kind], f"{at}: {kind}"), resume)
    if kind == "reboot":
        _fields(action, at, ACTION_FIELDS[kind])
        if not deadline:
            _fail(where, "a reboot needs a positive recovery_deadline_s")
        if action.get("cables", REBOOT_CABLES) != REBOOT_CABLES:
            _fail(f"{at}: cables", "must be down")
        return Reboot(
            _text(action["reboot"], f"{where}: reboot"), deadline, "cables" in action
        )
    if kind == "observe":
        _fields(action, at, ACTION_FIELDS[kind])
        if action["observe"] is not True or "recovery_deadline_s" in entry:
            _fail(at, "observe must be true and takes no recovery_deadline_s")
        return Observe()
    clear = action.get("clear", False)
    if not isinstance(clear, bool):
        _fail(at, "clear must be true or false")
    if clear:
        _fields(action, at, CLEAR_ACTION_FIELDS[kind])
    elif "recovery_deadline_s" in entry:
        _fail(where, "recovery_deadline_s belongs to a step that ends a fault")
    if kind == "impair":
        if not clear:
            _fields(action, at, ACTION_FIELDS[kind])
        direction = action.get("direction", "out")
        loss = _seconds(action.get("loss_percent", 0), f"{at}: loss_percent")
        delay = _seconds(action.get("delay_ms", 0), f"{at}: delay_ms")
        jitter = _seconds(action.get("jitter_ms", 0), f"{at}: jitter_ms")
        if direction not in IMPAIR_DIRECTIONS:
            _fail(at, "direction must be out, in or both")
        if loss > IMPAIR_MAX_LOSS or loss != round(loss, IMPAIR_LOSS_DECIMALS):
            _fail(at, "loss_percent must be at most 100 with up to two decimal places")
        if delay != int(delay) or jitter != int(jitter) or jitter > delay:
            _fail(
                at,
                "delay_ms and jitter_ms must be whole milliseconds, with jitter at most the delay",
            )
        if not clear and not (loss or delay):
            _fail(at, "impair needs positive loss_percent or delay_ms")
        delay_stream = _optional_text(action, "delay_stream", at)
        if delay_stream and not delay:
            _fail(at, "delay_stream needs a positive delay_ms")
        return lab_faults.Impair(
            _point(action[kind], at),
            clear,
            direction,
            loss,
            int(delay),
            int(jitter),
            delay_stream,
        )
    if kind == "cut_ping":
        point = ""
        if not clear:
            _fields(action, at, ACTION_FIELDS[kind])
            point = _point(action["at"], f"{at}: at")
        return lab_faults.CutPing(_text(action[kind], at), clear, point)
    bond = ""
    if not clear:
        _fields(action, at, ACTION_FIELDS[kind])
        bond = _text(action["bond"], f"{at}: bond")
        if not NAME.fullmatch(bond):
            _fail(at, "bond must be an interface name")
    return lab_faults.SilenceLacp(_point(action[kind], at), clear, bond)


def _with_verdict(window: dict[str, Any], verdict: Verdict) -> dict[str, Any]:
    """The window measurement with its verdict placed before the streams."""
    head = {key: value for key, value in window.items() if key != "streams"}
    return {**head, "verdict": verdict, "streams": window["streams"]}


def _fault_pairs(steps: Sequence[Step]) -> dict[int, int]:
    """Map install step number to mandatory later removal for each traffic rule."""
    active: dict[lab_faults.FaultKey, int] = {}
    pairs: dict[int, int] = {}
    for n, step in enumerate(steps, 1):
        action = step.action
        if not isinstance(action, lab_faults.TrafficFault):
            continue
        key = lab_faults.key(action)
        target = lab_faults.name(action)
        if action.clear:
            if key not in active:
                _fail(step.name, f"{target} must have an earlier matching fault")
            pairs[active.pop(key)] = n
        else:
            if key in active:
                _fail(step.name, f"{target} must be cleared before faulting it again")
            active[key] = n
    if active:
        _fail(
            steps[next(iter(active.values())) - 1].name,
            "the test needs a matching clear step",
        )
    return pairs


def _power_pairs(steps: Sequence[Step]) -> dict[int, int]:
    pairs: dict[int, int] = {}
    active: tuple[tuple[str, tuple[str, ...]], int] | None = None
    for n, step in enumerate(steps, 1):
        if not isinstance(action := step.action, lab_power.Power):
            continue
        target = action.target, action.nodes
        if action.on:
            if active is None or active[0] != target:
                _fail(step.name, "power_on needs a matching power_off")
            pairs[active[1]] = n
            active = None
        else:
            if active:
                _fail(
                    step.name,
                    "restore the powered-off nodes before powering off others",
                )
            if step.hold_s <= 0:
                _fail(step.name, "power_off needs a positive hold_s")
            active = target, n
    if active:
        _fail(steps[active[1] - 1].name, "power_off needs a matching power_on")
    return pairs


def _mobile_actions(steps: Sequence[Step]) -> dict[int, lab_mobile.Action]:
    return {
        number: step.action
        for number, step in enumerate(steps, 1)
        if isinstance(step.action, lab_mobile.Action)
    }


def _guest_pairs(steps: Sequence[Step]) -> dict[int, int]:
    pairs = {}
    for n, step in enumerate(steps, 1):
        if not isinstance(action := step.action, lab_guest.Pause):
            continue
        if action.resume:
            if n - 1 not in pairs:
                _fail(
                    step.name, "resume_guest needs an immediately preceding pause_guest"
                )
            continue
        if not lab_guest.MIN_HOLD_S <= step.hold_s <= lab_guest.MAX_HOLD_S:
            _fail(
                step.name,
                f"pause_guest needs hold_s between {lab_guest.MIN_HOLD_S} and {lab_guest.MAX_HOLD_S}",
            )
        if step.state_checks:
            _fail(step.name, "check_state belongs after resume_guest")
        if n == len(steps) or steps[n].action != lab_guest.Pause(action.switch, True):
            _fail(
                step.name,
                "pause_guest needs a following resume_guest for the same switch",
            )
        pairs[n] = n + 1
    return pairs


def _flood(value: Any, where: str) -> lab_flood.Flood:
    keys = lab_flood.FIELDS
    raw = _fields(value, where, (keys, lab_flood.OPTIONAL_FIELDS))
    measure_delivery = raw.get("measure_delivery", False)
    if not isinstance(measure_delivery, bool):
        _fail(where, "measure_delivery must be true or false")
    try:
        return lab_flood.parse(
            {key: _text(raw[key], f"{where}: {key}") for key in keys},
            measure_delivery=measure_delivery,
        )
    except (ValueError, lab.LabError) as error:
        _fail(where, str(error))


def _watch(raw: Mapping[str, Any], key: str, path: Path, parse: Any) -> Any:
    if key not in raw:
        return None
    try:
        return parse(raw[key], f"{path}: {key}")
    except lab.LabError as error:
        raise LabTestError(error.message) from None


def _state_watch(
    raw: Mapping[str, Any], path: Path, diagnostic: lab_watch.MlagSpec | None
) -> StateWatch | None:
    scopes = [owner for owner in [raw, *raw["steps"]] if "watch_state" in owner]
    if not scopes:
        return None
    if len(scopes) != 1:
        _fail(str(path), "put watch_state on the test or on one step")
    owner = scopes[0]
    step = None if owner is raw else owner["name"]
    where = f"{path}: {step or 'test'}: watch_state"
    groups = _list(owner["watch_state"], where)
    if len(groups) != 1 or not isinstance(groups[0], dict):
        _fail(where, "use one named state check")
    group = groups[0].copy()
    timing = {k: group.pop(k, None) for k in ("interval_s", "max_interval_s")}
    try:
        intent.check_timing(timing, where, standalone=False)
    except intent.IntentError as error:
        raise LabTestError(error.message) from None
    state = _state_checks([group], where, step=True)[0]
    params = state.checks[0].params
    if any(item.params != params for item in state.checks):
        _fail(where, "use the same parameters for every device in a watch")
    period = float(timing["interval_s"])
    kinds = {item.check for item in state.checks}
    reader: lab_watch.StateSpec
    try:
        devices = lab_watch.watch_devices([item.device for item in state.checks], where)
        if kinds == {"active_gateway"}:
            intent.validate(state.checks[0])
            reader = lab_watch.GatewaySpec(
                period, devices, params["table"], params["prefix"]
            )
        elif kinds <= {"mlag", "stp_bridge"}:
            bridge = intent.name(params.get("bridge"), "bridge")
            reader = lab_watch.BridgeSpec(period, devices, bridge)
            if diagnostic and set(devices).intersection(diagnostic.devices):
                if not (
                    set(devices) <= set(diagnostic.devices)
                    and diagnostic.interval_s == period
                    and diagnostic.bridge == bridge
                ):
                    _fail(
                        where,
                        "overlapping watch_mlag_state must cover these devices at the same interval on the same bridge",
                    )
                reader = diagnostic
        else:
            _fail(
                where,
                "watch mlag or stp_bridge on one bridge, or active_gateway on one prefix and table",
            )
    except (lab.LabError, intent.IntentError, ValueError) as error:
        _fail(where, str(error))
    state = replace(
        state, checks=tuple(replace(i, in_watch=True) for i in state.checks)
    )
    return StateWatch(state, reader, float(timing["max_interval_s"]), step)


def load_test(
    path: str | Path, lab_file: Path | None = None, *, validate_inputs: bool = True
) -> LabTest:
    """Read and strictly validate a test file and its lab file.

    The lab path is relative to the test file, and both files get their
    `${NAME}` variables from the environment. With `lab_file`, as in a saved
    evidence folder, the lab file is read from there instead and neither file
    is expanded: a run saves both files expanded, so replay needs no variable.
    With `validate_inputs=False`, callers validate against inventory or evidence.
    """
    path = Path(path)

    def read(file: Path) -> str:
        text = _read_text(file)
        return text if lab_file else _expand(text, file, os.environ)

    text = read(path)
    raw = _fields(_parse_yaml(text, path), f"{path}", TEST_FIELDS)
    name = _text(raw["name"], f"{path}: name")
    lab_path = lab_file or path.parent / _text(raw["lab"], f"{path}: lab")
    if not lab_path.is_file():
        _fail(f"{path}: lab", f"there is no lab file {lab_path}")
    lab_text = read(lab_path)
    lab_raw = _fields(_parse_yaml(lab_text, lab_path), f"{lab_path}", LAB_FIELDS)
    state_checks = _state_checks(lab_raw["state"], f"{lab_path}: state")
    try:
        transport = (
            lab_transport.parse(lab_raw["transport_streams"])
            if "transport_streams" in lab_raw
            else ()
        )
    except (ValueError, lab.LabError) as error:
        _fail(f"{lab_path}: transport_streams", str(error))
    streams = (
        ()
        if lab_raw["streams"] == [] and transport
        else _streams(lab_raw["streams"], f"{lab_path}: stream")
    )
    if {item.name for item in transport} & {stream.name for stream in streams}:
        _fail(str(lab_path), "a transport stream and a ping stream cannot share a name")
    switch_log = _switch_log(lab_raw, f"{lab_path}")
    try:
        frame_rate = (
            lab_frames.parse(lab_raw["frame_rate"]) if "frame_rate" in lab_raw else ()
        )
    except (ValueError, lab.LabError) as error:
        _fail(f"{lab_path}: frame_rate", str(error))
    names = [s.name for s in streams]
    carried = [spec.name for spec in transport]
    datagrams = [spec.name for spec in transport if spec.protocol == "udp"]
    test_rules = _rules(raw["log"], f"{path}: log") if "log" in raw else ()
    steps: list[Step] = []
    mtu_ident = lab_mtu.FIRST_IDENT
    for n, entry in enumerate(_list(raw["steps"], f"{path}: steps"), 1):
        where = f"{path}: step {n}"
        _fields(entry, where, STEP_FIELDS)
        step_name = _text(entry["name"], f"{where}: name")
        if step_name in (QUIET, CLOSING) or step_name in (s.name for s in steps):
            _fail(f"{where}: name", f"{step_name!r} is taken")
        limits = entry["max_outage_s"]
        if not isinstance(limits, dict) or sorted(limits) != sorted(names + carried):
            _fail(
                f"{where}: max_outage_s",
                f"must give a limit for each stream and transport stream of "
                f"{lab_path}: {', '.join(names + carried)}",
            )
        control = None
        if "control" in entry:
            at = f"{where}: control"
            control = _text(entry["control"], at)
            if control not in names:
                _fail(at, f"{control!r} must name a ping stream in {lab_path}")
            if len(names) < 2:
                _fail(at, "a control needs another ping stream to measure")
        duplicates = entry.get("max_duplicates", {})
        if not isinstance(duplicates, dict) or not set(duplicates) <= set(
            names + datagrams
        ):
            _fail(
                f"{where}: max_duplicates",
                f"must map streams or UDP transport streams of {lab_path} to a "
                f"number of pings or datagrams: {', '.join(names + datagrams)}",
            )
        deadline = _seconds(
            entry.get("recovery_deadline_s", 0), f"{where}: recovery_deadline_s"
        )
        action = _action(entry, where, deadline)
        rejoin_limits: tuple[tuple[str, float], ...] = ()
        if "max_rejoin_outage_s" in entry:
            at = f"{where}: max_rejoin_outage_s"
            if not isinstance(action, Reboot) or not action.cables_down:
                _fail(at, "requires a reboot with cables: down")
            given = entry["max_rejoin_outage_s"]
            if not isinstance(given, dict) or not given or not set(given) <= set(names):
                _fail(
                    at, f"must give limits for one or more ping streams of {lab_path}"
                )
            rejoin_limits = tuple(
                (s, _seconds(given[s], f"{at}: {s}")) for s in names if s in given
            )
        stream = (
            action.stream
            if isinstance(action, lab_faults.CutPing)
            else action.delay_stream
            if isinstance(action, lab_faults.Impair)
            else None
        )
        if stream is not None and stream not in names:
            _fail(where, f"no stream named {stream!r} in {lab_path}")
        frame_counts: tuple[lab_frame_counts.Count, ...] = ()
        if "frame_counts" in entry:
            if not isinstance(action, Observe):
                _fail(where, "frame_counts requires an observe step")
            try:
                frame_counts = lab_frame_counts.parse(entry["frame_counts"])
            except (ValueError, lab.LabError) as error:
                _fail(f"{where}: frame_counts", str(error))
        distribution = None
        if "distribution" in entry:
            if not isinstance(action, Observe):
                _fail(where, "distribution requires an observe step")
            try:
                distribution = lab_distribution.parse(entry["distribution"])
            except (ValueError, lab.LabError) as error:
                _fail(where, str(error))
        crossed: tuple[lab_paths.StreamPath, ...] = ()
        if "path" in entry:
            if not isinstance(action, Observe):
                _fail(where, "path requires an observe step")
            try:
                crossed = lab_paths.parse(entry["path"], names)
            except (ValueError, lab.LabError) as error:
                _fail(f"{where}: path", str(error))
        transport_path: tuple[lab_transport_paths.TransportPath, ...] = ()
        if "transport_path" in entry:
            if not isinstance(action, Observe):
                _fail(where, "transport_path requires an observe step")
            try:
                transport_path = lab_transport_paths.parse(
                    entry["transport_path"], carried
                )
            except (ValueError, lab.LabError) as error:
                _fail(f"{where}: transport_path", str(error))
        mtu: tuple[lab_mtu.Path, ...] = ()
        if "mtu" in entry:
            if not isinstance(action, Observe):
                _fail(where, "mtu requires an observe step")
            try:
                mtu = lab_mtu.parse(entry["mtu"], mtu_ident)
            except (ValueError, lab.LabError) as error:
                _fail(f"{where}: mtu", str(error))
            mtu_ident += len(mtu) * lab_mtu.IDENTS_PER_PATH
        after_cable_up: tuple[str, ...] = ()
        if "outage_after_cable_up" in entry:
            at = f"{where}: outage_after_cable_up"
            if (
                not isinstance(action, Cable)
                or action.state != "up"
                or not steps
                or steps[-1].action != Cable(action.cable, "down")
            ):
                _fail(at, "requires a cable up directly after the same cable went down")
            after_cable_up = tuple(
                _text(name, at) for name in _list(entry["outage_after_cable_up"], at)
            )
            if len(set(after_cable_up)) != len(after_cable_up) or not set(
                after_cable_up
            ) <= set(names):
                _fail(at, "must list distinct ping streams from the lab file")
            if control in after_cable_up or steps[-1].control in after_cable_up:
                _fail(at, "a control stream must avoid the interruption")
            if not _seconds(entry["hold_s"], f"{where}: hold_s"):
                _fail(at, "requires a positive hold_s")
        steps.append(
            Step(
                step_name,
                action,
                _seconds(entry["hold_s"], f"{where}: hold_s"),
                tuple(
                    (s, _seconds(limits[s], f"{where}: max_outage_s: {s}"))
                    for s in names
                ),
                _text(entry["expected"], f"{where}: expected"),
                _rules(entry["log"], f"{where}: log") if "log" in entry else (),
                deadline,
                _state_checks(entry["check_state"], f"{where}: check_state", step=True)
                if "check_state" in entry
                else (),
                distribution,
                crossed,
                tuple(
                    (s, _pings(duplicates[s], f"{where}: max_duplicates: {s}"))
                    for s in names + datagrams
                    if s in duplicates
                ),
                mtu,
                tuple(
                    (s, _seconds(limits[s], f"{where}: max_outage_s: {s}"))
                    for s in carried
                ),
                control,
                transport_path,
                frame_counts,
                after_cable_up,
                rejoin_limits,
            )
        )
    _fault_pairs(steps)
    _power_pairs(steps)
    _guest_pairs(steps)
    try:
        lab_mobile.validate(list(_mobile_actions(steps).values()))
    except lab.LabError as error:
        raise LabTestError(error.message) from None
    if switch_log is None and (test_rules or any(s.log for s in steps)):
        _fail(f"{path}: log", f"log rules need switch_log in {lab_path}")
    mlag_watch = _watch(raw, "watch_mlag_state", path, lab_watch.parse_mlag)
    test = LabTest(
        path,
        text,
        name,
        _text(raw["purpose"], f"{path}: purpose"),
        _optional_text(raw, "source", f"{path}"),
        lab_text,
        state_checks,
        streams,
        switch_log,
        test_rules,
        tuple(steps),
        _flood(raw["flood"], f"{path}: flood") if "flood" in raw else None,
        _watch(raw, "watch_host_entries", path, lab_watch.parse),
        mlag_watch,
        _watch(raw, "watch_host_bonds", path, lab_watch.parse_bonds),
        _seconds(lab_raw.get("start_deadline_s", 0), f"{lab_path}: start_deadline_s"),
        transport,
        _state_watch(raw, path, mlag_watch),
        frame_rate,
        _watch(raw, "watch_vrrp", path, lab_watch.parse_vrrp),
    )
    if (
        test.flood
        and test.flood.measure_delivery
        and not any(isinstance(step.action, Reboot) for step in test.steps)
    ):
        _fail(f"{path}: flood", "measure_delivery needs a reboot step")
    if validate_inputs:
        try:
            intent.validate_intent(test.all_items())
        except intent.IntentError as error:
            raise LabTestError(error.message) from None
    return test


# Why a step's traffic is diagnostic only, and which pings before it still count.
CADENCE_INVALID = "Sender cadence was invalid in this step."
STEP_STOPPED = "The step stopped before it completed."
STEADY_PINGS = {
    CADENCE_INVALID: "before the sender paused",
    STEP_STOPPED: "before the run stopped",
}


def _outage_above_limit(
    outages: Sequence[Mapping[str, Any]],
    pauses: Sequence[Mapping[str, Any]],
    window: str,
    limit: float,
) -> dict[str, Any] | None:
    """The longest outage of a window whose lower bound alone exceeds the limit.

    The lower bound runs from the first to the last lost ping of one outage.
    It proves the outage only when the sender kept its pace between them, so
    an outage with a send pause inside it gives None. A pause or a stop after
    the last lost ping cannot shorten what the earlier pings show.
    """
    bounds = [
        {"lost": outage["lost"], "lower_s": outage["lower_s"], "upper_s": None}
        for outage in outages
        if window in outage["windows"]
        and outage["lost"]
        and not any(
            pause["from_s"] < outage["ends_s"] and outage["begins_s"] < pause["to_s"]
            for pause in pauses
        )
    ]
    proven = [bound for bound in bounds if traffic.judge(bound, limit)[0] == "fail"]
    return max(proven, key=lambda outage: outage["lower_s"], default=None)


def _test_verdict(
    parts: Sequence[Verdict], result: Mapping[str, Any], *, untried: bool
) -> Verdict:
    """The verdict of the whole test from its parts.

    A run error or a starting state that does not pass leaves the test
    untried, which is error, unless a step's pings already prove an outage
    above its limit and every validity check passed, a transport stream
    already failed a step, a frame-rate check found a window above its limit,
    or the devices showed a wrong state on the last try before the start
    deadline. Such a failure stands however the run ended.
    The validity checks prove the captures, which no transport stream uses:
    the judge of a transport stream checks its worker records itself.
    """
    if not untried:
        return rollup(parts)
    if (result["state"].get("start") or {}).get("verdict") == "fail":
        return "fail"
    # _ping_verdicts has already excluded outages with a missing or failed control.
    ping_failed = all(check["ok"] for check in result["validity"]) and any(
        stream["verdict"] == "fail"
        for step in result["steps"]
        for stream in (
            *step["streams"].values(),
            *(
                row["rejoin"]
                for row in step.get("reboot_outages", {}).get("streams", {}).values()
            ),
        )
    )
    transport_failed = any(
        verdict == "fail"
        for stream in result.get("transport", {}).values()
        for verdict in stream.get("steps", {}).values()
    )
    frames_failed = any(
        check["verdict"] == "fail" for check in result.get("frame_rate", [])
    )
    return "fail" if ping_failed or transport_failed or frames_failed else "error"


def rollup(verdicts: Sequence[Verdict]) -> Verdict:
    """fail if anything fails, else error if anything is error, else pass."""
    return "fail" if "fail" in verdicts else "error" if "error" in verdicts else "pass"


def marker(test: LabTest, which: str) -> str:
    """The log marker that proves a switch's log reaches the collector."""
    return f"networka {test.name} {which}"


def parse_log(text: str) -> list[LogLine]:
    """The lines of a switch log: RFC 3339 receive time, switch name, text.

    A line without an RFC 3339 time with a zone is not a switch log line and is skipped.
    """
    lines = []
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    for raw in text.splitlines():
        stamp, _, rest = raw.partition(" ")
        switch, _, message = rest.partition(" ")
        try:
            when = datetime.fromisoformat(stamp)
        except ValueError:
            continue
        if when.tzinfo is None or not switch:
            continue
        lines.append(
            LogLine(
                (when - epoch) // timedelta(microseconds=1) * 1000, switch, message, raw
            )
        )
    return lines


def _fill_hosts(client: NetworkaClient, the_lab: lab.Lab) -> None:
    """Give each inventory device without a host the management address of its lab node."""
    for name, node in the_lab.nodes.items():
        device = client.devices.get(name)
        if device is not None and not device.host:
            device.host = node.address


def _switches(client: NetworkaClient, the_lab: lab.Lab, test: LabTest) -> list[str]:
    """Lab switches with marker support, or identified by inventory or log rules."""
    rules = [*test.log, *(rule for step in test.steps for rule in step.log)]
    found = {rule.switch for rule in rules if rule.switch != EVERY}
    if "switches" in client.groups:
        found.update(
            set(client.config.get_group_members("switches")) & the_lab.nodes.keys()
        )
    for name in the_lab.nodes:
        device = client.devices.get(name)
        try:
            module = intent.platform(device.device_type) if device else None
        except intent.IntentError:
            module = None
        if module and hasattr(module, "log_marker"):
            found.add(name)
    return sorted(found)


def _markers(
    client: NetworkaClient,
    session: lab.Session,
    switches: Sequence[str],
    text: str,
    which: str,
    run_options: Mapping[str, Any],
) -> None:
    errors = {}
    for switch in switches:
        if switch not in session.lab.nodes or switch not in client.devices:
            errors[switch] = "not a device of this lab"
            continue
        try:
            module = intent.platform(client.devices[switch].device_type)
            if not hasattr(module, "log_marker"):
                errors[switch] = "platform has no log marker"
            elif error := module.log_marker(client, switch, text, **run_options):
                errors[switch] = error
        except Exception as error:
            errors[switch] = str(error) or type(error).__name__
    session.mark(
        "log_marker", which=which, text=text, switches=list(switches), errors=errors
    )


def _added(path: Path, offset: int) -> bytes | None:
    """What was added to the switch log since `offset`, or None without the file."""
    if not path.is_file():
        return None
    data = path.read_bytes()
    return data[offset:] if len(data) >= offset else data


def _wait_for_repair_logs(
    session: lab.Session, test: LabTest, switches: list[str], path: Path, offset: int
) -> None:
    """Wait for the restored cable's normal up indications before ending its log."""
    for end, started in session.repairs.items():
        ends = {str(end), str(session.lab.peer(end))}
        up = next(
            (
                s
                for s in test.steps
                if isinstance(s.action, Cable)
                and s.action.state == "up"
                and s.action.cable in ends
            ),
            None,
        )
        pending = {
            (switch, rule.text)
            for rule in (up.log if up else ())
            if rule.kind == "must"
            for switch in (switches if rule.switch == EVERY else [rule.switch])
        }
        if not pending or up is None:
            session.mark(
                "repair_log",
                point=str(end),
                detail="no required switch log line for this repair",
            )
            continue
        # The up step's hold is the test author's allowed time for its switch log.
        deadline = time.monotonic() + up.hold_s
        while True:
            lines = parse_log((_added(path, offset) or b"").decode(errors="replace"))
            pending = {
                (switch, text)
                for switch, text in pending
                if not any(
                    line.epoch_ns >= started
                    and line.switch == switch
                    and text.casefold() in line.text.casefold()
                    for line in lines
                )
            }
            if not pending or time.monotonic() >= deadline:
                break
            time.sleep(LOG_POLL_S)
        if pending:
            rows = ", ".join(f"{switch} {text!r}" for switch, text in sorted(pending))
            session.mark("run_error", reason=f"Missing repair log for {end}: {rows}.")
        else:
            session.mark(
                "repair_log",
                point=str(end),
                detail="switch confirmed the repair in its log",
            )


def _save_log(
    path: Path, offset: int, folder: Path, switches: list[str], end: str
) -> None:
    """Wait for the end markers, including when the collector creates its first file."""
    deadline = time.monotonic() + MARKER_WAIT_S
    while True:
        added = _added(path, offset)
        if added is not None:
            seen = {
                line.switch
                for line in parse_log(added.decode(errors="replace"))
                if line.is_marker(end)
            }
            if seen >= set(switches):
                break
        if time.monotonic() >= deadline:
            break
        time.sleep(LOG_POLL_S)
    if added is not None:
        (folder / SYSLOG_FILE).write_bytes(added)


def _require_tshark() -> None:
    problem = traffic.tshark_problem()
    if problem is not None:
        raise LabTestError(problem)


def run_test(
    client: NetworkaClient,
    test: LabTest,
    lab_dir: str | Path,
    save_dir: str | Path,
    **run_options: Any,
) -> dict[str, Any]:
    """Run one test in a deployed lab and save its evidence; return result.json.

    The evidence goes to `<save_dir>/<test file name>/`, which must not hold
    evidence yet. `run_options` are passed to the intent runs.
    """
    if problems := intent.intent_problems(client, test.all_items()):
        raise LabTestError("\n".join(problems))
    _require_tshark()
    folder = Path(save_dir) / test.path.stem
    if folder.exists() and any(folder.iterdir()):
        msg = f"{folder} already holds evidence; save to another directory"
        raise LabTestError(msg)
    lab_dir = Path(lab_dir)
    the_lab = lab.load_lab(lab_dir)
    for where in test.ends():
        the_lab.node(lab.point(where).node)
    cables = {
        str(end)
        for step in test.steps
        if isinstance(step.action, Cable)
        for end in (
            lab.point(step.action.cable),
            the_lab.peer(lab.point(step.action.cable)),
        )
    }
    _fill_hosts(client, the_lab)
    for watch, what in (
        (test.watch, "Host entry"),
        (test.mlag_watch, "MLAG-state"),
        (test.state_watch.reader if test.state_watch else None, "State"),
        (test.vrrp_watch, "VRRP"),
    ):
        for device in watch.devices if watch else ():
            lab_reboot.validate_target(client, the_lab, device, f"{what} watch")
    power_layouts: dict[str, lab_power.Layout] = {}
    for step in test.steps:
        if isinstance(step.action, Reboot):
            lab_reboot.validate_target(client, the_lab, step.action.switch)
        if isinstance(step.action, lab_guest.Pause) and not step.action.resume:
            lab_reboot.validate_target(
                client, the_lab, step.action.switch, "Guest pause"
            )
        if isinstance(step.action, lab_power.Power) and not step.action.on:
            nodes = lab_power.resolve(client, the_lab, step.action)
            for node in nodes:
                if the_lab.node(node).kind != "linux":
                    lab_reboot.validate_target(
                        client, the_lab, node, "Power loss", power=True
                    )
            plan = lab_power.layout(the_lab, nodes)
            for peer in {end.node for end in plan.peers}:
                lab_reboot.validate_target(
                    client, the_lab, peer, "Power loss neighbour", power=True
                )
            power_layouts[step.action.target] = plan
        if isinstance(step.action, lab_faults.TrafficFault) and not step.action.clear:
            the_lab.peer(lab.point(step.action.point))
    switches = _switches(client, the_lab, test) if test.switch_log else []
    if test.switch_log and not switches:
        msg = f"lab {the_lab.name} has no device that can write a log marker"
        raise LabTestError(msg)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / TEST_FILE).write_text(test.text, encoding="utf-8")
    (folder / LAB_FILE).write_text(test.lab_text, encoding="utf-8")
    # Replay uses the topology to check which data cables the action covers.
    if power_layouts or any(
        isinstance(step.action, lab_guest.Pause)
        or (isinstance(step.action, Reboot) and step.action.cables_down)
        for step in test.steps
    ):
        (folder / lab.TOPOLOGY_DATA).write_bytes(
            (lab_dir / lab.TOPOLOGY_DATA).read_bytes()
        )
    items = test.items()
    log_path = lab_dir / test.switch_log if test.switch_log else None
    session = lab.Session(the_lab, folder)
    interrupted: BaseException | None = None

    @contextmanager
    def record_errors() -> Iterator[None]:
        nonlocal interrupted
        try:
            yield
        except BaseException as error:
            # A cleanup that failed after the error adds a note to it.
            notes = getattr(error, "__notes__", [])
            reason = "; ".join([str(error) or type(error).__name__, *notes])
            session.mark("run_error", reason=reason)
            if not isinstance(error, Exception):
                interrupted = error

    offset = 0
    session.mark(
        "test_started",
        test=test.name,
        lab=the_lab.name,
        format=STATE_WATCH_FORMAT
        if test.state_watch or any(i.comparison for i in test.all_items())
        else EVIDENCE_FORMAT,
    )
    with lab.stop_on_signals():
        with record_errors(), session, _hold_stop_signal_on_exit():
            if test.start_deadline_s:
                _pass_before_start(client, session, test, items, run_options)
            if log_path is not None:
                if log_path.is_file():
                    offset = log_path.stat().st_size
                _markers(
                    client,
                    session,
                    switches,
                    marker(test, "start"),
                    "start",
                    run_options,
                )
            before = intent.run_intent(
                client,
                items,
                folder / "state-before",
                capture=tuple(i for i in test.all_items() if i.comparison),
                **run_options,
            )
            session.mark("state_checked", when="before", verdict=before.verdict)
            if before.verdict == "pass":
                for item in test.all_items():
                    if item.comparison:
                        reference = before.evidence["devices"][item.device]
                        try:
                            intent.with_reference(
                                item, reference, reference["device_type"]
                            )
                        except (intent.IntentError, ValueError, KeyError) as error:
                            msg = f"{item.where}: cannot read test_start for {item.device}: {error}"
                            raise lab.LabError(msg) from None
                with lab_transport.running(session, test.transport) as transport_start:
                    _run_steps(
                        client,
                        test,
                        session,
                        items,
                        sorted(cables),
                        power_layouts,
                        run_options,
                        transport_start=transport_start,
                    )
        # The stop signal is held from the end of the steps until the report is written.
        try:
            if session.stopped is None:
                # An interrupt during cleanup can leave a sender, capture or cable outstanding.
                with record_errors():
                    session.stop()
            if log_path is not None:
                end = marker(test, "end")
                with record_errors():
                    _wait_for_repair_logs(session, test, switches, log_path, offset)
                with record_errors():
                    _markers(client, session, switches, end, "end", run_options)
                with record_errors():
                    _save_log(log_path, offset, folder, switches, end)
            signum = lab.stop_signal()
            if signum is not None and interrupted is None:
                # The signal came while cleanup held it, or code below swallowed it.
                session.mark("run_error", reason=str(lab.Stopped(signum)))
                interrupted = lab.Stopped(signum)
            result = evaluate(folder)
            (folder / RESULT_FILE).write_bytes(result_bytes(result))
            (folder / REPORT_FILE).write_text(report(folder, result), encoding="utf-8")
        finally:
            lab.release_stop_signal(raise_held=False)
    if interrupted is not None:
        raise interrupted
    return result


@contextmanager
def _hold_stop_signal_on_exit() -> Iterator[None]:
    """Start holding a stop signal as the steps end, before the session cleans up.

    `run_test` releases the hold once the report is written.
    """
    try:
        yield
    finally:
        lab.hold_stop_signal()


@contextmanager
def _mark_actions_end(session: lab.Session) -> Iterator[None]:
    """Mark the end of the actions, before the contexts around it undo them."""
    try:
        yield
    finally:
        session.mark("actions_end")


def _streams_of(test: LabTest) -> list[traffic.Stream]:
    return [
        traffic.Stream(
            s.name, s.ident, s.source, s.destination, source_only=s.address is not None
        )
        for s in test.streams
    ]


def _first_replies(pcaps: Mapping[str, Path], streams: Sequence[traffic.Stream]) -> int:
    """The epoch ns by which every stream had its first reply, read from the captures.

    A capture that holds no packet yet cannot be decoded, so it counts as no reply
    until the deadline; a capture still unreadable then is named as unreadable.
    """
    deadline = time.monotonic() + FIRST_REPLY_S
    while True:
        firsts: dict[str, int | None] = {}
        unread: dict[str, str] = {}
        for stream in streams:
            try:
                frames = traffic.decode(pcaps[stream.source])
            except (OSError, subprocess.SubprocessError) as error:
                frames = {}
                unread[stream.name] = traffic.tshark_failure(error)
            firsts[stream.name] = traffic.first_reply(frames, stream.ident)
        found = [v for v in firsts.values() if v is not None]
        if len(found) == len(streams):
            return max(found)
        if time.monotonic() > deadline:
            silent = ", ".join(n for n, v in firsts.items() if v is None)
            msg = f"no reply within {FIRST_REPLY_S:g} s for {silent}"
            if unread:
                reasons = "; ".join(f"{n}: {r}" for n, r in unread.items())
                msg += f"; TShark cannot read the source capture of {reasons}"
            raise lab.LabError(msg)
        # A new request can yield another first reply once per ping interval.
        time.sleep(traffic.INTERVAL_NS / NS)


def _pass_before_start(
    client: NetworkaClient,
    session: lab.Session,
    test: LabTest,
    items: list[IntentItem],
    run_options: Mapping[str, Any],
) -> None:
    """Retry the lab state checks until they pass, within the start deadline.

    A freshly deployed lab passes once its bonds and protocols have formed.
    The tries are saved under recovery/0; the starting state check follows.
    A missed deadline is recorded, and the judge reads the last finished try.
    """
    try:
        with lab_reboot._deadline(test.start_deadline_s, "Start"):
            lab_reboot.wait_recovered(
                client,
                session,
                session.lab.name,
                0,
                items,
                run_options,
                "start",
            )
    except lab.LabError as error:
        session.mark("start_deadline_missed", deadline_s=test.start_deadline_s)
        msg = (
            "The lab state checks did not pass within the "
            f"{test.start_deadline_s:g} s start deadline"
        )
        raise lab.LabError(msg) from error


def _run_steps(
    client: NetworkaClient,
    test: LabTest,
    session: lab.Session,
    items: list[IntentItem],
    cables: list[str],
    power_layouts: Mapping[str, lab_power.Layout],
    run_options: Mapping[str, Any],
    *,
    transport_start: tuple[int, int] = (0, 0),
) -> None:
    mobile = lab_mobile.Actions(session)
    extra = mobile.points(list(_mobile_actions(test.steps).values()))
    transport = {spec.name: spec for spec in test.transport}
    for step in test.steps:
        if step.distribution:
            extra.update(step.distribution.points())
        extra.update(c.point for c in step.frame_counts)
        extra.update(lab_paths.points(step.path))
        extra.update(lab_mtu.points(step.mtu))
        extra.update(lab_transport_paths.points(step.transport_path, transport))
    flood_members = lab_flood.preflight(session, test.flood) if test.flood else ()
    if test.flood:
        extra.update(
            (test.flood.source, test.flood.receiver, *(str(p) for p in flood_members))
        )
    capture_points = test.ends() | set(cables) | extra
    stopped_nodes = {node for plan in power_layouts.values() for node in plan.switches}
    ingress = (
        lab_ingress.filters(test.watch) if test.watch and test.watch.ingress else {}
    )
    for where in ingress:
        session.lab.peer(lab.point(where))
    all_points = (
        capture_points
        | set(ingress)
        | {
            point
            for spec in test.transport
            for point in (spec.source, spec.destination)
        }
    )
    if stopped_nodes & {lab.point(point).node for point in all_points}:
        msg = "Power actions need capture points outside the switches they stop"
        raise lab.LabError(msg)
    # A capture on a switch ends when the test stops it, so a frame-rate check
    # is captured at its other points only; the judge names the points left out.
    frame_points = lab_frames.points(test.frame_rate)
    frame_stopped = sorted(
        point for point in frame_points if lab.point(point).node in stopped_nodes
    )
    capture_points |= frame_points - set(frame_stopped)
    if test.frame_rate:
        session.mark(FRAME_RATE_EVENT, not_captured=frame_stopped)
    # The diagnostic watches also sample the quiet window, before any action.
    with lab_watch.sample(client, session, test.diagnostic_watches(), run_options):
        directional = {}
        if test.flood and test.flood.measure_delivery:
            directional = {
                test.flood.source: "out",
                test.flood.receiver: "in",
                **{str(point): "in" for point in flood_members},
            }
        # Resuming a paused guest can release queued frames at once, including
        # on the host bond members that prove the path before and after the pause.
        burst_points = capture_points if _guest_pairs(test.steps) else frame_points
        pcaps = session.start_captures(
            sorted(capture_points),
            directional=directional,
            ingress=ingress,
            burst_points=burst_points,
        )
        for stream in test.streams:
            session.start_stream(
                stream.ident,
                stream.name,
                stream.source,
                stream.destination,
                traffic.INTERVAL_NS / NS,
                address=stream.address,
            )
        if test.flood:
            lab_flood.start(session, test.flood, len(test.streams) + 1)
        streams = _streams_of(test)
        start = max(
            _first_replies(pcaps, streams) if streams else 0, transport_start[0]
        )
        end = start + round(lab_transport.quiet_seconds(test.transport) * NS)
        time.sleep(max(0.0, (end - time.time_ns()) / NS + SETTLE_S))
        try:
            measured = traffic.measure(
                pcaps, streams, [traffic.Window(QUIET, start, end)]
            )
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            msg = f"the captures cannot be decoded: {error}"
            raise lab.LabError(msg) from error
        problems = traffic.quiet_problems(traffic.quiet(measured, QUIET))
        if test.flood:
            problems.extend(
                lab_flood.quiet_problems(
                    test.flood,
                    pcaps,
                    flood_members,
                    len(test.streams) + 1,
                    start,
                    end,
                )
            )
        transport_mark = {}
        if test.transport:
            checked_at = time.monotonic_ns()
            problems.extend(
                lab_transport.quiet_problems(
                    session.directory, test.transport, transport_start[1], checked_at
                )
            )
            transport_mark["transport_checked_at"] = checked_at
        session.mark(
            "quiet_checked", start_ns=start, problems=problems, **transport_mark
        )
        if problems:
            return
        with (
            lab_faults.TrafficActions(session) as faults,
            lab_power.PowerActions(
                client, session, power_layouts, run_options
            ) as power,
            lab_guest.GuestActions(client, session, run_options) as guests,
            mobile,
            lab_watch.sample(
                client, session, [test.watch] if test.watch else [], run_options
            ),
            _mark_actions_end(session),
            ExitStack() as companions,
            ExitStack() as step_readers,
        ):
            for number, step in enumerate(test.steps, 1):
                watch = test.state_watch
                if (
                    watch
                    and step.name == watch.step
                    and watch.reader is not test.mlag_watch
                ):
                    step_readers.enter_context(
                        lab_watch.sample(client, session, [watch.reader], run_options)
                    )
                session.mark("step_start", step=step.name)
                action = step.action
                if isinstance(action, Cable):
                    session.set_link(action.cable, action.state)
                elif isinstance(action, Reboot):
                    lab_reboot.run(
                        client,
                        session,
                        action.switch,
                        number,
                        action.recovery_deadline_s,
                        items,
                        run_options,
                        cables_down=action.cables_down,
                        measure_delivery=bool(
                            test.flood and test.flood.measure_delivery
                        ),
                    )
                elif isinstance(action, lab_mobile.Action):
                    mobile.run(action, number)
                elif isinstance(action, lab_power.Power):
                    if action.on:
                        power.on(action.target, number, step.recovery_deadline_s, items)
                    else:
                        power.off(action.target, number)
                elif isinstance(action, lab_guest.Pause):
                    if action.resume:
                        guests.resume(number, step.recovery_deadline_s, items)
                    else:
                        guests.pause(action.switch, number, step.hold_s)
                elif isinstance(action, lab_faults.TrafficFault):
                    if action.clear:
                        faults.clear(
                            client,
                            action,
                            number,
                            step.recovery_deadline_s,
                            items,
                            run_options,
                        )
                    else:
                        addresses = ("", "")
                        if isinstance(action, lab_faults.CutPing):
                            stream = next(
                                s for s in test.streams if s.name == action.stream
                            )
                            addresses = (
                                session.lab.ipv4(lab.point(stream.source)),
                                stream.address
                                or session.lab.ipv4(lab.point(stream.destination)),
                            )
                        faults.install(action, number, addresses)
                if step.distribution:
                    lab_distribution.run(session, step.distribution, number, companions)
                if step.mtu:
                    lab_mtu.run(session, step.mtu, step.name)
                time.sleep(step.hold_s)
                if watch and (
                    step.name == watch.step
                    or (watch.step is None and number == len(test.steps))
                ):
                    session.mark("watch_state_end")
                    step_readers.close()
                if step.state_checks:
                    checks = [
                        item
                        for state_check in step.state_checks
                        for item in state_check.checks
                    ]
                    evidence = intent.run_intent(
                        client,
                        checks,
                        session.directory / "step-state" / str(number),
                        test_start=session.directory / "state-before",
                        **run_options,
                    )
                    session.mark(
                        "step_state_checked",
                        number=number,
                        step=step.name,
                        verdict=evidence.verdict,
                    )
    session.mark("steps_end")
    interval = max((spec.interval_ms for spec in test.transport), default=0)
    time.sleep(max(SETTLE_S, 2 * interval / 1000))
    after = intent.run_intent(
        client, items, session.directory / "state-after", **run_options
    )
    session.mark("state_checked", when="after", verdict=after.verdict)


def _events(path: Path) -> list[dict[str, Any]]:
    try:
        return [json.loads(line) for line in path.read_text().splitlines() if line]
    except (OSError, ValueError) as error:
        msg = f"{path}: cannot read the events: {error}"
        raise LabTestError(msg) from None


def _state(state_checks: Sequence[StateCheck], folder: Path) -> dict[str, Any] | None:
    """The state checks and their checks, replayed from one saved intent run."""
    if not (folder / intent.EVIDENCE_FILE).is_file():
        return None
    try:
        evidence = intent.load_json((folder / intent.EVIDENCE_FILE).read_text())
        report = intent.replay_intent(
            [item for state_check in state_checks for item in state_check.checks],
            evidence,
        )
    except (OSError, ValueError, intent.IntentError) as error:
        msg = f"{folder}: cannot replay the state: {error}"
        raise LabTestError(msg) from None
    results = iter(report.results)
    outcomes: list[dict[str, Any]] = []
    for state_check in state_checks:
        checks: list[dict[str, Any]] = []
        for item, outcome in (next(results) for _ in state_check.checks):
            checks.append(
                {
                    "name": item.name,
                    "device": item.device,
                    "check": item.check,
                    "params": item.params,
                    "expected": outcome.expected,
                    "observed": outcome.observed,
                    "verdict": outcome.verdict,
                    "reason": outcome.reason,
                }
            )
        outcomes.append(
            {
                "name": state_check.name,
                "source": state_check.source,
                "verdict": rollup([c["verdict"] for c in checks]),
                "checks": checks,
            }
        )
    return {
        "verdict": rollup([s["verdict"] for s in outcomes]),
        "state_checks": outcomes,
    }


def _start_deadline(
    test: LabTest, folder: Path, events: Sequence[Mapping[str, Any]]
) -> dict[str, Any] | None:
    """The last finished start try of a run that missed its start deadline.

    It is fail only when the devices answered every check of that try and each
    check that did not pass shows an observed value other than the expected one.
    No finished try, an undecided check or missing replies keep it error.
    """
    if not any(e["name"] == "start_deadline_missed" for e in events):
        return None
    seconds = test.start_deadline_s
    tries = [
        e for e in events if e["name"] == "start_state_checked" and e.get("number") == 0
    ]
    start: dict[str, Any] = {
        "deadline_s": seconds,
        "try_number": None,
        "verdict": "error",
        "reason": f"No try of the lab state checks finished within the {seconds:g} s "
        "start deadline.",
        "state_checks": [],
    }
    if not tries:
        return start
    number = tries[-1]["try_number"]
    start["try_number"] = number
    state = _state(test.state_checks, folder / "recovery" / "0" / str(number))
    if state is None:
        start["reason"] = f"Start try {number} has no saved device replies."
        return start
    start["state_checks"] = state["state_checks"]
    failing = [
        check
        for state_check in state["state_checks"]
        for check in state_check["checks"]
        if check["verdict"] != "pass"
    ]
    proven = bool(failing) and all(
        check["verdict"] == "fail" and check["observed"] is not None
        for check in failing
    )
    texts = "; ".join(
        f"{check['device']} {check['check']}: "
        + (
            check["reason"]
            if check["reason"]
            else f"expected {json.dumps(check['expected'])}, "
            f"observed {json.dumps(check['observed'])}"
        )
        for check in failing
    )
    if proven:
        start["verdict"] = "fail"
        start["reason"] = (
            f"The devices showed a state other than the expected one on try {number}, "
            f"the last before the {seconds:g} s start deadline: {texts}."
        )
    else:
        start["reason"] = (
            f"On try {number}, the last before the {seconds:g} s start deadline, "
            f"these checks did not pass, and not all of them show the device's "
            f"state: {texts}."
        )
    return start


def _zero(events: Sequence[Mapping[str, Any]]) -> int:
    """The start of the quiet window, or the first event when there was none."""
    quiet = next((e for e in events if e["name"] == "quiet_checked"), None)
    return quiet["start_ns"] if quiet else events[0]["epoch_ns"]


@dataclass(frozen=True)
class SwitchLog:
    """The saved switch log with the span between each switch's two markers."""

    lines: list[LogLine]  # Device messages, with the engine's markers removed.
    switches: list[str]
    spans: dict[str, tuple[int, int]]


def _judge_rules(
    rules: Sequence[Rule],
    log: SwitchLog,
    spans: Mapping[str, tuple[int, int]],
    zero: int,
) -> list[dict[str, Any]]:
    """Each rule with its verdict and the lines that match it within each switch's span.

    A switch without a span has no proven log path, so its rules are error.
    """
    judged = []
    for rule in rules:
        targets = log.switches if rule.switch == EVERY else [rule.switch]
        unproven = [s for s in targets if s not in spans]
        hits: dict[str, list[LogLine]] = {}
        for switch in targets:
            if (window := spans.get(switch)) is not None:
                hits[switch] = [
                    line
                    for line in log.lines
                    if line.switch == switch
                    and window[0] <= line.epoch_ns <= window[1]
                    and rule.text.lower() in line.text.lower()
                ]
        verdict: Verdict
        if unproven:
            verdict = "error"
            reason = (
                f"the log path of {', '.join(unproven)} is not proven by both markers"
            )
        elif rule.kind == "must":
            silent = [s for s in targets if not hits[s]]
            verdict = "fail" if silent else "pass"
            reason = f"{', '.join(silent)} did not log it" if silent else "logged"
        else:
            loud = [s for s in targets if hits[s]]
            verdict = "fail" if loud else "pass"
            reason = f"{', '.join(loud)} logged it" if loud else "not logged"
        judged.append(
            {
                "kind": rule.kind,
                "switch": rule.switch,
                "text": rule.text,
                "verdict": verdict,
                "reason": reason,
                "lines": [
                    {
                        "time_s": traffic.seconds(line.epoch_ns - zero),
                        "switch": line.switch,
                        "text": line.text,
                    }
                    for found in hits.values()
                    for line in found
                ],
            }
        )
    return judged


def _read_switch_log(
    test: LabTest, folder: Path, events: Sequence[Mapping[str, Any]], part: Any
) -> tuple[SwitchLog | None, dict[str, Any] | None]:
    """The saved switch log, its markers and its line counts; a missing marker is error."""
    if test.switch_log is None:
        return None, None
    starts = [e for e in events if e["name"] == "log_marker" and e["which"] == "start"]
    ends = [e for e in events if e["name"] == "log_marker" and e["which"] == "end"]
    if not starts:
        part(
            "error",
            "The run stopped before the switch log window started, so the log "
            "rules are not judged.",
        )
        return None, {"file": test.switch_log, "saved": False, "started": False}
    if not (folder / SYSLOG_FILE).is_file():
        part(
            "error",
            f"The switch log {test.switch_log} was not saved, so the log rules are not judged.",
        )
        return None, {"file": test.switch_log, "saved": False}
    lines = parse_log((folder / SYSLOG_FILE).read_text(errors="replace"))
    expected = set(starts[0]["switches"])
    unknown = {line.switch for line in lines} - expected
    if unknown:
        part(
            "error",
            f"The collector recorded unknown senders: {', '.join(sorted(unknown))}.",
        )
    switches = sorted(expected | unknown)
    for event in [*starts, *ends]:
        for switch, error in event["errors"].items():
            part(
                "error",
                f"{switch} could not write the {event['which']} marker: {error}.",
            )
    texts = {"start": starts[0]["text"], "end": ends[0]["text"] if ends else None}
    markers: dict[str, dict[str, int | None]] = {}
    for switch in switches:
        markers[switch] = {
            which: next(
                (
                    line.epoch_ns
                    for line in lines
                    if text and line.switch == switch and line.is_marker(text)
                ),
                None,
            )
            for which, text in texts.items()
        }
        for which, at in markers[switch].items():
            if at is None:
                part(
                    "error",
                    f"{switch} did not log the {which} marker, so its log path is not proven.",
                )
        first, last = markers[switch]["start"], markers[switch]["end"]
        if first is not None and last is not None and last < first:
            part("error", f"{switch} logged its end marker before its start.")
    spans = {
        s: (m["start"], m["end"])
        for s, m in markers.items()
        if s in expected
        and m["start"] is not None
        and m["end"] is not None
        and m["start"] <= m["end"]
    }
    zero = _zero(events)
    summary = {
        "file": test.switch_log,
        "saved": True,
        "lines": dict(sorted(Counter(line.switch for line in lines).items())),
        "markers": {
            s: {
                w: None if t is None else traffic.seconds(t - zero)
                for w, t in m.items()
            }
            for s, m in markers.items()
        },
    }
    messages = [
        line
        for line in lines
        if not any(text and line.is_marker(text) for text in texts.values())
    ]
    return SwitchLog(messages, switches, spans), summary


def _flood_delivery(
    test: LabTest,
    spec: lab_flood.Flood,
    folder: Path,
    events: Sequence[Mapping[str, Any]],
    marks: Mapping[str, Mapping[str, Any]],
    log: SwitchLog | None,
) -> dict[str, Any]:
    spans = {name: (first, last) for name, first, last in lab_watch.windows(events)}
    zero = _zero(events)
    timing: dict[str, Any] = {}
    windows = []
    for number, step in enumerate(test.steps, 1):
        action = step.action
        if not isinstance(action, Reboot):
            continue
        bounds = spans.get(step.name)
        if bounds is None:
            timing[step.name] = {"reason": "The reboot step did not start."}
            continue
        first, last = bounds
        if last is None:
            last = (marks.get("actions_end") or marks.get("stream_cutoff") or {}).get(
                "epoch_ns"
            )
        if last is None or last <= first:
            timing[step.name] = {
                "reason": "The end of the reboot window was not saved."
            }
            continue
        windows.append(traffic.Window(step.name, first, last))
        dispatch = next(
            (
                e["epoch_ns"]
                for e in events
                if e["name"] == "reboot_start"
                and e["switch"] == action.switch
                and e["number"] == number
                and first <= e["epoch_ns"] < last
            ),
            None,
        )
        timing[step.name] = {
            "start_s": traffic.seconds(first - zero),
            "end_s": traffic.seconds(last - zero),
            "ended_early": bounds[1] is None,
            "switch": action.switch,
            "cables_down": action.cables_down,
            "dispatch_s": None
            if dispatch is None
            else traffic.seconds(dispatch - zero),
        }
        row = timing[step.name]
        if dispatch is None:
            row["reason"] = "The reboot was not dispatched in this window."
            continue
        row["announcements"] = (
            [
                {"switch": line.switch, "time_s": traffic.seconds(line.epoch_ns - zero)}
                for line in log.lines
                if line.switch != action.switch
                and line.switch in log.spans
                and dispatch <= line.epoch_ns < last
                and log.spans[line.switch][0]
                <= line.epoch_ns
                <= log.spans[line.switch][1]
                and re.fullmatch(r'(?:bridge,\S+ )?"[^"]+" peer rebooted', line.text)
            ]
            if log
            else []
        )
        row["guest"] = lab_reboot.guest_timing(
            events,
            action.switch,
            number,
            dispatch,
            last,
            zero,
            cables_down=action.cables_down,
        )
        watch = test.mlag_watch
        row["mlag_rejoin"] = (
            {
                device: lab_watch.mlag_rejoin(
                    folder, events, watch, device, dispatch, last, zero
                )
                for device in watch.devices
            }
            if watch
            else {}
        )
    result = lab_flood.delivery_proof(
        spec, folder, events, windows, len(test.streams) + 1, zero
    )
    result["timing"] = timing
    return result


def _report_frame_rate(checks: Sequence[Mapping[str, Any]]) -> list[str]:
    output: list[str] = []
    for check in checks:
        verdict = check["verdict"] or "not captured"
        output += [
            "",
            f"## Frame-rate check · {_cell(check['name'])}",
            "",
            (
                f"**{_cell(verdict)}** · EtherType {check['ethertype']}, at most "
                f"{check['max_frames']} frames in any {check['window_s']:g} s"
            ),
        ]
        for row in check["points"]:
            if "frames" not in row:
                output.append(f"- {_cell(row['point'])} · {_cell(row['reason'])}.")
                continue
            line = f"- {_cell(row['point'])} · {row['frames']} frames"
            if row["frames"]:
                senders = ", ".join(
                    f"{count} from {source}" for source, count in row["sources"].items()
                )
                line += (
                    f" ({_cell(senders)}), most in {check['window_s']:g} s: "
                    f"{row['highest_window']}, from {row['highest_window_starts_s']:g} s "
                    f"({_cell(row['highest_window_during'])}), most in 1 s: "
                    f"{row['highest_second']}"
                )
            line += f" · {row['verdict']}"
            if "reason" in row:
                line += f": {_cell(row['reason'])}"
            output.append(line + ".")
    return output


def _report_mtu(step: str, proof: Mapping[str, Any]) -> list[str]:
    output = ["", f"## MTU check · {_cell(step)}", "", f"**{_cell(proof['verdict'])}**"]
    for path in proof["paths"]:
        output.append(
            f"- {_cell(path['from'])} → {_cell(path['to'])}, MTU {path['mtu']} · "
            f"**{_cell(path['verdict'])}**"
            + (f": {_cell(path['reason'])}." if "reason" in path else ".")
        )
        for row in path["sets"]:
            what = (
                f"  - {row['protocol'].upper()} {row['size']} bytes, DF "
                f"{'set' if row['df'] else 'clear'}"
            )
            if "sent" not in row:
                output.append(f"{what} · {row['verdict']}: {_cell(row['reason'])}.")
                continue
            icmp = ", ".join(f"MTU {r['mtu']} from {r['router']}" for r in row["icmp"])
            answered = (
                "" if row["answered"] is None else f"{row['answered']} answered, "
            )
            output.append(
                f"{what}, must {lab_mtu.EXPECTED[row['expect']]}: {row['sent']} sent, "
                f"{answered}{row['arrived_whole']} arrived whole, "
                f"{row['arrived_fragmented']} in fragments, fragmentation needed "
                f"{_cell(icmp or 'none')} · {row['verdict']}."
            )
        for row in path["mss"]:
            if "offered" not in row:
                output.append(f"  - TCP · {row['verdict']}: {_cell(row['reason'])}.")
                continue
            output.append(
                f"  - TCP {_cell(row['from'])} → {_cell(row['to'])} port {row['port']}: "
                f"MSS offered {', '.join(map(str, row['offered'])) or 'none'}, arrived "
                f"{', '.join(map(str, row['arrived'])) or 'none'}, limit {row['mss']} · "
                f"{row['verdict']}."
            )
    return output


def evaluate(folder: str | Path) -> dict[str, Any]:
    """Compute result.json from the files of one evidence folder, without the lab."""
    folder = Path(folder)
    events = _events(folder / EVENTS_FILE)
    marks: dict[str, dict[str, Any]] = {}
    for event in events:
        marks.setdefault(event["name"], event)
    recorded = marks.get("test_started", {}).get("format", 1)
    if type(recorded) is not int or recorded not in (
        EVIDENCE_FORMAT,
        STATE_WATCH_FORMAT,
    ):
        msg = (
            f"{folder / EVENTS_FILE}: the evidence has format {recorded!r}, and this nw "
            f"judges formats {EVIDENCE_FORMAT} and {STATE_WATCH_FORMAT}. Replay it with the nw that recorded it."
        )
        raise LabTestError(msg)
    test = load_test(folder / TEST_FILE, folder / LAB_FILE, validate_inputs=False)
    parts: list[Verdict] = []
    reasons: list[str] = []
    result: dict[str, Any] = {
        "name": test.name,
        "purpose": test.purpose,
        "source": test.source,
        "verdict": "error",
        "reasons": reasons,
        "state": {},
        "quiet": None,
        "steps": [],
        "log": [],
        "switch_log": None,
        "validity": [],
        "traffic": None,
    }

    def part(verdict: Verdict, reason: str) -> None:
        parts.append(verdict)
        if verdict != "pass":
            reasons.append(reason)

    start = _start_deadline(test, folder, events)
    if start is not None:
        result["state"]["start"] = start
        part(start["verdict"], start["reason"])
    before = _state(test.state_checks, folder / "state-before")
    result["state"]["before"] = before
    if before is None:
        part("error", "The state before the test was not checked.")
    elif before["verdict"] != "pass":
        part(
            "error",
            f"The state before the test is {before['verdict']}, so the steps were not run.",
        )
    log, result["switch_log"] = _read_switch_log(test, folder, events, part)
    if log is not None:
        result["log"] = _judge_rules(test.log, log, log.spans, _zero(events))
        for rule in result["log"]:
            part(
                rule["verdict"],
                f"Log rule {rule['kind']} {rule['text']!r} on {rule['switch']} is "
                f"{rule['verdict']}: {rule['reason']}.",
            )
    for event in events:
        if event["name"] == "run_error":
            part("error", f"The run stopped: {event['reason']}")
    for error in marks.get("stopped", {}).get("restore_errors", []):
        part("error", f"Cleanup failed: {error}")
    if marks.get("quiet_checked", {}).get("problems"):
        problems = "; ".join(marks["quiet_checked"]["problems"])
        part(
            "error",
            f"The quiet window was not clean, so no cable was changed: {problems}",
        )
    reboots: dict[str, Any] = {}
    for n, step in enumerate(test.steps, 1):
        if isinstance(step.action, Reboot) and any(
            e["name"] == "step_start" and e["step"] == step.name for e in events
        ):
            action = step.action
            proof = lab_reboot.proof(
                folder,
                events,
                action.switch,
                n,
                action.recovery_deadline_s,
                test.items(),
                cables_down=action.cables_down,
                rejoin_timing=bool(step.rejoin_limits),
            )
            reboots[step.name] = proof
            part(
                proof["verdict"],
                f"Reboot of {action.switch}: {proof.get('reason', proof['verdict'])}",
            )
    if reboots:
        result["reboots"] = reboots
    started_steps = {e["step"] for e in events if e["name"] == "step_start"}
    for opening, restoring in _guest_pairs(test.steps).items():
        initial = test.steps[opening - 1]
        if initial.name not in started_steps:
            continue
        guest_action = initial.action
        assert isinstance(guest_action, lab_guest.Pause)
        final = test.steps[restoring - 1]
        proof = lab_guest.proof(
            folder,
            events,
            guest_action.switch,
            opening,
            restoring,
            initial.hold_s,
            final.recovery_deadline_s,
            test.items(),
        )
        result.setdefault("guest_pauses", {})[initial.name] = {
            **proof,
            "resume_step": final.name,
        }
        part(
            proof["verdict"], f"{initial.name}: {proof.get('reason', proof['verdict'])}"
        )
    completed = "steps_end" in marks
    # An action may apply and produce valid traffic evidence before recovery
    # times out. Only judge the full set of started steps through sender cutoff.
    recovery_stopped = (
        "run_error" in marks
        and "stream_cutoff" in marks
        and any(
            event in marks
            for event in ("fault_cleared", "power_on_start", "guest_resume_start")
        )
        and sum(e["name"] == "step_start" for e in events) == len(test.steps)
    )
    if completed or recovery_stopped:
        _traffic(test, folder, events, marks, result, log, part)
    if test.flood and test.flood.measure_delivery:
        delivery = _flood_delivery(test, test.flood, folder, events, marks, log)
        result["flood_delivery"] = delivery
        if delivery["verdict"] == "error":
            part("error", delivery["reason"])
    if test.transport:
        transport = lab_transport.proof(
            test.transport,
            folder,
            events,
            {step.name: dict(step.transport_limits) for step in test.steps},
            {step.name: dict(step.duplicate_limits) for step in test.steps},
        )
        result["transport"] = transport
        for name, observed in transport.items():
            reason = observed.get("reason", observed["verdict"])
            part(observed["verdict"], f"Transport stream {name}: {reason}.")
        for measured_step in result["steps"]:
            verdicts = [measured_step["verdict"]]
            for row in transport.values():
                verdicts.append(
                    row.get("steps", {}).get(measured_step["name"], "error")
                )
            measured_step["verdict"] = rollup(verdicts)
    if test.frame_rate:
        _frame_rate_checks(test, folder, events, marks, result, part)
    if completed:
        for number, step in enumerate(test.steps, 1):
            if step.distribution:
                proof = lab_distribution.proof(
                    step.distribution, folder, events, number
                )
                result.setdefault("distribution", {})[step.name] = proof
                part(
                    proof["verdict"],
                    f"{step.name}: {proof.get('reason', proof['verdict'])}",
                )
        if test.watch:
            watch = lab_watch.proof(folder, events, test.watch, _zero(events))
            result["host_watch"] = watch
            part(
                watch["verdict"],
                f"Bridge host entries: {watch.get('reason', watch['verdict'])}",
            )
            if test.watch.ingress:
                ingress = lab_ingress.measure(
                    folder, events, test.watch, watch, _zero(events)
                )
                result["host_ingress"] = ingress
                if ingress["verdict"] == "error":
                    part("error", ingress["reason"])
        if test.state_watch:
            _judge_watch(test.state_watch, folder, events, marks, result, part)
        after = _state(test.state_checks, folder / "state-after")
        result["state"]["after"] = after
        if after is None:
            part("error", "The state after the test was not checked.")
        else:
            part(after["verdict"], f"The state after the test is {after['verdict']}.")
    elif before is not None and before["verdict"] == "pass" and not reasons:
        part("error", "The steps did not finish.")
    # Diagnostic watches list what they saw and never add a verdict part.
    if test.mlag_watch and "mlag_watch_started" in marks:
        result["mlag_watch"] = lab_watch.mlag_changes(
            folder, events, test.mlag_watch, _zero(events), _traffic_back(test, result)
        )
    if test.bond_watch and "bond_watch_started" in marks:
        result["bond_watch"] = lab_watch.bond_changes(
            folder, events, test.bond_watch, _zero(events)
        )
    if test.vrrp_watch and "vrrp_watch_started" in marks:
        result["vrrp_watch"] = lab_watch.vrrp_changes(
            folder, events, test.vrrp_watch, _zero(events)
        )
    untried = "run_error" in marks or before is None or before["verdict"] != "pass"
    result["verdict"] = _test_verdict(parts, result, untried=untried)
    return result


def _judge_watch(
    watch: StateWatch,
    folder: Path,
    events: list[dict[str, Any]],
    marks: dict[str, dict[str, Any]],
    result: dict[str, Any],
    part: Any,
) -> None:
    """Apply the same fixed reference and timing rules live and during replay."""
    target = result
    if watch.step:
        selected = next((s for s in result["steps"] if s["name"] == watch.step), None)
        if selected is None:
            part("error", f"No result for watched step {watch.step}.")
            return
        target = selected
    target["watch_state"] = {"name": watch.state.name, "checks": []}
    for entry in watch.state.checks:
        item = entry
        try:
            start = next(
                e["mono_ns"]
                for e in events
                if e["name"] == "step_start"
                and (not watch.step or e["step"] == watch.step)
            )
            end = marks["watch_state_end"]["mono_ns"]
            rows = lab_watch.state_rows(folder, events, watch.reader, item.device)
            if item.comparison:
                reference = intent.load_json(
                    (folder / "state-before" / intent.EVIDENCE_FILE).read_text()
                )
                item = intent.with_reference(
                    item, reference["devices"][item.device], watch.reader.platform
                )
            checked = intent.watch_result(
                item,
                rows,
                start,
                end,
                watch.max_interval_s,
                watch.reader.platform,
                watch.reader.interval_s,
            )
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            StopIteration,
            intent.IntentError,
        ) as error:
            checked = intent.IntentResult(item.expected, None, "error", str(error))
        target["watch_state"]["checks"].append(
            {
                "device": item.device,
                "check": item.check,
                "expected": checked.expected,
                "observed": checked.observed,
                "verdict": checked.verdict,
                "reason": checked.reason,
            }
        )
        if watch.step:
            target["verdict"] = rollup([target["verdict"], checked.verdict])
        part(checked.verdict, f"{item.device} {item.check} watch: {checked.reason}")


def _frame_rate_checks(
    test: LabTest,
    folder: Path,
    events: Sequence[Mapping[str, Any]],
    marks: Mapping[str, dict[str, Any]],
    result: dict[str, Any],
    part: Any,
) -> None:
    """Judge each frame-rate check of the lab file from the captures at its points.

    The whole capture counts, also when the steps never ran: a storm that
    spoils the quiet window must still fail. A capture that ended early or
    dropped frames can only count too few, so it still shows a window above
    the limit and cannot show a pass.
    """
    pcaps = {
        e["point"]: folder / e["pcap"] for e in events if e["name"] == "capture_started"
    }
    stopped_switch = set(marks.get(FRAME_RATE_EVENT, {}).get("not_captured", []))
    early = set(marks.get("stopped", {}).get("early_exits", []))
    captures: dict[str, dict[str, lab_frames.Capture | str]] = {}
    for check in test.frame_rate:
        seen = captures.setdefault(check.name, {})
        for point in check.points:
            pcap = pcaps.get(point)
            if point in stopped_switch:
                seen[point] = lab_frames.STOPPED
                continue
            if pcap is None or not pcap.is_file():
                seen[point] = lab_frames.MISSING
                continue
            try:
                frames = lab_frames.decode(pcap, check.ethertype)
            except (ValueError, OSError, subprocess.SubprocessError) as error:
                reason = traffic.tshark_failure(error)
                seen[point] = f"the capture cannot be decoded ({reason})"
                continue
            doubt = None
            if "stopped" not in marks or point in early:
                doubt = "the capture did not run to the end"
            elif not traffic.check_capture(pcap, pcap.with_suffix(".log"))["valid"]:
                doubt = "the capture dropped frames or reports no drop count"
            seen[point] = lab_frames.Capture(frames, doubt)
    steps = [(e["epoch_ns"], e["step"]) for e in events if e["name"] == "step_start"]
    end = marks.get("steps_end", {}).get("epoch_ns")
    zero = _zero(events)
    checks = lab_frames.proof(test.frame_rate, captures)
    for judged in checks:
        for row in judged["points"]:
            start = row.pop("highest_window_start_ns", None)
            if start is None:
                continue
            during = QUIET if start >= zero else BEFORE_QUIET
            for begins, name in steps:
                if begins <= start:
                    during = name
            if end is not None and start >= end:
                during = CLOSING
            row["highest_window_starts_s"] = traffic.seconds(start - zero)
            row["highest_window_during"] = during
        if judged["verdict"] is not None:
            part(
                judged["verdict"],
                f"Frame-rate check {judged['name']}: "
                f"{judged.get('reason', judged['verdict'])}.",
            )
    result["frame_rate"] = checks


def _path_points(test: LabTest) -> set[str]:
    """The points of every path check of the test."""
    return {point for step in test.steps for point in lab_paths.points(step.path)}


def _decode_points[T](
    points: set[str],
    pcaps: Mapping[str, Path],
    frames: dict[str, T],
    stopped: Mapping[str, Any],
    decode: Callable[[Path], T],
) -> dict[str, str]:
    """Decode with `decode` the capture of each point not yet in `frames`.

    Return the points whose capture cannot be used, with the reason.
    """
    invalid: dict[str, str] = {}
    for point in sorted(points - set(frames)):
        pcap = pcaps.get(point)
        if pcap is None or point in stopped.get("early_exits", []):
            invalid[point] = "no complete capture"
        elif not traffic.check_capture(pcap, pcap.with_suffix(".log"))["valid"]:
            invalid[point] = "the capture is missing or dropped packets"
        else:
            try:
                frames[point] = decode(pcap)
            except (ValueError, OSError, subprocess.SubprocessError) as error:
                invalid[point] = f"the capture cannot be decoded ({error})"
    return invalid


def _path_checks(
    test: LabTest,
    frames: dict[str, traffic.Frames],
    invalid: Mapping[str, str],
    windows: Sequence[traffic.Window],
    result: dict[str, Any],
    part: Any,
) -> None:
    """Judge each step's path check from the captures at its points."""
    streams = {s.name: s for s in _streams_of(test)}
    by_name = {w.name: w for w in windows}
    for step in test.steps:
        if not step.path:
            continue
        own = {p: invalid[p] for p in lab_paths.points(step.path) if p in invalid}
        proof = lab_paths.proof(step.path, frames, streams, by_name[step.name], own)
        result.setdefault("path", {})[step.name] = proof
        part(
            proof["verdict"],
            f"{step.name}: path check {proof.get('reason', proof['verdict'])}",
        )


def _transport_path_checks(
    test: LabTest,
    pcaps: Mapping[str, Path],
    marks: Mapping[str, Mapping[str, Any]],
    windows: Sequence[traffic.Window],
    result: dict[str, Any],
    part: Any,
    *,
    clock_ok: bool,
) -> None:
    checks = {
        step.name: step.transport_path for step in test.steps if step.transport_path
    }
    streams = {spec.name: spec for spec in test.transport}
    points = {
        point
        for paths in checks.values()
        for point in lab_transport_paths.points(paths, streams)
    }
    captures: dict[str, lab_transport_paths.Capture] = {}
    invalid = (
        _decode_points(
            points,
            pcaps,
            captures,
            marks.get("stopped", {}),
            lab_transport_paths.decode,
        )
        if clock_ok
        else {}
    )
    manifests = marks.get("transport_started", {}).get("streams", {})
    for window in windows:
        if not (paths := checks.get(window.name)):
            continue
        proof = (
            lab_transport_paths.proof(
                paths, streams, manifests, captures, window, invalid
            )
            if clock_ok
            else {
                "verdict": "error",
                "reason": "The lab machine clock could not be verified.",
                "streams": {},
            }
        )
        result.setdefault("transport_path", {})[window.name] = proof
        part(
            proof["verdict"],
            f"{window.name}: transport path check {proof.get('reason', proof['verdict'])}",
        )


def _mtu_checks(
    test: LabTest,
    pcaps: Mapping[str, Path],
    events: Sequence[Mapping[str, Any]],
    stopped: Mapping[str, Any],
    windows: Sequence[traffic.Window],
    result: dict[str, Any],
    part: Any,
) -> None:
    """Judge each step's MTU check from the captures at its points."""
    points = {p for step in test.steps for p in lab_mtu.points(step.mtu)}
    frames: dict[str, list[lab_mtu.Packet]] = {}
    invalid = _decode_points(points, pcaps, frames, stopped, lab_mtu.decode)
    by_name = {w.name: w for w in windows}
    for step in test.steps:
        if not step.mtu:
            continue
        proof = lab_mtu.proof(step.mtu, events, frames, by_name[step.name], invalid)
        result.setdefault("mtu", {})[step.name] = proof
        part(
            proof["verdict"],
            f"{step.name}: MTU check {proof.get('reason', proof['verdict'])}",
        )


def _ping_verdicts(
    control: str | None,
    streams: dict[str, Any],
    doubts: Mapping[str, str],
) -> dict[str, str] | None:
    """Apply the step's control to outages before judging duplicates (ADR 0034).

    Both the completed and stopped run judges use these stream verdicts. A
    control miss is diagnostic, including on the control stream itself.
    """
    result = None
    problem = None
    if control is not None:
        reading = streams[control]
        reason = doubts.get(control, reading["reason"])
        if control in doubts or reading["verdict"] != "pass":
            problem = f"Control {control} did not validate this outage measurement."
        result = {
            "name": control,
            "verdict": "error" if problem else "pass",
            "reason": reason,
        }

    for stream in streams.values():
        if stream.get("diagnostic_only"):
            continue
        if problem:
            stream.update(verdict="error", reason=problem, diagnostic_only=True)
        duplicates = stream["duplicates"]
        allowed = stream.get("duplicate_limit", 0)
        if duplicates > allowed and stream["verdict"] != "fail":
            reason = f"{duplicates} duplicated pings"
            if allowed:
                reason += f", more than the {allowed} allowed"
            stream.update(verdict="fail", reason=reason)
    return result


def _deliberate_interruption(
    cut: Mapping[str, Any], back: str, before: str | None
) -> dict[str, Any]:
    """The row of a stream whose last path this step cut: the cut, and no verdict.

    The step's limit covers only pings sent before the down action, so a pass
    would say nothing about the cut. The counts are those with carrier down.
    `before` keeps the reading of an outage within that limit.
    """
    text = (
        f"Deliberate interruption: {cut['sent']} pings sent and "
        f"{cut['delivered']} delivered with carrier down. "
        f"Recovery is judged from confirmed carrier up in step {back}."
    )
    if before:
        text += f" Before the cut: {before}."
    return {
        "lower_s": None,
        "upper_s": None,
        "lost": cut["sent"] - cut["delivered"],
        "sent": cut["sent"],
        "delivered": cut["delivered"],
        "summary": text,
        "verdict": None,
        "reason": text,
        "recovery_step": back,
        **({"before_cut": before} if before else {}),
    }


def _cable_outages(
    steps: Sequence[Step],
    events: Sequence[Mapping[str, Any]],
    edges: Sequence[int],
) -> dict[str, traffic.CableOutage | None]:
    """Pair actions and confirm carrier using the events within each step."""
    outages: dict[str, traffic.CableOutage | None] = {}
    for n, step in enumerate(steps):
        if not step.outage_after_cable_up:
            continue
        action = step.action
        assert isinstance(action, Cable)

        stamps = []
        for state, index in (("down", n - 1), ("up", n)):
            for event_name in ("cable_start", "cable_observed"):
                matches = [
                    stamp
                    for event in events
                    if event["name"] == event_name
                    and event.get("point") == action.cable
                    and event.get("state") == state
                    and (event_name == "cable_start" or event.get("confirmed") is True)
                    and type(stamp := event.get("epoch_ns")) is int
                    and edges[index] <= stamp < edges[index + 1]
                ]
                if len(matches) == 1:
                    stamps.append(matches[0])
        outages[step.name] = (
            traffic.CableOutage(step.name, *stamps)
            if len(stamps) == 4 and stamps[0] <= stamps[1] < stamps[2] <= stamps[3]
            else None
        )
    return outages


def _reboot_windows(
    test: LabTest, edges: Sequence[int], proofs: Mapping[str, Any]
) -> dict[str, list[tuple[traffic.Window, traffic.Window]]]:
    windows: dict[str, list[tuple[traffic.Window, traffic.Window]]] = {}
    for n, step in enumerate(test.steps):
        if not step.rejoin_limits:
            continue
        proof = proofs[step.name]
        dispatch, up = proof.get("dispatch_ns"), proof.get("cables_up_ns")
        if (
            dispatch is None
            or up is None
            or not edges[n] <= dispatch < up < edges[n + 1]
        ):
            continue
        failover = traffic.Window(step.name, dispatch, up)
        rejoin = traffic.Window(step.name, up, edges[n + 1])
        for name, _ in step.rejoin_limits:
            windows.setdefault(name, []).append((failover, rejoin))
    return windows


def _reboot_outage_result(
    step: Step,
    proof: Mapping[str, Any],
    measured: Mapping[str, Any],
    doubts: Mapping[str, str],
    problem: str | None,
    zero: int,
    *,
    stopped: bool,
) -> dict[str, Any]:
    result: dict[str, Any] = {"streams": {}}
    if measured:
        result.update(
            dispatch_s=traffic.seconds(proof["dispatch_ns"] - zero),
            cables_up_s=traffic.seconds(proof["cables_up_ns"] - zero),
        )
    else:
        problem = proof.get("reason") or (
            "The confirmed cable up time could not be placed in this reboot step."
        )
    for name, limit in step.rejoin_limits:
        stream: dict[str, Any] = {}
        for label in ("failover", "rejoin"):
            counts = measured.get(name, {}).get(label, {})
            outage = counts.get("outage")
            reason = problem or doubts.get(name)
            if not reason:
                if not counts.get("sent"):
                    reason = "No sender pings were captured in this interval."
                elif not counts["cadence_ok"]:
                    reason = CADENCE_INVALID
            row: dict[str, Any] = {
                "sent": counts.get("sent"),
                "delivered": counts.get("delivered"),
                "lost": counts["sent"] - counts["delivered"] if counts else None,
                "lower_s": outage["lower_s"] if outage else 0.0 if counts else None,
                "upper_s": outage["upper_s"] if outage else 0.0 if counts else None,
            }
            if label == "rejoin":
                verdict, judged = traffic.judge(outage, limit)
                if verdict == "pass" and not reason:
                    if stopped:
                        reason = STEP_STOPPED
                    elif not counts["delivered"]:
                        reason = (
                            "No delivered ping was seen after the cables came back."
                        )
                row.update(limit_s=limit, verdict="error" if reason else verdict)
                row["reason"] = reason or judged
            elif reason:
                row["reason"] = reason
            stream[label] = row
        result["streams"][name] = stream
    return result


def _traffic(
    test: LabTest,
    folder: Path,
    events: list[dict[str, Any]],
    marks: Mapping[str, dict[str, Any]],
    result: dict[str, Any],
    log: SwitchLog | None,
    part: Any,
) -> None:
    """Measure the streams, judge the steps and record the validity checks.

    Only the captures at the ends of the streams count. Cable captures are
    diagnostics and never change the verdict.
    """
    validity: list[dict[str, Any]] = result["validity"]

    def check(ok: object, text: str) -> None:
        validity.append({"check": text, "ok": bool(ok)})
        if not ok:
            part("error", f"Not valid: {text}.")

    starts = [e for e in events if e["name"] == "step_start"]
    if [e["step"] for e in starts] != [s.name for s in test.steps]:
        part("error", "The step events do not match the steps of the test.")
        return
    completed = "steps_end" in marks
    end = marks["steps_end"] if completed else marks["stream_cutoff"]
    edges = [e["epoch_ns"] for e in starts] + [end["epoch_ns"]]
    windows = [traffic.Window(QUIET, marks["quiet_checked"]["start_ns"], edges[0])]
    windows += [
        traffic.Window(step.name, edges[n], edges[n + 1])
        for n, step in enumerate(test.steps)
    ]
    cutoff = marks.get("stream_cutoff") or marks.get("transport_cutoff")
    if cutoff and completed:
        windows.append(traffic.Window(CLOSING, edges[-1], cutoff["epoch_ns"]))
    pcaps = {
        e["point"]: folder / e["pcap"] for e in events if e["name"] == "capture_started"
    }
    # Why a stream's own captures cannot show that its pings were lost.
    unsound: dict[str, str] = {}
    for where in sorted(test.ends()):
        pcap = pcaps.get(where)
        if pcap is None:
            check(False, f"capture at {where} started")
            doubt = f"the capture at {where} did not start"
        else:
            found = traffic.check_capture(pcap, pcap.with_suffix(".log"))
            detail = f"capture at {where} is complete and dropped no packet"
            if not found["valid"]:
                detail += f" (file present: {found['present']}, kernel drops: {found['kernel_dropped']})"
            check(found["valid"], detail)
            if found["valid"]:
                continue
            doubt = f"the capture at {where} is incomplete or dropped packets"
        for stream in test.streams:
            if where == stream.source or (
                stream.address is None and where == stream.destination
            ):
                unsound.setdefault(stream.name, doubt)
    stopped = marks.get("stopped", {})
    judged = test.ends() | {s.name for s in test.streams}
    early = judged.intersection(stopped.get("early_exits", []))
    check("stopped" in marks and not early, "every stream and its captures stayed up")
    check(not stopped.get("restore_errors"), "every cable set down was set up again")
    clock_ok = abs(stopped.get("clock_delta_ns", CLOCK_LIMIT_NS)) < CLOCK_LIMIT_NS
    check(
        clock_ok,
        "the wall clock and the monotonic clock of the lab host agree within 50 ms",
    )
    if completed and any(step.transport_path for step in test.steps):
        _transport_path_checks(
            test, pcaps, marks, windows, result, part, clock_ok=clock_ok
        )
    cable_outages = _cable_outages(test.steps, events, edges)
    reboot_windows = _reboot_windows(test, edges, result.get("reboots", {}))
    cut_streams: dict[str, list[traffic.CableOutage]] = {}
    for step in test.steps:
        if cut := cable_outages.get(step.name):
            for name in step.outage_after_cable_up:
                cut_streams.setdefault(name, []).append(cut)
    # Decode each capture once here; everything below judges these frames.
    try:
        frames = traffic.decode_points(pcaps, test.ends())
        # The path check points also locate each outage's lost pings.
        invalid = _decode_points(
            _path_points(test), pcaps, frames, stopped, traffic.decode
        )
        along = {
            point: None if point in invalid else frames[point]
            for point in _path_points(test)
        }
        measured = traffic.measure_frames(
            frames,
            _streams_of(test),
            windows,
            along,
            cable_outages=cut_streams,
            reboot_windows=reboot_windows,
        )
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        check(False, f"the captures can be decoded ({error})")
        return
    # A flood capture that cannot be decoded fails only the flood proof.
    flood_error: Exception | None = None
    if test.flood:
        flood_points = lab_flood.capture_points(test.flood, events)
        try:
            for point, pcap in pcaps.items():
                if (
                    point in flood_points
                    and point not in frames
                    and traffic.check_capture(pcap, pcap.with_suffix(".log"))["valid"]
                ):
                    frames[point] = traffic.decode(pcap)
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            flood_error = error
    for window in measured["windows"].values():
        for counts in window["streams"].values():
            if outage := counts["outage"]:
                lost = counts["lost"]
                pings = "ping" if lost == 1 else "pings"
                counts["summary"] = (
                    f"{lost} {pings} lost in total at one ping every "
                    f"{traffic.INTERVAL_NS // 1_000_000} ms, longest measured outage "
                    f"{_outage_text(outage['lower_s'], outage['upper_s'])}"
                )
    result["traffic"] = measured
    if not completed:
        measured["complete"] = False
    step_limits = {step.name: dict(step.limits) for step in test.steps}

    def overlaps(pause: Mapping[str, Any], span: Mapping[str, Any]) -> bool:
        return bool(pause["from_s"] < span["end_s"] and span["start_s"] < pause["to_s"])

    def covered(name: str, pause: Mapping[str, Any], label: str) -> bool:
        """A pause no longer than the step's limit cannot hide an outage above it."""
        limit = step_limits.get(label, {}).get(name)
        return bool(limit) and pause["gap_s"] <= limit

    def step_judged(name: str, pause: Mapping[str, Any]) -> bool:
        """Whether only steps with a non-zero limit overlap the pause, so they judge it."""
        labels = [
            label
            for label, span in measured["windows"].items()
            if overlaps(pause, span)
        ]
        return bool(labels) and all(
            step_limits.get(label, {}).get(name) for label in labels
        )

    fixed = {s.name for s in test.streams if s.address is not None}
    for name, measured_stream in measured["streams"].items():
        limit_ms = round(measured_stream["send_gap_limit_s"] * 1000)
        pauses = measured_stream["send_pauses"]
        unjudged = [pause for pause in pauses if not step_judged(name, pause)]
        if pauses and not unjudged:
            check(
                True, f"{name} paused sending only inside steps with a non-zero limit"
            )
        else:
            check(not unjudged, f"{name} sent a ping at least every {limit_ms} ms")
        if name not in fixed:
            mismatches = measured_stream["capture_mismatches"]
            check(
                not mismatches, f"{name} shows the same replies at both capture points"
            )
            if mismatches:
                unsound.setdefault(
                    name, f"its two captures disagree on {len(mismatches)} pings"
                )
    if test.flood:
        flood = lab_flood.proof(
            test.flood,
            folder,
            events,
            frames,
            flood_error,
            len(test.streams) + 1,
            windows[0].start_ns,
            windows[-1].end_ns,
            edges[0],
        )
        result["flood"] = flood
        part(flood["verdict"], f"Flood check: {flood.get('reason', flood['verdict'])}")
    if completed:
        _path_checks(test, frames, invalid, windows, result, part)
        _mtu_checks(test, pcaps, events, stopped, windows, result, part)
    quiet = traffic.quiet(measured, QUIET)
    # An unclean quiet window makes the measurement unsound, not the network faulty (ADR 0012).
    clean = all(counts["ok"] for counts in quiet["streams"].values())
    result["quiet"] = _with_verdict(quiet, "pass" if clean else "error")
    if cutoff and completed:
        closing = traffic.quiet(measured, CLOSING)
        verdicts: list[Verdict] = []
        for name, counts in closing["streams"].items():
            if counts["ok"]:
                continue
            if counts["duplicates"] or (counts["lost"] and name not in unsound):
                verdicts.append("fail")
                part(
                    "fail",
                    f"After the steps, {name}: {counts['summary']}, {counts['duplicates']} duplicated.",
                )
            elif counts["lost"]:
                verdicts.append("error")
                part(
                    "error",
                    f"After the steps, {name}: {counts['summary']}; not judged, "
                    f"as {unsound[name]}.",
                )
            else:
                verdicts.append("error")
                part(
                    "error", f"After the steps, {name} had insufficient ping evidence."
                )
        result["closing"] = _with_verdict(closing, rollup(verdicts))
    for name, counts in quiet["streams"].items():
        check(
            counts["ok"],
            f"{name} delivered {counts['min_delivered']} pings or more in the quiet "
            f"window at one ping every {traffic.INTERVAL_NS // 1_000_000} ms, "
            "none lost or duplicated",
        )
    zero = measured["start_ns"]
    counted: dict[str, dict[str, list[int]]] = {}
    doubtful: dict[str, dict[str, str]] = {}
    for selector in sorted(
        {c.selector for step in test.steps for c in step.frame_counts}
    ):
        points = {
            c.point
            for step in test.steps
            for c in step.frame_counts
            if c.selector == selector
        }
        counted[selector] = {}
        doubtful[selector] = _decode_points(
            points,
            pcaps,
            counted[selector],
            stopped,
            partial(lab_frame_counts.decode, selector=selector),
        )
    fault_steps: dict[int, dict[str, Any]] = {}
    for opening, clearing in _fault_pairs(test.steps).items():
        initial = test.steps[opening - 1]
        action = initial.action
        assert isinstance(action, lab_faults.TrafficFault)
        proof = lab_faults.proofs(
            folder,
            events,
            action,
            opening,
            clearing,
            test.steps[clearing - 1].recovery_deadline_s,
            test.items(),
            measured,
            initial.hold_s,
            frames,
        )
        fault_steps[opening] = fault_steps[clearing] = proof
        part(
            proof["verdict"], f"{initial.name}: {proof.get('reason', proof['verdict'])}"
        )
    power_steps: dict[int, dict[str, Any]] = {}
    for opening, restoring in _power_pairs(test.steps).items():
        initial = test.steps[opening - 1]
        action = initial.action
        assert isinstance(action, lab_power.Power)
        proof = lab_power.proof(
            folder,
            events,
            action,
            opening,
            restoring,
            initial.hold_s,
            test.steps[restoring - 1].recovery_deadline_s,
            test.items(),
        )
        power_steps[opening] = power_steps[restoring] = proof
        part(
            proof["verdict"], f"{initial.name}: {proof.get('reason', proof['verdict'])}"
        )
    # Even a zero-loss observation cannot validate another stream if the
    # control's own sender, captures or timing were not trustworthy.
    control_doubts = unsound.copy()
    for stream in test.streams:
        if not clock_ok:
            control_doubts[stream.name] = "the lab host clock could not be verified"
        elif early.intersection((stream.name, stream.source, stream.destination)):
            control_doubts[stream.name] = "its sender or capture stopped early"
    cable_readings = measured.pop("cable_outages", {})
    reboot_readings = measured.pop("reboot_outages", {})
    cut_steps: dict[tuple[str, str], tuple[bool, str | None]] = {}
    for n, step in enumerate(test.steps):
        if not step.outage_after_cable_up:
            continue
        cut = cable_outages[step.name]
        streams_in_cut = cable_readings.get(step.name, {})
        reading: dict[str, Any] = {
            "down_step": test.steps[n - 1].name,
            "streams": streams_in_cut,
        }
        if cut:
            reading.update(
                down_observed_s=traffic.seconds(cut.down_observed_ns - zero),
                up_started_s=traffic.seconds(cut.up_start_ns - zero),
                up_observed_s=traffic.seconds(cut.up_observed_ns - zero),
                disconnected_s=traffic.seconds(cut.up_start_ns - cut.down_observed_ns),
            )
        else:
            reading["reason"] = (
                "The cable actions or carrier confirmations are missing."
            )
        result.setdefault("cable_restoration", {})[step.name] = reading
        for name in step.outage_after_cable_up:
            observed = streams_in_cut.get(name, {})
            reason = reading.get("reason") or control_doubts.get(name)
            if not reason and (not observed["sent"] or observed["delivered"]):
                reason = "The pings did not show an interruption during the confirmed cable down interval."
            cut_steps[test.steps[n - 1].name, name] = (True, reason)
            cut_steps[step.name, name] = (False, reason)
    mobile_actions = _mobile_actions(test.steps)
    for n, step in enumerate(test.steps):
        window = measured["windows"][step.name]
        streams: dict[str, Any] = {}
        for name, limit in step.limits:
            counts = window["streams"][name]
            outage = counts["outage"]
            measured_stream = measured["streams"][name]
            cut_step = cut_steps.get((step.name, name))
            cuts_cable, diagnostic_reason = cut_step or (False, None)
            if not diagnostic_reason:
                if not counts["sent"] and not cuts_cable:
                    diagnostic_reason = "No sender pings were captured in this step."
                elif any(
                    overlaps(pause, window)
                    and (cut_step is not None or not covered(name, pause, step.name))
                    for pause in measured_stream["send_pauses"]
                ):
                    diagnostic_reason = CADENCE_INVALID
                elif not completed and n == len(starts) - 1:
                    diagnostic_reason = STEP_STOPPED
            steady = STEADY_PINGS.get(diagnostic_reason or "")
            above = (
                _outage_above_limit(
                    measured_stream.get("judged_outages", measured_stream["outages"]),
                    measured_stream["send_pauses"],
                    step.name,
                    limit,
                )
                if steady and not (cut_step and diagnostic_reason == CADENCE_INVALID)
                else None
            )
            if above is not None:
                outage = above
                pings = "ping" if above["lost"] == 1 else "pings"
                summary = (
                    f"{above['lost']} {pings} lost in total at one ping every "
                    f"{traffic.INTERVAL_NS // 1_000_000} ms, longest measured outage "
                    f"{_outage_text(above['lower_s'], None)}"
                )
                verdict, reason = traffic.judge(above, limit, summary=summary)
                reason += f", proven by the pings sent {steady}"
                diagnostic_reason = None
            elif diagnostic_reason:
                verdict, reason = "error", diagnostic_reason
                summary = (
                    f"Diagnostic only: {counts['lost']} pings recorded lost, "
                    f"{counts['sent']} sent in this step "
                    f"(configured interval {traffic.INTERVAL_NS // 1_000_000} ms)"
                )
            else:
                summary = counts["summary"]
                # A pause within the limit hides what happened during it.
                paused = max(
                    (
                        pause["gap_s"]
                        for pause in measured_stream["send_pauses"]
                        if overlaps(pause, window)
                    ),
                    default=None,
                )
                hidden = False
                if paused is not None and (
                    outage is None
                    or (outage["upper_s"] is not None and outage["upper_s"] < paused)
                ):
                    hidden = True
                    lower = outage["lower_s"] if outage else 0.0
                    outage = {
                        "lost": counts["lost"],
                        "lower_s": lower,
                        "upper_s": paused,
                    }
                    summary = (
                        f"{traffic.lost_text(counts['lost'], lower, paused)}, "
                        f"sending paused for {paused:g} s"
                    )
                verdict, reason = traffic.judge(
                    outage,
                    limit,
                    summary=summary if outage is None or cutoff or hidden else None,
                )
            if verdict == "pass" and cut_step and not cuts_cable:
                recovery_upper = cable_readings[step.name][name]["recovery_upper_s"]
                if recovery_upper is None:
                    verdict, reason = (
                        "error",
                        "No delivered ping was seen in this up step.",
                    )
                elif limit and recovery_upper > limit:
                    verdict = "error"
                    reason = f"The initial recovery upper bound is {recovery_upper:g} s against a {limit:g} s limit."
            if verdict == "fail" and name in unsound:
                # Lost frames in a capture look like lost pings, never like delivered ones.
                verdict, reason = "error", f"{reason}; not judged, as {unsound[name]}"
            allowed = dict(step.duplicate_limits).get(name)
            empty_stop = None if diagnostic_reason else 0.0
            streams[name] = {
                "interval_s": measured["interval_s"],
                "limit_s": limit,
                "lower_s": outage["lower_s"] if outage else empty_stop,
                "upper_s": outage["upper_s"] if outage else empty_stop,
                "lost": counts["lost"],
                "summary": summary,
                "duplicates": counts["duplicates"],
                "sent": counts["sent"],
                "delivered": counts["delivered"],
                "verdict": verdict,
                "reason": reason,
            }
            if allowed is not None:
                streams[name]["duplicate_limit"] = allowed
            if diagnostic_reason:
                streams[name]["diagnostic_only"] = True
            if cuts_cable and verdict == "pass":
                back = test.steps[n + 1].name
                streams[name].update(
                    _deliberate_interruption(
                        cable_readings[back][name], back, reason if outage else None
                    )
                )
        control = _ping_verdicts(step.control, streams, control_doubts)
        span = (edges[n], edges[n + 1] - 1)
        spans = (
            {
                switch: span
                for switch, (begin, end) in log.spans.items()
                if begin <= span[0] and span[1] <= end
            }
            if log
            else {}
        )
        rules = _judge_rules(step.log, log, spans, zero) if log else []
        verdicts = [s["verdict"] for s in streams.values()] + [
            r["verdict"] for r in rules
        ]
        if transport_path := result.get("transport_path", {}).get(step.name):
            verdicts.append(transport_path["verdict"])
        action = step.action
        step_detail: dict[str, Any] = {}
        if control:
            step_detail["control"] = control
            if control["verdict"] == "error":
                part(
                    "error",
                    f"{step.name}: control {step.control} cannot validate ping outages: {control['reason']}",
                )
        if isinstance(action, Cable):
            step_detail.update(cable=action.cable, state=action.state)
        elif isinstance(action, Reboot):
            step_detail.update(reboot=action.switch)
            if action.cables_down:
                step_detail.update(cables="down")
            proof = result["reboots"][step.name]
            verdicts.append(proof["verdict"])
            if step.rejoin_limits:
                problem = None
                if not clean or "stopped" not in marks:
                    problem = (
                        "The validity of the ping captures could not be confirmed."
                    )
                elif control and control["verdict"] != "pass":
                    problem = f"Control {step.control} did not validate this outage measurement."
                reading = _reboot_outage_result(
                    step,
                    proof,
                    reboot_readings.get(step.name, {}),
                    control_doubts,
                    problem,
                    zero,
                    stopped=not completed and n == len(starts) - 1,
                )
                step_detail["reboot_outages"] = reading
                for name, stream in reading["streams"].items():
                    rejoin = stream["rejoin"]
                    verdicts.append(rejoin["verdict"])
                    part(
                        rejoin["verdict"],
                        f"{step.name}, {name} during rejoin: {rejoin['reason']}",
                    )
                    if reason := stream["failover"].get("reason"):
                        verdicts.append("error")
                        if reason != rejoin["reason"]:
                            part(
                                "error",
                                f"{step.name}, {name} during failover: {reason}",
                            )
        elif isinstance(action, lab_mobile.Action):
            proof = lab_mobile.proof(folder, events, mobile_actions, n + 1, measured)
            step_detail["mobile"] = proof
            verdicts.append(proof["verdict"])
            part(
                proof["verdict"],
                f"{step.name}: {proof.get('reason', proof['verdict'])}",
            )
        elif isinstance(action, lab_power.Power):
            proof = power_steps[n + 1]
            step_detail["power"] = {**proof, "state": "on" if action.on else "off"}
            verdicts.append(proof["verdict"])
        elif isinstance(action, lab_guest.Pause):
            pause_step = test.steps[n - int(action.resume)].name
            proof = result["guest_pauses"][pause_step]
            step_detail["resume_guest" if action.resume else "pause_guest"] = (
                action.switch
            )
            verdicts.append(proof["verdict"])
        elif isinstance(action, lab_faults.TrafficFault):
            proof = fault_steps[n + 1]
            step_detail["fault"] = proof
            verdicts.append(proof["verdict"])
        if step.frame_counts:
            rows = []
            for count in step.frame_counts:
                problem = doubtful[count.selector].get(count.point)
                if not clock_ok or not completed:
                    problem = "incomplete steps or unreliable capture clock"
                row = lab_frame_counts.proof(
                    count,
                    counted[count.selector].get(count.point, []),
                    windows[n + 1],
                    zero,
                    problem,
                )
                rows.append(row)
                verdicts.append(row["verdict"])
            step_detail["frame_counts"] = rows
        if step.state_checks:
            observed = _state(step.state_checks, folder / "step-state" / str(n + 1))
            step_detail["state_check"] = observed
            verdicts.append(observed["verdict"] if observed else "error")
        verdict = rollup(verdicts)
        result["steps"].append(
            {
                "name": step.name,
                "expected": step.expected,
                **step_detail,
                "hold_s": step.hold_s,
                "start_s": window["start_s"],
                "end_s": window["end_s"],
                "verdict": verdict,
                "streams": streams,
                "log": rules,
            }
        )
        part(verdict, f"Step {step.name} is {verdict}.")
    if cutoff:
        # Window measurements live alongside their verdicts in quiet, closing and steps.
        del measured["windows"]
        for step_result in result["steps"]:
            for counts in step_result["streams"].values():
                del counts["interval_s"]
        for measured_stream in measured["streams"].values():
            del measured_stream["interval_s"]
            for outage in measured_stream["outages"]:
                if not_sent := outage.pop("absent_at_source"):
                    outage["not_sent"] = not_sent


def _event_row(event: Mapping[str, Any]) -> tuple[str, str] | None:
    """What an event was and a short detail in words, or None for no row."""
    name = event["name"]
    if name == "host_watch_started":
        return "state", f"watching bridge host entries on {', '.join(event['devices'])}"
    if name == "host_watch_stopped":
        return "state", "bridge host-entry sampling stopped"
    if name == "mlag_watch_started":
        return "state", f"watching MLAG state on {', '.join(event['devices'])}"
    if name == "mlag_watch_stopped":
        return "state", "MLAG-state sampling stopped"
    if name == "bond_watch_started":
        return "state", f"watching host bonds on {', '.join(event['devices'])}"
    if name == "bond_watch_stopped":
        return "state", "host-bond sampling stopped"
    if name == "vrrp_watch_started":
        return "state", f"watching VRRP roles on {', '.join(event['devices'])}"
    if name == "vrrp_watch_stopped":
        return "state", "VRRP sampling stopped"
    if name.startswith("mobile_"):
        return lab_mobile.event_row(event)
    if name == "test_started":
        return "test", f"{event['test']} started in lab {event['lab']}"
    if name == "log_marker":
        errors = "".join(f", {s} failed: {e}" for s, e in event["errors"].items())
        return (
            "switch log",
            f"marker {event['text']!r} written on {', '.join(event['switches'])}{errors}",
        )
    if name == "state_checked":
        return "state", f"check {event['when']} the steps: {event['verdict']}"
    if name == "capture_started":
        return "capture", f"started at {event['point']}"
    if name == "stream_started" and event["stream"].startswith("_flood-"):
        return "flood check", f"started from {event['source']} to {event['address']}"
    if name == "stream_started" and event["destination"] == event["address"]:
        return event["stream"], f"started from {event['source']} to {event['address']}"
    if name == "stream_started":
        return (
            event["stream"],
            f"started from {event['source']} to {event['destination']} at {event['address']}",
        )
    if name == "mtu_sent":
        df = "with" if event["df"] else "without"
        return (
            "MTU check",
            (
                f"{event['protocol'].upper()} {event['size']} bytes {df} DF from "
                f"{event['source']} to {event['address']}"
            ),
        )
    if name == "mtu_connect":
        return (
            "MTU check",
            f"TCP from {event['source']} to {event['address']} port {event['port']}: {event['reply']}",
        )
    if name == "quiet_checked":
        problems = "; ".join(event["problems"])
        return QUIET, f"not clean: {problems}" if problems else "clean"
    if name == "step_start":
        return "step", event["step"]
    if name == "cable_applied":
        detail = f"{event['point']} set {event['state']}"
        if event.get("launcher"):
            detail += (
                f", containerlab sets guest carrier at {', '.join(event['launcher'])}"
            )
        return "cable", detail
    if name == "cable_observed":
        if not event["confirmed"]:
            return "cable", f"{event['point']} is not {event['state']} at the far end"
        far = ", ".join(event["far"])
        seen = (
            f", seen at {far} after {event['latency_s'] * 1000:.0f} ms" if far else ""
        )
        return "cable", f"{event['point']} {event['state']} at both ends{seen}"
    if name == "steps_end":
        return "steps", "last step ended"
    if name == "reboot_start":
        return "reboot", f"dispatching the reboot to {event['switch']}"
    if name == "reboot_command":
        return (
            "reboot",
            f"{event['switch']} command returned: {event['reply']['error'] or 'accepted'}",
        )
    if name == "reboot_reset":
        return (
            "reboot",
            f"{event['switch']} reset; setting {', '.join(event['cables'])} down",
        )
    if name == "reboot_port_started":
        return (
            "reboot",
            f"{event['switch']} started its port behind {event['point']}; setting the cable up",
        )
    if name == "reboot_state_checked":
        return (
            "recovery",
            f"full lab state after reboot of {event['switch']}: {event['verdict']}",
        )
    if name.startswith("power_") and name != "power_state_checked":
        nodes = event.get("nodes", [event["switch"]])
        who = (
            event["switch"]
            if nodes == [event["switch"]]
            else f"{event['switch']} ({', '.join(nodes)})"
        )
        rows = {
            "power_off_start": f"cutting power to {who}",
            "power_off_observed": f"{who} off and all data cables down",
            "power_on_start": f"restoring power to {who}",
            "power_on_observed": f"{who} running and all data cables up",
        }
        if name in rows:
            return "power", rows[name]
    if name == "power_cleanup":
        return (
            "recovery",
            f"restored power and cables after an interrupted action on {event['switch']}",
        )
    if name == "power_state_checked":
        return (
            "recovery",
            f"full lab state after the power loss of {event['switch']}: {event['verdict']}",
        )
    guest = {
        "guest_pause_start": "requesting a guest pause",
        "guest_pause_observed": "QEMU reported the guest paused",
        "guest_resume_start": "requesting guest resumption",
        "guest_resume_observed": "QEMU reported the guest running",
        "guest_resume_verified": "read the recovered guest's uptime and interface counters",
        "guest_pause_cleanup": "guest pause cleanup finished",
    }
    if name in guest:
        return "guest pause", f"{event['switch']}: {guest[name]}"
    if name == "guest_resume_state_checked":
        return (
            "recovery",
            f"lab state after {event['switch']} resumed: {event['verdict']}",
        )
    if name == "fault_installing":
        return (
            "fault",
            f"applying the rule for {event['target']} on {', '.join(event['points'])}",
        )
    if name == "fault_installed":
        return "fault", f"read back the rule for {event['target']}"
    if name == "fault_cleared":
        counters = event.get("counters")
        if (
            not isinstance(counters, Mapping)
            or not counters
            or not all(isinstance(raw, str) for raw in counters.values())
        ):
            return (
                "fault",
                f"removal readback for {event['target']} has unusable counters",
            )
        if len(counters) > 1:
            readings = []
            for point, raw in counters.items():
                try:
                    sent, drops = lab_faults.queue_counts(point, raw)
                except lab.LabError as error:
                    readings.append(str(error))
                else:
                    readings.append(f"{point} ({sent} sent, {drops} dropped)")
            return "fault", "removed the rule at " + ", ".join(readings)
        drops = lab_faults._drop_count(next(iter(counters.values())))
        return (
            "fault",
            f"removed the rule for {event['target']}, {drops} packets dropped",
        )
    if name == "fault_lacp_restored":
        return "recovery", "the host bond member is eligible again"
    if name == "fault_cleanup":
        return "recovery", f"removed the rule for {event['target']} during cleanup"
    if name == "fault_state_checked":
        return (
            "recovery",
            f"full lab state after clearing the rule is {event['verdict']}",
        )
    if name == "step_state_checked":
        return "state", f"{event['step']} {event['verdict']}"
    if name == "start_state_checked":
        return (
            "state",
            f"lab state before the test, try {event['try_number']}: {event['verdict']}",
        )
    if name == "start_deadline_missed":
        return "state", f"start deadline of {event['deadline_s']:g} s passed"
    if name == "stream_cutoff":
        return "streams", "measurement ended; captures wait for final replies"
    if name == "repair_start":
        return "cable", f"repairing {event['point']}"
    if name == "repair_log":
        return "cable", f"{event['point']}: {event['detail']}"
    if name == "run_error":
        return "run error", event["reason"]
    if name == "stopped":
        notes = (
            [f"ended early: {', '.join(event['early_exits'])}"]
            if event["early_exits"]
            else []
        )
        notes += [f"not set up again: {e}" for e in event["restore_errors"]]
        return "stopped", "; ".join(["captures and streams stopped", *notes])
    return None


def _outage_text(lower: float, upper: float | None) -> str:
    if upper is None:
        return f"at least {lower:g} s"
    if lower == upper:
        return f"{lower:g} s"
    return f"{lower:g} to {upper:g} s"


def _cell(value: object) -> str:
    """Render untrusted YAML and syslog text as literal Markdown table content."""
    value = html.escape(str(value), quote=False)
    value = re.sub(r"([\\|`*_\[\]~])", r"\\\1", value)
    return "<br>".join(value.splitlines()) or "—"


def _row(*cells: object) -> str:
    return "| " + " | ".join(_cell(cell) for cell in cells) + " |"


def report(folder: Path, result: Mapping[str, Any]) -> str:
    """Render verdicts, evidence for the log rules and the sequence of events."""
    test = load_test(folder / TEST_FILE, folder / LAB_FILE, validate_inputs=False)
    events = _events(folder / EVENTS_FILE)
    zero = _zero(events)
    log_lines = (
        parse_log((folder / SYSLOG_FILE).read_text(errors="replace"))
        if (folder / SYSLOG_FILE).is_file()
        else []
    )
    output = [
        f"# {result['verdict'].upper()} — {_cell(test.name)}",
        "",
        _cell(test.purpose),
    ]
    if result["reasons"]:
        output += ["", *[f"- {_cell(reason)}" for reason in result["reasons"]]]
    for scope in [result, *result["steps"]]:
        if not (state_watch := scope.get("watch_state")):
            continue
        title = f"## Watch · {_cell(state_watch['name'])}"
        if scope is not result:
            title += f" · {_cell(scope['name'])}"
        output.extend(["", title, ""])
        for outcome in state_watch["checks"]:
            line = f"- {_cell(outcome['device'])} {_cell(outcome['check'])} · {outcome['verdict']} · expected {_cell(outcome['expected'])}"
            if seen := outcome["observed"]:
                line += f" · {seen['reads']} readings every {seen['interval_s']:g} s · longest interval or read {seen['longest_s']:.3f} s (limit {seen['max_interval_s']:g} s)"
                if "recovered_s" in seen:
                    line += (
                        f" · back to the expected state at {seen['recovered_s']:.3f} s"
                    )
            if outcome["reason"]:
                line += f" · {_cell(outcome['reason'])}"
            output.append(line)
    comparisons = []
    for step, measured in zip(test.steps, result["steps"], strict=False):
        for state, group in zip(
            step.state_checks,
            (measured.get("state_check") or {}).get("state_checks", []),
            strict=False,
        ):
            for entry, check in zip(state.checks, group["checks"], strict=False):
                if entry.comparison:
                    comparisons.append(
                        f"- {_cell(step.name)} · {_cell(entry.device)} {_cell(entry.check)} · expected {_cell(check['expected'])} · read {_cell(check['observed'])} · {check['verdict']}"
                    )
    if comparisons:
        output.extend(["", "## Comparisons with the test start", "", *comparisons])
    if (result.get("traffic") or {}).get("complete") is False:
        output += [
            "",
            (
                "Traffic is shown through the sender cutoff after the run stopped. "
                "The final lab state and closing window are error."
            ),
        ]
    measured_steps = {s["name"]: s for s in result["steps"]}
    output += _report_guest_pauses(result.get("guest_pauses", {}))
    if test.streams:
        output += _report_traffic(test, result, measured_steps)
    output += _report_transport(result.get("transport", {}))
    for step, proof in result.get("distribution", {}).items():
        output += ["", f"## {_cell(step)}", "", f"**{_cell(proof['verdict'])}**"]
        if "lost" in proof:
            output.append(
                f"- Destination capture · {proof['lost']} lost, {proof['duplicates']} duplicates."
            )
        for group in proof.get("groups", []):
            for member in group["members"]:
                share = member["share_percent"]
                summary = f"{share:g}%" if share is not None else "idle"
                output.append(
                    f"- {_cell(member['point'])} · {member['flows']} flows, "
                    f"{member['packets']} packets, {member['payload_bytes']} UDP payload bytes, {summary}."
                )
    for step, proof in result.get("path", {}).items():
        output += [
            "",
            f"## Path check · {_cell(step)}",
            "",
            f"**{_cell(proof['verdict'])}**",
        ]
        for name, checked in proof["streams"].items():
            for row in checked["points"]:
                seen = "not checked" if row["seen"] is None else row["seen"]
                output.append(
                    f"- {_cell(name)} {row['kind']} at {_cell(row['point'])} · "
                    f"{seen} of {checked['delivered']} delivered pings."
                )
    for step, proof in result.get("mtu", {}).items():
        output += _report_mtu(step, proof)
    for step, proof in result.get("transport_path", {}).items():
        output += _report_transport_path(step, proof)
    for measured_step in result["steps"]:
        if "frame_counts" not in measured_step:
            continue
        output += [
            "",
            f"## Frame counts · {_cell(measured_step['name'])}",
            "",
            "Seconds from the start of the quiet window. The last match before the end can be in an earlier step.",
            "",
            "| Point | Match | Frames | First (s) | Last (s) | Last before end (s) | Verdict |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for row in measured_step["frame_counts"]:
            cells = [
                row["point"],
                row["selector"],
                *(
                    row.get(k)
                    for k in ("frames", "first_s", "last_s", "last_before_end_s")
                ),
                row["verdict"] + " " + row.get("reason", ""),
            ]
            output.append(
                "| "
                + " | ".join("—" if c is None else _cell(str(c).strip()) for c in cells)
                + " |"
            )
    output += _report_frame_rate(result.get("frame_rate", []))
    if watch := result.get("host_watch"):
        output += ["", "## Bridge host entries", "", f"**{_cell(watch['verdict'])}**"]
        for device, details in watch["devices"].items():
            counts = details["samples_per_step"]
            output.append(
                f"- {_cell(device)} · {sum(counts.values())} samples across {len(counts)} steps, "
                f"longest interval {details['max_sample_interval_s']:g} s."
            )
        output += _report_host_placements(watch["devices"])
    if ingress := result.get("host_ingress"):
        output += _report_ingress(ingress)
    output += _report_watches(result, test)
    if flood := result.get("flood"):
        output += ["", "## Flood check", "", f"**{_cell(flood['verdict'])}**"]
        for sent in flood["frames"]:
            output.append(
                f"- {_cell(flood['source'])} → {_cell(sent['destination'])} · "
                f"{sent['sent']} frames at one every {traffic.INTERVAL_NS // 1_000_000} ms, "
                f"{len(sent['sender_returns'])} returned to the sender, "
                f"{sent['quiet_sent'] - len(sent['quiet_exceptions'])} reached "
                f"the witness {_cell(flood['receiver'])} once."
            )
    if delivery := result.get("flood_delivery"):
        output += _report_flood_delivery(delivery)
    output += _report_rules(test, result, measured_steps, log_lines, zero)
    output += _report_events(result, events, log_lines, zero)
    return "\n".join(output) + "\n"


def _report_transport_path(step: str, proof: Mapping[str, Any]) -> list[str]:
    output = [
        "",
        f"## Transport path check · {_cell(step)}",
        "",
        f"**{proof['verdict']}**",
    ]
    for name, stream in proof["streams"].items():
        for direction, details in stream["directions"].items():
            src, sport = details["from"]
            dst, dport = details["to"]
            for row in details["points"]:
                seen = (
                    "no usable comparison"
                    if row["seen"] is None
                    else f"{row['seen']} of {details['matched']} {details['unit']}"
                )
                output.append(
                    f"- {_cell(name)} {direction} ({src}:{sport} → {dst}:{dport}) "
                    f"at {_cell(row['point'])} · {seen}."
                )
    return output


def _report_flood_delivery(delivery: Mapping[str, Any]) -> list[str]:
    output = [
        "",
        "## Timed flood delivery",
        "",
        f"**Capture completeness · {delivery['verdict'].upper()}**. Times are seconds from the start of the quiet window.",
        "QEMU port starts report guest receive filter changes. Announcement times are collector receipts. MLAG readings bound when a peer rejoined.",
    ]

    def at(value: float | None) -> str:
        return "—" if value is None else f"+{value:.3f} s"

    def copies(times: Sequence[float], frames: int) -> str:
        if not times:
            return "0"
        return f"{frames} ({len(times)} copies), {at(min(times))} to {at(max(times))}"

    if reason := delivery.get("reason"):
        output += ["", _cell(reason)]
    for point, reason in delivery["captures"].items():
        if reason:
            output.append(f"- {_cell(point)} · {_cell(reason)}")
    for step, timing in delivery["timing"].items():
        output += ["", f"### {_cell(step)}", ""]
        if reason := timing.get("reason"):
            output.append(_cell(reason))
        if timing.get("ended_early"):
            output.append("The run ended during this reboot window.")
        if "guest" in timing:
            guest = timing["guest"]
            carrier = (
                "cables follow the guest"
                if timing["cables_down"]
                else "carrier kept up"
            )
            output += [
                f"- {_cell(timing['switch'])} dispatch {at(timing['dispatch_s'])} · {carrier}.",
                f"- QEMU reset {at(guest['reset_s'])}."
                + (f" {_cell(guest['reason'])}" if guest.get("reason") else ""),
            ]
            for point, port in guest["ports"].items():
                returned = (
                    f", carrier confirmed up {at(port['carrier_up_s'])}"
                    if timing["cables_down"]
                    else ""
                )
                reason = f" {_cell(port['reason'])}" if port.get("reason") else ""
                output.append(
                    f"- {_cell(point)} guest port start {at(port['guest_start_s'])}{returned}.{reason}"
                )
            if not timing["announcements"]:
                output.append(
                    "- No peer reboot announcement was saved within the collector markers."
                )
            for notice in timing["announcements"]:
                output.append(
                    f"- {_cell(notice['switch'])} peer reboot announcement received {at(notice['time_s'])}."
                )
            if not timing["mlag_rejoin"]:
                output.append("- MLAG rejoin has no watch readings.")
            for device, read in timing["mlag_rejoin"].items():
                if read["after_s"] is not None:
                    summary = f"MLAG rejoined between {at(read['after_s'])} and {at(read['by_s'])}."
                else:
                    first = read.get("first_connected_by_s")
                    summary = _cell(read["reason"])
                    if first is not None:
                        summary += f" First connected reading by {at(first)}."
                output.append(f"- {_cell(device)} · {summary}")
        rows = delivery["steps"].get(step, ())
        if not rows:
            continue
        output += [
            "",
            "| Destination | Sent | Returned frames (copies) | Duplicated frames at receiver (extra copies) | Frames with no delivery observed |",
            "| --- | --- | --- | --- | --- |",
        ]
        for row in rows:
            destination = row["destination"]
            if "sent" not in row:
                output.append(_row(destination, row["reason"], "—", "—", "—"))
                continue
            returned = row["sender_returns"]
            return_times = [
                copy["time_s"] for frame in returned for copy in frame["copies"]
            ]
            returns = copies(return_times, len(returned))
            if not row["sender_returns_complete"]:
                returns = f"At least {returns}" if return_times else "Unknown"
            duplicated = row["receiver_duplicates"]
            extras = [
                stamp for frame in (duplicated or []) for stamp in frame["copies_s"]
            ]
            missing = row["receiver_missing"]
            sent = row["sent"]
            if "reason" in row:
                sent = f"{sent} observed. {_cell(row['reason'])}"
            output.append(
                _row(
                    destination,
                    sent,
                    returns,
                    "Unknown"
                    if duplicated is None
                    else copies(extras, len(duplicated)),
                    "Unknown" if missing is None else len(missing),
                )
            )
    return output


def _report_transport(transport: Mapping[str, Any]) -> list[str]:
    if not transport:
        return []
    output = ["", "## Transport streams"]
    for name, stream in transport.items():
        protocol = stream["protocol"].upper()
        output += ["", f"### {_cell(name)} · {protocol} · {stream['verdict'].upper()}"]
        if reason := stream.get("reason"):
            output += ["", _cell(reason)]
        for direction, observed in stream.get("directions", {}).items():
            continuity = (
                " · original socket retained"
                if observed.get("continuous")
                else " · continuity failed"
                if protocol == "TCP"
                else ""
            )
            output += [
                "",
                (
                    f"**{direction}** · {observed['received']} received · "
                    f"{observed['bytes']} payload bytes{continuity}"
                ),
            ]
            output += [
                "",
                "| Step | Limit | Sent | Delivered | Measured | Verdict |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
            for label, row in observed["windows"].items():
                detail = row["reason"]
                if protocol == "UDP":
                    detail += (
                        f" · {row['late']} late, {row['duplicates']} duplicated, "
                        f"{row['reordered']} reordered"
                    )
                if unobserved := row.get("unobserved"):
                    detail += f" · {unobserved} unobserved"
                output.append(
                    _row(
                        label,
                        f"{row['limit_s']:g} s",
                        row["sent"],
                        row["delivered"],
                        detail,
                        row["verdict"],
                    )
                )
    return output


def _watch_lines(watch: Mapping[str, Any]) -> list[str]:
    output = [f"- Not read: {_cell(watch['reason'])}"] if "reason" in watch else []
    output += [
        f"- {_cell(device)} · {details['samples']} samples, "
        f"{details['unreachable']} unreachable, "
        f"longest interval {details['max_sample_interval_s']:g} s."
        for device, details in watch["devices"].items()
    ]
    return output


def _report_ingress(ingress: Mapping[str, Any]) -> list[str]:
    lines = ["", "## Ingress frames at watched bridge ports", ""]
    if ingress["verdict"] == "error":
        return [*lines, f"ERROR · {_cell(ingress['reason'])}"]
    lines += [
        "The counts cover Ethernet source frames during the host-entry watch. Frame numbers refer to the ingress capture at each point. A sync record names the watched address in its payload.",
        "",
        "| Point | Source MAC | Frames by protocol |",
        "| --- | --- | --- |",
    ]
    for point, macs in ingress["counts"].items():
        for mac, totals in macs.items():
            lines.append(
                _row(
                    point,
                    mac,
                    ", ".join(f"{key} {count}" for key, count in totals.items()) or "0",
                )
            )
    if ingress["moves"]:
        lines += [
            "",
            "Each interval spans the start of the last read on the old port through the end of the first read on the new port. Candidates entered the new port on either peer. A read can overlap a frame. Timing alone cannot establish what the bridge learned.",
            "",
            "| Device | MAC | From | To | Interval (s) | Candidates at the new port |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for move in ingress["moves"]:
            candidates = [
                f"{c['point']} #{c['number']} ({'local' if c['local'] else 'other switch'}, {'between reads' if c['between_reads'] else 'overlaps read'})"
                for c in move["candidates"]
            ]
            lines.append(
                _row(
                    move["device"],
                    move["mac"],
                    move["from"],
                    move["to"],
                    f"{move['previous_start_s']:.6f} to {move['done_s']:.6f}",
                    ", ".join(candidates) or "none",
                )
            )
    lines += [
        "",
        f"Shown below are up to {ingress['examples_per_protocol']} examples per point, address and protocol, all ARP frames, all candidates and all matching sync records. The result includes the capture times and full SHA-256 digests.",
        "",
        "| Time (s) | Point | Frame | Source | Destination | Bytes | Protocol | Detail | SHA-256 prefix |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for f in sorted(
        [*ingress["frames"], *ingress["sync"]],
        key=lambda item: (item["epoch_ns"], item["point"], item["number"]),
    ):
        lines.append(
            _row(
                f"{f['time_s']:.6f}",
                f["point"],
                f["number"],
                f["source"],
                f["destination"],
                f["length"],
                f["protocol"],
                f["detail"],
                f["sha256"][:16],
            )
        )
    return lines


def _report_host_placements(devices: Mapping[str, Any]) -> list[str]:
    entries = [
        (device, mac, entry)
        for device, details in devices.items()
        for mac, entry in details.get("entries", {}).items()
    ]
    if not entries:
        return []
    output = [
        "",
        "| Switch | MAC | Step | Expected port | Last port | Moves | Missing | Unexpected |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for device, mac, entry in entries:
        for step, reading in entry["steps"].items():
            output.append(
                _row(
                    device,
                    mac,
                    step,
                    entry["expected_port"],
                    reading["last_port"] or "absent",
                    reading["moves"],
                    reading["missing"],
                    reading["unexpected"],
                )
            )
    return output


def _delta_table(
    devices: Mapping[str, Any], what: str, part: str, *, hide_idle: bool
) -> list[str]:
    """Per window, one row per device and interface with its tx and rx packets."""
    output: list[str] = []
    names = dict.fromkeys(w for d in devices.values() for w in d["windows"])
    for window in names:
        output += [
            "",
            f"**{_cell(window)}**",
            "",
            f"| {what} | {part} | From (s) | To (s) | tx packets | rx packets |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for device, details in devices.items():
            counts = details["windows"].get(window) or {}
            if not counts:
                output.append(_row(device, "no sample in this window", "", "", "", ""))
            for interface, count in counts.items():
                if hide_idle and count["tx_packets"] == count["rx_packets"] == 0:
                    continue
                output.append(
                    _row(
                        device,
                        interface,
                        f"{count['from_s']:.3f}",
                        f"{count['to_s']:.3f}",
                        "—" if count["tx_packets"] is None else count["tx_packets"],
                        "—" if count["rx_packets"] is None else count["rx_packets"],
                    )
                )
    return output


def _after_action(step: str, found: Mapping[str, Any]) -> str:
    """One line on what the watched switches reported after a reboot or power action."""
    other = found["other_state"]
    unreachable = found["unreachable"]
    back = found["back_s"]
    words = [
        f"**{_cell(step)}**: first state other than connected: "
        + (
            f"{other['device']} {other['state']} at {other['time_s']:.3f} s"
            if other
            else "none"
        ),
        "first unreachable sample: "
        + (
            f"{unreachable['device']} at {unreachable['time_s']:.3f} s"
            if unreachable
            else "none"
        ),
    ]
    if back is None:
        words.append("traffic was not judged")
    elif not any(t is not None for t in back.values()):
        words += [
            "no stream had an outage",
            f"a state other than connected in the step: {'yes' if other else 'no'}",
        ]
    else:
        words += [
            "traffic back: "
            + ", ".join(
                f"{stream} {'no outage' if t is None else f'at {t:.3f} s'}"
                for stream, t in back.items()
            ),
            "a state other than connected before traffic came back: "
            + ("yes" if found["before_back"] else "no"),
        ]
    last = ", ".join(f"{device} {state}" for device, state in found["last"].items())
    words.append(
        "every switch connected in the last sample of the step: "
        f"{'yes' if found['connected_at_end'] else 'no'} ({last or 'no sample'})"
    )
    return "- " + "; ".join(_cell(w) if i else w for i, w in enumerate(words)) + "."


def _report_watches(result: Mapping[str, Any], test: LabTest) -> list[str]:
    """The diagnostic watches: sampling per device and per-window packet counts."""
    output: list[str] = []
    if watch := result.get("vrrp_watch"):
        output += [
            "",
            "## VRRP roles",
            "",
            f"Sampled {_cell(watch['interface'])} every {watch['interval_s']:g} s.",
            "",
            *_watch_lines(watch),
        ]
    if watch := result.get("mlag_watch"):
        label = (
            "Sampled"
            if test.state_watch and test.state_watch.reader is test.mlag_watch
            else "Diagnostic only, sampled"
        )
        output += [
            "",
            "## MLAG state",
            "",
            (
                f"{label} every {watch['interval_s']:g} s from the "
                "start of the streams. What happened lists each switch's first "
                "state and every change."
            ),
            "",
            *_watch_lines(watch),
        ]
        if after := watch.get("after_actions"):
            output += [
                "",
                (
                    "After each reboot or power action, from the start of its step "
                    "to its end. Traffic is back at the end of each stream's longest "
                    "outage in the step."
                ),
                "",
                *(_after_action(step, found) for step, found in after.items()),
            ]
        output += [
            "",
            (
                "Per window, the tx and rx packets of each switch interface that "
                "counted any. A counter that went back, as after a reboot, counts "
                "from zero."
            ),
            *_delta_table(watch["devices"], "Switch", "Interface", hide_idle=True),
        ]
    if watch := result.get("bond_watch"):
        output += [
            "",
            "## Host bonds",
            "",
            (
                f"Diagnostic only, sampled every {watch['interval_s']:g} s from the "
                "start of the streams. What happened lists each member's first "
                "state and every change. Per window, the tx and rx packets of each "
                "member."
            ),
            "",
            *_watch_lines(watch),
            *_delta_table(watch["devices"], "Host", "Member", hide_idle=False),
        ]
    return output


def _traffic_back(
    test: LabTest, result: Mapping[str, Any]
) -> dict[str, dict[str, float | None] | None]:
    """Per reboot or power step, each stream's end of its longest outage in the step.

    A stream without an outage in the step gives None, and a step whose
    traffic was not judged gives None for the whole step.
    """
    streams = (result.get("traffic") or {}).get("streams")
    found: dict[str, dict[str, float | None] | None] = {}
    for step in test.steps:
        if not isinstance(step.action, (Reboot, lab_power.Power)):
            continue
        if streams is None:
            found[step.name] = None
            continue
        back: dict[str, float | None] = {}
        found[step.name] = back
        for name, measured in streams.items():
            outages = [o for o in measured["outages"] if step.name in o["windows"]]
            longest = max(
                outages,
                key=lambda o: (o["upper_s"] is None, o["upper_s"] or 0, o["lower_s"]),
                default=None,
            )
            back[name] = None if longest is None else longest["ends_s"]
    return found


def intentional_outages(
    test: LabTest, measured_steps: Mapping[str, Any]
) -> dict[tuple[str, str], str]:
    """Identify deliberate host interruptions for reporting, without changing judgement."""
    interruptions = {}
    for step in test.steps:
        action = step.action
        if isinstance(action, lab_mobile.SilenceHost):
            affected = {action.bond}
            cause = "Host silence"
        elif isinstance(action, lab_power.Power):
            power = measured_steps.get(step.name, {}).get("power", {})
            nodes = set(action.nodes or power.get("nodes", [action.target]))
            affected = {
                point
                for stream in test.streams
                for point in (stream.source, stream.destination)
                if point.split(":", 1)[0] in nodes
            }
            cause = "Host power loss"
        else:
            continue
        for stream in test.streams:
            if affected.intersection((stream.source, stream.destination)):
                interruptions[step.name, stream.name] = cause
    return interruptions


def _stream_verdict(counts: Mapping[str, Any]) -> str:
    """A stream's verdict for the report, with its duplicated pings when it has any."""
    verdict = str(
        counts["verdict"] or f"none, recovery judged in step {counts['recovery_step']}"
    )
    if duplicates := counts.get("duplicates"):
        verdict += f". {duplicates} duplicated {'ping' if duplicates == 1 else 'pings'}"
        if allowed := counts.get("duplicate_limit"):
            verdict += f", {allowed} allowed"
    return verdict


def _report_power_survivors(
    test: LabTest, measured_steps: Mapping[str, Any]
) -> list[str]:
    """Lead a host power-loss report with traffic that should survive the fault."""
    intentional = intentional_outages(test, measured_steps)
    output: list[str] = []
    for step in test.steps:
        if (
            not isinstance(step.action, lab_power.Power)
            or step.action.on
            or not any(
                (step.name, stream.name) in intentional for stream in test.streams
            )
        ):
            continue
        survivors = [
            stream
            for stream in test.streams
            if (step.name, stream.name) not in intentional
        ]
        if not survivors:
            continue
        if not output:
            output += ["", "## Forwarding and failover during power loss"]
        output += [
            "",
            f"**{_cell(step.name)}**",
            "",
            f"Expected: {_cell(step.expected)}",
            "",
            "| Stream | Measured outage | Limit | Lost pings | Verdict |",
            "| --- | --- | --- | --- | --- |",
        ]
        measured = measured_steps.get(step.name, {})
        limits = dict(step.limits)
        for stream in survivors:
            counts = measured.get("streams", {}).get(stream.name)
            if counts is None:
                outage = lost = "unmeasured"
                verdict = "error"
            else:
                lower, upper = counts["lower_s"], counts["upper_s"]
                outage = "error" if lower is None else _outage_text(lower, upper)
                lost = str(counts["lost"])
                verdict = _stream_verdict(counts)
                if counts.get("diagnostic_only"):
                    outage += " (diagnostic)"
                    verdict = f"{counts['verdict']}. {counts['reason']}"
            output.append(
                _row(
                    stream.name,
                    outage,
                    f"{limits[stream.name]:g} s",
                    lost,
                    verdict,
                )
            )
    return output


def _report_traffic(
    test: LabTest, result: Mapping[str, Any], measured_steps: dict[str, Any]
) -> list[str]:
    surviving_traffic = _report_power_survivors(test, measured_steps)
    output = [
        *surviving_traffic,
        "",
        "## Traffic details" if surviving_traffic else "## Traffic",
        "",
        "| Step | Stream | Limit | Total lost pings | Longest measured outage | Verdict |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    points = {s.name: f"{s.source} → {s.destination}" for s in test.streams}
    intentional = intentional_outages(test, measured_steps)
    intentional_rows = []
    for step in test.steps:
        measured = measured_steps.get(step.name, {})
        for name, limit in step.limits:
            counts = measured.get("streams", {}).get(name)
            if counts is None:
                loss = outage = "unmeasured"
                verdict = "error"
            else:
                lower, upper = counts["lower_s"], counts["upper_s"]
                outage = "error" if lower is None else _outage_text(lower, upper)
                loss = f"{counts['lost']} at one ping every {traffic.INTERVAL_NS // 1_000_000} ms"
                if "recovery_step" in counts:
                    outage = "deliberate interruption"
                    loss = (
                        f"{counts['lost']} of {counts['sent']} sent with carrier down"
                    )
                    if before := counts.get("before_cut"):
                        loss += f". Before the cut: {before}"
                verdict = _stream_verdict(counts)
                if counts.get("diagnostic_only"):
                    if lower is None:
                        loss = counts["summary"]
                    else:
                        outage += " (diagnostic)"
                    verdict = f"{counts['verdict']}. {counts['reason']}"
            point = points[name]
            if step.control == name:
                point += f" (control {name})"
            if cause := intentional.get((step.name, name)):
                intentional_rows.append(
                    _row(
                        step.name,
                        point,
                        cause,
                        f"{limit:g} s",
                        loss,
                        outage,
                        verdict,
                    )
                )
            else:
                output.append(
                    _row(step.name, point, f"{limit:g} s", loss, outage, verdict)
                )
    if intentional_rows:
        output += [
            "",
            "## Intentional interruptions",
            "",
            (
                "These measured interruptions include deliberate host silence or power loss "
                "at a host. The combined interruption limits remain in force; they are "
                "not failover limits for a path that should stay available. "
                "Recovery is checked separately below."
            ),
            "",
            "| Step | Stream | Cause | Combined limit | Total lost pings | Longest measured interruption | Verdict |",
            "| --- | --- | --- | --- | --- | --- | --- |",
            *intentional_rows,
            "",
            "## State checks" if surviving_traffic else "## Recovery and state checks",
        ]
    for step_name, restoration in result.get("cable_restoration", {}).items():
        output += ["", f"## Cable restoration · {_cell(step_name)}", ""]
        if "reason" in restoration:
            output.append(_cell(restoration["reason"]))
            continue
        output.append(
            f"Carrier was confirmed down at {restoration['down_observed_s']:.3f} s and the up action "
            f"started at {restoration['up_started_s']:.3f} s, an interval of "
            f"{restoration['disconnected_s']:.3f} s. The restoration limit starts at "
            f"confirmed carrier up at {restoration['up_observed_s']:.3f} s."
        )
        output += [
            "",
            "| Stream | Pings sent with carrier down | Pings delivered | Initial recovery during the up step |",
            "| --- | --- | --- | --- |",
        ]
        for name, stream in restoration["streams"].items():
            lower = stream["recovery_lower_s"]
            upper = stream["recovery_upper_s"]
            output.append(
                _row(
                    points[name],
                    stream["sent"],
                    stream["delivered"],
                    "No pings captured"
                    if lower is None
                    else _outage_text(lower, upper),
                )
            )
    for step in test.steps:
        if step.rejoin_limits:
            output += _report_reboot_outages(
                step, measured_steps.get(step.name, {}).get("reboot_outages", {})
            )
    for step in test.steps:
        measured = measured_steps.get(step.name, {})
        if "state_check" in measured:
            state = measured["state_check"] or {}
            output += [
                "",
                f"**{_cell(step.name)} state** · {_cell(state.get('verdict', 'error'))}",
            ]
            for state_check in state.get("state_checks", []):
                output.append(
                    f"- {_cell(state_check['name'])} · {_cell(state_check['verdict'])}"
                )
                for check in state_check["checks"]:
                    if check["verdict"] != "pass":
                        output.append(
                            f"  - {_cell(check['device'])} {_cell(check['check'])} · "
                            f"expected {_cell(check['expected'])}, observed {_cell(check['observed'])}"
                        )
    for step in test.steps:
        action = step.action
        if not isinstance(action, lab_faults.Impair) or not action.delay_stream:
            continue
        proof = measured_steps.get(step.name, {}).get("fault", {})
        if delay := proof.get("delay"):
            output += [
                "",
                f"**{_cell(step.name)}** · {_cell(proof['verdict'])}",
                "",
                (
                    f"- {_cell(delay['stream'])} median ping round trip was {delay['before_ms']:g} ms before "
                    f"the delay, {delay['impaired_ms']:g} ms during it, and {delay['after_ms']:g} ms after removal."
                ),
            ]
    if surviving_traffic:
        output += [
            "",
            "## Restart and rejoin after power returns",
            "",
            "Boot and rejoin times start at power-on dispatch.",
        ]
    for step in test.steps:
        power = measured_steps.get(step.name, {}).get("power", {})
        if power.get("state") != "on" or power.get("verdict") != "pass":
            continue
        if "boots" not in power:
            output += [
                "",
                f"**Power loss of {_cell(power['switch'])}** · {_cell(power['verdict'])}",
                "",
                f"- Data cables lost carrier and the guest was paused for {power['held_s']:.3f} s.",
                f"- The new boot was detected at +{power['elapsed_s']:.3f} s, with all lab checks passing at +{power['recovered_s']:.3f} s after power-on dispatch, against a {power['limit_s']:g} s recovery deadline.",
            ]
            continue
        output += [
            "",
            f"**Power loss of {_cell(', '.join(power['nodes']))}** · {_cell(power['verdict'])}",
            "",
            f"- Every data cable of these nodes lost carrier for {power['held_s']:.3f} s"
            + (", and their RouterOS guests were paused." if power["boots"] else "."),
        ]
        output += [
            f"- {_cell(node)} showed a new boot at +{boot['elapsed_s']:.3f} s."
            for node, boot in power["boots"].items()
        ]
        output.append(
            f"- All lab checks passed at +{power['recovered_s']:.3f} s after power-on dispatch, "
            f"against a {power['limit_s']:g} s recovery deadline."
        )
    relearn_limits: dict[str, float] = {}
    for step in test.steps:
        if isinstance(step.action, lab_mobile.SilenceHost) and not step.action.clear:
            relearn_limits[step.action.bond] = step.action.relearn_s
        mobile = measured_steps.get(step.name, {}).get("mobile", {})
        if "gratuitous_arp_s" in mobile:
            output += [
                "",
                f"**{_cell(step.name)}** · {_cell(mobile['verdict'])}",
                "",
                (
                    f"- The gratuitous ARP reached {_cell(mobile['new_point'])} at "
                    f"{mobile['gratuitous_arp_s']:.3f} s from the start of the quiet window. "
                    f"{_cell(mobile['old_point'])} saw {mobile['old_port_unicast_after_garp']} "
                    "further unicast frames addressed to the host."
                ),
            ]
        if (
            isinstance(step.action, lab_mobile.SilenceHost)
            and step.action.clear
            and "first_host_frame_s" in mobile
        ):
            output += [
                "",
                f"**{_cell(step.name)}** · {_cell(mobile['verdict'])}",
                "",
                (
                    f"- The deliberate silence lasted {mobile['held_s']:.3f} s. The first host frame "
                    f"reached a switch TAP at {mobile['first_host_frame_s']:.3f} s "
                    "from the start of the quiet window."
                ),
                (
                    f"- The relearning limit is {relearn_limits[step.action.bond]:g} s "
                    "from that first returning host frame, for delivery and the end "
                    "of unknown-unicast flooding."
                ),
            ]
            for stream, reading in mobile["delivery"].items():
                elapsed = reading["first_reply_s"]
                detail = (
                    f"{elapsed:.3f} s after the first host frame"
                    if elapsed is not None
                    else "unobserved"
                )
                output.append(f"- {_cell(points[stream])} · first reply {detail}.")
            for stream, reading in mobile["flooding"].items():
                elapsed = reading["last_flood_after_first_frame_s"]
                stopped = (
                    f"last flood {elapsed:.3f} s after its first frame"
                    if reading["after_first_frame"]
                    else "no flood after its first frame"
                )
                output.append(
                    f"- {_cell(points[stream])} · {reading['while_silent']} frames flooded "
                    f"while the host was silent, {stopped}."
                )
    for when in ("quiet", "closing"):
        if window := result.get(when):
            output += [
                "",
                f"**{_cell(window['window'])}** · {_cell(window['verdict'])}",
                "",
            ]
            for name, counts in window["streams"].items():
                output.append(
                    f"- {_cell(points[name])} · {_cell(counts['summary'])} · {_cell(counts['duplicates'])} duplicates"
                )
    for step_name, reboot in result.get("reboots", {}).items():
        output += [
            "",
            f"## Reboot of {_cell(reboot['switch'])}",
            "",
            f"{_cell(step_name)} · {_cell(reboot['verdict'])}",
            "",
        ]
        if "after_uptime_s" in reboot:
            output.append(
                f"- Uptime before dispatch was {reboot['before_uptime_s']:g} s. The switch reported {reboot['after_uptime_s']:g} s at +{reboot['elapsed_s']:g} s."
            )
        if "reset_s" in reboot:
            output.append(
                f"- QEMU reported the switch's reset at +{reboot['reset_s']:g} s, and its cables {_cell(', '.join(reboot['cables']))} were down at both ends by +{reboot['down_s']:g} s."
            )
            output += [
                f"- The switch started its port behind {_cell(port['cable'])} at +{port['started_s']:g} s, and that cable was up at both ends by +{port['up_s']:g} s."
                for port in reboot["ports"]
            ]
        if "recovered_s" in reboot:
            output.append(
                f"- Full lab state was {_cell(reboot['state'])} at +{reboot['recovered_s']:g} s, against a {reboot['limit_s']:g} s limit."
            )
        if "reason" in reboot:
            output.append(f"- {_cell(reboot['reason'])}")
    return output


def _report_reboot_outages(step: Step, reading: Mapping[str, Any]) -> list[str]:
    output = ["", f"## Failover and rejoin · {_cell(step.name)}", ""]
    if "cables_up_s" in reading:
        output += [
            f"Reboot dispatched at {reading['dispatch_s']:.3f} s. Rejoin starts at {reading['cables_up_s']:.3f} s, when the last cable was confirmed up.",
            "",
        ]
    output += [
        "| Stream | Failover outage | Rejoin outage | Rejoin limit | Verdict |",
        "| --- | --- | --- | --- | --- |",
    ]

    def outage(row: Mapping[str, Any]) -> str:
        if row.get("lower_s") is None:
            return "unmeasured"
        count = row["lost"]
        unit = "ping" if count == 1 else "pings"
        return f"{_outage_text(row['lower_s'], row['upper_s'])} ({count} lost {unit} total)"

    for name, limit in step.rejoin_limits:
        stream = reading.get("streams", {}).get(name, {})
        failover = stream.get("failover", {})
        rejoin = stream.get("rejoin", {})
        early = outage(failover)
        if reason := failover.get("reason"):
            early += f". {reason}"
        verdict = rejoin.get("verdict", "error")
        if verdict == "error":
            verdict += (
                f". {rejoin.get('reason', 'The rejoin outage was not measured.')}"
            )
        output.append(_row(name, early, outage(rejoin), f"{limit:g} s", verdict))
    return output


def _report_guest_pauses(pauses: Mapping[str, Any]) -> list[str]:
    if not pauses:
        return []
    output = ["", "## Guest pauses"]
    for step, pause in pauses.items():
        output += [
            "",
            f"**{_cell(step)}** · {_cell(pause['switch'])} · {_cell(pause['verdict'])}",
            "",
        ]
        if pause["verdict"] != "pass":
            output.append(_cell(pause["reason"]))
            continue
        output += [
            f"- QEMU held the guest paused for {pause['held_s']:.3f} s with carrier on all {pause['cables']} data cables.",
            f"- The data cables brought {pause['packets_toward_paused_guest']} packets toward the paused guest. Its TAP interfaces counted zero from it, and {pause['packets_from_resumed_guest']} after it resumed.",
            f"- QEMU reported no reset. RouterOS uptime read {pause['uptime_before_s']:g} s before the pause and {pause['uptime_after_s']:g} s after resume.",
            f"- All lab state checks passed {pause['recovered_s']:.3f} s after the resume action started.",
        ]
    return output


def _report_rules(
    test: LabTest,
    result: Mapping[str, Any],
    measured_steps: dict[str, Any],
    log_lines: list[LogLine],
    zero: int,
) -> list[str]:
    output = ["", "## Switch log rules", ""]
    raw = {
        (line.switch, traffic.seconds(line.epoch_ns - zero), line.text): line.raw
        for line in log_lines
    }
    markers = (result.get("switch_log") or {}).get("markers", {})
    groups: list[tuple[str, tuple[Rule, ...], list, dict | None]] = [
        ("Whole test", test.log, result.get("log", []), None)
    ]
    for step in test.steps:
        measured = measured_steps.get(step.name, {})
        groups.append((step.name, step.log, measured.get("log", []), measured))
    if not any(rules for _, rules, _, _ in groups):
        output.append("This test declares no switch log rules.")
    else:
        output += [
            "| Scope | Switch | Rule | Verdict | Evidence |",
            "| --- | --- | --- | --- | --- |",
        ]
    for scope, rules, judged, step_result in groups:
        for i, rule in enumerate(rules):
            item = judged[i] if i < len(judged) else {}
            targets = sorted(markers) if rule.switch == EVERY else [rule.switch]
            spans = []
            for target in targets:
                if step_result is not None:
                    bounds = (step_result.get("start_s"), step_result.get("end_s"))
                else:
                    bounds = (
                        markers.get(target, {}).get("start"),
                        markers.get(target, {}).get("end"),
                    )
                spans.append(
                    f"{target} {bounds[0]:g} to {bounds[1]:g} s"
                    if None not in bounds
                    else f"{target} unproven"
                )
            matches = [
                raw.get((hit["switch"], hit["time_s"], hit["text"]), hit["text"])
                for hit in item.get("lines", [])
            ]
            if not matches or item["verdict"] != "pass":
                matches.insert(0, item.get("reason", "error"))
            output.append(
                _row(
                    scope,
                    ", ".join(spans) or rule.switch,
                    f"{rule.kind} {rule.text}",
                    item.get("verdict", "error"),
                    "\n".join(matches),
                )
            )
    return output


def _report_events(
    result: Mapping[str, Any],
    events: list[dict[str, Any]],
    log_lines: list[LogLine],
    zero: int,
) -> list[str]:
    output = [
        "",
        "## What happened",
        "",
        "Times are relative to the start of the quiet window or, if it never started, the first recorded event.",
        "",
        "| Time (s) | Event | Detail |",
        "| --- | --- | --- |",
    ]
    rows = []
    for event in events:
        if (row := _event_row(event)) is not None:
            rows.append((event["epoch_ns"] - zero, *row))
        if event["name"] == "state_checked":
            state = result["state"].get(event["when"]) or {}
            for state_check in state.get("state_checks", []):
                rows.append(
                    (
                        event["epoch_ns"] - zero,
                        "state",
                        f"{state_check['name']} {state_check['verdict']}",
                    )
                )
    if (
        quiet := next((e for e in events if e["name"] == "quiet_checked"), None)
    ) is not None:
        rows.append(
            (
                quiet["start_ns"] - zero,
                QUIET,
                "starts at the first reply of every stream",
            )
        )
    for name, measured_stream in (
        (result.get("traffic") or {}).get("streams") or {}
    ).items():
        diagnostic_steps = {
            step["name"]
            for step in result["steps"]
            if step["streams"][name].get("diagnostic_only")
        }
        for outage in measured_stream.get("outages", ()):
            where = ", ".join(outage["where"]) or "not sent"
            summary = outage["summary"]
            if diagnostic_steps.intersection(outage["windows"]):
                summary = (
                    f"Diagnostic only: {outage['lost']} pings recorded lost "
                    f"(configured interval {traffic.INTERVAL_NS // 1_000_000} ms), "
                    f"observed outage bounds {_outage_text(outage['lower_s'], outage['upper_s'])}"
                )
            if seen := _seen_text(outage):
                where = f"{where}; {seen}"
            rows.append((round(outage["begins_s"] * NS), name, f"{summary}, {where}"))
    for key, label in (("mlag_watch", "MLAG"), ("bond_watch", None)):
        for device, details in ((result.get(key) or {}).get("devices") or {}).items():
            for change in details["changes"]:
                what = f"{device} {label or change['member']}"
                rows.append((round(change["time_s"] * NS), what, change["detail"]))
    for device, details in (result.get("vrrp_watch") or {}).get("devices", {}).items():
        for change in details["changes"]:
            rows.append(
                (
                    round(change["time_s"] * NS),
                    f"{device} VRRP",
                    f"{change['detail']} (read ended at {change['done_s']:.3f} s)",
                )
            )
    for device, details in (result.get("host_watch") or {}).get("devices", {}).items():
        for mac, entry in details.get("entries", {}).items():
            for change in entry["changes"]:
                port = change["port"] or "absent"
                rows.append(
                    (
                        round(change["time_s"] * NS),
                        f"{device} {mac}",
                        f"{port} (read ended at {change['done_s']:.3f} s)",
                    )
                )
    ingress = result.get("host_ingress", {})
    candidates = {
        (c["point"], c["number"])
        for move in ingress.get("moves", [])
        for c in move["candidates"]
    }
    for frame in ingress.get("frames", []):
        if (
            frame["protocol"] == "ARP"
            or (frame["point"], frame["number"]) in candidates
        ):
            rows.append(
                (
                    frame["epoch_ns"] - zero,
                    f"{frame['point']} ingress #{frame['number']}",
                    f"{frame['protocol']} · {frame['detail']}",
                )
            )
    for frame in ingress.get("sync", []):
        rows.append(
            (
                frame["epoch_ns"] - zero,
                f"{frame['point']} ingress #{frame['number']}",
                frame["detail"],
            )
        )
    for line in log_lines:
        rows.append((line.epoch_ns - zero, f"{line.switch} log", line.text))
    output.extend(
        _row(f"{t / NS:.3f}", what, detail)
        for t, what, detail in sorted(rows, key=lambda row: row[0])
    )
    return output


def _seen_text(outage: Mapping[str, Any]) -> str:
    """Which path check points saw the lost requests and, past the destination, the replies."""
    seen_at = outage.get("seen_at")
    if not seen_at or not outage["lost"]:
        return ""
    of = outage["lost"]
    kinds = ["requests"]
    if set(outage["where"]) - {"request absent at destination"}:
        kinds.append("replies")
    return "; ".join(
        f"lost {kind} seen at "
        + ", ".join(
            f"{row['point']} "
            + ("capture unusable" if row[kind] is None else f"{row[kind]} of {of}")
            for row in seen_at
        )
        for kind in kinds
    )


def result_bytes(result: Mapping[str, Any]) -> bytes:
    return (json.dumps(result, indent=2) + "\n").encode("utf-8")


def replay(folder: str | Path) -> tuple[dict[str, Any], list[str]]:
    """Judge the saved evidence again without writing to the folder.

    Also name the saved files, result.json and report.md, that the new
    judgement does not reproduce byte for byte.
    """
    folder = Path(folder)
    _require_tshark()
    computed = evaluate(folder)
    fresh = {
        RESULT_FILE: result_bytes(computed),
        REPORT_FILE: report(folder, computed).encode("utf-8"),
    }
    differs = []
    for name, content in fresh.items():
        try:
            saved = (folder / name).read_bytes()
        except OSError as error:
            msg = f"{folder / name}: cannot read the saved file: {error}"
            raise LabTestError(msg) from None
        if content != saved:
            differs.append(name)
    return computed, differs
