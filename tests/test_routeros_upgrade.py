"""Tests for the plan, port comparison and progress output of the RouterOS upgrade."""

import json
import time
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from network_toolkit.api import routeros_upgrade
from network_toolkit.commands.routeros_upgrade import _ApplyDisplay
from network_toolkit.device_transfers import calculate_file_checksum

UP = {"status": "link-ok", "rate": "1Gbps", "full-duplex": True}
DOWN = {"status": "no-link"}


def test_port_changes_names_port_and_field() -> None:
    changes = routeros_upgrade.port_changes(
        {"ether3": UP, "ether4": UP}, {"ether3": DOWN, "ether4": UP}
    )

    assert changes == [
        'ether3 status "link-ok" -> "no-link"',
        'ether3 rate "1Gbps" -> not reported',
        "ether3 full-duplex true -> not reported",
    ]


def test_port_changes_skips_excluded_port() -> None:
    before = {"ether3": UP, "ether5": UP}
    after = {"ether3": UP, "ether5": DOWN}

    assert routeros_upgrade.port_changes(before, after, ["ether5"]) == []
    assert routeros_upgrade.port_changes(before, {"ether3": UP}, ["ether5"]) == [], (
        "an excluded port that is no longer reported is not judged"
    )
    assert routeros_upgrade.port_changes(before, after, ["ether3"]) == [
        'ether5 status "link-ok" -> "no-link"',
        'ether5 rate "1Gbps" -> not reported',
        "ether5 full-duplex true -> not reported",
    ]


def test_excluded_ports_groups_ports_by_device() -> None:
    assert routeros_upgrade.excluded_ports(
        ["switch2:ether5", "switch1:ether7", "switch1:ether2", "switch1:ether7"],
        ["switch1", "switch2"],
    ) == {"switch1": ["ether2", "ether7"], "switch2": ["ether5"]}


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("ether5", "must be written DEVICE:PORT"),
        ("switch1:", "must be written DEVICE:PORT"),
        ("switch9:ether5", "switch9, which is not in the group"),
    ],
)
def test_excluded_ports_rejects_unusable_value(value: str, message: str) -> None:
    with pytest.raises(routeros_upgrade.UpgradeError, match=message):
        routeros_upgrade.excluded_ports([value], ["switch1"])


def _recover_one_device(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    ports_after: dict[str, dict[str, Any]],
    excluded: dict[str, list[str]] | None,
) -> dict[str, Any]:
    now = time.time()
    before = {
        "identity": ["switch1", "arm64", "CRS326", "S1"],
        "boot": now - 3600,
        "boot_uncertainty": 0.1,
        "ports": {"ether3": UP, "ether5": UP},
    }
    after = {
        **before,
        "version": "7.25.2",
        "boot": now - 30,
        "packages": [{"name": "routeros", "version": "7.25.2"}],
        "routerboard": {"routerboard": "no"},
        "ports": ports_after,
    }
    session = MagicMock()
    session.return_value.__enter__.return_value.execute_command.return_value = ""
    monkeypatch.setattr(routeros_upgrade, "DeviceSession", session)
    monkeypatch.setattr(routeros_upgrade, "read_device", lambda _session: dict(after))
    record: dict[str, Any] = {
        "release": "7.25.2",
        "packages": {"switch1": {"routeros": {}}},
    }
    round_ = {
        "phase": "os",
        "members": ["switch1"],
        "target": now - 60,
        "job": "nwupgrade0123456789abcdefos",
        "before": {"switch1": before},
    }
    return routeros_upgrade.recover(
        MagicMock(), tmp_path / "upgrade.json", record, round_, 2, excluded=excluded
    )["switch1"]


def test_recover_passes_with_difference_on_excluded_port(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    result = _recover_one_device(
        monkeypatch,
        tmp_path,
        {"ether3": UP, "ether5": DOWN},
        {"switch1": ["ether5"]},
    )

    assert result["verdict"] == "pass"
    assert result["evidence"]["excluded_ports"] == ["ether5"]
    assert result["evidence"]["ports"]["ether5"] == DOWN


def test_recover_fails_with_difference_on_judged_port(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    result = _recover_one_device(
        monkeypatch,
        tmp_path,
        {"ether3": DOWN, "ether5": DOWN},
        {"switch1": ["ether5"]},
    )

    assert result["verdict"] == "fail"
    assert "ether3 status" in result["error"]
    assert "ether5" not in result["error"]
    assert result["evidence"]["excluded_ports"] == ["ether5"]


def test_progress_stops_for_device_after_its_final_result(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    progress = routeros_upgrade.UpgradeProgress
    display = _ApplyDisplay(
        "core",
        "7.25.2",
        {"switch1": "192.0.2.11", "switch2": "192.0.2.12"},
        tmp_path / "upgrade.json",
        has_intent=False,
    )
    for event in (
        progress("os_schedule", ("switch1", "switch2")),
        progress("os_schedule", device="switch2", status="checking"),
        progress(
            "os_schedule",
            device="switch1",
            status="error",
            detail="No reply before the cutoff.",
        ),
        # The worker run_group stopped waiting for reports after the cutoff.
        progress("os_schedule", device="switch1", status="checking"),
        progress("os_schedule", device="switch1", status="pass"),
        progress("os_schedule", device="switch2", status="pass"),
        progress("os_wait", ("switch1", "switch2")),
        # A worker of the previous phase reports after the phase changed.
        progress("os_schedule", device="switch1", status="fail", detail="late"),
        None,
    ):
        display.events.put(event)

    display.watch()

    lines = capsys.readouterr().err.splitlines()
    failures = [line for line in lines if " ERROR " in line or " FAIL " in line]
    assert any(
        "Registering and confirming RouterOS reboot" in line
        and line.endswith("1 error · 1 passed")
        for line in lines
    )
    assert len(failures) == 1
    assert "ERROR switch1  192.0.2.11" in failures[0]
    assert "No reply before the cutoff." in failures[0]
    assert display.devices == {}


def _write_plan(tmp_path: Path, **keys: Any) -> Path:
    package = tmp_path / "routeros-7.25.2-arm64.npk"
    package.write_bytes(b"npk")
    plan = {
        "release": "7.25.2",
        "devices": {
            "switch1": {
                "routeros": {
                    "path": package.name,
                    "sha256": calculate_file_checksum(package),
                }
            }
        },
        **keys,
    }
    path = tmp_path / "packages.json"
    path.write_text(json.dumps(plan))
    return path


@pytest.mark.parametrize("keys", [{}, {"boot_firmware": "skip"}])
def test_prepare_plan_refuses_missing_or_unknown_boot_firmware(
    tmp_path: Path, keys: dict[str, Any]
) -> None:
    with pytest.raises(
        routeros_upgrade.UpgradeError,
        match='"boot_firmware" to "upgrade" or "keep"',
    ):
        routeros_upgrade.prepare_plan(_write_plan(tmp_path, **keys), ["switch1"])


def test_stage_saves_boot_firmware_in_record(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        routeros_upgrade, "group_members", lambda _client, _group: ["switch1"]
    )
    monkeypatch.setattr(
        routeros_upgrade, "_endpoint", lambda _device, _port: ["192.0.2.11", 22]
    )
    monkeypatch.setattr(
        routeros_upgrade,
        "run_group",
        lambda names, _action: {name: {"verdict": "pass"} for name in names},
    )
    record_path = tmp_path / "upgrade.json"

    routeros_upgrade.stage(
        MagicMock(),
        "core",
        _write_plan(tmp_path, boot_firmware="keep"),
        record_path,
    )

    assert json.loads(record_path.read_text())["boot_firmware"] == "keep"


ROUTERBOARD = {
    "routerboard": "yes",
    "current-firmware": "7.12",
    "upgrade-firmware": "7.25.2",
}


def test_plan_routerboot_keeps_firmware_and_records_readings() -> None:
    result = routeros_upgrade._outcome(
        lambda _name: routeros_upgrade.plan_routerboot(
            {"boot_firmware": "keep"}, ROUTERBOARD
        ),
        "switch1",
    )

    assert result == {
        "verdict": "pass",
        "evidence": {
            "status": "kept by the plan",
            "current-firmware": "7.12",
            "upgrade-firmware": "7.25.2",
        },
    }


@pytest.mark.parametrize("record", [{}, {"boot_firmware": "upgrade"}])
def test_plan_routerboot_upgrades_when_record_says_upgrade_or_nothing(
    record: dict[str, Any],
) -> None:
    assert routeros_upgrade.plan_routerboot(record, ROUTERBOARD) == {
        "status": "needs-upgrade",
        "version": "7.25.2",
    }
