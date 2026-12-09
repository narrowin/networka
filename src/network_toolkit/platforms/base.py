# SPDX-License-Identifier: Apache-2.0
"""Base platform abstraction classes for network device operations."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from network_toolkit.device import DeviceSession


@dataclass
class BackupResult:
    """Result of a backup operation with platform-specific outputs.

    This class captures all outputs from a backup operation, including
    text command outputs and files that need to be downloaded.

    Attributes
    ----------
    success : bool
        Whether the backup operation completed successfully
    text_outputs : dict[str, str]
        Mapping of filename to text content for command outputs
        Example: {"show_running-config.txt": "...config content..."}
    files_to_download : list[dict[str, str]]
        List of file specifications for files to download from device
        Each dict should contain: {"remote_file": "path", "local_filename": "name"}
    errors : list[str]
        List of error messages encountered during backup
    """

    success: bool
    text_outputs: dict[str, str] = field(default_factory=dict)
    files_to_download: list[dict[str, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class PlatformOperations(ABC):
    """Abstract base class for platform-specific operations.

    Each platform must implement these methods to provide vendor-specific
    implementations of common network operations.
    """

    def __init__(self, session: DeviceSession) -> None:
        """Initialize platform operations with device session.

        Parameters
        ----------
        session : DeviceSession
            Active device session for executing commands
        """
        self.session = session

    @abstractmethod
    def create_backup(
        self,
        backup_sequence: list[str],
    ) -> BackupResult:
        """Create device backup using platform-specific commands.

        Parameters
        ----------
        backup_sequence : list[str]
            List of commands to execute for backup

        Returns
        -------
        BackupResult
            Result containing text outputs, files to download, and status
        """
        ...

    @abstractmethod
    def config_backup(
        self,
        backup_sequence: list[str],
    ) -> BackupResult:
        """Create device configuration backup using platform-specific commands.

        This operation creates a text representation of the device configuration.
        For text-only configuration exports.

        Parameters
        ----------
        backup_sequence : list[str]
            List of commands to execute for configuration backup

        Returns
        -------
        BackupResult
            Result containing text outputs, files to download, and status
        """
        ...

    @classmethod
    @abstractmethod
    def get_platform_name(cls) -> str:
        """Get human-readable platform name.

        Returns
        -------
        str
            Platform name (e.g., 'MikroTik RouterOS')
        """
        ...


class UnsupportedOperationError(Exception):
    """Raised when an operation is not supported by a platform."""

    def __init__(self, platform: str, operation: str) -> None:
        """Initialize with platform and operation details.

        Parameters
        ----------
        platform : str
            Platform name
        operation : str
            Operation that is not supported
        """
        self.platform = platform
        self.operation = operation
        super().__init__(
            f"Operation '{operation}' is not supported on platform '{platform}'"
        )
