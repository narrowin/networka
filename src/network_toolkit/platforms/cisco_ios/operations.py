# SPDX-License-Identifier: Apache-2.0
"""Cisco IOS platform operations implementation."""

from __future__ import annotations

import logging
from typing import ClassVar

from network_toolkit.common.filename_utils import normalize_command_output_filename
from network_toolkit.exceptions import DeviceConnectionError, DeviceExecutionError
from network_toolkit.platforms.base import BackupResult, PlatformOperations
from network_toolkit.platforms.registry import get_platform_info

logger = logging.getLogger(__name__)


class CiscoIOSOperations(PlatformOperations):
    """Cisco IOS specific operations implementation.

    Implements backup for Cisco IOS. Cisco IOS-XE subclasses this class and
    shares backup and the platform metadata.
    """

    device_type: ClassVar[str] = "cisco_ios"

    def create_backup(
        self,
        backup_sequence: list[str],
    ) -> BackupResult:
        """Create a Cisco device backup using platform-specific commands.

        Parameters
        ----------
        backup_sequence : list[str]
            List of Cisco commands to execute for backup

        Returns
        -------
        BackupResult
            Result containing text outputs, files to download, and status
        """
        # Delegate to config_backup with default sequence
        if not backup_sequence:
            backup_sequence = ["show running-config"]

        logger.info(
            f"Creating {self.get_platform_name()} backup on {self.session.device_name}"
        )
        return self.config_backup(backup_sequence)

    def config_backup(
        self,
        backup_sequence: list[str],
    ) -> BackupResult:
        """Create a Cisco configuration backup using platform-specific commands.

        This operation creates a text representation of the device configuration
        using show commands and checks for critical files to download.

        Parameters
        ----------
        backup_sequence : list[str]
            List of Cisco commands to execute for configuration backup

        Returns
        -------
        BackupResult
            Result containing text outputs, files to download, and status
        """
        if not self.session.is_connected:
            msg = "Device not connected"
            raise DeviceConnectionError(msg)

        # Use provided sequence or fall back to default config backup
        if not backup_sequence:
            backup_sequence = ["show running-config", "show startup-config"]

        logger.info(
            f"Creating {self.get_platform_name()} configuration backup on "
            f"{self.session.device_name}"
        )

        text_outputs: dict[str, str] = {}
        files_to_download: list[dict[str, str]] = []
        errors: list[str] = []

        try:
            # Execute configuration backup commands and capture output
            for cmd in backup_sequence:
                try:
                    logger.debug(f"Executing config backup command: {cmd}")
                    output = self.session.execute_command(cmd)
                    # Convert command to normalized filename
                    filename = normalize_command_output_filename(cmd)
                    text_outputs[filename] = output
                except DeviceExecutionError as e:
                    error_msg = f"Command '{cmd}' failed: {e}"
                    logger.error(error_msg)
                    errors.append(error_msg)

            # Check for critical Cisco files to download
            potential_files = [
                {"remote": "flash:/vlan.dat", "local_name": "vlan.dat"},
                {"remote": "flash:/config.text", "local_name": "config.text"},
                {
                    "remote": "flash:/private-config.text",
                    "local_name": "private-config.text",
                },
            ]

            for file_spec in potential_files:
                try:
                    # Check if file exists on device
                    check_output = self.session.execute_command(
                        f"dir {file_spec['remote']}"
                    )
                    if (
                        "Error" not in check_output
                        and "No such file" not in check_output
                        and "Invalid" not in check_output
                    ):
                        files_to_download.append(
                            {
                                "remote_file": file_spec["remote"],
                                "local_filename": file_spec["local_name"],
                            }
                        )
                        logger.debug(
                            f"Found file to download: {file_spec['local_name']}"
                        )
                except Exception as e:
                    # File might not exist or command might fail - that's okay
                    logger.debug(f"Could not check for {file_spec['remote']}: {e}")

            success = len(errors) == 0
            if success:
                logger.info(
                    f"OK {self.get_platform_name()} configuration backup commands "
                    "executed successfully"
                )
            else:
                logger.warning(
                    f"{self.get_platform_name()} configuration backup completed "
                    f"with {len(errors)} errors"
                )

            return BackupResult(
                success=success,
                text_outputs=text_outputs,
                files_to_download=files_to_download,
                errors=errors,
            )

        except DeviceExecutionError as e:
            logger.error(f"{self.get_platform_name()} configuration backup failed: {e}")
            raise

    @classmethod
    def get_platform_name(cls) -> str:
        """Get human-readable platform name."""
        platform_info = get_platform_info(cls.device_type)
        if platform_info is None:
            return cls.device_type
        return platform_info.display_name
