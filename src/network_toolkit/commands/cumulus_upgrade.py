# SPDX-License-Identifier: Apache-2.0
"""Cumulus implementation of the staged firmware CLI."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import typer

from network_toolkit import intent
from network_toolkit.api import cumulus_preload, cumulus_ssh_upgrade, cumulus_upgrade
from network_toolkit.client import NetworkaClient


def _load[Model: cumulus_upgrade.Input](model: type[Model], path: Path) -> Model:
    return model.model_validate(intent.load_json(path.read_text(encoding="utf-8")))


def _show(data: dict[str, Any]) -> None:
    typer.echo(json.dumps(data, indent=2))


def _verdict(report: cumulus_upgrade.Report, verdict: str, **result: str) -> None:
    _show(
        {"verdict": verdict, **result, "report": str(report.directory / "report.json")}
    )
    if verdict != "PASS":
        raise typer.Exit(1 if verdict == "FAIL" else 2)


def _dispatch_plan(
    report: cumulus_upgrade.Report, path: Path | None
) -> tuple[Path, cumulus_upgrade.DispatchPlan]:
    model = (
        cumulus_ssh_upgrade.SshDispatchPlan
        if report.data.get("mode") == cumulus_preload.MODE
        else cumulus_upgrade.DispatchPlan
    )
    if path is not None:
        return path, _load(model, path)
    if "dispatch_plan" not in report.data:
        msg = "Supply --dispatch with the reviewed dispatch plan"
        raise ValueError(msg)
    return report.directory / "report.json", model.model_validate(
        report.data["dispatch_plan"]
    )


def _preview(report: cumulus_upgrade.Report, path: Path | None) -> None:
    path, plan = _dispatch_plan(report, path)
    if isinstance(plan, cumulus_ssh_upgrade.SshDispatchPlan):
        token, binding = cumulus_ssh_upgrade.activation_plan(report, path, plan)
    else:
        token, binding = cumulus_upgrade.activation_plan(report, path, plan)
    # The validated plan contains absolute evidence paths, so later invocations
    # can use it directly from the record.
    report.data["dispatch_plan"] = binding["dispatch"]
    report.save()
    _show({"approval_sha256": token, **binding})


def stage(
    target: str,
    plan: Path,
    manifest: dict[str, Any],
    directory: Path,
    image: Path | None,
    intent_file: Path | None,
    dispatch: Path | None,
    config: Path,
) -> None:
    if image is None:
        msg = "Cumulus staging requires --image"
        raise ValueError(msg)
    method = manifest["method"]
    if method == "vx" and dispatch is not None:
        msg = "VX staging does not accept an ONIE dispatch plan"
        raise ValueError(msg)
    with (
        cumulus_upgrade.open_report(directory, create=True) as report,
        NetworkaClient(config) as client,
    ):
        if method == cumulus_preload.MODE:
            inputs = {key: value for key, value in manifest.items() if key != "method"}
            preload = cumulus_preload.Preload.model_validate(
                {"target": target, **inputs}
            )
            if preload.target != target:
                msg = "TARGET must match the approved Cumulus preload target"
                raise ValueError(msg)
            verdict = cumulus_preload.preload(
                client,
                report,
                plan,
                preload,
                image,
                intent_file,
                sudo_tty=sys.stdin.isatty(),
            )
        else:
            request = cumulus_upgrade.Stage.model_validate(manifest)
            if request.group != target:
                msg = "TARGET must match the approved Cumulus inventory group"
                raise ValueError(msg)
            if request.method == "onie" and intent_file is None:
                msg = "--intent is required for console ONIE staging"
                raise ValueError(msg)
            verdict = cumulus_upgrade.stage_group(
                client, report, request, image, intent_file
            )
        if verdict == "PASS" and dispatch is not None:
            _preview(report, dispatch)
        else:
            _verdict(report, verdict)


def _ssh_apply(
    report: cumulus_upgrade.Report,
    config: Path,
    *,
    device: str | None,
    approve: str | None,
    dispatch: Path | None,
    receipt: Path | None,
) -> None:
    if device is None:
        msg = "SSH ONIE dispatch and verification require --device"
        raise ValueError(msg)
    if approve is None:
        if dispatch is not None:
            msg = "Review --dispatch separately, or supply --approve to dispatch"
            raise ValueError(msg)
        validation = _load(cumulus_ssh_upgrade.Validation, receipt) if receipt else None
        with NetworkaClient(config) as client:
            verdict = cumulus_ssh_upgrade.verify(
                client, report, device, receipt, validation, sudo_tty=sys.stdin.isatty()
            )
        phase = "validation" if receipt else "management"
        _verdict(report, verdict, device=device, phase=phase)
        return

    if not sys.stdin.isatty():
        msg = "SSH ONIE dispatch requires an interactive terminal"
        raise ValueError(msg)
    path, plan = _dispatch_plan(report, dispatch)
    assert isinstance(plan, cumulus_ssh_upgrade.SshDispatchPlan)
    with NetworkaClient(config) as client:
        phase = cumulus_ssh_upgrade.apply(
            client,
            report,
            path,
            plan,
            approve,
            device,
            lambda prompt: typer.confirm(prompt, default=False, err=True),
            lambda status: typer.echo(status, err=True),
            sudo_tty=True,
        )
    _show(
        {
            "device": device,
            "activation": phase,
            "report": str(report.directory / "report.json"),
        }
    )
    if phase == "reboot_outcome_unknown":
        raise typer.Exit(2)


def apply(
    directory: Path,
    config: Path,
    *,
    device: str | None,
    approve: str | None,
    dispatch: Path | None,
    receipt: Path | None,
    status: bool,
) -> None:
    with cumulus_upgrade.open_report(directory) as report:
        if status:
            _show(report.data)
            return
        if receipt is not None and (approve is not None or dispatch is not None):
            msg = "--receipt verifies a previous dispatch. Use it without --approve or --dispatch."
            raise ValueError(msg)
        if receipt is None and device is None and approve is None:
            _preview(report, dispatch)
            return
        if report.data.get("mode") == cumulus_preload.MODE:
            _ssh_apply(
                report,
                config,
                device=device,
                approve=approve,
                dispatch=dispatch,
                receipt=receipt,
            )
            return
        if device is not None:
            msg = "--device is used with an SSH ONIE record"
            raise ValueError(msg)
        with NetworkaClient(config) as client:
            if receipt is not None:
                evidence = _load(cumulus_upgrade.Receipt, receipt)
                _verdict(
                    report, cumulus_upgrade.verify(client, report, receipt, evidence)
                )
                return
            assert approve is not None
            path, plan = _dispatch_plan(report, dispatch)
            cumulus_upgrade.approve(client, report, path, plan, approve)
            _show({"activation": report.data["activation"], **report.data["approval"]})
