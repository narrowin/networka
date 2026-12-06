# SPDX-License-Identifier: Apache-2.0
"""MikroTik RouterOS platform operations implementation."""

from __future__ import annotations

import logging
import time
from pathlib import Path

from network_toolkit.api.routeros_upgrade import (
    BOOT_MARGIN,
    FILE,
    NS,
    PACKAGE_ARCHITECTURE,
    UPTIME,
    fields,
    ros_json,
)
from network_toolkit.common.filename_utils import normalize_command_output_filename
from network_toolkit.common.interactive_confirmation import ConfirmationPattern
from network_toolkit.exceptions import (
    DeviceConnectionError,
    DeviceExecutionError,
    NetworkToolkitError,
)
from network_toolkit.platforms.base import BackupResult, PlatformOperations
from network_toolkit.platforms.mikrotik_routeros.confirmation_patterns import (
    MIKROTIK_PACKAGE_DOWNGRADE,
    MIKROTIK_REBOOT,
    MIKROTIK_ROUTERBOARD_UPGRADE,
)
from network_toolkit.platforms.registry import get_platform_info
from network_toolkit.transport.recovery_logging import report_recovery_retries

logger = logging.getLogger(__name__)

# Seconds after the reboot command during which reconnect attempts start. An
# attempt started just before the deadline runs to its end, so the wait can
# exceed this by one connect (connection_retries SSH attempts and their delays).
RECOVERY_TIMEOUT = 600.0
# Seconds between SSH attempts while the device restarts.
RECOVERY_INTERVAL = 5.0


class MikroTikRouterOSOperations(PlatformOperations):
    """MikroTik RouterOS specific operations implementation."""

    def _check_package_file(self, local_firmware_path: Path) -> None:
        supported_extensions = self.get_supported_file_extensions()
        if local_firmware_path.suffix.lower() not in supported_extensions:
            expected_exts = ", ".join(supported_extensions)
            msg = f"Invalid firmware file for RouterOS. Expected {expected_exts}, got {local_firmware_path.suffix}"
            raise ValueError(msg)
        if not local_firmware_path.exists():
            msg = f"Firmware file not found: {local_firmware_path}"
            raise FileNotFoundError(msg)
        if not local_firmware_path.is_file():
            msg = f"Path is not a file: {local_firmware_path}"
            raise FileNotFoundError(msg)

    def _upload_package(
        self,
        local_firmware_path: Path,
        remote_filename: str | None,
        verify_upload: bool,
        verify_checksum: bool,
    ) -> tuple[str, str]:
        """Upload the NPK and return the package name and version RouterOS reads from it.

        The version comes from RouterOS's own reading of the uploaded file, not
        from the file name: a renamed file still reports what it installs, and
        a file RouterOS does not recognize stops the operation before the reboot.
        """
        remote_name = remote_filename or local_firmware_path.name
        if not FILE.fullmatch(remote_name):
            msg = f"Unsafe NPK filename: {remote_name}"
            raise ValueError(msg)
        logger.info("Uploading %s to %s", remote_name, self.session.device_name)
        if not self.session.upload_file(
            local_path=local_firmware_path,
            remote_filename=remote_filename,
            verify_upload=verify_upload,
            verify_checksum=verify_checksum,
        ):
            msg = f"Firmware file upload failed to {self.session.device_name}"
            raise DeviceExecutionError(
                msg, details={"reason": "Upload verification failed"}
            )
        row = ros_json(
            self.session, f'/file/print detail as-value where name="{remote_name}"'
        )
        if isinstance(row, list):
            row = row[0] if len(row) == 1 else None
        name = row.get("package-name") if isinstance(row, dict) else None
        version = row.get("package-version") if isinstance(row, dict) else None
        if not name or not version:
            msg = (
                f"RouterOS on {self.session.device_name} does not read {remote_name} "
                "as a package; the device was not rebooted"
            )
            raise DeviceExecutionError(msg, details={"file": row})
        built_for = row.get("package-architecture")
        if built_for:
            device = ros_json(self.session, "/system/resource/print as-value")
            runs = str(device.get("architecture-name") or "")
            runs = PACKAGE_ARCHITECTURE.get(runs, runs)
            if built_for != runs:
                msg = (
                    f"{remote_name} is built for {built_for}, but "
                    f"{self.session.device_name} runs {runs or 'unknown'}; "
                    "the device was not rebooted"
                )
                raise DeviceExecutionError(msg, details={"file": row})
        logger.info("RouterOS reads %s as %s %s", remote_name, name, version)
        return str(name), str(version)

    def _send_reboot(
        self, command: str, pattern: ConfirmationPattern, timeout: float
    ) -> str:
        """Send a prompted restart command and return its error text, if any.

        The device can drop SSH before the reply arrives, so an error here does
        not decide the outcome; the fresh-boot check does.
        """
        try:
            self.session.reboot(
                command=command,
                pattern=pattern,
                timeout=timeout,
                description=command,
            )
        except DeviceExecutionError as exc:
            logger.info(
                "%s on %s ended with: %s", command, self.session.device_name, exc
            )
            return str(exc)
        return ""

    def _wait_for_fresh_boot(self, sent: float, timeout: float, note: str) -> None:
        """Reconnect once the device runs a boot that started after `sent`."""
        session = self.session
        deadline = sent + timeout
        last = "no SSH session yet"

        def waiting(reason: str) -> None:
            logger.info("Waiting for SSH on %s: %s", session.device_name, reason)

        while time.time() < deadline:
            try:
                # Refused and timed-out attempts are expected while the device boots.
                with report_recovery_retries(waiting):
                    session.connect()
                uptime = int(session.execute_command(UPTIME).strip()) / NS
                if uptime <= time.time() - sent + BOOT_MARGIN:
                    return
                last = "the device still runs the boot from before the reboot"
            except (NetworkToolkitError, OSError, ValueError) as exc:
                last = str(exc)
            session.disconnect()
            time.sleep(max(0.0, min(RECOVERY_INTERVAL, deadline - time.time())))
        msg = (
            f"{session.device_name} did not return on a fresh boot within "
            f"{timeout:.0f} s: {last}"
        )
        if note:
            msg = f"{msg}; the restart command reported: {note}"
        raise DeviceExecutionError(msg)

    def _confirm_package(
        self, package: tuple[str, str], sent: float, timeout: float, note: str
    ) -> bool:
        """Wait for the fresh boot and confirm the package runs at the uploaded version."""
        name, wanted = package
        self._wait_for_fresh_boot(sent, timeout, note)
        # The NPK names the main package `system`; the running list calls it `routeros`.
        installed = "routeros" if name == "system" else name
        row = ros_json(
            self.session, f'/system/package/print as-value where name="{installed}"'
        )
        if isinstance(row, list):
            row = row[0] if len(row) == 1 else None
        running = str(row.get("version") or "") if isinstance(row, dict) else ""
        running = running.split()[0] if running.split() else "no version"
        if running != wanted:
            msg = (
                f"{self.session.device_name} runs {installed} {running} after the "
                f"reboot, not the uploaded {wanted}"
            )
            raise DeviceExecutionError(msg)
        logger.info("%s runs %s %s", self.session.device_name, installed, running)
        return True

    def firmware_upgrade(
        self,
        local_firmware_path: Path,
        remote_filename: str | None = None,
        verify_upload: bool = True,
        verify_checksum: bool = True,
        pre_reboot_delay: float = 3.0,
        confirmation_timeout: float = 10.0,
        recovery_timeout: float = RECOVERY_TIMEOUT,
    ) -> bool:
        """Upload a RouterOS package, reboot, and confirm the device runs it.

        Returns True only after the device accepted SSH on a fresh boot within
        `recovery_timeout` seconds and runs the uploaded package version.
        """
        if not self.session.is_connected:
            msg = "Device not connected"
            raise DeviceConnectionError(msg)
        self._check_package_file(local_firmware_path)

        try:
            package = self._upload_package(
                local_firmware_path, remote_filename, verify_upload, verify_checksum
            )
            logger.warning(
                "Rebooting %s in %ss to install %s %s",
                self.session.device_name,
                pre_reboot_delay,
                *package,
            )
            time.sleep(pre_reboot_delay)
            sent = time.time()
            note = self._send_reboot(
                "/system/reboot", MIKROTIK_REBOOT, confirmation_timeout
            )
            return self._confirm_package(package, sent, recovery_timeout, note)
        except (
            DeviceConnectionError,
            DeviceExecutionError,
            FileNotFoundError,
            ValueError,
        ):
            raise
        except Exception as e:
            msg = f"Firmware upgrade failed on {self.session.device_name}: {e}"
            raise DeviceExecutionError(msg, details={"error": str(e)}) from e

    def firmware_downgrade(
        self,
        local_firmware_path: Path,
        remote_filename: str | None = None,
        verify_upload: bool = True,
        verify_checksum: bool = True,
        confirmation_timeout: float = 10.0,
        recovery_timeout: float = RECOVERY_TIMEOUT,
    ) -> bool:
        """Upload an older RouterOS package, downgrade, and confirm the device runs it.

        Returns True only after the device accepted SSH on a fresh boot within
        `recovery_timeout` seconds and runs the uploaded package version.
        """
        if not self.session.is_connected:
            msg = "Device not connected"
            raise DeviceConnectionError(msg)
        self._check_package_file(local_firmware_path)

        try:
            package = self._upload_package(
                local_firmware_path, remote_filename, verify_upload, verify_checksum
            )
            logger.warning(
                "Downgrading %s to %s %s; the device reboots",
                self.session.device_name,
                *package,
            )
            sent = time.time()
            note = self._send_reboot(
                "/system/package/downgrade",
                MIKROTIK_PACKAGE_DOWNGRADE,
                confirmation_timeout,
            )
            return self._confirm_package(package, sent, recovery_timeout, note)
        except (
            DeviceConnectionError,
            DeviceExecutionError,
            FileNotFoundError,
            ValueError,
        ):
            raise
        except Exception as e:
            msg = f"Firmware downgrade failed on {self.session.device_name}: {e}"
            raise DeviceExecutionError(msg, details={"error": str(e)}) from e

    def bios_upgrade(
        self,
        pre_reboot_delay: float = 3.0,
        confirmation_timeout: float = 10.0,
        verify_before: bool = True,
        recovery_timeout: float = RECOVERY_TIMEOUT,
    ) -> bool:
        """Upgrade RouterBOOT, reboot, and confirm the new RouterBOOT runs.

        Returns True only after the device accepted SSH on a fresh boot within
        `recovery_timeout` seconds and RouterBOARD current-firmware equals
        upgrade-firmware.
        """
        if not self.session.is_connected:
            msg = "Device not connected"
            raise DeviceConnectionError(msg)

        try:
            if verify_before:
                try:
                    info = self.session.execute_command("/system/routerboard/print")
                    logger.debug(f"RouterBOARD status before upgrade: {info}")
                except DeviceExecutionError as e:
                    logger.warning(
                        f"Could not fetch RouterBOARD status (non-critical): {e}"
                    )

            try:
                self.session.send_prompted(
                    command="/system/routerboard/upgrade",
                    pattern=MIKROTIK_ROUTERBOARD_UPGRADE,
                    timeout=confirmation_timeout,
                    description="RouterBOARD upgrade",
                )
            except Exception as e:
                error_msg = f"RouterBOARD upgrade failed: {e}"
                raise DeviceExecutionError(error_msg) from e

            logger.warning(
                "Rebooting %s in %ss to apply the RouterBOOT upgrade",
                self.session.device_name,
                pre_reboot_delay,
            )
            time.sleep(pre_reboot_delay)
            sent = time.time()
            note = self._send_reboot(
                "/system/reboot", MIKROTIK_REBOOT, confirmation_timeout
            )
            self._wait_for_fresh_boot(sent, recovery_timeout, note)
            board = fields(self.session.execute_command("/system/routerboard/print"))
            current = board.get("current-firmware")
            wanted = board.get("upgrade-firmware")
            if not current or current != wanted:
                msg = (
                    f"{self.session.device_name} runs RouterBOOT {current or 'unknown'} "
                    f"after the reboot, not {wanted or 'unknown'}"
                )
                raise DeviceExecutionError(msg)
            logger.info("%s runs RouterBOOT %s", self.session.device_name, current)
            return True
        except DeviceConnectionError, DeviceExecutionError:
            raise
        except Exception as e:
            msg = f"RouterBOARD upgrade failed on {self.session.device_name}: {e}"
            raise DeviceExecutionError(msg, details={"error": str(e)}) from e

    def create_backup(
        self,
        backup_sequence: list[str],
    ) -> BackupResult:
        """Create RouterOS device backup using platform-specific commands.

        Creates a binary system backup and exports configuration.

        Parameters
        ----------
        backup_sequence : list[str]
            List of RouterOS commands to execute for backup

        Returns
        -------
        BackupResult
            Structured backup results with text outputs and files to download
        """
        if not self.session.is_connected:
            msg = "Device not connected"
            raise DeviceConnectionError(msg)

        # Use provided sequence or fall back to default RouterOS backup sequence
        if not backup_sequence:
            backup_sequence = [
                "/system/backup/save name=nw-backup",
                "/export file=nw-export",
            ]

        logger.info(f"Creating RouterOS backup on {self.session.device_name}")

        text_outputs: dict[str, str] = {}
        errors: list[str] = []
        files_to_download: list[dict[str, str]] = []

        try:
            # Execute backup commands and capture outputs
            for cmd in backup_sequence:
                logger.debug(f"Executing backup command: {cmd}")
                result = self.session.execute_command(cmd)
                # Store text output with normalized filename
                filename = normalize_command_output_filename(cmd)
                text_outputs[filename] = result

            # Specify files to download
            files_to_download.extend(
                [
                    {
                        "remote_file": "nw-backup.backup",
                        "local_filename": "nw-backup.backup",
                    },
                    {"remote_file": "nw-export.rsc", "local_filename": "nw-export.rsc"},
                ]
            )

            logger.info("OK RouterOS backup commands executed successfully")
            return BackupResult(
                success=True,
                text_outputs=text_outputs,
                files_to_download=files_to_download,
                errors=errors,
            )

        except DeviceExecutionError as e:
            errors.append(f"RouterOS backup failed: {e}")
            logger.error(errors[0])
            return BackupResult(
                success=False,
                text_outputs=text_outputs,
                files_to_download=[],
                errors=errors,
            )

    def config_backup(
        self,
        backup_sequence: list[str],
    ) -> BackupResult:
        """Create RouterOS configuration backup using platform-specific commands.

        This operation creates a text representation of the RouterOS configuration
        using export commands and captures command outputs.

        Parameters
        ----------
        backup_sequence : list[str]
            List of RouterOS commands to execute for configuration backup

        Returns
        -------
        BackupResult
            Structured backup results with text outputs and files to download
        """
        if not self.session.is_connected:
            msg = "Device not connected"
            raise DeviceConnectionError(msg)

        # Use provided sequence or fall back to default config export
        if not backup_sequence:
            backup_sequence = ["/export file=nw-export"]

        logger.info(
            f"Creating RouterOS configuration backup on {self.session.device_name}"
        )

        text_outputs: dict[str, str] = {}
        errors: list[str] = []
        files_to_download: list[dict[str, str]] = []

        try:
            # Execute configuration backup commands and capture outputs
            for cmd in backup_sequence:
                logger.debug(f"Executing config backup command: {cmd}")
                result = self.session.execute_command(cmd)
                # Store text output with normalized filename
                filename = normalize_command_output_filename(cmd)
                text_outputs[filename] = result

            # Specify the exported config file to download
            files_to_download.append(
                {"remote_file": "nw-export.rsc", "local_filename": "nw-export.rsc"}
            )

            logger.info(
                "OK RouterOS configuration backup commands executed successfully"
            )
            return BackupResult(
                success=True,
                text_outputs=text_outputs,
                files_to_download=files_to_download,
                errors=errors,
            )

        except DeviceExecutionError as e:
            errors.append(f"RouterOS configuration backup failed: {e}")
            logger.error(errors[0])
            return BackupResult(
                success=False,
                text_outputs=text_outputs,
                files_to_download=[],
                errors=errors,
            )

    @classmethod
    def get_supported_file_extensions(cls) -> list[str]:
        """Get list of supported firmware file extensions for RouterOS."""
        platform_info = get_platform_info("mikrotik_routeros")
        if platform_info is None:
            return []
        return platform_info.firmware_extensions.copy()

    @classmethod
    def get_platform_name(cls) -> str:
        """Get human-readable platform name."""
        platform_info = get_platform_info("mikrotik_routeros")
        if platform_info is None:
            return "MikroTik RouterOS"
        return platform_info.display_name
