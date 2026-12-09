"""CLI for the staged RouterOS firmware workflow."""

from __future__ import annotations

import json
import sys
import time
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
from typing import TYPE_CHECKING

import typer
from rich.console import Console, Group
from rich.live import Live
from rich.text import Text

from network_toolkit.api import routeros_upgrade
from network_toolkit.client import NetworkaClient
from network_toolkit.exceptions import NetworkToolkitError

if TYPE_CHECKING:
    from collections.abc import Iterator

STEPS = ("Preflight", "Schedule", "RouterOS", "Intent", "RouterBOOT")
PHASES = {
    "starting": (0, "Approved. Preparing firmware apply"),
    "preflight": (0, "Verifying staged packages"),
    "os_clock": (1, "Checking device clocks"),
    "os_schedule": (1, "Registering and confirming RouterOS reboot"),
    "os_wait": (1, "Waiting for scheduled RouterOS reboot"),
    "os_recovery": (2, "Verifying RouterOS recovery"),
    "os_intent": (3, "Checking recovery intent"),
    "routerboot_clock_sync": (
        4,
        "Waiting for clock synchronization before staging RouterBOOT",
    ),
    "routerboot_prepare": (4, "Preparing RouterBOOT where required"),
    "boot_clock": (4, "Checking clocks for RouterBOOT"),
    "boot_schedule": (4, "Registering and confirming RouterBOOT reboot"),
    "boot_wait": (4, "Waiting for scheduled RouterBOOT reboot"),
    "boot_recovery": (4, "Verifying RouterBOOT recovery"),
    "boot_intent": (4, "Checking recovery intent after RouterBOOT"),
}
STATUS = {
    "pass": ("passed", "green"),
    "fail": ("failed", "red"),
    "error": ("error", "red"),
    "checking": ("checking", "cyan"),
    "waiting": ("waiting", "yellow"),
    "queued": ("queued", "dim"),
}


def _duration(seconds: float) -> str:
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    return f"{minutes:02}:{seconds:02}"


def _utc(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, UTC).strftime("%H:%M:%SZ")


class _ApplyDisplay:
    def __init__(
        self,
        group: str,
        release: str,
        addresses: dict[str, str],
        record: Path,
        *,
        has_intent: bool,
        keep_boot: bool = False,
    ):
        self.addresses = addresses
        self.has_intent = has_intent
        self.keep_boot = keep_boot
        target = f"{len(addresses)} devices"
        if len(addresses) == 1:
            name, address = next(iter(addresses.items()))
            target = f"{name}  {address}"
        self.heading = f"{group} · {target} · RouterOS {release}"
        self.record = record
        self.started = time.monotonic()
        self.activity = routeros_upgrade.UpgradeProgress("starting", tuple(addresses))
        self.devices: dict[str, routeros_upgrade.UpgradeProgress] = {}
        self.events: SimpleQueue[routeros_upgrade.UpgradeProgress | None] = (
            SimpleQueue()
        )
        self.result: dict | None = None

    def _status(self) -> tuple[int, str, str]:
        activity = self.activity
        now = time.time()
        step, title = PHASES[activity.phase]
        if activity.phase == "routerboot_prepare" and self.keep_boot:
            title = "RouterBOOT kept by the plan"
        timing = f"{_duration(time.monotonic() - self.started)} elapsed"
        if activity.target is not None:
            target = activity.target
            if activity.phase.endswith("_wait"):
                timing = f"{_utc(target)} · {_duration(target - now)} to reboot"
            elif now >= target:
                timing = f"+{_duration(now - target)} since {_utc(target)}"
            else:
                timing = f"target {_utc(target)}"
        if activity.deadline is not None:
            timing += f" · deadline {_utc(activity.deadline)}"
            if activity.phase == "routerboot_clock_sync":
                timing += f" · {_duration(activity.deadline - now)} remaining"
        return step, title, timing

    def _counts(self) -> dict[str, int]:
        activity = self.activity
        if activity.phase.endswith("_wait"):
            return {"pass": len(activity.members)}
        counts: dict[str, int] = {}
        for member in activity.members:
            outcome = self.devices.get(member)
            status = outcome.status if outcome and outcome.status else "queued"
            counts[status] = counts.get(status, 0) + 1
        return counts

    def _count_label(self, status: str) -> str:
        if status == "pass" and self.activity.phase.endswith("_wait"):
            return "schedules confirmed"
        if status == "pass" and self.activity.phase.endswith("_recovery"):
            return "verified"
        return STATUS[status][0]

    def _late(self, event: routeros_upgrade.UpgradeProgress) -> bool:
        """Whether a device event arrives after that device's result is final.

        A worker that `run_group` stopped waiting for at a cutoff keeps running
        and may still report; its progress must not follow the ERROR shown.
        """
        if event.phase != self.activity.phase:
            return True
        shown = self.devices.get(event.device or "")
        return shown is not None and shown.status in {"error", "fail"}

    def _render(self, console: Console) -> Group:
        step, title, timing = self._status()
        width, height = console.size
        counts = self._counts()
        lines = [Text(self.heading, style="bold"), Text()]
        if width >= 64 and height >= 10:
            trail = Text()
            for index, name in enumerate(STEPS):
                if (name == "Intent" and not self.has_intent) or (
                    name == "RouterBOOT" and self.keep_boot
                ):
                    continue
                marker, style = (
                    ("✓", "green")
                    if index < step
                    else ("●", "bold cyan")
                    if index == step
                    else ("○", "dim")
                )
                trail.append(f"{marker} {name}  ", style=style)
            lines.append(trail)
        lines.extend((Text(title, style="bold"), Text(timing, style="cyan")))
        if counts and height >= 8:
            bar, labels = Text(), Text()
            for status, (_, style) in STATUS.items():
                if count := counts.get(status, 0):
                    bar.append("━" * count, style=style)
                    if labels:
                        labels.append(" · ")
                    labels.append(f"{count} {self._count_label(status)}", style=style)
            if sum(counts.values()) <= width and height >= 12:
                lines.append(bar)
            lines.append(labels)
        rows = [
            (name, event)
            for name, event in self.devices.items()
            if event.status in {"checking", "waiting", "error", "fail"}
        ]
        rows.sort(key=lambda item: item[1].status not in {"error", "fail"})
        limit = min(5, max(1, height - 10))
        for name, event in rows[:limit]:
            label, style = STATUS[event.status or "checking"]
            row = Text(f"{name}  {self.addresses[name]}", style="bold")
            detail = _one_line(event.detail or "")
            if event.status == "waiting" and detail.startswith("Waiting for "):
                row.append(f"  {detail}", style=style)
            else:
                row.append(f"  {label}", style=style)
                if detail:
                    row.append(f"  {detail}")
            lines.append(row)
        if len(rows) > limit:
            lines.append(
                Text(f"{len(rows) - limit} more active or blocked devices", style="dim")
            )
        lines.append(
            Text(
                f"Record {self.record}", style="dim", no_wrap=True, overflow="ellipsis"
            )
        )
        return Group(*lines)

    def watch(self) -> None:
        console = Console(file=sys.stderr)
        live = (
            Live(
                console=console,
                auto_refresh=False,
                transient=True,
                redirect_stdout=False,
            )
            if sys.stderr.isatty() and console.is_interactive
            else None
        )
        failures: dict[tuple[str, str], routeros_upgrade.UpgradeProgress] = {}
        try:
            with live or nullcontext():
                self._draw(console, live)
                last_draw = time.monotonic()
                while True:
                    phase_changed = False
                    try:
                        event = self.events.get(timeout=1)
                    except Empty:
                        pass
                    else:
                        if event is None:
                            if not live and self.devices:
                                self._draw(console, live)
                            break
                        phase_changed = event.device is None
                        if phase_changed:
                            if not live and self.devices:
                                self._draw(console, live)
                            self.activity = event
                            self.devices.clear()
                        elif event.device and not self._late(event):
                            self.devices[event.device] = event
                            if event.status in {"error", "fail"}:
                                failures[event.phase, event.device] = event
                                if not live:
                                    typer.echo(
                                        _failure_line(
                                            event, self.addresses[event.device]
                                        ),
                                        err=True,
                                        color=False,
                                    )
                    now = time.monotonic()
                    if phase_changed or now - last_draw >= (1 if live else 15):
                        self._draw(console, live)
                        last_draw = now
            if live:
                for (_, name), event in failures.items():
                    typer.echo(
                        _failure_line(event, self.addresses[name]),
                        err=True,
                        color=False,
                    )
            self._print_reboots()
            elapsed = _duration(time.monotonic() - self.started)
            typer.echo(
                f"Firmware apply elapsed {elapsed} · Record {self.record}",
                err=True,
                color=False,
            )
        except (OSError, ValueError):
            # An output pipe may close while the upgrade continues.
            return

    def _draw(self, console: Console, live: Live | None) -> None:
        if live:
            live.update(self._render(console), refresh=True)
            return
        _, title, timing = self._status()
        summary = " · ".join(
            (
                title,
                timing,
                *(
                    f"{count} {self._count_label(status)}"
                    for status, count in self._counts().items()
                ),
            )
        )
        typer.echo(f"{_utc(time.time())}  {summary}", err=True, color=False)
        for name, event in self.devices.items():
            if event.status == "waiting" and (event.detail or "").startswith(
                "Waiting for SSH · "
            ):
                typer.echo(
                    f"  {name}  {self.addresses[name]}  {event.detail}",
                    err=True,
                    color=False,
                )
                break

    def _print_reboots(self) -> None:
        record = self.result or {}
        if excluded := record.get("excluded_ports"):
            typer.echo(
                f"Excluded from port comparison: {_ports(excluded)}",
                err=True,
                color=False,
            )
        for canceled in record.get("canceled_reboots", []):
            typer.echo(
                f"Reboot {canceled['job']} canceled on every device",
                err=True,
                color=False,
            )
        os_round = record.get("reboots", {}).get("os")
        rounds = [("RouterOS", os_round)] if os_round else []
        rounds.extend(
            ("RouterBOOT", reboot)
            for reboot in routeros_upgrade.routerboot_rounds(record)
        )
        for label, reboot in rounds:
            if reboot["state"] == "canceled":
                typer.echo(
                    f"Reboot {reboot['job']} canceled on every device",
                    err=True,
                    color=False,
                )
            if reboot["state"] != "armed":
                summary = f"{label}  reboot {reboot['state']}"
                if error := reboot.get("error"):
                    summary += f" · {_one_line(error)}"
                typer.echo(summary, err=True, color=False)
            results = reboot.get("recovery", {})
            if not results:
                continue
            for name, result in results.items():
                if result["verdict"] != "pass":
                    typer.echo(
                        f"{label}  {name}  {self.addresses[name]}  "
                        f"{result['verdict'].upper()}  {_one_line(result['error'])}",
                        err=True,
                        color=False,
                    )
            verified = {
                name: result["evidence"]
                for name, result in results.items()
                if result["verdict"] == "pass"
            }
            times = {
                name: state.get("verified", state.get("reconnected"))
                for name, state in verified.items()
            }
            observed = [
                (timestamp, name)
                for name, timestamp in times.items()
                if timestamp is not None
            ]
            summary = f"{label}: {len(verified)}/{len(reboot['members'])} verified"
            if observed:
                timestamp, name = max(observed)
                summary += (
                    f" · last verified {name}  {self.addresses[name]} "
                    f"+{_duration(timestamp - reboot['target'])} from schedule"
                )
            typer.echo(summary, err=True, color=False)


def _ports(excluded: dict[str, list[str]]) -> str:
    return ", ".join(
        f"{name}:{port}" for name, ports in excluded.items() for port in ports
    )


def _one_line(message: str) -> str:
    return " ".join(
        "".join(c for c in message if c.isprintable() or c.isspace()).split()
    )


def _failure_line(event: routeros_upgrade.UpgradeProgress, address: str) -> str:
    _, title = PHASES[event.phase]
    return (
        f"{_utc(time.time())}  {event.status.upper() if event.status else 'ERROR'} "
        f"{event.device}  {address} · {title}: {_one_line(event.detail or '')}"
    )


@contextmanager
def _progress(
    group: str,
    release: str,
    addresses: dict[str, str],
    record: Path,
    *,
    has_intent: bool,
    keep_boot: bool,
) -> Iterator[_ApplyDisplay]:
    display = _ApplyDisplay(
        group, release, addresses, record, has_intent=has_intent, keep_boot=keep_boot
    )
    thread = Thread(target=display.watch, name="firmware-progress", daemon=True)
    thread.start()
    try:
        yield display
    finally:
        display.events.put(None)
        thread.join(timeout=2)


def _finish(record: dict, path: Path) -> None:
    decision = record["verdict"]
    typer.echo(f"{decision.upper()}  {path}")
    if decision != "pass":
        raise typer.Exit(1 if decision == "fail" else 2)


def _device_lines(record: dict) -> list[str]:
    """One line per device: what RouterOS and RouterBOOT do, or why staging failed."""
    lines = []
    for name in record["members"]:
        address = record["inventory"][name][0]
        result = record.get("staging", {}).get(name, {})
        before = result.get("evidence", {}).get("before")
        if before is None:
            status = result.get("verdict", "error").upper()
            error = _one_line(result.get("error", "not staged"))
            lines.append(f"  {name}  {address}  {status}  {error}")
            continue
        board = before["routerboard"]
        if board.get("routerboard") == "no":
            boot = "no RouterBOOT"
        else:
            action = (
                "keep"
                if routeros_upgrade.keeps_routerboot(record)
                else "upgrade after RouterOS"
            )
            boot = f"RouterBOOT {board.get('current-firmware', 'unknown')}: {action}"
        lines.append(
            f"  {name}  {address}  "
            f"RouterOS {before['version']} -> {record['release']}  {boot}"
        )
    return lines


def stage(group: str, plan: Path, record: Path, config: Path) -> None:
    try:
        with NetworkaClient(config) as client:
            result = routeros_upgrade.stage(client, group, plan, record)
    except (NetworkToolkitError, OSError, ValueError, KeyError, TypeError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2) from exc
    typer.echo(f"Group {group}  RouterOS {result['release']}")
    for line in _device_lines(result):
        typer.echo(line)
    _finish(result, record)


def apply(
    record: Path,
    lead: int,
    max_clock_skew: float,
    recovery_deadline: int,
    intent: Path | None,
    exclude_port: list[str] | None,
    config: Path,
    *,
    yes: bool,
) -> None:
    import fcntl

    try:
        with record.with_name(f"{record.name}.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            staged = json.loads(record.read_text())
            routeros_upgrade.read_upgrade_intent(staged, intent)
            excluded = routeros_upgrade.excluded_ports(
                exclude_port or [], staged["members"]
            )
            addresses = {}
            for name in staged["members"]:
                address, _port = staged["inventory"][name]
                addresses[name] = address
            typer.echo(f"Group {staged['group']}  RouterOS {staged['release']}")
            for line in _device_lines(staged):
                typer.echo(line)
            if intent is None:
                typer.echo("No intent file configured")
            if excluded:
                typer.echo(f"Excluded from port comparison: {_ports(excluded)}")
            if not yes:
                typer.confirm(
                    "Approve the coordinated reboots of these devices?",
                    abort=True,
                )
            with (
                _progress(
                    staged["group"],
                    staged["release"],
                    addresses,
                    record,
                    has_intent=intent is not None,
                    keep_boot=routeros_upgrade.keeps_routerboot(staged),
                ) as display,
                NetworkaClient(config) as client,
            ):
                display.result = staged
                result = routeros_upgrade.apply(
                    client,
                    record,
                    staged,
                    intent,
                    lead,
                    max_clock_skew,
                    recovery_deadline,
                    excluded=excluded,
                    progress=display.events.put,
                )
                display.result = result
    except (NetworkToolkitError, OSError, ValueError, KeyError, TypeError) as exc:
        typer.echo(f"{exc}\nRecord: {record}", err=True)
        raise typer.Exit(2) from exc
    if intent is None and result["verdict"] == "pass":
        typer.echo("Firmware recovery passed · no intent file configured")
    _finish(result, record)
