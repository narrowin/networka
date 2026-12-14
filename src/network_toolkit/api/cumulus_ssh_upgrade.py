# SPDX-License-Identifier: Apache-2.0
"""Dispatch one approved Cumulus ONIE install, then verify its recovery."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import Path
from shlex import quote
from typing import TYPE_CHECKING, Any, Literal

from pydantic import AwareDatetime

from network_toolkit import intent
from network_toolkit.api.cumulus_preload import (
    IMAGE,
    IMAGE_SHA256,
    MODE,
    RELEASE,
    Preload,
    PreloadDevice,
    SshSession,
    check_backups,
    intent_targets,
    management,
    private_directory,
    source_identity,
    ssh_sessions,
)
from network_toolkit.api.cumulus_upgrade import (
    Digest,
    DispatchPlan,
    EvidenceFile,
    Input,
    Report,
    Text,
    _fingerprint,
    _identity,
    _read,
    _remote_artifact,
    _same_boot,
    check_dispatch_evidence,
    digest,
    now,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from network_toolkit.client import NetworkaClient

_STAGED = "Found installer staged for installation."
_STARTUP = "Found startup.yaml (NVUE) file staged for installation."
_ARMED = "* Installer activation requested at next reboot. *"
_STATUS_BORDER = "**************************************************"
_NO_INSTALLER = "No staged installer found."
_NO_STARTUP = "No staged startup.yaml (NVUE) file found."
_NO_EXTRAS = {
    "No staged zero touch provisioning (ZTP) script found.",
    "No optional package overrides specified.",
}
_INSTALLER_METADATA = re.compile(
    r"(?:Build-Date|Build-ID|Build-Serial-ID|Build-User|Architecture|Switch-Architecture|"
    r"Platform|Version|Product|Vendor|Description|ID): .+"
)


class SshDispatchPlan(DispatchPlan):
    pilot: Text


class Validation(Input):
    approval: Digest
    device: Text
    operator: Text
    restored_at: AwareDatetime
    ansible: EvidenceFile
    validation: EvidenceFile
    verdict: Literal["PASS", "FAIL"]


def _intent_items(report: Report) -> list[intent.IntentItem]:
    expected = report.data["request"]["intent_sha256"]
    if expected is None:
        return []
    path = report.directory / "intent.yaml"
    content = path.read_text(encoding="utf-8")
    if hashlib.sha256(content.encode()).hexdigest() != expected:
        msg = "The approved intent file changed"
        raise ValueError(msg)
    return intent.load_intent(path, contents=content, validate_inputs=False)


def _preload_request(report: Report) -> Preload:
    return Preload.model_validate(report.data["request"]["preload"])


def _preloaded(report: Report) -> dict[str, dict[str, Any]]:
    return {name: data["preloads"][-1] for name, data in report.data["devices"].items()}


def activation_plan(
    report: Report,
    path: Path,
    plan: SshDispatchPlan,
) -> tuple[str, dict[str, Any]]:
    private_directory(report.directory)
    if report.data.get("mode") != MODE:
        msg = "Expected a Cumulus SSH preload record"
        raise ValueError(msg)
    prepared = _preloaded(report)
    request = _preload_request(report)
    if prepared.keys() != request.devices.keys() or not all(
        row.get("ready") for row in prepared.values()
    ):
        msg = "Every approved device must pass preload"
        raise ValueError(msg)
    if any(
        row["payload"][IMAGE]["sha256"] != IMAGE_SHA256
        or row["payload"]["startup.yaml"]["sha256"]
        != report.data["request"]["startup"][name]
        for name, row in prepared.items()
    ):
        msg = "The preload record does not identify the approved installer and startup files"
        raise ValueError(msg)
    if not (
        plan.dispatch_start
        < plan.dispatch_deadline
        < plan.recovery_deadline
        <= plan.rollback_start_by
        < plan.rollback_complete_by
    ):
        msg = "Set ordered dispatch and recovery times with time reserved for rollback"
        raise ValueError(msg)
    if plan.devices[0].device != plan.pilot:
        msg = "Name the pilot explicitly and list it first in the dispatch order"
        raise ValueError(msg)
    request.provenance.check(report.directory)
    check_dispatch_evidence(
        path, plan, {name: row["identity"] for name, row in prepared.items()}
    )
    _intent_items(report)
    binding = {
        "request": report.data["request"],
        "preload": prepared,
        "dispatch": plan.model_dump(mode="json"),
    }
    token = digest(binding)
    if report.data.get("approval", {}).get("sha256", token) != token:
        msg = "This upgrade record already has a different dispatch approval"
        raise ValueError(msg)
    return token, binding


def _in_window(plan: SshDispatchPlan) -> None:
    if not plan.dispatch_start <= now() < plan.dispatch_deadline:
        msg = "SSH ONIE dispatch is outside the approved maintenance window"
        raise ValueError(msg)


def _state(status: str, payload: dict[str, Any]) -> Literal["idle", "staged", "armed"]:
    lines = [line.strip() for line in status.splitlines() if line.strip()]
    armed = lines[-3:] == [_STATUS_BORDER, _ARMED, _STATUS_BORDER]
    if armed:
        lines = lines[:-3]
    distinct = set(lines)
    if len(lines) == len(distinct) and _NO_EXTRAS <= distinct:
        extra = distinct - _NO_EXTRAS
        if extra == {_NO_INSTALLER, _NO_STARTUP} and not armed:
            return "idle"
        required = {
            _STAGED,
            _STARTUP,
            f"Release: {RELEASE}",
            f"Installer-URL: {payload[IMAGE]['path']}",
            f"startup.yaml-URL: {payload['startup.yaml']['path']}",
        }
        if required <= extra and all(
            _INSTALLER_METADATA.fullmatch(line) for line in extra - required
        ):
            return "armed" if armed else "staged"
    msg = "Unexpected ONIE status. Review the recorded reply and reconcile on the console."
    raise ValueError(msg)


def _status(
    session: SshSession,
    report: Report,
    run: dict[str, Any],
    payload: dict[str, Any],
) -> tuple[str, str]:
    result = session.run(f"{session.sudo} onie-install -s", tty=True)
    status = result.returncode
    reply = result.stdout.decode(errors="replace").rstrip("\n")
    run["onie_status"].append(
        {
            "at": now().isoformat(),
            "status": status,
            "reply": reply,
            "stderr": result.stderr.decode(errors="replace").rstrip("\n"),
        }
    )
    report.save()
    if status:
        msg = "Cannot read ONIE status. Review the recorded reply."
        raise ValueError(msg)
    return reply, _state(reply, payload)


def _guarded(
    session: SshSession,
    plan: SshDispatchPlan,
    row: dict[str, Any],
    status: str,
    action: str,
    *,
    rehash: bool = True,
) -> tuple[int, str]:
    _in_window(plan)
    boot = quote(row["identity"]["boot_id"])
    deadline = int(plan.dispatch_deadline.timestamp())
    # Use the same per-device lock for all SSH dispatch requests, even from different records.
    checks = [
        f'test "$(cat /proc/sys/kernel/random/boot_id)" = {boot}',
        f"actual=$({session.sudo} onie-install -s)",
        f'test "$actual" = {quote(status)}',
    ]
    if rehash:
        payload = row["payload"].values()
        manifest = "".join(f"{item['sha256']}  {item['path']}\n" for item in payload)
        checks.append(
            f"printf %s {quote(manifest)} | sha256sum --check --strict --status"
        )
    checks.extend([f'test "$(date -u +%s)" -lt {deadline}', action])
    remote = " && ".join(checks)
    result = session.run(
        'umask 077; flock -n "$HOME/.networka-cumulus-dispatch.lock" '
        f"sh -c {quote(remote)}",
        tty=True,
        timeout=(plan.dispatch_deadline - now()).total_seconds(),
    )
    reply = b"\n".join(part for part in (result.stdout, result.stderr) if part)
    return result.returncode, reply.decode(errors="replace").strip()


def _select(report: Report, plan: SshDispatchPlan, name: str) -> dict[str, Any]:
    devices = report.data["devices"]
    order = [member.device for member in plan.devices]
    if name not in order:
        msg = f"{name} is outside the approved dispatch"
        raise ValueError(msg)
    if (
        name != plan.pilot
        and devices[plan.pilot].get("validated", {}).get("verdict") != "PASS"
    ):
        msg = (
            f"Record a validation PASS for pilot {plan.pilot} before dispatching {name}"
        )
        raise ValueError(msg)
    for prior in order[: order.index(name)]:
        if not devices[prior].get("management"):
            msg = f"Confirm recovery for {prior} before continuing in the approved dispatch order"
            raise ValueError(msg)
    row: dict[str, Any] = devices[name]
    if row.get("phase") in {
        "activation_requested",
        "activation_verified",
        "reboot_requested",
    }:
        msg = f"{name} already has an activation request. Run apply without --approve to verify recovery, or reconcile on the console."
        raise ValueError(msg)
    return row


def apply(
    client: NetworkaClient,
    report: Report,
    path: Path,
    plan: SshDispatchPlan,
    approval: str,
    name: str,
    confirm: Callable[[str], bool],
    show_status: Callable[[str], None],
    *,
    sudo_tty: bool = False,
) -> str:
    expected, binding = activation_plan(report, path, plan)
    if approval != expected:
        msg = "Approval SHA-256 does not match the exact SSH ONIE dispatch plan"
        raise ValueError(msg)
    _in_window(plan)
    row = _select(report, plan, name)
    prepared = binding["preload"][name]
    payload = prepared["payload"]
    request = _preload_request(report)
    devices = ssh_sessions(client, request, sudo_tty=sudo_tty)
    session = devices[name]
    if {key: s.destination() for key, s in devices.items()} != binding["request"][
        "targets"
    ]:
        msg = "Approved inventory SSH destinations changed since preload"
        raise ValueError(msg)
    items = _intent_items(report)
    if (
        intent_targets(client, items, request.devices)
        != binding["request"]["intent_targets"]
    ):
        msg = "Approved intent SSH destinations changed since preload"
        raise ValueError(msg)
    device = request.devices[name]
    run: dict[str, Any] = {"started_at": now().isoformat(), "onie_status": []}
    row.setdefault("dispatch", []).append(run)
    report.save()
    try:
        run["identity"] = source_identity(session, name, device)
        if not _same_boot(prepared["identity"], run["identity"]):
            msg = "Device identity, boot or release changed since preload"
            raise ValueError(msg)
        run["management"] = management(
            session, str(device.address), str(device.gateway)
        )
        check_backups(session, report.directory / name, prepared["backup"])
        for item in payload.values():
            if _remote_artifact(session, item["path"]) != item:
                msg = f"Preloaded device file changed: {item['path']}"
                raise ValueError(msg)
        status, state = _status(session, report, run, payload)
        show_status(status)
        phase = row.get("phase")
        if state == "idle" and phase is None:
            if not confirm(f"Stage the verified image and startup YAML on {name}?"):
                return "stage_declined"
            _in_window(plan)
            report.data.setdefault(
                "approval",
                {
                    "sha256": approval,
                    "granted_at": now().isoformat(),
                    "plan": binding,
                },
            )
            row["phase"] = "stage_requested"
            report.save()
            action = f"{session.sudo} onie-install -i {quote(payload[IMAGE]['path'])} -t {quote(payload['startup.yaml']['path'])}"
            code, reply = _guarded(session, plan, prepared, status, action)
            run["stage"] = {"status": code, "reply": reply}
            report.save()
            status, state = _status(session, report, run, payload)
            show_status(status)
            if code or state != "staged":
                msg = "ONIE staging did not confirm the approved payload. Reconcile on the console."
                raise ValueError(msg)
        elif state != "staged" or phase not in {"stage_requested", "staged"}:
            msg = "ONIE status cannot resume this record. Reconcile on the console."
            raise ValueError(msg)
        row["phase"] = "staged"
        report.data.update(activation="in_progress", verdict="ERROR")
        report.save()
        if not confirm(f"Activate the checked installer and reboot {name} now?"):
            return "activation_declined"
        _in_window(plan)
        row["phase"] = "activation_requested"
        report.save()
        # NVIDIA's -f only skips the onie-install prompt. The operator confirmed above.
        code, reply = _guarded(
            session, plan, prepared, status, f"{session.sudo} onie-install -fa"
        )
        run["activate"] = {"status": code, "reply": reply}
        report.save()
        status, state = _status(session, report, run, payload)
        show_status(status)
        if code or state != "armed":
            msg = "ONIE did not confirm the exact activated payload. Reconcile on the console."
            raise ValueError(msg)
        row["phase"] = "activation_verified"
        report.save()
        _in_window(plan)
        row["phase"] = "reboot_requested"
        run["reboot_requested_at"] = now().isoformat()
        report.save()
        code, reply = _guarded(
            session, plan, prepared, status, f"{session.sudo} reboot", rehash=False
        )
        row["reboot"] = {"status": code, "reply": reply}
        if code not in {0, 255}:
            msg = (
                "Reboot returned an error. Reconcile on the console before proceeding."
            )
            raise ValueError(msg)
        return "reboot_requested" if code == 0 else "reboot_outcome_unknown"
    except Exception as error:
        run["error"] = str(error)
        raise
    finally:
        run["finished_at"] = now().isoformat()
        report.save()


def _recovered(
    session: SshSession,
    name: str,
    prepared: dict[str, Any],
    device: PreloadDevice,
) -> dict[str, Any]:
    installed = _identity(session, "onie")
    before = prepared["identity"]
    if (
        _fingerprint(installed) != _fingerprint(before)
        or installed["hostname"].partition(".")[0] != name
        or installed["management_mac"] != before["management_mac"]
    ):
        msg = "Recovered device does not match the approved chassis and management identity"
        raise ValueError(msg)
    image_release = _read(
        session, "sed -n 's/^IMAGE_RELEASE=//p' /etc/image-release"
    ).strip("'\042")
    if (
        installed["boot_id"] == before["boot_id"]
        or installed["release"] != RELEASE
        or image_release != RELEASE
    ):
        msg = f"Expected a fresh boot of the approved Cumulus {RELEASE} image"
        raise ValueError(msg)
    network = management(session, str(device.address), str(device.gateway))
    startup = _read(
        session,
        "systemctl show nvue-startup.service -p LoadState -p Result -p ExecMainStatus -p ExecMainStartTimestampMonotonic",
    )
    fields = dict(line.split("=", 1) for line in startup.splitlines())
    if (
        fields.get("LoadState") != "loaded"
        or fields.get("Result") != "success"
        or fields.get("ExecMainStatus") != "0"
        or not int(fields.get("ExecMainStartTimestampMonotonic", "0"))
    ):
        msg = "NVUE startup has not completed successfully on the recovered device"
        raise ValueError(msg)
    return {
        "at": now().isoformat(),
        "identity": installed,
        "management": network,
        "startup": fields,
    }


def verify(
    client: NetworkaClient,
    report: Report,
    name: str,
    receipt_path: Path | None,
    receipt: Validation | None,
    *,
    sudo_tty: bool = False,
) -> str:
    private_directory(report.directory)
    data = report.data
    approval = data.get("approval")
    row = data["devices"].get(name, {})
    if not approval or row.get("phase") not in {
        "activation_requested",
        "activation_verified",
        "reboot_requested",
    }:
        msg = f"No activation request is recorded for {name}"
        raise ValueError(msg)
    plan = SshDispatchPlan.model_validate(approval["plan"]["dispatch"])
    if receipt:
        assert receipt_path is not None
        if receipt.approval != approval["sha256"] or receipt.device != name:
            msg = "Validation receipt must name the approved change and the device"
            raise ValueError(msg)
        if not row.get("management") or not (
            datetime.fromisoformat(row["management"]["at"])
            <= receipt.restored_at
            <= now()
        ):
            msg = "Verify first-boot management before applying the full config with Ansible"
            raise ValueError(msg)
        receipt.ansible.check(receipt_path.parent)
        receipt.validation.check(receipt_path.parent)
        if row.get("validated"):
            if row["validated"]["receipt"] == receipt.model_dump(mode="json"):
                return "PASS"
            msg = f"{name} already has a final validation PASS"
            raise ValueError(msg)
    evidence: dict[str, Any] = {"started_at": now().isoformat(), "verdict": "ERROR"}
    row.setdefault("verification", []).append(evidence)
    report.save()
    try:
        if now() >= plan.recovery_deadline:
            msg = "Recovery deadline elapsed. Follow the approved rollback procedure."
            raise ValueError(msg)
        request = _preload_request(report)
        items = _intent_items(report) if receipt else []
        ssh_sessions(client, request)
        session = SshSession(client, name, bootstrap=receipt is None, sudo_tty=sudo_tty)
        if session.destination() != data["request"]["targets"][name]:
            msg = "Approved inventory SSH destination changed since preload"
            raise ValueError(msg)
        if items:
            targets = intent_targets(client, items, request.devices)
            items = [
                item
                for item in items
                if item.device == name or item.device not in request.devices
            ]
            approved_targets = data["request"]["intent_targets"]
            if any(
                targets[item.device] != approved_targets.get(item.device)
                for item in items
            ):
                msg = "Approved intent SSH destinations changed since preload"
                raise ValueError(msg)
        evidence["recovery"] = _recovered(
            session, name, _preloaded(report)[name], request.devices[name]
        )
        if not receipt:
            previous = row.get("management", {}).get("identity", {}).get("boot_id")
            if previous != evidence["recovery"]["identity"]["boot_id"]:
                row["management"] = evidence["recovery"]
            evidence["verdict"] = "PASS"
        else:
            if (
                row["management"]["identity"]["boot_id"]
                != evidence["recovery"]["identity"]["boot_id"]
            ):
                msg = "Device rebooted since first-boot management verification"
                raise ValueError(msg)
            evidence["receipt"] = receipt.model_dump(mode="json")
            if items:
                with client._for_selected_devices(
                    {item.device for item in items}
                ) as checks:
                    result = intent.run_intent(checks, items, parallel=True)
                evidence["intent"] = {
                    "results": result.to_json(),
                    "evidence": result.evidence,
                }
            verdict = (
                evidence.get("intent", {})
                .get("results", {})
                .get("verdict", "pass")
                .upper()
            )
            if now() >= plan.recovery_deadline:
                msg = "Recovery deadline elapsed during validation"
                raise ValueError(msg)
            evidence["verdict"] = "FAIL" if receipt.verdict == "FAIL" else verdict
            if evidence["verdict"] == "PASS":
                row["validated"] = evidence
    except Exception as error:
        evidence["error"] = str(error)
    finally:
        evidence["finished_at"] = now().isoformat()
        if all(device.get("validated") for device in data["devices"].values()):
            data.update(activation="verified", verdict="PASS")
        elif evidence["verdict"] == "FAIL":
            data.update(activation="in_progress", verdict="FAIL")
        report.save()
    return evidence["verdict"]
