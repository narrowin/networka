"""Tests for Cisco platform operations."""

from unittest.mock import MagicMock

from network_toolkit.platforms.base import BackupResult
from network_toolkit.platforms.cisco_ios.operations import CiscoIOSOperations
from network_toolkit.platforms.cisco_iosxe.operations import CiscoIOSXEOperations


class TestCiscoIOSOperations:
    """Test Cisco IOS platform operations."""

    def setup_method(self) -> None:
        """Set up test fixtures."""
        self.mock_session = MagicMock()
        self.mock_session.device_name = "test_switch"
        self.mock_session.is_connected = False  # Expect disconnected for tests
        self.platform_ops = CiscoIOSOperations(self.mock_session)

    def test_platform_metadata(self) -> None:
        """Test platform metadata methods."""
        assert self.platform_ops.get_platform_name() == "Cisco IOS"

    def test_create_backup_success(self) -> None:
        """Test that backup creation works successfully."""
        # Mock device session
        self.mock_session.is_connected = True
        # Mock execute_command to return success for both backup command and file checks
        self.mock_session.execute_command.return_value = "config output"

        result = self.platform_ops.create_backup(["show running-config"])

        assert isinstance(result, BackupResult)
        assert result.success is True
        assert len(result.text_outputs) > 0
        # Verify the backup command was called (it will be called along with file checks)
        assert any(
            call[0][0] == "show running-config"
            for call in self.mock_session.execute_command.call_args_list
        )


class TestCiscoIOSXEOperations:
    """Test Cisco IOS-XE platform operations."""

    def setup_method(self) -> None:
        """Set up test fixtures."""
        self.mock_session = MagicMock()
        self.mock_session.device_name = "test_switch"
        self.mock_session.is_connected = False  # Expect disconnected for tests
        self.platform_ops = CiscoIOSXEOperations(self.mock_session)

    def test_platform_metadata(self) -> None:
        """Test platform metadata methods."""
        assert self.platform_ops.get_platform_name() == "Cisco IOS-XE"

    def test_create_backup_success(self) -> None:
        """Test that backup creation works successfully."""
        # Mock device session
        self.mock_session.is_connected = True
        # Mock execute_command to return success for both backup command and file checks
        self.mock_session.execute_command.return_value = "config output"

        result = self.platform_ops.create_backup(["show running-config"])

        assert isinstance(result, BackupResult)
        assert result.success is True
        assert len(result.text_outputs) > 0
        # Verify the backup command was called (it will be called along with file checks)
        assert any(
            call[0][0] == "show running-config"
            for call in self.mock_session.execute_command.call_args_list
        )
