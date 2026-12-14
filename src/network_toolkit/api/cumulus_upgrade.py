# SPDX-License-Identifier: Apache-2.0
"""Stage Cumulus images and record a single operator-controlled ONIE activation."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from shlex import quote
from typing import TYPE_CHECKING, Annotated, Any, Literal, Protocol

import paramiko
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from network_toolkit import intent
from network_toolkit.device import DeviceSession
from network_toolkit.device_transfers import calculate_file_checksum
from network_toolkit.inventory.resolve import (
    require_selected_devices,
    resolve_named_targets,
    select_named_target,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from network_toolkit.client import NetworkaClient


Release = Annotated[str, Field(pattern=r"^\d+\.\d+\.\d+$")]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Text = Annotated[str, Field(min_length=1, pattern=r"\S")]
Package = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9+.-]+(:[a-z0-9-]+)?$")]
Service = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.@:-]*\.service$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DeviceRequirements(Input):
    packages: Annotated[dict[Package, Text], Field(min_length=1)]
    services: Annotated[list[Service], Field(min_length=1)]


class Stage(Input):
    group: Text
    method: Literal["onie", "vx"]
    release: Release
    sha256: Digest
    devices: Annotated[dict[str, DeviceRequirements], Field(min_length=1)]


class EvidenceFile(Input):
    path: Path
    sha256: Digest

    def check(self, directory: Path) -> None:
        path = (directory / self.path).resolve()
        if not path.is_file() or not path.stat().st_size:
            msg = f"Missing or empty evidence file {path}"
            raise ValueError(msg)
        if calculate_file_checksum(path) != self.sha256:
            msg = f"SHA-256 differs for {path}"
            raise ValueError(msg)
        self.path = path


class DispatchDevice(Input):
    device: Text
    serial: Text
    console: Text
    platform_eligibility: EvidenceFile
    oob_rehearsal: EvidenceFile
    backup: EvidenceFile
    restore: EvidenceFile
    rollback_image: EvidenceFile
    rollback_rehearsal: EvidenceFile


class DispatchPlan(Input):
    change: Text
    dispatch_start: AwareDatetime
    dispatch_deadline: AwareDatetime
    recovery_deadline: AwareDatetime
    rollback_start_by: AwareDatetime
    rollback_complete_by: AwareDatetime
    timing_evidence: EvidenceFile
    devices: Annotated[list[DispatchDevice], Field(min_length=1)]


class DispatchResult(Input):
    state: Literal["installed", "failed", "not_dispatched", "unknown"]
    console_log: EvidenceFile
    dispatched_at: AwareDatetime | None = None
    installer_sha256: Digest | None = None


class Receipt(Input):
    approval: Digest
    devices: Annotated[dict[str, DispatchResult], Field(min_length=1)]


def now() -> datetime:
    return datetime.now(UTC)


def digest(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _atomic_write(path: Path, content: str | bytes) -> None:
    with tempfile.NamedTemporaryFile(
        mode="wb", dir=path.parent, delete=False
    ) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content.encode() if isinstance(content, str) else content)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            temporary.replace(path)
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            temporary.unlink(missing_ok=True)


class Report:
    """Write evidence before granting approval and after each device check."""

    def __init__(self, directory: Path, data: dict[str, Any]) -> None:
        self.directory = directory
        self.data = data

    def save(self) -> None:
        _atomic_write(
            self.directory / "report.json", json.dumps(self.data, indent=2) + "\n"
        )


@contextmanager
def open_report(directory: Path, *, create: bool = False) -> Iterator[Report]:
    if create:
        directory.mkdir(mode=0o700, exist_ok=True)
    if not directory.is_dir():
        msg = f"Report directory does not exist: {directory}"
        raise ValueError(msg)
    path = directory / "report.json"
    with (directory / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            msg = f"Report is in use: {directory}"
            raise ValueError(msg) from None
        data = intent.load_json(path.read_text()) if path.exists() or not create else {}
        if not isinstance(data, dict):
            msg = f"Expected a JSON object in {path}"
            raise ValueError(msg)
        yield Report(directory, data)


class _LinuxSession:
    def __init__(self, transport: paramiko.Transport, timeout: float) -> None:
        self.transport = transport
        self.timeout = timeout

    def command(self, command: str, *, privileged: bool = False) -> tuple[int, str]:
        if privileged:
            command = f"sudo -n {command}"
        with self.transport.open_session(timeout=self.timeout) as channel:
            channel.settimeout(self.timeout)
            channel.set_combine_stderr(True)
            channel.exec_command(f"LC_ALL=C sh -c {quote(command)}")
            with channel.makefile("rb") as stream:
                reply = stream.read().decode("utf-8", errors="replace").strip()
            status = channel.recv_exit_status()
        if status == -1:
            msg = f"Missing exit status for {command!r}"
            raise ValueError(msg)
        return status, reply

    def upload(self, image: Path, path: str) -> None:
        with self.transport.open_session(timeout=self.timeout) as channel:
            channel.settimeout(self.timeout)
            channel.invoke_subsystem("sftp")
            with paramiko.SFTPClient(channel) as sftp:
                sftp.put(str(image), path)


class CommandSession(Protocol):
    def command(self, command: str, *, privileged: bool = False) -> tuple[int, str]: ...


def _read(session: CommandSession, command: str, *, privileged: bool = False) -> str:
    status, output = session.command(command, privileged=privileged)
    if status or not output:
        msg = f"{command!r} returned status {status}: {output}"
        raise ValueError(msg)
    return output


@contextmanager
def _linux_session(client: NetworkaClient, name: str) -> Iterator[_LinuxSession]:
    with DeviceSession(name, client.config).open_ssh_transport() as transport:
        yield _LinuxSession(transport, client.config.general.command_timeout)


def _identity(session: CommandSession, method: str) -> dict[str, str]:
    release_info = dict(
        line.split("=", 1)
        for line in _read(session, "cat /etc/os-release").splitlines()
        if "=" in line
    )
    release = release_info.get("VERSION_ID", "").strip("'\042")
    if release_info.get("ID", "").strip("'\042") != "cumulus-linux" or not re.fullmatch(
        r"\d+\.\d+\.\d+", release
    ):
        msg = "Expected a Cumulus Linux release in /etc/os-release"
        raise ValueError(msg)
    boot_id = _read(session, "cat /proc/sys/kernel/random/boot_id")
    architecture = _read(session, "uname -m")
    machine = _read(session, "systemd-detect-virt || test $? -eq 1")
    if architecture != "x86_64" or (method == "onie") != (machine == "none"):
        msg = f"{method} cannot use {architecture} with virtualization {machine}"
        raise ValueError(msg)
    if method == "onie":
        eeprom = _read(session, "decode-syseeprom", privileged=True)
        serials = re.findall(r"(?mi)^.*?\b0x23\s+\d+\s+(\S+)\s*$", eeprom)
        models = re.findall(r"(?mi)^.*?\b0x22\s+\d+\s+(\S+)\s*$", eeprom)
        if len(serials) != 1 or len(models) != 1:
            msg = "Expected one platform part number and serial in the ONIE EEPROM"
            raise ValueError(msg)
        serial, model = serials[0], models[0]
    else:
        serial = _read(session, "cat /etc/machine-id")
        model = machine
    if not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", boot_id):
        msg = "Missing valid Linux boot ID"
        raise ValueError(msg)
    return {
        "release": release,
        "boot_id": boot_id,
        "architecture": architecture,
        "model": model,
        "serial": serial,
        "virtualization": machine,
        "hostname": _read(session, "hostname"),
        "uptime": _read(session, "cat /proc/uptime").split()[0],
        "management_mac": _read(session, "cat /sys/class/net/eth0/address"),
    }


def _software(
    session: _LinuxSession, requirements: DeviceRequirements
) -> dict[str, Any]:
    packages: dict[str, Any] = {}
    services: dict[str, Any] = {}
    for package in requirements.packages:
        fmt = quote("${db:Status-Abbrev}\\t${Version}\\n")
        status, reply = session.command(f"dpkg-query -W -f={fmt} -- {quote(package)}")
        code, _, version = reply.partition("\t")
        if status and not (status == 1 and "no packages found" in reply):
            msg = f"Cannot query package {package}: {reply}"
            raise ValueError(msg)
        packages[package] = {
            "status": code.strip() if not status else "absent",
            "version": version,
            "reply": reply,
        }
    for service in requirements.services:
        services[service] = _read(
            session, f"systemctl show -p ActiveState --value -- {quote(service)}"
        )
    return {"packages": packages, "services": services}


def _fingerprint(identity: dict[str, str]) -> tuple[str, ...]:
    return tuple(
        identity[key] for key in ("serial", "model", "architecture", "virtualization")
    )


def _same_boot(first: dict[str, str], second: dict[str, str]) -> bool:
    return _fingerprint(first) == _fingerprint(second) and all(
        first[key] == second[key]
        for key in ("release", "boot_id", "hostname", "management_mac")
    )


def _targets(client: NetworkaClient, stage: Stage) -> dict[str, dict[str, Any]]:
    config = client.config
    if "," in stage.group or select_named_target(config, stage.group) != "group":
        msg = f"Expected a named inventory group: {stage.group}"
        raise ValueError(msg)
    resolved = resolve_named_targets(config, stage.group)
    if (
        resolved.unknown_targets
        or set(resolved.resolved_devices) != stage.devices.keys()
    ):
        msg = f"Group {stage.group} must match the approved devices exactly"
        raise ValueError(msg)
    targets = {}
    for name in resolved.resolved_devices:
        params = config.get_device_connection_params(name)
        if (
            not intent.cumulus(client.devices[name].device_type)
            or params["transport"] == "telnet"
        ):
            msg = f"{name} requires the cumulus_linux or linux platform over SSH"
            raise ValueError(msg)
        if stage.method == "onie" and not config.general.ssh_strict_host_key_checking:
            msg = f"{name} requires strict SSH host key checking for ONIE"
            raise ValueError(msg)
        targets[name] = {
            key: params[key] for key in ("host", "port", "auth_username", "transport")
        }
        # Where the session goes, which an SSH config host decides.
        targets[name]["ssh_destination"] = params.get("ssh_destination", "")
    if len(
        {
            (value["host"], value["port"], value["ssh_destination"])
            for value in targets.values()
        }
    ) != len(targets):
        msg = "The group contains duplicate SSH addresses"
        raise ValueError(msg)
    return targets


def _remote_artifact(session: CommandSession, path: str) -> dict[str, Any] | None:
    name = quote(path)
    status, reply = session.command(
        f"test -f {name} && test ! -L {name} || exit 3; "
        f"stat -c %s -- {name} && sha256sum -- {name}",
    )
    if status == 3:
        return None
    lines = reply.splitlines()
    if status or len(lines) != 2 or not lines[0].isdecimal():
        msg = f"Cannot verify {path}: {reply}"
        raise ValueError(msg)
    sha256 = lines[1].split(maxsplit=1)[0]
    return {"path": path, "bytes": int(lines[0]), "sha256": sha256}


def _local_image(stage: Stage, image: Path) -> dict[str, Any]:
    suffix = "-mlx-amd64.bin" if stage.method == "onie" else "-vx-amd64-qemu.qcow2"
    if image.name != f"cumulus-linux-{stage.release}{suffix}":
        msg = f"Image filename must identify Cumulus {stage.release}{suffix}"
        raise ValueError(msg)
    if not image.is_file() or not image.stat().st_size:
        msg = f"Missing or empty image: {image}"
        raise ValueError(msg)
    if calculate_file_checksum(image) != stage.sha256:
        msg = "Local image does not match the approved SHA-256"
        raise ValueError(msg)
    return {
        "path": str(image.resolve()),
        "bytes": image.stat().st_size,
        "sha256": stage.sha256,
    }


def _stage_items(
    directory: Path,
    stage: Stage,
    path: Path | None = None,
    *,
    client: NetworkaClient | None = None,
) -> tuple[list[intent.IntentItem], str | None]:
    if stage.method == "vx":
        if path is not None:
            msg = "VX staging accepts only image and software requirements"
            raise ValueError(msg)
        return [], None
    path = path or directory / "intent.yaml"
    content = path.read_text(encoding="utf-8")
    items = intent.load_intent(path, contents=content, validate_inputs=client is None)
    if client is not None:
        require_selected_devices(client.config, stage.devices)
        intent.resolve_intent(client, items)
    switches = {item.device for item in items if item.check != "ping"}
    forwarding = [
        item
        for item in items
        if item.check == "ping"
        and item.device not in stage.devices
        and item.params.get("interface")
        and item.expected.get("reachable") is True
    ]
    if (
        switches != stage.devices.keys()
        or len({item.device for item in forwarding}) < 2
        or len({item.params["dest"] for item in forwarding}) < 2
    ):
        msg = "Supply configuration checks for every device and bidirectional forwarding checks from independent Linux devices"
        raise ValueError(msg)
    return items, hashlib.sha256(content.encode()).hexdigest()


def _forwarding_targets(
    client: NetworkaClient,
    items: list[intent.IntentItem],
    targets: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    addresses = {(value["host"], value["port"]) for value in targets.values()}
    forwarding = {}
    for name in sorted({item.device for item in items} - targets.keys()):
        if client.devices[name].device_type != "linux":
            msg = f"Forwarding source {name} must be a named Linux device"
            raise ValueError(msg)
        params = client.config.get_device_connection_params(name)
        address = params["host"], params["port"]
        if address in addresses or params["transport"] == "telnet":
            msg = f"Forwarding source {name} must have its own SSH address"
            raise ValueError(msg)
        forwarding[name] = {
            key: params[key] for key in ("host", "port", "auth_username", "transport")
        }
        addresses.add(address)
    return forwarding


def stage_group(
    client: NetworkaClient,
    report: Report,
    stage: Stage,
    image: Path,
    intent_file: Path | None,
) -> str:
    artifact = _local_image(stage, image)
    targets = _targets(client, stage)
    items, intent_digest = _stage_items(
        report.directory, stage, intent_file, client=client
    )
    request = {
        "stage": stage.model_dump(mode="json"),
        "image": artifact,
        "intent_sha256": intent_digest,
        "targets": targets,
        "forwarding_targets": _forwarding_targets(client, items, targets),
    }
    data = report.data
    if data:
        if data["request"] != request or data.get("approval"):
            msg = "The report binds a different request or already has an approval"
            raise ValueError(msg)
    else:
        if intent_digest is not None and intent_file is not None:
            _atomic_write(
                report.directory / "intent.yaml",
                intent_file.read_text(encoding="utf-8"),
            )
        data.update(
            request=request, created_at=now().isoformat(), devices={}, verdict="ERROR"
        )
    data.update(verdict="ERROR", activation="staging_incomplete")
    report.save()
    for name, requirements in stage.devices.items():
        row = data["devices"].setdefault(name, {"staging": []})
        entry: dict[str, Any] = {"started_at": now().isoformat()}
        row["staging"].append(entry)
        report.save()
        try:
            with _linux_session(client, name) as session:
                before = _identity(session, stage.method)
                entry["before"] = before
                if stage.method == "onie" and before["release"] == stage.release:
                    msg = "The approved release is already running"
                    raise ValueError(msg)
                entry["software_before"] = _software(session, requirements)
                folder = digest({"created_at": data["created_at"], "request": request})[
                    :24
                ]
                remote_dir = _read(
                    session,
                    f'dir="$HOME/.networka-cumulus-{folder}"; '
                    'umask 077; mkdir -p -- "$dir" && test ! -L "$dir" && printf "%s\\n" "$dir"',
                )
                if not remote_dir.startswith("/") or "\n" in remote_dir:
                    msg = "The device did not return an absolute staging directory"
                    raise ValueError(msg)
                remote = f"{remote_dir}/{image.name}"
                expected = {
                    "path": remote,
                    "bytes": artifact["bytes"],
                    "sha256": stage.sha256,
                }
                report.save()
                existing = _remote_artifact(session, remote)
                entry["reused"] = existing == expected
                if not entry["reused"]:
                    session.upload(image, remote)
                entry["artifact"] = _remote_artifact(session, remote)
                entry["after"] = _identity(session, stage.method)
                entry["software_after"] = _software(session, requirements)
                if entry["artifact"] != expected:
                    msg = "Device image size or SHA-256 differs from the approved image"
                    raise ValueError(msg)
                if (
                    not _same_boot(before, entry["after"])
                    or entry["software_before"] != entry["software_after"]
                ):
                    msg = "The running identity, boot, release, or required software changed during staging"
                    raise ValueError(msg)
                entry["ready"] = True
        except Exception as error:
            entry["error"] = str(error)
        entry["finished_at"] = now().isoformat()
        report.save()
    ready = _ready(data, stage)
    if ready:
        data.update(verdict="PASS", activation="staged")
    report.save()
    return data["verdict"]


def _ready(data: dict[str, Any], stage: Stage) -> bool:
    rows = [
        data["devices"].get(name, {}).get("staging", [{}])[-1] for name in stage.devices
    ]
    return all(row.get("ready") for row in rows) and (
        len({row["after"]["boot_id"] for row in rows}) == len(rows)
        and (
            stage.method == "vx"
            or len({_fingerprint(row["after"]) for row in rows}) == len(rows)
        )
    )


def _stage_record(report: Report) -> Stage:
    return Stage.model_validate(report.data["request"]["stage"])


def check_dispatch_evidence(
    path: Path, plan: DispatchPlan, identities: dict[str, dict[str, str]]
) -> None:
    names = [member.device for member in plan.devices]
    if len(names) != len(identities) or set(names) != identities.keys():
        msg = "Dispatch must list each prepared device exactly once"
        raise ValueError(msg)
    if len({member.console.strip() for member in plan.devices}) != len(names):
        msg = "Each device requires its own independently verified console route"
        raise ValueError(msg)
    plan.timing_evidence.check(path.parent)
    for member in plan.devices:
        identity = identities[member.device]
        if member.serial != identity["serial"]:
            msg = (
                f"Console serial differs from the recorded identity for {member.device}"
            )
            raise ValueError(msg)
        for evidence in (
            member.platform_eligibility,
            member.oob_rehearsal,
            member.backup,
            member.restore,
            member.rollback_image,
            member.rollback_rehearsal,
        ):
            evidence.check(path.parent)
        starting_release = identity["release"]
        if (
            member.rollback_image.path.name
            != f"cumulus-linux-{starting_release}-mlx-amd64.bin"
        ):
            msg = f"{member.device} rollback image must identify {starting_release}"
            raise ValueError(msg)


def activation_plan(
    report: Report,
    path: Path,
    plan: DispatchPlan,
    *,
    client: NetworkaClient | None = None,
) -> tuple[str, dict[str, Any]]:
    data = report.data
    stage = _stage_record(report)
    if data.get("approval"):
        msg = "This report already has an activation approval"
        raise ValueError(msg)
    if stage.method != "onie":
        msg = "VX staging cannot be approved for ONIE activation"
        raise ValueError(msg)
    if not _ready(data, stage):
        msg = "Every unique device must have current staging evidence"
        raise ValueError(msg)
    if not (
        now()
        < plan.dispatch_start
        < plan.dispatch_deadline
        < plan.recovery_deadline
        <= plan.rollback_start_by
        < plan.rollback_complete_by
    ):
        msg = "Set future dispatch and recovery times with time reserved for rollback"
        raise ValueError(msg)
    entries = {name: data["devices"][name]["staging"][-1] for name in stage.devices}
    check_dispatch_evidence(
        path, plan, {name: entry["after"] for name, entry in entries.items()}
    )
    if client is not None:
        _check_inventory(client, report, stage)
    else:
        _, intent_digest = _stage_items(report.directory, stage)
        if intent_digest != data["request"]["intent_sha256"]:
            msg = "The staged intent file changed"
            raise ValueError(msg)
    binding = {
        "request": data["request"],
        "staging": {member.device: entries[member.device] for member in plan.devices},
        "dispatch": plan.model_dump(mode="json"),
    }
    return digest(binding), binding


def approve(
    client: NetworkaClient,
    report: Report,
    path: Path,
    plan: DispatchPlan,
    approval: str,
) -> None:
    data = report.data
    if data.get("approval"):
        msg = "This activation already has an approval. Verify its outcome before any new change."
        raise ValueError(msg)
    expected, binding = activation_plan(report, path, plan, client=client)
    if approval != expected:
        msg = "Approval SHA-256 does not match the exact activation plan"
        raise ValueError(msg)
    stage = _stage_record(report)
    artifact = data["request"]["image"]
    _local_image(stage, Path(artifact["path"]))
    check: dict[str, Any] = {"started_at": now().isoformat(), "devices": {}}
    data.setdefault("approval_checks", []).append(check)
    data.update(verdict="ERROR", activation="pre_dispatch_incomplete")
    report.save()
    for name, entry in binding["staging"].items():
        evidence: dict[str, Any] = {}
        check["devices"][name] = evidence
        try:
            with _linux_session(client, name) as session:
                evidence["identity"] = _identity(session, "onie")
                evidence["artifact"] = _remote_artifact(
                    session, entry["artifact"]["path"]
                )
                if (
                    not _same_boot(entry["after"], evidence["identity"])
                    or evidence["artifact"] != entry["artifact"]
                ):
                    msg = "Device identity, boot, release, or staged image changed"
                    raise ValueError(msg)
                evidence["software"] = _software(session, stage.devices[name])
                if evidence["software"] != entry["software_after"]:
                    msg = "Required software changed since staging"
                    raise ValueError(msg)
                evidence["ready"] = True
        except Exception as error:
            evidence["error"] = str(error)
        report.save()
    if not all(item.get("ready") for item in check["devices"].values()):
        msg = "Every device must pass the final pre-dispatch check"
        raise ValueError(msg)
    if now() >= plan.dispatch_start:
        msg = "Pre-dispatch checks ran past the approved dispatch start"
        raise ValueError(msg)
    data.update(
        approval={"sha256": approval, "granted_at": now().isoformat(), "plan": binding},
        verdict="ERROR",
        activation="awaiting_console_evidence",
    )
    report.save()


def _verify_receipt(report: Report, path: Path, receipt: Receipt) -> dict[str, Any]:
    data = report.data
    approval = data.get("approval")
    if not approval or approval["sha256"] != receipt.approval:
        msg = "Console evidence must name this report's approval"
        raise ValueError(msg)
    if not receipt.devices.keys() <= _stage_record(report).devices.keys():
        msg = "Console evidence names a device outside the approved group"
        raise ValueError(msg)
    accepted = data.setdefault("console", {})
    for name, evidence in receipt.devices.items():
        evidence.console_log.check(path.parent)
        record = evidence.model_dump(mode="json")
        records = accepted.setdefault(name, [])
        if records and records[-1] == record:
            continue
        if records and records[-1]["state"] != "unknown":
            msg = f"{name} already has a final console result"
            raise ValueError(msg)
        records.append(record)
        report.save()
    return {name: records[-1] for name, records in accepted.items() if records}


def _console_verdict(
    reported: DispatchResult, plan: DispatchPlan, stage: Stage
) -> tuple[str, str | None]:
    dispatched_at = reported.dispatched_at
    if dispatched_at and not plan.dispatch_start <= dispatched_at <= min(
        plan.dispatch_deadline, now()
    ):
        return "FAIL", "Dispatch time falls outside the approved window"
    if reported.state == "failed":
        return "FAIL", "ONIE installation failed"
    if reported.state == "not_dispatched":
        if not dispatched_at and now() > plan.dispatch_deadline:
            return (
                "FAIL",
                "Console evidence confirms no dispatch in the approved window",
            )
        return (
            "ERROR",
            "Undispatched status requires console evidence after the dispatch window",
        )
    if reported.state == "unknown":
        return "ERROR", "Console evidence does not establish the activation outcome"
    if not dispatched_at or not reported.installer_sha256:
        return (
            "ERROR",
            "Installation evidence requires a dispatch time and installer SHA-256",
        )
    if reported.installer_sha256 != stage.sha256:
        return "FAIL", "Console evidence identifies a different installer"
    return "PASS", None


def _check_recovered_device(
    client: NetworkaClient,
    report: Report,
    name: str,
    stage: Stage,
    dispatched_at: datetime,
    row: dict[str, Any],
) -> None:
    before = report.data["approval"]["plan"]["staging"][name]["after"]
    with _linux_session(client, name) as session:
        connected_at = now()
        installed = _identity(session, "onie")
        row["identity"] = installed
        if _fingerprint(before) != _fingerprint(installed):
            msg = "Recovered device does not match the staged hardware identity"
            raise ValueError(msg)
        row["management_observed_at"] = connected_at.isoformat()
        row["seconds_from_reported_dispatch"] = (
            connected_at - dispatched_at
        ).total_seconds()
        report.save()
        row["installed_image"] = _read(
            session, "sed -n 's/^IMAGE_RELEASE=//p' /etc/image-release"
        ).strip("'\042")
        requirements = stage.devices[name]
        software = _software(session, requirements)
    row["software"] = software
    row["checks"] = {
        "fresh_boot": installed["boot_id"] != before["boot_id"],
        "running_release": installed["release"] == stage.release,
        "installed_image": row["installed_image"] == stage.release,
        "packages": all(
            software["packages"][package]["status"] in {"ii", "hi"}
            and software["packages"][package]["version"] == version
            for package, version in requirements.packages.items()
        ),
        "services": all(state == "active" for state in software["services"].values()),
    }
    row["verdict"] = "PASS" if all(row["checks"].values()) else "FAIL"


def _check_inventory(
    client: NetworkaClient, report: Report, stage: Stage
) -> list[intent.IntentItem]:
    request = report.data["request"]
    targets = _targets(client, stage)
    items, intent_digest = _stage_items(report.directory, stage, client=client)
    if intent_digest != request["intent_sha256"]:
        msg = "The approved intent file changed"
        raise ValueError(msg)
    if (
        targets != request["targets"]
        or _forwarding_targets(client, items, targets) != request["forwarding_targets"]
    ):
        msg = "Inventory SSH details changed since staging"
        raise ValueError(msg)
    return items


def verify(client: NetworkaClient, report: Report, path: Path, receipt: Receipt) -> str:
    data = report.data
    console = _verify_receipt(report, path, receipt)
    if data["activation"] == "verified":
        return "PASS"
    stage = _stage_record(report)
    plan = DispatchPlan.model_validate(data["approval"]["plan"]["dispatch"])
    run: dict[str, Any] = {
        "started_at": now().isoformat(),
        "devices": {},
        "verdict": "ERROR",
    }
    data.setdefault("verification", []).append(run)
    data.update(verdict="ERROR", activation="requires_review")
    report.save()

    try:
        items = _check_inventory(client, report, stage)

        ordered = [console.get(member.device, {}) for member in plan.devices]
        dispatch_times = [
            datetime.fromisoformat(row["dispatched_at"])
            for row in ordered
            if row.get("dispatched_at")
        ]
        in_order = dispatch_times == sorted(dispatch_times)
        run["dispatch"] = {"in_approved_order": in_order}
        if dispatch_times:
            run["dispatch"]["reported_spread_seconds"] = (
                max(dispatch_times) - min(dispatch_times)
            ).total_seconds()

        for name in stage.devices:
            row: dict[str, Any] = {"verdict": "ERROR", "console_state": "unknown"}
            run["devices"][name] = row
            if name not in console:
                row["error"] = "No console evidence received"
            else:
                submitted = DispatchResult.model_validate(console[name])
                row["console_state"] = submitted.state
                verdict, error = _console_verdict(submitted, plan, stage)
                if verdict == "PASS" and submitted.dispatched_at:
                    try:
                        _check_recovered_device(
                            client, report, name, stage, submitted.dispatched_at, row
                        )
                    except Exception as failure:
                        row["error"] = str(failure)
                else:
                    row.update(verdict=verdict, error=error)
            report.save()

        recovered = {
            name for name, field in run["devices"].items() if field["verdict"] == "PASS"
        }
        if recovered:
            # Keep the configuration and forwarding evidence even for a partial group.
            selected = [
                item
                for item in items
                if item.device in recovered or item.device not in stage.devices
            ]
            with client._for_selected_devices(
                {item.device for item in selected}
            ) as checks:
                result = intent.run_intent(checks, selected, parallel=True)
            run["intent"] = {"results": result.to_json(), "evidence": result.evidence}
            for item, check in result.results:
                if item.device in recovered and check.verdict != "pass":
                    row = run["devices"][item.device]
                    row["verdict"] = (
                        "FAIL"
                        if check.verdict == "fail" or row["verdict"] == "FAIL"
                        else "ERROR"
                    )
        verdicts = {row["verdict"] for row in run["devices"].values()}
        if "intent" in run:
            verdicts.add(run["intent"]["results"]["verdict"].upper())
        if not in_order:
            verdicts.add("FAIL")
        if now() > plan.recovery_deadline:
            run["recovery_deadline_elapsed"] = True
            verdicts.add("ERROR")
        run["verdict"] = (
            "FAIL" if "FAIL" in verdicts else "ERROR" if "ERROR" in verdicts else "PASS"
        )
    except Exception as failure:
        run["error"] = str(failure)
    run["finished_at"] = now().isoformat()
    data["verdict"] = run["verdict"]
    if run["verdict"] == "PASS":
        data["activation"] = "verified"
    report.save()
    return run["verdict"]
