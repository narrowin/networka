# SPDX-FileCopyrightText: 2025-present narrowin <info@narrowin.com>
#
# SPDX-License-Identifier: Apache-2.0
"""Pytest configuration and fixtures."""

from __future__ import annotations

import logging
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import yaml

from network_toolkit.config import NetworkConfig
from network_toolkit.device import DeviceSession
from network_toolkit.runtime import reset_runtime_settings


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(
    item: pytest.Item, nextitem: pytest.Item | None
) -> Iterator[None]:
    """Restore process-wide logging after each test.

    Every CLI invocation calls `setup_logging`, which replaces the root
    handlers and level; `--verbose` leaves DEBUG on. Without this, the next
    CLI test in the same worker prints config DEBUG lines into its output.
    """
    root = logging.getLogger()
    level, handlers = root.level, list(root.handlers)
    disabled = logging.root.manager.disable
    loggers = {
        name: (logger.level, logger.disabled)
        for name, logger in logging.root.manager.loggerDict.items()
        if isinstance(logger, logging.Logger)
    }
    yield
    for handler in root.handlers:
        if handler not in handlers:
            handler.close()
    root.handlers[:] = handlers
    root.setLevel(level)
    logging.disable(disabled)
    for name, logger in logging.root.manager.loggerDict.items():
        if isinstance(logger, logging.Logger):
            logger_level, logger.disabled = loggers.get(name, (logging.NOTSET, False))
            if logger.level != logger_level:
                logger.setLevel(logger_level)


@pytest.fixture(autouse=True)
def _isolate_home_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """Prevent tests from reading/writing the real user home directory."""
    home_dir = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home_dir))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home_dir / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home_dir / ".local" / "share"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(home_dir / ".cache"))
    # Stabilize Rich/Click output width so tables don't truncate test strings.
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("LINES", "50")


@pytest.fixture(autouse=True)
def _fresh_output_manager(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test with no output manager, as a new nw process does.

    A command run with --output-mode sets the manager for the whole process.
    Left in place, a raw-mode test silences the info lines of the next test.
    """
    monkeypatch.setattr("network_toolkit.common.output._output_manager", None)


@pytest.fixture
def temp_dir():
    """Create a temporary directory for test files."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        yield Path(tmp_dir)


@pytest.fixture
def sample_config_data(temp_dir: Path) -> dict[str, Any]:
    """Sample configuration data for testing."""
    return {
        "general": {
            "backup_dir": str(temp_dir / "backups"),
            "results_dir": str(temp_dir / "results"),
            "transport": "system",
            "port": 22,
            "timeout": 30,
            "connection_retries": 3,
            "retry_delay": 5,
            "verify_checksums": True,
            "command_timeout": 60,
            "enable_logging": True,
            "log_level": "INFO",
            "store_results": False,
            "results_format": "txt",
            "results_include_timestamp": True,
            "results_include_command": True,
        },
        "devices": {
            "test_device1": {
                "host": "192.168.1.10",
                "description": "Test Device 1",
                "device_type": "mikrotik_routeros",
                "model": "CRS328-24P-4S+",
                "platform": "mipsbe",
                "location": "Test Lab",
                "user": "admin",
                "password": "testpass",
                "tags": ["switch", "access", "lab"],
                "command_sequences": {
                    "health_check": [
                        "/system/health/print",
                        "/system/resource/print",
                    ]
                },
            },
            "test_device2": {
                "host": "192.168.1.20",
                "description": "Test Device 2",
                "user": "testuser",
                "password": "testpass2",
                "tags": ["router", "core"],
                "overrides": {
                    "timeout": 60,
                    "port": 2222,
                },
            },
            "test_device3": {
                "host": "192.168.1.30",
                "description": "Test Device 3",
                "user": "admin",
                "password": "testpass3",
                "tags": ["switch", "distribution"],
            },
        },
        "device_groups": {
            "all_switches": {
                "description": "All switch devices",
                "match_tags": ["switch"],
            },
            "lab_devices": {
                "description": "Lab devices",
                "members": ["test_device1", "test_device2"],
            },
            "core_network": {
                "description": "Core network devices",
                "members": ["test_device2"],
                "match_tags": ["core"],
            },
        },
    }


@pytest.fixture
def sample_config(sample_config_data: dict[str, Any]) -> NetworkConfig:
    """Create a NetworkConfig instance from sample data."""
    return NetworkConfig(**sample_config_data)


@pytest.fixture
def mock_config(sample_config: NetworkConfig) -> NetworkConfig:
    """Alias for sample_config to maintain compatibility with existing tests."""
    return sample_config


@pytest.fixture
def config_file(temp_dir: Path, sample_config_data: dict[str, Any]) -> Path:
    """Create a temporary modular config with config.yml and return its path.

    The loader now supports only modular directories or a direct path to
    config.yml. Tests expecting a "config file" should use the path to
    the created config.yml.
    """
    config_dir = temp_dir / "config"
    config_dir.mkdir(parents=True, exist_ok=True)

    # Create minimal modular structure; subdirs are optional for most tests
    (config_dir / "devices").mkdir(exist_ok=True)
    (config_dir / "groups").mkdir(exist_ok=True)
    (config_dir / "sequences").mkdir(exist_ok=True)

    config_path = config_dir / "config.yml"
    with config_path.open("w", encoding="utf-8") as f:
        yaml.dump(sample_config_data, f)
    return config_path


@pytest.fixture
def invalid_config_file(temp_dir: Path) -> Path:
    """Create an invalid config file for testing error handling."""
    config_path = temp_dir / "invalid_config.yml"
    with config_path.open("w") as f:
        f.write("invalid: yaml: content: [")
    return config_path


@pytest.fixture
def mock_scrapli_driver() -> MagicMock:
    """Mock Scrapli driver for testing."""
    driver = MagicMock()
    driver.open = MagicMock()
    driver.close = MagicMock()

    # Create a mock response with proper attributes
    mock_response = MagicMock()
    mock_response.result = "test output"
    mock_response.failed = False

    driver.send_command = MagicMock(return_value=mock_response)
    driver.send_commands = MagicMock(return_value=[mock_response])
    driver.channel = MagicMock()
    driver.channel.send_input = MagicMock()
    driver.channel.read_until_prompt = MagicMock()
    return driver


@pytest.fixture
def mock_device_session(
    sample_config: NetworkConfig, mock_scrapli_driver: MagicMock
) -> DeviceSession:
    """Mock DeviceSession for testing."""
    session = DeviceSession("test_device1", sample_config)
    # Access protected members for testing purposes
    session._transport = mock_scrapli_driver
    session._connected = True
    return session


@pytest.fixture
def mock_command_result() -> MagicMock:
    """Mock command result for testing."""
    result = MagicMock()
    result.result = "test output"
    result.failed = False
    result.channel_log = "test log"
    return result


@pytest.fixture(autouse=True)
def _reset_runtime_settings_fixture() -> Iterator[None]:
    reset_runtime_settings()
    yield
    reset_runtime_settings()


@pytest.fixture
def mock_failed_command_result() -> MagicMock:
    """Mock failed command result for testing."""
    result = MagicMock()
    result.result = "error output"
    result.failed = True
    result.channel_log = "error log"
    return result


@pytest.fixture
def firmware_file(temp_dir: Path) -> Path:
    """Create a mock firmware file."""
    firmware_path = temp_dir / "test_firmware.npk"
    firmware_path.write_bytes(b"mock firmware content")
    return firmware_path


@pytest.fixture
def backup_file(temp_dir: Path) -> Path:
    """Create a mock backup file."""
    backup_path = temp_dir / "test_backup.backup"
    backup_path.write_bytes(b"mock backup content")
    return backup_path


@pytest.fixture
def mock_paramiko_sftp() -> MagicMock:
    """Mock paramiko SFTP client."""
    sftp = MagicMock()
    sftp.put = MagicMock()
    sftp.get = MagicMock()
    sftp.stat = MagicMock()
    sftp.close = MagicMock()
    return sftp


@pytest.fixture
def mock_paramiko_ssh() -> MagicMock:
    """Mock paramiko SSH client."""
    ssh = MagicMock()
    ssh.connect = MagicMock()
    ssh.open_sftp = MagicMock()
    ssh.close = MagicMock()
    return ssh


# --- Config Directory Fixtures for Integration Tests ----------------------


@pytest.fixture(scope="session")
def test_config_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Create a temporary config directory structure for tests that need real config files.

    This fixture uses the existing 'nw config init' functions to ensure
    tests use the exact same config structure that real users get.
    """
    from network_toolkit.commands.config import (
        create_config_yml,
        create_example_groups,
        create_example_sequences,
    )

    config_root = tmp_path_factory.mktemp("test_config")

    # Create directory structure
    config_dir = config_root / "config"
    config_dir.mkdir()
    (config_dir / "devices").mkdir()
    (config_dir / "groups").mkdir()
    (config_dir / "sequences").mkdir()

    # Config, groups and sequences come from the init functions. `nw config
    # init` writes no devices, so the test devices are written here.
    create_config_yml(config_dir)
    (config_dir / "devices" / "devices.yml").write_text(
        """devices:
  router1:
    host: 192.168.1.1
    device_type: mikrotik_routeros
    platform: tile
    tags: [office, critical]
  switch1:
    host: 192.168.1.2
    device_type: cisco_iosxe
    platform: x86
    tags: [switch, access]
"""
    )
    create_example_groups(config_dir / "groups")
    create_example_sequences(config_dir / "sequences")

    return config_root


@pytest.fixture
def test_config_dir(test_config_root: Path) -> Path:
    """Get the config directory from the test config root."""
    return test_config_root / "config"


@pytest.fixture
def mock_repo_config(test_config_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Mock the repository config directory to point to test config.

    This fixture redirects code that looks for the real config/ directory
    to use our test config instead.
    """
    # Change working directory to the test config root so relative 'config' path works
    monkeypatch.chdir(test_config_dir.parent)
    return test_config_dir
