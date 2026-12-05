"""Tests for the Explorer inventory sync (`nw sync explorer`)."""

from __future__ import annotations

import http.client
import os
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from network_toolkit.cli import app
from network_toolkit.commands import sync_explorer
from network_toolkit.config import load_config
from network_toolkit.exceptions import ConfigurationError
from network_toolkit.inventory import explorer
from network_toolkit.inventory.explorer import (
    ExplorerData,
    ExplorerInventory,
    compile_explorer_inventory,
)

NETWORKS = [{"id": 1, "name": "default"}, {"id": 2, "name": "Lab New Design"}]


def row(
    row_id: int,
    name: str,
    host: str,
    *,
    network: int = 1,
    platform: str = "mikrotik_routeros",
    protocol: str = "ssh",
    port: int | None = 22,
) -> dict[str, Any]:
    return {
        "id": row_id,
        "name": name,
        "host": host,
        "port": port,
        "platform": platform,
        "protocol": protocol,
        "explorer_network_id": network,
    }


def compile_rows(
    rows: list[dict[str, Any]],
    *,
    selected: list[str | int] | None = None,
    platform_map: dict[str, str] | None = None,
) -> ExplorerInventory:
    return compile_explorer_inventory(
        NETWORKS,
        rows,
        selected=selected or [],
        platform_map=platform_map or {},
    )


# Compile function


def test_names_become_ascii() -> None:
    inventory = compile_rows(
        [
            row(1, "SW_Bärenplatz", "192.0.2.1"),
            row(2, "GR_Café_Süd", "192.0.2.2"),
            row(3, "Depot Nord 1", "192.0.2.3"),
        ]
    )

    assert inventory.devices["SW_Baerenplatz"]["description"] == "SW_Bärenplatz"
    assert inventory.devices["GR_Cafe_Sued"]["description"] == "GR_Café_Süd"
    assert inventory.devices["Depot_Nord_1"]["description"] == "Depot Nord 1"
    assert inventory.renamed == 3


def test_duplicate_names_get_the_id() -> None:
    inventory = compile_rows(
        [row(4, "Depot", "192.0.2.4"), row(9, "Depot", "192.0.2.9")]
    )

    assert list(inventory.devices) == ["Depot_4", "Depot_9"]


def test_rows_that_cannot_be_used_are_skipped() -> None:
    inventory = compile_rows(
        [
            row(1, "edge-1", "192.0.2.1"),
            row(2, "edge-2", "192.0.2.2", protocol="snmp"),
            row(3, "edge-3", "192.0.2.3", platform="autodetect"),
        ]
    )

    assert list(inventory.devices) == ["edge-1"]
    assert inventory.skipped == {"protocol snmp": 1, "platform autodetect": 1}


def test_platform_map_applies() -> None:
    inventory = compile_rows(
        [
            row(1, "core-1", "192.0.2.1", platform="cisco_ios"),
            row(2, "access-1", "192.0.2.2", platform="hirschmann_hios"),
        ],
        platform_map={"cisco_ios": "cisco_iosxe"},
    )

    assert inventory.devices["core-1"]["device_type"] == "cisco_iosxe"
    assert inventory.devices["access-1"]["device_type"] == "hirschmann_hios"


@pytest.mark.parametrize("selected", [["Lab New Design"], [2]])
def test_networks_are_selected_by_name_and_by_id(selected: list[str | int]) -> None:
    inventory = compile_rows(
        [row(1, "edge-1", "192.0.2.1"), row(2, "lab-1", "192.0.2.2", network=2)],
        selected=selected,
    )

    assert list(inventory.devices) == ["lab-1"]


def test_unknown_network_is_an_error() -> None:
    with pytest.raises(ConfigurationError, match=r"default \(1\)"):
        compile_rows([row(1, "edge-1", "192.0.2.1")], selected=["nope"])


def test_one_group_per_network() -> None:
    inventory = compile_rows(
        [
            row(1, "edge-2", "192.0.2.2"),
            row(2, "edge-1", "192.0.2.1"),
            row(3, "lab-1", "192.0.2.3", network=2),
        ]
    )

    assert inventory.groups == {
        "explorer_Lab_New_Design": {
            "description": "Explorer network Lab New Design",
            "members": ["lab-1"],
            "credentials": {},
        },
        "explorer_default": {
            "description": "Explorer network default",
            "members": ["edge-1", "edge-2"],
            "credentials": {},
        },
    }


def test_network_labels_that_still_collide_are_an_error() -> None:
    networks = [
        {"id": 1, "name": "a b"},
        {"id": 2, "name": "a_b"},
        {"id": 3, "name": "a_b_1"},
    ]
    rows = [row(n, f"sw-{n}", f"192.0.2.{n}", network=n) for n in (1, 2, 3)]

    with pytest.raises(ConfigurationError, match="a_b_1"):
        compile_explorer_inventory(networks, rows, selected=[], platform_map={})


# Command

runner = CliRunner()

ROWS = [
    row(1, "edge-1", "192.0.2.1"),
    row(2, "Depot Nord", "192.0.2.2"),
    row(3, "lab-1", "192.0.2.3", network=2),
]


def make_config(tmp_path: Path, url: str = "https://explorer.invalid") -> Path:
    (tmp_path / "config.yml").write_text(
        yaml.safe_dump({"inventory": {"explorer": {"url": url}}}), encoding="utf-8"
    )
    return tmp_path


def fake_reader(
    monkeypatch: pytest.MonkeyPatch, rows: list[dict[str, Any]]
) -> list[str]:
    calls: list[str] = []

    def read(settings: Any, *, user: str, password: str) -> ExplorerData:
        calls.append(settings.url)
        return ExplorerData(networks=NETWORKS, login_devices=rows)

    monkeypatch.setattr(sync_explorer.explorer, "read_explorer", read)
    return calls


@pytest.fixture(autouse=True)
def _no_outside_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a developer's shell variables and a `.env` in the cwd out of the tests."""
    monkeypatch.chdir(tmp_path)
    for name in list(os.environ):
        if name.startswith("NW_"):
            monkeypatch.delenv(name)


@pytest.fixture
def credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NW_EXPLORER_USER", "reader")
    monkeypatch.setenv("NW_EXPLORER_PASSWORD", "not-a-secret")


@pytest.mark.usefixtures("credentials")
def test_run_writes_both_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config_dir = make_config(tmp_path)
    fake_reader(monkeypatch, ROWS)

    result = runner.invoke(app, ["sync", "explorer", "--config", str(config_dir)])

    assert result.exit_code == 0, result.output
    devices_file = config_dir / "devices" / "explorer.yml"
    groups_file = config_dir / "groups" / "explorer.yml"
    for path in (devices_file, groups_file):
        first_line = path.read_text(encoding="utf-8").splitlines()[0]
        assert first_line == sync_explorer.HEADER
    devices = yaml.safe_load(devices_file.read_text(encoding="utf-8"))["devices"]
    groups = yaml.safe_load(groups_file.read_text(encoding="utf-8"))["groups"]
    assert sorted(devices) == ["Depot_Nord", "edge-1", "lab-1"]
    assert sorted(groups) == ["explorer_Lab_New_Design", "explorer_default"]
    config = load_config(config_dir)
    assert sorted(config.devices or {}) == sorted(devices)
    monkeypatch.setenv("NW_USER_EXPLORER_DEFAULT", "group-user")
    monkeypatch.setenv("NW_PASSWORD_EXPLORER_DEFAULT", "group-password")
    assert config.get_group_credentials("edge-1") == ("group-user", "group-password")


@pytest.mark.usefixtures("credentials")
def test_dry_run_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_dir = make_config(tmp_path)
    fake_reader(monkeypatch, ROWS)

    result = runner.invoke(
        app, ["sync", "explorer", "--config", str(config_dir), "--dry-run"]
    )

    assert result.exit_code == 0, result.output
    assert "[DRY RUN] No changes written" in result.output
    assert not (config_dir / "devices" / "explorer.yml").exists()
    assert not (config_dir / "groups" / "explorer.yml").exists()


def test_missing_password(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config_dir = make_config(tmp_path)
    monkeypatch.setenv("NW_EXPLORER_USER", "reader")
    monkeypatch.delenv("NW_EXPLORER_PASSWORD", raising=False)
    calls = fake_reader(monkeypatch, ROWS)

    result = runner.invoke(app, ["sync", "explorer", "--config", str(config_dir)])

    assert result.exit_code == 1
    assert "NW_EXPLORER_USER" in result.output
    assert "NW_EXPLORER_PASSWORD" in result.output
    assert calls == []


@pytest.mark.usefixtures("credentials")
def test_hand_written_devices_file_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_dir = make_config(tmp_path)
    devices_file = config_dir / "devices" / "explorer.yml"
    devices_file.parent.mkdir()
    original = "devices:\n  my-router:\n    host: 192.0.2.50\n"
    devices_file.write_text(original, encoding="utf-8")
    fake_reader(monkeypatch, ROWS)

    result = runner.invoke(app, ["sync", "explorer", "--config", str(config_dir)])

    assert result.exit_code == 1
    assert "was not written by 'nw sync explorer'" in result.output
    assert devices_file.read_text(encoding="utf-8") == original


@pytest.mark.usefixtures("credentials")
def test_no_devices(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config_dir = make_config(tmp_path)
    fake_reader(monkeypatch, [])

    result = runner.invoke(app, ["sync", "explorer", "--config", str(config_dir)])

    assert result.exit_code == 1
    assert "Nothing written" in result.output
    assert not (config_dir / "devices" / "explorer.yml").exists()
    assert not (config_dir / "groups" / "explorer.yml").exists()


@pytest.mark.usefixtures("credentials")
def test_http_url_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config_dir = make_config(tmp_path, url="http://explorer.invalid")
    fake_reader(monkeypatch, ROWS)

    result = runner.invoke(app, ["sync", "explorer", "--config", str(config_dir)])

    assert result.exit_code == 1
    assert "must start with https://" in result.output


@pytest.mark.usefixtures("credentials")
@pytest.mark.parametrize(
    "failure",
    [
        OSError("connection reset"),
        http.client.RemoteDisconnected("closed without response"),
        UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
    ],
)
def test_broken_answer_is_a_clean_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    config_dir = make_config(tmp_path)

    class BrokenOpener:
        def open(self, request: Any, timeout: int) -> Any:
            raise failure

    monkeypatch.setattr(explorer, "_opener", lambda _settings: BrokenOpener())

    result = runner.invoke(app, ["sync", "explorer", "--config", str(config_dir)])

    assert result.exit_code == 1
    assert "Error: Cannot reach Explorer at https://explorer.invalid" in result.output
    assert "Traceback" not in result.output


@pytest.mark.usefixtures("credentials")
def test_missing_ca_file_is_a_clean_error(tmp_path: Path) -> None:
    (tmp_path / "config.yml").write_text(
        yaml.safe_dump(
            {
                "inventory": {
                    "explorer": {"url": "https://explorer.invalid", "ca_file": "no.pem"}
                }
            }
        ),
        encoding="utf-8",
    )

    result = runner.invoke(app, ["sync", "explorer", "--config", str(tmp_path)])

    assert result.exit_code == 1
    assert "Error: Cannot read inventory.explorer.ca_file" in result.output


@pytest.mark.usefixtures("credentials")
def test_write_failure_keeps_both_old_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_dir = make_config(tmp_path)
    fake_reader(monkeypatch, ROWS)
    assert runner.invoke(app, ["sync", "explorer", "--config", str(config_dir)])
    devices_file = config_dir / "devices" / "explorer.yml"
    before = devices_file.read_text(encoding="utf-8")
    fake_reader(monkeypatch, [row(9, "new-1", "192.0.2.9")])
    groups_dir = config_dir / "groups"
    groups_dir.chmod(0o500)
    try:
        result = runner.invoke(app, ["sync", "explorer", "--config", str(config_dir)])
    finally:
        groups_dir.chmod(0o700)

    assert result.exit_code == 1
    assert "Error: Cannot read or write the inventory files" in result.output
    assert devices_file.read_text(encoding="utf-8") == before
    assert not list(config_dir.rglob("*.tmp"))


def test_missing_config_file_path_is_reported_once(tmp_path: Path) -> None:
    missing = tmp_path / "nope" / "config.yml"

    result = runner.invoke(app, ["sync", "explorer", "--config", str(missing)])

    assert result.exit_code == 1
    assert f"Configuration file not found: {missing}." in result.output
