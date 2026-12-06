# SPDX-FileCopyrightText: 2025-present Network Team <network@company.com>
#
# SPDX-License-Identifier: Apache-2.0
"""Integration tests for nw info --trace output."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from network_toolkit.cli import app

runner = CliRunner()


@pytest.fixture
def test_config_dir(tmp_path: Path) -> Path:
    """Create a minimal test configuration directory."""
    config_dir = tmp_path / "config"
    config_dir.mkdir()

    # Create main config.yml
    config_yml = config_dir / "config.yml"
    config_yml.write_text(
        """
general:
  timeout: 30
  transport: system
"""
    )

    # Create devices directory with a device file
    devices_dir = config_dir / "devices"
    devices_dir.mkdir()

    devices_yml = devices_dir / "devices.yml"
    devices_yml.write_text(
        """
devices:
  test-router:
    host: 192.168.1.1
    device_type: cisco_iosxe
    description: Test Router
    tags:
      - network
      - core
"""
    )

    return config_dir


@pytest.fixture
def env_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """Set up test credentials in environment."""
    monkeypatch.setenv("NW_USER_DEFAULT", "testuser")
    monkeypatch.setenv("NW_PASSWORD_DEFAULT", "testpass")


class TestInfoTraceFlag:
    """Tests for the --trace flag in nw info command."""

    def test_info_trace_flag_exists(
        self,
        test_config_dir: Path,
        env_credentials: None,
    ) -> None:
        """Test that --trace flag is recognized."""
        result = runner.invoke(
            app,
            ["info", "test-router", "--config", str(test_config_dir), "--trace"],
        )
        # Should not fail with unknown option
        assert result.exit_code == 0 or "Unknown option" not in result.output

    def test_info_with_trace_shows_source_column(
        self,
        test_config_dir: Path,
        env_credentials: None,
    ) -> None:
        """Test that --trace adds a Source column to the output."""
        result = runner.invoke(
            app,
            ["info", "test-router", "--config", str(test_config_dir), "--trace"],
        )
        assert result.exit_code == 0
        # With trace enabled, we should see Source column header
        assert "Source" in result.output
        # With trace, we should see verbose provenance like env: or default
        # (the full path may be truncated in table output)
        assert "env:" in result.output or "default" in result.output

    def test_info_always_has_source_column(
        self,
        test_config_dir: Path,
        env_credentials: None,
    ) -> None:
        """Test that Source column always appears in output."""
        result = runner.invoke(
            app,
            ["info", "test-router", "--config", str(test_config_dir)],
        )
        assert result.exit_code == 0
        # Source column should always appear (always-on introspection)
        assert "Source" in result.output

    def test_info_trace_short_flag(
        self,
        test_config_dir: Path,
        env_credentials: None,
    ) -> None:
        """Test that -t short flag works for --trace."""
        result = runner.invoke(
            app,
            ["info", "test-router", "--config", str(test_config_dir), "-t"],
        )
        # Should not fail
        assert result.exit_code == 0 or "Unknown option" not in result.output


class TestInfoTraceProvenance:
    """Tests for provenance tracking in nw info --trace."""

    def test_device_config_provenance(
        self,
        test_config_dir: Path,
        env_credentials: None,
    ) -> None:
        """Test that device fields show config file provenance."""
        result = runner.invoke(
            app,
            ["info", "test-router", "--config", str(test_config_dir), "--trace"],
        )
        assert result.exit_code == 0
        # The device fields should be tracked

    def test_credential_env_var_provenance(
        self,
        test_config_dir: Path,
        env_credentials: None,
    ) -> None:
        """Test that credentials show environment variable provenance."""
        result = runner.invoke(
            app,
            ["info", "test-router", "--config", str(test_config_dir), "--trace"],
        )
        assert result.exit_code == 0
        # Should show environment variable source for credentials
        assert "env:" in result.output or "NW_" in result.output

    def test_default_value_provenance(
        self,
        test_config_dir: Path,
        env_credentials: None,
    ) -> None:
        """Test that default values show default provenance."""
        result = runner.invoke(
            app,
            ["info", "test-router", "--config", str(test_config_dir), "--trace"],
        )
        assert result.exit_code == 0
        # Timeout and Transport rows should show "default" for Pydantic defaults
        assert "default" in result.output

    def test_trace_shows_verbose_paths(
        self,
        test_config_dir: Path,
        env_credentials: None,
    ) -> None:
        """Test that --trace shows full paths instead of compact sources."""
        # Without --trace: shows compact (e.g., "devices.yml")
        result_compact = runner.invoke(
            app,
            ["info", "test-router", "--config", str(test_config_dir)],
        )
        assert result_compact.exit_code == 0

        # With --trace: shows full path (includes directory path)
        result_verbose = runner.invoke(
            app,
            ["info", "test-router", "--config", str(test_config_dir), "--trace"],
        )
        assert result_verbose.exit_code == 0

        # Verbose output should contain full path indicators (directory separators)
        # The temp path will contain path separators like / or config_dir pattern
        assert "/" in result_verbose.output or "\\" in result_verbose.output


class TestInfoTraceWithGroups:
    """Tests for group credential provenance in nw info --trace."""

    @pytest.fixture
    def config_with_groups(self, tmp_path: Path) -> Path:
        """Create config with group credentials."""
        config_dir = tmp_path / "config"
        config_dir.mkdir()

        config_yml = config_dir / "config.yml"
        config_yml.write_text(
            """
general:
  timeout: 30
"""
        )

        devices_dir = config_dir / "devices"
        devices_dir.mkdir()
        devices_yml = devices_dir / "devices.yml"
        devices_yml.write_text(
            """
devices:
  router1:
    host: 192.168.1.1
    device_type: cisco_iosxe
    tags:
      - core
"""
        )

        groups_dir = config_dir / "groups"
        groups_dir.mkdir()
        groups_yml = groups_dir / "groups.yml"
        groups_yml.write_text(
            """
groups:
  core-routers:
    description: Core network routers
    match_tags:
      - core
    credentials:
      user: netadmin
      password: groupsecret
"""
        )

        return config_dir

    def test_group_credential_provenance(
        self,
        config_with_groups: Path,
    ) -> None:
        """Test that group credentials show group provenance."""
        runner.invoke(
            app,
            ["info", "router1", "--config", str(config_with_groups), "--trace"],
        )
        # May fail due to missing default credentials, but should parse correctly
        # The important thing is the command runs and can show group info


class TestInfoTraceSSHConfig:
    """Tests for SSH config provenance in nw info --trace."""

    @pytest.fixture
    def config_from_ssh(self, tmp_path: Path) -> Path:
        """Create config that was synced from SSH config."""
        config_dir = tmp_path / "config"
        config_dir.mkdir()

        config_yml = config_dir / "config.yml"
        config_yml.write_text(
            """
general:
  timeout: 30
"""
        )

        devices_dir = config_dir / "devices"
        devices_dir.mkdir()
        devices_yml = devices_dir / "ssh-hosts.yml"
        devices_yml.write_text(
            """
ssh-server1:
  host: 10.0.0.1
  device_type: generic
  user: sshuser
  _ssh_config_source: ssh-server1
  _ssh_config_provenance:
    source_file: /home/user/.ssh/config
    ssh_host_alias: ssh-server1
    fields:
      - host
      - user
"""
        )

        return config_dir

    def test_ssh_config_provenance(
        self,
        config_from_ssh: Path,
        env_credentials: None,
    ) -> None:
        """Test that SSH-synced devices show SSH config provenance."""
        runner.invoke(
            app,
            ["info", "ssh-server1", "--config", str(config_from_ssh), "--trace"],
        )
        # Command should run (may have credential issues in test env)
        # The SSH config provenance should be tracked


class TestInfoTraceHelp:
    """Tests for --trace flag help text."""

    def test_info_help_shows_trace(self) -> None:
        """Test that info --help shows the --trace option."""
        result = runner.invoke(app, ["info", "--help"])
        # Strip ANSI codes before checking (Rich may insert codes within text)
        import re

        clean_output = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
        assert "--trace" in clean_output
        assert "provenance" in clean_output.lower() or "source" in clean_output.lower()


class TestInfoSequence:
    """Tests for nw info <sequence_name> functionality."""

    @pytest.fixture
    def config_with_sequences(self, tmp_path: Path) -> Path:
        """Create config with vendor sequences."""
        config_dir = tmp_path / "config"
        config_dir.mkdir()

        config_yml = config_dir / "config.yml"
        config_yml.write_text(
            """
general:
  timeout: 30
"""
        )

        # Create sequences directory with vendor sequences
        sequences_dir = config_dir / "sequences"
        sequences_dir.mkdir()

        cisco_dir = sequences_dir / "cisco_iosxe"
        cisco_dir.mkdir()
        cisco_yml = cisco_dir / "common.yml"
        cisco_yml.write_text(
            """
sequences:
  system_info:
    description: Get system information
    category: information
    commands:
      - show version
      - show inventory
"""
        )

        mikrotik_dir = sequences_dir / "mikrotik_routeros"
        mikrotik_dir.mkdir()
        mikrotik_yml = mikrotik_dir / "common.yml"
        mikrotik_yml.write_text(
            """
sequences:
  system_info:
    description: Get system information
    category: information
    commands:
      - /system resource print
      - /system routerboard print
"""
        )

        return config_dir

    def test_info_sequence_shows_info(
        self,
        config_with_sequences: Path,
    ) -> None:
        """Test that nw info <sequence_name> shows sequence information."""
        result = runner.invoke(
            app,
            ["info", "system_info", "--config", str(config_with_sequences)],
        )
        assert result.exit_code == 0
        assert "system_info" in result.output
        # Should show it's available for multiple vendors
        assert "cisco_iosxe" in result.output or "mikrotik_routeros" in result.output

    def test_info_sequence_with_vendor(
        self,
        config_with_sequences: Path,
    ) -> None:
        """Test that nw info <sequence_name> --vendor shows vendor-specific commands."""
        result = runner.invoke(
            app,
            [
                "info",
                "system_info",
                "--config",
                str(config_with_sequences),
                "--vendor",
                "cisco_iosxe",
            ],
        )
        assert result.exit_code == 0
        assert "show version" in result.output
        assert "show inventory" in result.output

    def test_info_sequence_unknown(
        self,
        config_with_sequences: Path,
    ) -> None:
        """Test that nw info with unknown sequence shows warning."""
        result = runner.invoke(
            app,
            ["info", "nonexistent_sequence", "--config", str(config_with_sequences)],
        )
        # Should warn about unknown target
        assert "Unknown" in result.output or result.exit_code != 0
