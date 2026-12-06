"""Stage and apply an exact RouterOS package set to an inventory group."""

from __future__ import annotations

import json
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import suppress
from contextvars import copy_context
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import Timer
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from network_toolkit.device import DeviceSession
from network_toolkit.device_transfers import calculate_file_checksum
from network_toolkit.exceptions import (
    DeviceAuthError,
    DeviceConnectionError,
    NetworkToolkitError,
)
from network_toolkit.intent import load_intent, resolve_intent, run_intent
from network_toolkit.inventory.resolve import resolve_named_targets, select_named_target
from network_toolkit.transport.cancellation import cancellable_operation
from network_toolkit.transport.recovery_logging import (
    report_recovery_retries,
    ssh_retry_reason,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Collection

    from network_toolkit.client import NetworkaClient
    from network_toolkit.intent import IntentItem

VERSION = re.compile(r"7\.\d+(?:\.\d+)?")
FILE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]*\.npk")
UPTIME = ":put [:tonsec [/system/resource/get uptime]]"
TIMESTAMP = ":put [:tonsec [:timestamp]]"
NS = 1_000_000_000
BOOT_MARGIN = 5
# Seconds between intent reads while LACP, MLAG and STP converge after a reboot.
INTENT_INTERVAL = 5
CLOCK_CHECK_INTERVAL = 5
SCHEDULE = re.compile(r"nwupgrade[0-9a-f]{16}(?:os|boot)")
# x86 NPKs report i386 while x86 devices report x86_64.
PACKAGE_ARCHITECTURE = {"x86_64": "i386"}
PORT_STATE = (
    "status",
    "rate",
    "full-duplex",
    "sfp-module-present",
    "sfp-vendor-part-number",
    "sfp-vendor-serial",
)
PORT_RECORDED = ("sfp-rx-power", "sfp-tx-power")


@dataclass(frozen=True, slots=True)
class UpgradeProgress:
    """Phase changes and device observations during apply."""

    phase: str
    members: tuple[str, ...] = ()
    device: str | None = None
    status: str | None = None
    detail: str | None = None
    target: float | None = None
    deadline: float | None = None


class UpgradeError(NetworkToolkitError):
    """Missing, unsafe, or contradictory upgrade evidence."""


class UpgradeMismatchError(UpgradeError):
    """A device returned an unexpected state; `evidence` is the reading that shows it."""

    def __init__(self, message: str, evidence: Any = None) -> None:
        super().__init__(message)
        self.evidence = evidence


def require(condition: object, message: str) -> None:
    if not condition:
        raise UpgradeError(message)


def save(path: Path, record: dict[str, Any]) -> None:
    """Replace the on-disk record only after the new JSON is complete."""
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        temporary = Path(tmp.name)
        try:
            json.dump(record, tmp, indent=2)
            tmp.write("\n")
            tmp.flush()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def replace(
    record: dict[str, Any],
    container: dict[str, Any],
    key: str,
    value: Any,
    label: str,
) -> None:
    """Store a new result and keep the one it replaces in the record."""
    if key in container:
        record.setdefault("superseded", []).append(
            {"field": label, "replaced": time.time(), "value": container[key]}
        )
    container[key] = value


def group_members(client: NetworkaClient, group: str) -> list[str]:
    require(
        select_named_target(client.config, group) == "group", "Select a named group."
    )
    resolution = resolve_named_targets(client.config, group)
    names = resolution.resolved_devices
    require(names and not resolution.unknown_targets, "Group membership is incomplete.")
    require(
        all(client.devices[name].device_type == "mikrotik_routeros" for name in names),
        "Every group member must run RouterOS.",
    )
    addresses = [
        (
            client.devices[name].host,
            client.devices[name].port or client.config.general.port,
        )
        for name in names
    ]
    require(
        len(set(addresses)) == len(names), "Group includes duplicate device addresses."
    )
    return sorted(names)


def ros_json(session: DeviceSession, query: str) -> Any:
    reply = session.execute_command(
        f":put [:serialize to=json options=json.no-string-conversion [{query}]]"
    )
    try:
        return json.loads(reply.strip())
    except ValueError as exc:
        msg = f"Expected RouterOS JSON from {query}: {reply}"
        raise UpgradeError(msg) from exc


def fields(reply: str) -> dict[str, str]:
    return dict(re.findall(r"(?m)^\s*([a-z][\w-]*):\s*([^\r\n]+)", reply))


def pending_reboots(session: DeviceSession, own: str) -> list[str]:
    """Names of enabled reboot entries that another upgrade record scheduled."""
    rows = ros_json(
        session, '/system/scheduler/print detail as-value where name~"^nwupgrade"'
    )
    if isinstance(rows, dict):
        rows = [rows]
    require(rows is None or isinstance(rows, list), "Unexpected Scheduler reply.")
    return sorted(
        row["name"]
        for row in rows or []
        if row["name"] != own
        and row.get("disabled") not in (True, "true", "yes")
        and row.get("next-run")
    )


def read_ports(session: DeviceSession) -> dict[str, dict[str, Any]]:
    """Read link and SFP module state of every Ethernet port, by port name."""
    rows = ros_json(session, "/interface/ethernet/monitor [find] once as-value")
    # RouterOS returns one object, not a list, when the device has a single port.
    if isinstance(rows, dict):
        rows = [rows]
    require(
        isinstance(rows, list)
        and rows
        and all(
            isinstance(row, dict) and "name" in row and "status" in row for row in rows
        ),
        "The Ethernet port reply is empty or incomplete.",
    )
    return {
        row["name"]: {
            key: row[key] for key in (*PORT_STATE, *PORT_RECORDED) if key in row
        }
        for row in rows
    }


def excluded_ports(values: list[str], members: list[str]) -> dict[str, list[str]]:
    """Map each `DEVICE:PORT` value to the ports the port comparison does not judge."""
    excluded: dict[str, set[str]] = {}
    for value in values:
        device, _, port = value.partition(":")
        if not device or not port:
            msg = f"Excluded port {value!r} must be written DEVICE:PORT."
            raise UpgradeError(msg)
        if device not in members:
            msg = f"Excluded port {value!r} names {device}, which is not in the group."
            raise UpgradeError(msg)
        excluded.setdefault(device, set()).add(port)
    return {device: sorted(excluded[device]) for device in sorted(excluded)}


def port_changes(
    before: dict[str, dict[str, Any]],
    after: dict[str, dict[str, Any]],
    excluded: Collection[str] = (),
) -> list[str]:
    """Name each judged port whose state differs; optical power is recorded, not judged."""

    def shown(port: dict[str, Any], key: str) -> str:
        return json.dumps(port[key]) if key in port else "not reported"

    changes = []
    for name in sorted((before.keys() | after.keys()) - set(excluded)):
        if name not in before or name not in after:
            when = "after" if name in before else "before"
            changes.append(f"{name} not reported {when} the reboot")
            continue
        changes.extend(
            f"{name} {key} {shown(before[name], key)} -> {shown(after[name], key)}"
            for key in PORT_STATE
            if before[name].get(key) != after[name].get(key)
        )
    return changes


def read_device(session: DeviceSession) -> dict[str, Any]:
    before = time.time()
    uptime = int(session.execute_command(UPTIME).strip()) / NS
    after = time.time()
    device = ros_json(session, "/system/resource/print as-value")
    if device["board-name"].startswith("CHR"):
        # CHR has no RouterBOOT, and x86 CHR has no RouterBOARD menu.
        board = {"routerboard": "no"}
    else:
        board = fields(session.execute_command("/system/routerboard/print"))
    identity = session.execute_command(":put [/system/identity/get name]").strip()
    require(
        identity and board.get("routerboard") in {"yes", "no"},
        "Device identity is incomplete.",
    )
    return {
        "identity": [
            identity,
            device["architecture-name"],
            device["board-name"],
            board.get("serial-number"),
        ],
        "version": device["version"].split()[0],
        "uptime": uptime,
        "boot": (before + after) / 2 - uptime,
        "boot_uncertainty": (after - before) / 2,
        "routerboard": board,
        "packages": ros_json(session, "/system/package/print as-value"),
        "ports": read_ports(session),
    }


def same_boot(first: dict[str, Any], second: dict[str, Any]) -> bool:
    return abs(first["boot"] - second["boot"]) <= (
        BOOT_MARGIN + first["boot_uncertainty"] + second["boot_uncertainty"]
    )


def verify_hash(session: DeviceSession, package: dict[str, Any]) -> None:
    require(FILE.fullmatch(package["file"]), "Invalid NPK filename in the record.")
    with TemporaryDirectory() as directory:
        path = Path(directory) / package["file"]
        require(
            session.download_file(package["file"], path),
            f"Cannot read {package['file']}.",
        )
        if (
            path.stat().st_size != package["size"]
            or calculate_file_checksum(path) != package["sha256"]
        ):
            msg = f"Size or SHA-256 mismatch for {package['file']}."
            raise UpgradeMismatchError(msg)


def prepare_plan(path: Path, members: list[str]) -> dict[str, Any]:
    plan = json.loads(path.read_text())
    release = plan["release"]
    require(
        isinstance(release, str) and VERSION.fullmatch(release),
        "Use an exact RouterOS 7 release.",
    )
    require(
        set(plan["devices"]) == set(members),
        "Provide a package set for every group member.",
    )
    for name, packages in plan["devices"].items():
        require(
            packages and isinstance(packages, dict) and "routeros" in packages,
            f"Missing main package for {name}.",
        )
        filenames = set()
        for package in packages.values():
            source = (path.parent / package.pop("path")).resolve()
            require(
                FILE.fullmatch(source.name)
                and not source.name.lower().endswith(".auto.npk"),
                f"Unsafe NPK filename: {source.name}",
            )
            require(source.name not in filenames, f"Duplicate NPK filename for {name}.")
            filenames.add(source.name)
            digest = calculate_file_checksum(source)
            require(
                digest == package["sha256"].lower(),
                f"Published SHA-256 mismatch for {source}.",
            )
            package.update(
                file=source.name,
                path=str(source),
                sha256=digest,
                size=source.stat().st_size,
            )
    return plan


def verify_files(
    session: DeviceSession,
    member: dict[str, Any],
    packages: dict[str, Any],
    release: str,
) -> dict[str, Any]:
    rows = ros_json(session, '/file/print detail as-value where type="package"')
    files = {row["name"]: row for row in rows}
    expected = {package["file"] for package in packages.values()}
    require(
        set(files) == expected, "Unexpected, missing or unrecognized upgrade files."
    )
    architecture = member["identity"][1]
    architecture = PACKAGE_ARCHITECTURE.get(architecture, architecture)
    for name, package in packages.items():
        row = files[package["file"]]
        wanted_name = "system" if name == "routeros" else name
        if (
            row["package-name"] != wanted_name
            or row["package-version"] != release
            or row["package-architecture"] != architecture
            or int(row["size"]) != package["size"]
        ):
            msg = f"RouterOS package metadata mismatch for {package['file']}."
            raise UpgradeMismatchError(msg)
    return files


def _outcome(action: Callable[[str], Any], name: str) -> dict[str, Any]:
    try:
        return {"verdict": "pass", "evidence": action(name)}
    except UpgradeMismatchError as exc:
        result = {"verdict": "fail", "error": str(exc)}
        if exc.evidence is not None:
            result["evidence"] = exc.evidence
        return result
    except Exception as exc:
        # One device's unexpected reply must not discard the other devices' results.
        return {"verdict": "error", "error": str(exc) or type(exc).__name__}


def _report(
    progress: Callable[[UpgradeProgress], None] | None, event: UpgradeProgress
) -> None:
    if progress is not None:
        # A display failure must not affect reboot registration or recovery.
        with suppress(Exception):
            progress(event)


def _brief(message: str) -> str:
    first = next((line for line in message.splitlines() if line.strip()), "")
    return re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", first).strip()[:160]


def _report_device(
    progress: Callable[[UpgradeProgress], None] | None,
    phase: str,
    name: str,
    status: str,
    detail: str | None = None,
) -> None:
    _report(
        progress,
        UpgradeProgress(
            phase, device=name, status=status, detail=_brief(detail) if detail else None
        ),
    )


def run_group(
    names: list[str],
    action: Callable[[str], Any],
    *,
    until: float | None = None,
    progress: Callable[[UpgradeProgress], None] | None = None,
    phase: str = "",
    success_status: str = "pass",
) -> dict[str, Any]:
    """Run the action on every device at once and return each outcome by name.

    With `until`, a device that has not answered by that time gets the verdict
    error and is no longer waited for, so one stalled session cannot hold up
    the step that must follow.
    """

    def work(name: str) -> dict[str, Any]:
        _report_device(progress, phase, name, "checking")
        result = _outcome(action, name)
        status = result["verdict"]
        _report_device(
            progress,
            phase,
            name,
            success_status if status == "pass" else status,
            result.get("error"),
        )
        return result

    pool = ThreadPoolExecutor(max_workers=len(names))
    futures = {name: pool.submit(work, name) for name in names}
    try:
        wait(
            futures.values(),
            timeout=None if until is None else max(0.0, until - time.time()),
        )
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    results = {}
    for name, future in futures.items():
        if future.done() and not future.cancelled():
            results[name] = future.result()
        else:
            results[name] = {"verdict": "error", "error": "No reply before the cutoff."}
            _report_device(progress, phase, name, "error", results[name]["error"])
    return results


def verdict(results: dict[str, Any]) -> str:
    decisions = {result["verdict"] for result in results.values()}
    # A confirmed failure outranks evidence that cannot decide (ADR 0014).
    if "fail" in decisions:
        return "fail"
    return "error" if "error" in decisions else "pass"


def stage(
    client: NetworkaClient, group: str, plan_path: Path, record_path: Path
) -> dict[str, Any]:
    names = group_members(client, group)
    plan = prepare_plan(plan_path, names)
    record: dict[str, Any] = {
        "group": group,
        "members": names,
        "release": plan["release"],
        "packages": plan["devices"],
        "id": uuid4().hex[:16],
        "inventory": {
            name: [
                client.devices[name].host,
                client.devices[name].port or client.config.general.port,
            ]
            for name in names
        },
        "verdict": "error",
    }
    with record_path.open("x"):
        pass
    save(record_path, record)

    def stage_device(name: str) -> dict[str, Any]:
        packages = plan["devices"][name]
        with DeviceSession(name, client.config) as session:
            before = read_device(session)
            release = plan["release"]
            current = before["version"]
            require(
                VERSION.fullmatch(current)
                and tuple(map(int, current.split(".")))
                < tuple(map(int, release.split("."))),
                "The selected release must upgrade the installed release.",
            )
            installed = {
                row["name"] for row in before["packages"] if row.get("version")
            }
            require(
                installed <= packages.keys(),
                "The package set omits an installed package.",
            )
            require(
                not any(row.get("scheduled") for row in before["packages"]),
                "Device has pending package changes.",
            )
            names_on_device = {
                row["name"] for row in ros_json(session, "/file/print as-value")
            }
            pending = {
                item
                for item in names_on_device
                if item.lower().endswith(".npk") and "/" not in item
            }
            require(
                pending <= {package["file"] for package in packages.values()},
                "An unrelated NPK is in the Files root.",
            )
            transfers = {}
            for package in packages.values():
                transfer = "uploaded"
                if package["file"] in pending:
                    try:
                        verify_hash(session, package)
                        transfers[package["file"]] = "present"
                        continue
                    except UpgradeMismatchError:
                        # An earlier stage can leave a partial file under the approved name.
                        transfer = "replaced"
                session.upload_file(package["path"], verify_upload=False)
                # Read back against the recorded digest, not the local file at upload time.
                verify_hash(session, package)
                transfers[package["file"]] = transfer
            files = verify_files(session, before, packages, release)
            after = read_device(session)
            require(
                after["identity"] == before["identity"]
                and after["version"] == current
                and same_boot(before, after),
                "Device identity, release or boot changed during staging.",
            )
            return {
                "before": before,
                "after": after,
                "files": files,
                "transfers": transfers,
            }

    record["staging"] = run_group(names, stage_device)
    record["verdict"] = verdict(record["staging"])
    save(record_path, record)
    return record


def check_clock(session: DeviceSession, skew: float) -> float:
    start = time.time()
    device_time = int(session.execute_command(TIMESTAMP).strip()) / NS
    end = time.time()
    offset = device_time - (start + end) / 2
    require(
        max(abs(start - device_time), abs(end - device_time)) <= skew,
        f"Clock offset {offset:+.3f} s exceeds or cannot be verified within the {skew:g} s limit.",
    )
    return offset


def measure_clocks(
    client: NetworkaClient,
    names: list[str],
    skew: float,
    *,
    end: float | None = None,
    progress: Callable[[UpgradeProgress], None] | None = None,
    phase: str = "",
) -> dict[str, Any]:
    def measure(name: str) -> float:
        with DeviceSession(name, client.config) as session:
            return check_clock(session, skew)

    if end is None:
        return run_group(names, measure, progress=progress, phase=phase)
    with cancellable_operation(deadline=end) as cancel:
        context = copy_context()
        timer = Timer(max(0, end - time.monotonic()), cancel.cancel)
        timer.start()
        try:
            return run_group(names, lambda name: context.copy().run(measure, name))
        finally:
            timer.cancel()


def wait_for_routerboot_clocks(
    client: NetworkaClient,
    path: Path,
    record: dict[str, Any],
    names: list[str],
    skew: float,
    deadline: float,
    *,
    progress: Callable[[UpgradeProgress], None] | None = None,
) -> None:
    """Wait for the clock checks that must pass before staging RouterBOOT."""
    end = time.monotonic() + max(0, deadline - time.time())
    waiting = names
    phase = "routerboot_clock_sync"
    clock_wait: dict[str, Any] = {
        "deadline": deadline,
        "state": "waiting",
        "checks": {},
    }
    replace(
        record, record, "routerboot_clock_wait", clock_wait, "routerboot_clock_wait"
    )
    record["verdict"] = "error"
    save(path, record)
    _report(progress, UpgradeProgress(phase, tuple(names), deadline=deadline))
    while time.monotonic() < end:
        checks = measure_clocks(client, names, skew, end=end)
        clock_wait["checks"] = checks
        waiting = [name for name, check in checks.items() if check["verdict"] != "pass"]
        remaining = end - time.monotonic()
        if remaining <= 0:
            break
        for name, check in checks.items():
            if check["verdict"] == "pass":
                _report_device(
                    progress,
                    phase,
                    name,
                    "pass",
                    f"Clock offset {check['evidence']:+.3f} s",
                )
            else:
                _report_device(progress, phase, name, "waiting", check["error"])
        if not waiting:
            clock_wait["state"] = "pass"
            save(path, record)
            return
        save(path, record)
        time.sleep(min(CLOCK_CHECK_INTERVAL, remaining))

    clock_wait["state"] = "timeout"
    save(path, record)
    timed_out = waiting or names
    for name in timed_out:
        check = clock_wait["checks"].get(name, {})
        detail = check.get("error") or "Clock check exceeded the recovery deadline"
        _report_device(progress, phase, name, "error", detail)
    bindings = record.get("inventory", {})
    devices = ", ".join(
        f"{name} ({bindings[name][0]})" if name in bindings else name
        for name in timed_out
    )
    msg = f"Timed out waiting for RouterBOOT clock checks on {devices}."
    raise UpgradeError(msg)


def local_start(session: DeviceSession, target: float) -> tuple[str, str]:
    clock = fields(session.execute_command("/system/clock/print"))
    offset = clock["gmt-offset"]
    match = re.fullmatch(r"([+-])(\d\d):(\d\d)", offset)
    require(match, "Device clock offset is unavailable.")
    assert match is not None
    sign, hours, minutes = match.groups()
    delta = timedelta(hours=int(hours), minutes=int(minutes))
    instant = datetime.fromtimestamp(target, UTC) + (delta if sign == "+" else -delta)
    return instant.strftime("%Y-%m-%d"), instant.strftime("%H:%M:%S")


def reboot_round(
    client: NetworkaClient,
    path: Path,
    record: dict[str, Any],
    phase: str,
    before: dict[str, Any],
    lead: int,
    skew: float,
    *,
    progress: Callable[[UpgradeProgress], None] | None = None,
) -> dict[str, Any]:
    names = sorted(before)
    rounds = record.setdefault("reboots", {})
    if phase in rounds:
        existing = rounds[phase]
        require(
            sorted(existing["members"]) == names, "Recorded reboot membership changed."
        )
        if existing["state"] == "armed":
            return existing
        if existing["state"] == "interrupted":
            cancel_round(client, path, record, existing)
        if existing["state"] != "canceled":
            msg = "Reboot registration needs reconciliation. See the saved record."
            raise UpgradeError(msg)
        # Every device confirmed the removal, so the round can be scheduled again.
        record.setdefault("canceled_reboots", []).append(rounds.pop(phase))
    job = f"nwupgrade{record['id']}{phase}"
    require(SCHEDULE.fullmatch(job), "Invalid reboot entry name.")
    require(
        0 < skew < lead - 20,
        "Reboot lead must exceed the clock limit by more than 20 seconds.",
    )

    clock_phase = f"{phase}_clock"
    _report(progress, UpgradeProgress(clock_phase, tuple(names)))
    clocks = measure_clocks(client, names, skew, progress=progress, phase=clock_phase)
    replace(
        record,
        record.setdefault("clock_checks", {}),
        phase,
        clocks,
        f"clock_checks.{phase}",
    )
    save(path, record)
    require(
        verdict(clocks) == "pass",
        "Clock check failed. No reboot was scheduled for this round.",
    )
    target = math.ceil(time.time()) + lead
    schedule_phase = f"{phase}_schedule"
    _report(progress, UpgradeProgress(schedule_phase, tuple(names), target=target))
    earliest_dispatch = target - skew
    event = f':log info "{job}"; :delay 1s; /system/reboot'
    query = f'/system/scheduler/print detail without-paging where name="{job}"'
    # A detail print with no match still prints its flags header.
    count = f'/system/scheduler/print count-only where name="{job}"'
    selector = f'[find where name="{job}"]'
    round_: dict[str, Any] = {
        "phase": phase,
        "members": names,
        "target": target,
        "earliest_dispatch": earliest_dispatch,
        "job": job,
        "state": "interrupted",
        "before": before,
    }
    rounds[phase] = round_
    save(path, record)

    def register(name: str) -> dict[str, Any]:
        with DeviceSession(name, client.config) as session:
            date, clock = local_start(session, target)
            require(
                session.execute_command(count).strip() == "0",
                "Reboot entry already exists or cannot be counted.",
            )
            others = pending_reboots(session, job)
            require(
                not others,
                f"Another upgrade has a reboot scheduled: {', '.join(others)}.",
            )
            require(
                time.time() < earliest_dispatch - 20,
                "Reboot registration cutoff passed.",
            )
            command = (
                f'/system/scheduler/add name="{job}" disabled=yes '
                f"start-date={date} start-time={clock} interval=0s policy=read,reboot "
                f'on-event="{event.replace(chr(34), chr(92) + chr(34))}"'
            )
            session.execute_command(command)
            reading = session.execute_command(query)
            require(
                re.search(r"(?m)^\s*\d+\s+X\s+name=", reading),
                "Disabled reboot entry was not confirmed.",
            )
            require(
                f"start-date={date}" in reading
                and f"start-time={clock}" in reading
                and f"on-event={event}" in reading
                and "interval=0s" in reading,
                "Disabled reboot entry differs from the requested entry.",
            )
            return {"date": date, "time": clock, "reply": reading}

    def arm(name: str) -> dict[str, Any]:
        expected = round_["registered"][name]["evidence"]
        with DeviceSession(name, client.config) as session:
            require(
                time.time() < earliest_dispatch - 20,
                "Reboot registration cutoff passed.",
            )
            session.execute_command(f"/system/scheduler/enable {selector}")
            reading = session.execute_command(query)
            require(
                f"next-run={expected['date']} {expected['time']}" in reading
                and f"on-event={event}" in reading,
                "Enabled reboot entry differs from the requested entry.",
            )
            # Two records arming at once each see the other's entry here and cancel.
            others = pending_reboots(session, job)
            require(
                not others,
                f"Another upgrade has a reboot scheduled: {', '.join(others)}.",
            )
            require(
                time.time() < earliest_dispatch - 10,
                "Reboot confirmation cutoff passed.",
            )
            return {"confirmed": time.time(), "reply": reading}

    try:
        # Each step stops waiting at its cutoff, so cancellation starts in time.
        round_["registered"] = run_group(
            names,
            register,
            until=earliest_dispatch - 20,
            progress=progress,
            phase=schedule_phase,
            success_status="checking",
        )
        save(path, record)
        require(
            verdict(round_["registered"]) == "pass", "Could not register every reboot."
        )
        round_["confirmed"] = run_group(
            names,
            arm,
            until=earliest_dispatch - 10,
            progress=progress,
            phase=schedule_phase,
        )
        require(
            verdict(round_["confirmed"]) == "pass"
            and time.time() < earliest_dispatch - 10,
            "Could not confirm every reboot before cutoff.",
        )
        round_["state"] = "armed"
        save(path, record)
    except BaseException:
        cancel_round(client, path, record, round_)
        raise
    return round_


def cancel_round(
    client: NetworkaClient, path: Path, record: dict[str, Any], round_: dict[str, Any]
) -> None:
    job = round_["job"]
    require(SCHEDULE.fullmatch(job), "Invalid reboot entry name.")
    earliest_dispatch = round_.get("earliest_dispatch")

    def cancel(name: str) -> str:
        with DeviceSession(name, client.config) as session:
            session.execute_command(
                f'/system/scheduler/remove [find where name="{job}"]'
            )
            require(
                session.execute_command(
                    f'/system/scheduler/print count-only where name="{job}"'
                ).strip()
                == "0"
                and earliest_dispatch is not None
                and time.time() < earliest_dispatch,
                "Cancellation could not be confirmed before dispatch.",
            )
            return "canceled"

    replace(
        record,
        round_,
        "cancellation",
        run_group(round_["members"], cancel, until=earliest_dispatch),
        f"reboots.{round_['phase']}.cancellation",
    )
    round_["state"] = (
        "canceled" if verdict(round_["cancellation"]) == "pass" else "unknown"
    )
    save(path, record)


def recover(
    client: NetworkaClient,
    path: Path,
    record: dict[str, Any],
    round_: dict[str, Any],
    timeout: int,
    expected_bootloader: dict[str, str] | None = None,
    *,
    excluded: dict[str, list[str]] | None = None,
    progress: Callable[[UpgradeProgress], None] | None = None,
) -> dict[str, Any]:
    target = round_["target"]
    phase = round_["phase"]
    names = round_["members"]
    if time.time() < target:
        _report(progress, UpgradeProgress(f"{phase}_wait", tuple(names), target=target))
        try:
            time.sleep(max(0, target - time.time()))
        except BaseException:
            # Interrupted during the countdown: do not leave the reboot scheduled.
            if time.time() < round_["earliest_dispatch"]:
                cancel_round(client, path, record, round_)
            raise
    # A device that passed keeps its evidence. After the recovery deadline a
    # saved result stands: a later reading proves nothing about it.
    deadline = target + timeout
    saved = round_.get("recovery", {})
    now = time.time()
    pending = [
        name
        for name in names
        if name not in saved or (saved[name]["verdict"] != "pass" and now < deadline)
    ]
    # A device without a saved result, as after an interrupted recovery, is
    # verified within a new window from this run's start.
    deadlines = {
        name: deadline if name in saved else max(target, now) + timeout
        for name in pending
    }
    recovery_phase = f"{phase}_recovery"
    _report(
        progress,
        UpgradeProgress(
            recovery_phase,
            tuple(names),
            target=target,
            deadline=max(deadlines.values(), default=deadline),
        ),
    )
    fresh_sessions: dict[str, float] = {}

    def check_device(name: str) -> dict[str, Any]:
        starting = round_["before"][name]
        deadline = deadlines[name]
        last = "Device did not return before the recovery deadline."
        require("ports" in starting, "No port reading from before the reboot.")
        unjudged = (excluded or {}).get(name, [])
        differing: dict[str, Any] | None = None
        waiting_detail: str | None = None

        def show_waiting(detail: str) -> None:
            nonlocal waiting_detail
            if detail != waiting_detail:
                waiting_detail = detail
                _report_device(progress, recovery_phase, name, "waiting", detail)

        def show_ssh_retry(reason: str) -> None:
            show_waiting(f"Waiting for SSH · {reason}")

        show_waiting("Waiting for SSH")
        while time.time() < deadline:
            differing = None
            try:
                with (
                    report_recovery_retries(
                        show_ssh_retry if progress is not None else None
                    ),
                    DeviceSession(name, client.config) as session,
                ):
                    entered = time.time()
                    state = read_device(session)
                    if unjudged:
                        state["excluded_ports"] = unjudged
                    if state["identity"] != starting["identity"]:
                        msg = "Device identity changed."
                        raise UpgradeMismatchError(msg)
                    require(
                        not same_boot(starting, state)
                        and state["boot"] >= target - BOOT_MARGIN,
                        "A fresh boot after the scheduled instant could not be confirmed.",
                    )
                    ready = fresh_sessions.setdefault(name, entered)
                    waiting_detail = None
                    _report_device(
                        progress,
                        recovery_phase,
                        name,
                        "checking",
                        f"SSH on fresh boot at {ready - target:+.1f} s",
                    )
                    session.execute_command(
                        f'/system/scheduler/remove [find where name="{round_["job"]}"]'
                    )
                    if state["version"] != record["release"]:
                        msg = f"Running RouterOS is {state['version']}."
                        raise UpgradeMismatchError(msg)
                    packages = {
                        row["name"]: row.get("version")
                        for row in state["packages"]
                        if row.get("disabled") not in (True, "true", "yes")
                        and row.get("version")
                    }
                    if any(
                        packages.get(package) != record["release"]
                        for package in record["packages"][name]
                    ):
                        msg = "An expected package is missing, disabled or at the wrong version."
                        raise UpgradeMismatchError(msg)
                    if (
                        expected_bootloader
                        and state["routerboard"].get("current-firmware")
                        != expected_bootloader[name]
                    ):
                        msg = "The running RouterBOOT version differs from the pending version."
                        raise UpgradeMismatchError(msg)
                    changes = port_changes(starting["ports"], state["ports"], unjudged)
                    if changes:
                        # Links can return after SSH does: read again until the deadline.
                        differing = state
                        msg = f"Port state differs from before the reboot: {'; '.join(changes)}."
                        raise UpgradeError(msg)
                    state["reconnected"] = time.time()
                    state["log"] = session.execute_command(
                        '/log/print without-paging where message~"installed|rebooted|package|firmware"'
                    )
                    state["verified"] = time.time()
                    require(
                        state["verified"] <= deadline,
                        "Recovery deadline passed during verification.",
                    )
                    return state
            except UpgradeMismatchError:
                raise
            except (NetworkToolkitError, OSError, ValueError, KeyError) as exc:
                last = str(exc)
                reason = None
                if isinstance(exc, DeviceConnectionError) and not isinstance(
                    exc, DeviceAuthError
                ):
                    reason = ssh_retry_reason(
                        str(exc.details.get("original_error", last))
                    )
                if reason is not None:
                    show_ssh_retry(reason)
                else:
                    show_waiting(last)
                time.sleep(min(2, max(0, deadline - time.time())))
        if differing is not None:
            raise UpgradeMismatchError(last, differing)
        raise UpgradeError(last)

    for name in names:
        if name not in pending:
            result = saved[name]
            if result["verdict"] == "pass":
                detail = "Using saved verification"
            else:
                detail = f"Saved result after the recovery deadline: {result['error']}"
            _report_device(progress, recovery_phase, name, result["verdict"], detail)
    if pending:
        results = run_group(
            pending, check_device, progress=progress, phase=recovery_phase
        )
        for name, ready in fresh_sessions.items():
            results[name].setdefault("evidence", {})["ssh_ready"] = ready
        recovery = round_.setdefault("recovery", {})
        for name, result in results.items():
            replace(
                record,
                recovery,
                name,
                result,
                f"reboots.{round_['phase']}.recovery.{name}",
            )
        save(path, record)
    return round_["recovery"]


def read_upgrade_intent(
    record: dict[str, Any], intent_path: Path | None
) -> tuple[Path, bytes, str] | None:
    """Read the intent file and verify any digest already bound to the record."""
    intent_file = None
    digest = None
    if intent_path is not None:
        contents = intent_path.read_bytes()
        digest = sha256(contents).hexdigest()
        intent_file = (intent_path, contents, digest)
    if "checks_sha256" in record:
        if record["checks_sha256"] is None:
            require(
                digest is None,
                "Rerun without --intent to resume this upgrade. "
                "Stage a new record to add an intent file.",
            )
        else:
            require(
                digest == record["checks_sha256"],
                "Supply the original --intent file to resume this upgrade. "
                "Stage a new record to change the intent file.",
            )
    return intent_file


def apply(
    client: NetworkaClient,
    path: Path,
    record: dict[str, Any],
    intent_path: Path | None,
    lead: int,
    skew: float,
    timeout: int,
    *,
    excluded: dict[str, list[str]] | None = None,
    progress: Callable[[UpgradeProgress], None] | None = None,
) -> dict[str, Any]:
    """Apply the staged upgrade, optionally observing progress from worker threads.

    `excluded` names, per device, the ports that are read and saved but not
    judged by the port comparison.
    """
    started = time.time()
    names = group_members(client, record["group"])
    require(
        names == record["members"], "Inventory group membership changed after staging."
    )
    require(
        record["inventory"]
        == {
            name: [
                client.devices[name].host,
                client.devices[name].port or client.config.general.port,
            ]
            for name in names
        },
        "A device address changed after staging.",
    )
    require(
        verdict(record["staging"]) == "pass" and sorted(record["staging"]) == names,
        "The group has incomplete staging evidence.",
    )
    intent_file = read_upgrade_intent(record, intent_path)
    checks: list[IntentItem] | None = None
    intent_digest = None
    if intent_file is not None:
        source, contents, intent_digest = intent_file
        checks = load_intent(source, contents=contents.decode("utf-8"))
        # Reject a check the platform cannot run before any device reboots.
        resolve_intent(client, checks)
        require(
            {item.device for item in checks} == set(names),
            "Provide recovery checks for each group member.",
        )
    excluded = excluded or {}
    require(
        set(excluded) <= set(names),
        "An excluded port names a device outside the group.",
    )
    if record.get("applied"):
        return record
    if record.get("excluded_ports", {}) != excluded:
        replace(record, record, "excluded_ports", excluded, "excluded_ports")
    record["checks_sha256"] = intent_digest
    record["verdict"] = "error"
    save(path, record)

    def save_phase(decision: str) -> bool:
        # Reserve PASS for the completed upgrade.
        if decision != "pass":
            record["verdict"] = decision
        save(path, record)
        return decision == "pass"

    def preflight(name: str) -> dict[str, Any]:
        with DeviceSession(name, client.config) as session:
            current = read_device(session)
            staged = record["staging"][name]["evidence"]["after"]
            require(
                current["identity"] == staged["identity"]
                and current["version"] == staged["version"]
                and same_boot(staged, current)
                and current["packages"] == staged["packages"],
                "Device or package state changed since staging.",
            )
            mode = fields(session.execute_command("/system/device-mode/print"))
            require(
                mode.get("scheduler") != "no" and mode.get("flagged") != "yes",
                "Device mode does not allow scheduling.",
            )
            session.execute_command("/system/scheduler/print count-only")
            packages = record["packages"][name]
            verify_files(session, current, packages, record["release"])
            for package in packages.values():
                verify_hash(session, package)
            return current

    if "os" in record.get("reboots", {}):
        starting = record["reboots"]["os"]["before"]
    else:
        _report(progress, UpgradeProgress("preflight", tuple(names)))
        preflight_results = run_group(
            names, preflight, progress=progress, phase="preflight"
        )
        replace(record, record, "preflight", preflight_results, "preflight")
        save(path, record)
        require(
            verdict(record["preflight"]) == "pass",
            "Apply preflight failed. See the saved record.",
        )
        starting = {
            name: item["evidence"] for name, item in record["preflight"].items()
        }
    os_round = reboot_round(
        client, path, record, "os", starting, lead, skew, progress=progress
    )
    os_result = recover(
        client,
        path,
        record,
        os_round,
        timeout,
        excluded=excluded,
        progress=progress,
    )
    if not save_phase(verdict(os_result)):
        return record

    def check_intent(phase: str, round_: dict[str, Any]) -> bool:
        key = f"{phase}_checks"
        if checks is None:
            unconfigured = {"status": "not_configured"}
            if record.get(key) != unconfigured:
                replace(record, record, key, unconfigured, key)
                save(path, record)
            return True
        # Read again until the checks pass or the round's recovery deadline passes.
        target = round_["target"]
        deadline = target + timeout
        intent_phase = f"{phase}_intent"
        _report(
            progress,
            UpgradeProgress(
                intent_phase, tuple(names), target=target, deadline=deadline
            ),
        )
        while True:
            result = run_intent(client, checks, parallel=True)
            finished = time.time()
            client.close()
            done = result.verdict == "pass" or time.time() >= deadline
            failures: dict[str, tuple[str, str | None]] = {}
            for item, reading in result.results:
                if reading.verdict == "fail" or (
                    reading.verdict == "error" and item.device not in failures
                ):
                    failures[item.device] = (reading.verdict, reading.reason)
            for name in names:
                status, reason = failures.get(name, ("pass", None))
                _report_device(
                    progress,
                    intent_phase,
                    name,
                    "waiting" if status != "pass" and not done else status,
                    reason,
                )
            if done:
                break
            time.sleep(max(0, min(INTENT_INTERVAL, deadline - time.time())))
        replace(
            record,
            record,
            key,
            {
                **result.to_json(),
                "status": "checked",
                "finished": finished,
                "device_finished": {
                    name: datetime.fromisoformat(device["finished"]).timestamp()
                    for name, device in result.evidence["devices"].items()
                    if "finished" in device
                },
            },
            key,
        )
        return save_phase(result.verdict)

    if "boot" not in record["reboots"] and not check_intent("os", os_round):
        return record

    def plan_routerboot(name: str) -> dict[str, Any]:
        board = os_result[name]["evidence"]["routerboard"]
        if board["routerboard"] == "no":
            return {"status": "device has no RouterBOOT"}
        current = board.get("current-firmware")
        wanted = board.get("upgrade-firmware")
        require(current and wanted, "RouterBOOT version is missing.")
        return {
            "status": "current" if current == wanted else "needs-upgrade",
            "version": wanted,
        }

    if "boot" not in record["reboots"]:
        routerboot = {name: _outcome(plan_routerboot, name) for name in names}
        if verdict(routerboot) == "pass":
            candidates = [
                name
                for name, item in routerboot.items()
                if item["evidence"]["status"] == "needs-upgrade"
            ]
        else:
            candidates = []
        if candidates:
            wait_for_routerboot_clocks(
                client,
                path,
                record,
                candidates,
                skew,
                max(os_round["target"], started) + timeout,
                progress=progress,
            )

        prepare_phase = "routerboot_prepare"
        _report(progress, UpgradeProgress(prepare_phase, tuple(names)))
        for name, item in routerboot.items():
            if name not in candidates:
                _report_device(
                    progress, prepare_phase, name, item["verdict"], item.get("error")
                )
        if candidates:

            def stage_bootloader(name: str) -> dict[str, Any]:
                wanted = routerboot[name]["evidence"]["version"]
                with DeviceSession(name, client.config) as session:
                    stage_routerboot(session, wanted)
                    before = read_device(session)
                    # Ports must still match the reading from before the first reboot.
                    before["ports"] = record["reboots"]["os"]["before"][name]["ports"]
                    return {"status": "pending", "version": wanted, "before": before}

            routerboot.update(
                run_group(
                    candidates, stage_bootloader, progress=progress, phase=prepare_phase
                )
            )
        replace(record, record, "routerboot", routerboot, "routerboot")
        if not save_phase(verdict(routerboot)):
            return record
    pending = {
        name: item["evidence"]
        for name, item in record["routerboot"].items()
        if item["evidence"]["status"] == "pending"
    }
    if pending:
        boot_round = reboot_round(
            client,
            path,
            record,
            "boot",
            {name: item["before"] for name, item in pending.items()},
            lead,
            skew,
            progress=progress,
        )
        boot_result = recover(
            client,
            path,
            record,
            boot_round,
            timeout,
            {name: item["version"] for name, item in pending.items()},
            excluded=excluded,
            progress=progress,
        )
        if not save_phase(verdict(boot_result)) or not check_intent("boot", boot_round):
            return record
    record["verdict"] = "pass"
    record["applied"] = True
    save(path, record)
    return record


def stage_routerboot(session: DeviceSession, wanted: str) -> None:
    from network_toolkit.common.interactive_confirmation import (
        create_confirmation_handler,
    )
    from network_toolkit.platforms.mikrotik_routeros.confirmation_patterns import (
        MIKROTIK_ROUTERBOARD_UPGRADE,
    )

    command = "/system/routerboard/print"
    reading = session.execute_command(command)
    if "please reboot" not in reading.lower():
        require(session._transport is not None, "RouterBOARD transport is unavailable.")
        assert session._transport is not None
        handler = create_confirmation_handler(session._transport)
        handler.execute_with_confirmation(
            command="/system/routerboard/upgrade",
            pattern=MIKROTIK_ROUTERBOARD_UPGRADE,
            timeout_ops=10,
            description="Stage RouterBOOT",
        )
        reading = session.execute_command(command)
    require(
        fields(reading).get("upgrade-firmware") == wanted
        and "please reboot" in reading.lower(),
        "RouterBOOT is not confirmed pending.",
    )
