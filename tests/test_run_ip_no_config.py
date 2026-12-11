"""Test create_minimal_config function for IP-based commands without config directory.

This tests the fix for: nw run --platform mikrotik_routeros 10.99.1.21 "/cmd" --interactive-auth
failing with FileNotFoundError when ~/.config/networka/ doesn't exist.

The fix adds create_minimal_config() which creates a minimal NetworkConfig without requiring
config files on the filesystem.
"""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from network_toolkit.cli import app
from network_toolkit.common.paths import default_output_root
from network_toolkit.config import NetworkConfig, create_minimal_config


class TestMinimalConfig:
    """Test the create_minimal_config function used for IP-only mode."""

    def test_create_minimal_config_returns_valid_config(self) -> None:
        """Test that create_minimal_config returns a valid NetworkConfig."""
        config = create_minimal_config()

        assert isinstance(config, NetworkConfig)
        assert config.general is not None
        assert config.devices is None
        assert config.device_groups is None

    def test_minimal_config_has_required_defaults(self) -> None:
        """Test that minimal config has required default settings."""
        config = create_minimal_config()

        # Should have default directories
        assert config.general.results_dir == str(default_output_root() / "results")
        assert config.general.backup_dir == str(default_output_root() / "backups")

        # Should have reasonable timeouts
        assert config.general.timeout == 30
        assert config.general.command_timeout == 60

    def test_minimal_config_works_without_filesystem(self) -> None:
        """Test that minimal config can be created without any config files."""
        # Create config without accessing filesystem
        config = create_minimal_config()

        # Should succeed without accessing filesystem
        assert config is not None
        assert hasattr(config, "general")

    def test_minimal_config_can_be_created_multiple_times(self) -> None:
        """Test that minimal config can be created multiple times independently."""
        config1 = create_minimal_config()
        config2 = create_minimal_config()

        # Should be separate instances
        assert config1 is not config2

        # But should have same defaults
        assert config1.general == config2.general


@patch("network_toolkit.device.DeviceSession")
def test_run_on_address_with_env_credentials_needs_no_config_dir(
    mock_device_session: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An address with --platform runs on NW_*_DEFAULT credentials alone."""
    session = MagicMock()
    session.execute_command.return_value = "name: lab-router"
    session.__enter__ = MagicMock(return_value=session)
    session.__exit__ = MagicMock(return_value=None)
    mock_device_session.return_value = session
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NW_CONFIG_DIR", raising=False)
    monkeypatch.setenv("NW_USER_DEFAULT", "admin")
    monkeypatch.setenv("NW_PASSWORD_DEFAULT", "secret")
    missing = tmp_path / "missing"
    monkeypatch.setattr("network_toolkit.config.DEFAULT_CONFIG_PATH", missing)
    monkeypatch.setattr(
        "network_toolkit.common.command_helpers.DEFAULT_CONFIG_PATH", missing
    )

    result = CliRunner().invoke(
        app,
        [
            "run",
            "192.0.2.10",
            "/system/identity/print",
            "--platform",
            "mikrotik_routeros",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Configuration directory not found" not in result.output
    session.execute_command.assert_called_once_with("/system/identity/print")
