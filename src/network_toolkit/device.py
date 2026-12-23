# SPDX-FileCopyrightText: 2025-present narrowin <info@narrowin.com>
#
# SPDX-License-Identifier: Apache-2.0
"""Device session management for network devices."""

from __future__ import annotations

import logging
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

import paramiko
from scrapli.exceptions import ScrapliException

from network_toolkit.device_transfers import calculate_file_checksum, verify_file_upload
from network_toolkit.exceptions import (
    DeviceAuthError,
    DeviceConnectionError,
    DeviceExecutionError,
    FileTransferError,
)
from network_toolkit.transport.cancellation import current_cancel
from network_toolkit.transport.recovery_logging import report_ssh_retry
from network_toolkit.transport.scrapli_sync import ScrapliSyncTransport
from network_toolkit.transport.sftp import open_sftp

if TYPE_CHECKING:
    from collections.abc import Iterator
    from types import TracebackType

    from network_toolkit.common.interactive_confirmation import ConfirmationPattern
    from network_toolkit.config import NetworkConfig
    from network_toolkit.transport.interfaces import Transport

logger = logging.getLogger(__name__)
# Lowercase text that SSH clients and libscrapli use for a rejected login.
_AUTH_FAILURE_MARKERS = (
    "permission denied",
    "authentication failed",
    "too many authentication failures",
)


class DeviceSession:
    """
    Session manager for network device connections using Scrapli.

    Applies the configured SSH host key policy to device CLI sessions.

    Parameters
    ----------
    device_name : str
        Name of the device as defined in the configuration file
    config : NetworkConfig
        Configuration object containing device and connection settings

    Examples
    --------
    >>> config = load_config("devices.yml")
    >>> with DeviceSession("router1", config) as session:
    ...     result = session.execute_command("/system/clock/print")
    ...     print(result)
    """

    def __init__(
        self,
        device_name: str,
        config: NetworkConfig,
        username_override: str | None = None,
        password_override: str | None = None,
    ) -> None:
        """Initialize device session.

        Parameters
        ----------
        device_name : str
            Name of the device as defined in configuration
        config : NetworkConfig
            Network configuration containing device settings
        username_override : str | None
            Override username (takes precedence over all other sources)
        password_override : str | None
            Override password (takes precedence over all other sources)
        """
        self.device_name = device_name
        self.config = config
        self._transport: Transport | None = None
        self._connected = False

        # Get device connection parameters with optional credential overrides
        self._connection_params = config.get_device_connection_params(
            device_name, username_override, password_override, ssh_auth="auto"
        )

        # Only set defaults if not already provided by config/overrides
        defaults = {
            "auth_strict_key": config.general.ssh_strict_host_key_checking,
            "ssh_config_file": config.general.ssh_config_file,
            "ssh_known_hosts_file": config.general.ssh_known_hosts_file,
            "timeout_socket": 10,  # Socket timeout
            "timeout_transport": 30,  # Transport timeout
            "timeout_ops": config.general.command_timeout,
        }

        for key, value in defaults.items():
            if key not in self._connection_params:
                self._connection_params[key] = value

        logger.info(f"Initialized session for device: {device_name}")
        # Log only non-sensitive connection parameters
        safe_keys = ("host", "port", "auth_username", "platform", "auth_strict_key")
        safe_params = {k: self._connection_params.get(k) for k in safe_keys}
        logger.debug(f"Connection parameters: {safe_params}")

    def connect(self) -> None:
        """Establish connection to the device.

        Raises
        ------
        DeviceConnectionError
            If connection cannot be established after retries
        """
        if self._connected:
            logger.debug(f"Device {self.device_name} already connected")
            return

        logger.info(f"Connecting to device: {self.device_name}")

        try:
            attempts = max(1, self.config.general.connection_retries)
            for attempt in range(1, attempts + 1):
                cancel = current_cancel()
                if cancel is not None and cancel.cancelled:
                    msg = "Operation cancelled before connecting"
                    raise DeviceConnectionError(msg)
                transport = ScrapliSyncTransport.from_connection_params(
                    self._connection_params
                )
                try:
                    transport.open()
                except Exception as exc:
                    # A device state such as a first-login prompt does not clear on retry.
                    if attempt == attempts or isinstance(exc, DeviceConnectionError):
                        raise
                    reason = self._error_reason(exc)
                    if not report_ssh_retry(reason):
                        logger.warning(
                            "Connection attempt %d/%d failed for %s: %s",
                            attempt,
                            attempts,
                            self.device_name,
                            reason,
                        )
                    if cancel is None:
                        time.sleep(self.config.general.retry_delay)
                    elif cancel.wait(self.config.general.retry_delay):
                        raise
                else:
                    self._transport = transport
                    self._connected = True
                    return

        except (TypeError, ValueError, KeyError) as e:
            logger.error(f"Invalid configuration for {self.device_name}: {e}")
            msg = f"Invalid configuration for {self.device_name}: {e}"
            raise DeviceConnectionError(
                msg,
                details={"original_error": str(e)},
            ) from e
        except Exception as e:
            reason = self._error_reason(e)
            if not report_ssh_retry(reason):
                logger.error(f"Failed to connect to {self.device_name}: {reason}")
            details = {"original_error": reason}
            if any(marker in reason.lower() for marker in _AUTH_FAILURE_MARKERS):
                msg = f"Authentication failed for {self.device_name}: {reason}"
                raise DeviceAuthError(msg, details=details) from e
            msg = f"Connection failed for {self.device_name}: {reason}"
            raise DeviceConnectionError(msg, details=details) from e

    def _error_reason(self, exc: BaseException) -> str:
        """Return the exception text without the device password."""
        reason = str(exc) or type(exc).__name__
        password = self._connection_params.get("auth_password")
        if password:
            reason = reason.replace(password, "***")
        return reason

    def disconnect(self) -> None:
        """Close connection to the device."""
        if self._transport is None:
            return

        try:
            self._transport.close()
            logger.info(f"Disconnected from {self.device_name}")
        except Exception as e:
            logger.warning(f"Error during disconnect from {self.device_name}: {e}")
        finally:
            self._connected = False
            self._transport = None

    def ensure_answers(self) -> None:
        """Raise ``DeviceConnectionError`` when the open session no longer answers.

        A device can reboot between two uses of a pooled session; the session
        then looks open but fails on the next command.
        """
        if self._connected and self._transport is not None:
            if not self._transport.answers():
                msg = f"Session to {self.device_name} no longer answers"
                raise DeviceConnectionError(msg)

    def execute_command(self, command: str) -> str:
        """Execute a single command on the device.

        Parameters
        ----------
        command : str
            Command to execute

        Returns
        -------
        str
            Command output

        Raises
        ------
        DeviceExecutionError
            If command execution fails
        """
        if not self._connected or not self._transport:
            msg = f"Device {self.device_name} not connected"
            raise DeviceExecutionError(msg)

        logger.debug(f"Executing command on {self.device_name}: {command}")

        try:
            response = self._transport.send_command(command)

            if response.failed:
                msg = f"Command failed on {self.device_name}: {command}"
                reply = response.result.strip()
                if reply:
                    msg = f"{msg}: {reply}"
                raise DeviceExecutionError(
                    msg,
                    details={"error": response.result},
                )

            logger.debug(f"Command completed on {self.device_name}")
            return response.result

        except DeviceExecutionError:
            raise
        except ScrapliException as e:
            logger.error(f"Command execution failed on {self.device_name}: {e}")
            msg = f"Command execution failed on {self.device_name}"
            raise DeviceExecutionError(
                msg,
                details={"command": command, "original_error": str(e)},
            ) from e
        except Exception as e:
            # Normalize unknown transport/library exceptions
            logger.error(
                f"Unexpected error executing command on {self.device_name}: {e}"
            )
            msg = f"Command execution failed on {self.device_name}"
            raise DeviceExecutionError(
                msg,
                details={"command": command, "original_error": str(e)},
            ) from e

    def execute_commands(self, commands: list[str]) -> dict[str, str]:
        """Execute multiple commands on the device.

        Parameters
        ----------
        commands : list[str]
            List of commands to execute

        Returns
        -------
        dict[str, str]
            Dictionary mapping commands to their outputs
        """
        results: dict[str, str] = {}

        for command in commands:
            try:
                result = self.execute_command(command)
                results[command] = result
            except DeviceExecutionError as e:
                logger.error(f"Command '{command}' failed: {e}")
                results[command] = f"ERROR: {e}"

        return results

    def send_prompted(
        self,
        command: str,
        pattern: ConfirmationPattern,
        *,
        timeout: float = 10.0,
        description: str = "",
    ) -> str:
        """Send a command that asks one confirmation question and answer it.

        The pattern's ``is_reboot_operation`` tells the transport that the
        device may end the session after the reply.

        Raises
        ------
        DeviceExecutionError
            If the session is not connected or the command fails
        """
        if not self._connected or self._transport is None:
            msg = f"Device {self.device_name} not connected"
            raise DeviceExecutionError(msg)

        operation_desc = description or f"command '{command}'"
        logger.debug(f"Executing {operation_desc} with confirmation")
        logger.debug(f"Command: {command}")
        logger.debug(f"Expected prompt: {pattern.prompt!r}")
        logger.debug(f"Response: {pattern.response!r}")

        try:
            response = self._transport.send_interactive(
                interact_events=[
                    (command, pattern.prompt, True),
                    (pattern.response, "", False),
                ],
                timeout_ops=timeout,
                expect_disconnect=pattern.is_reboot_operation,
            )
        except DeviceExecutionError:
            raise
        except Exception as e:
            logger.error(f"Interactive {operation_desc} failed: {e}")
            msg = f"Interactive {operation_desc} failed: {e}"
            raise DeviceExecutionError(msg) from e

        logger.info(f"Interactive {operation_desc} completed successfully")
        logger.debug(f"Device response: {response!r}")
        return response

    def reboot(
        self,
        command: str,
        pattern: ConfirmationPattern,
        *,
        timeout: float = 10.0,
        description: str = "",
    ) -> str:
        """Send a prompted command that restarts the device, then close the session.

        The session is closed whether or not the command succeeds, because
        the device state is unknown after a restart command. Afterwards
        ``is_connected`` is False and ``connect()`` opens a fresh transport.
        """
        try:
            return self.send_prompted(
                command, pattern, timeout=timeout, description=description
            )
        finally:
            self.disconnect()

    def _authenticate_file_transfer(self, transport: paramiko.Transport) -> None:
        """Apply the inventory's SSH trust policy before sending SFTP credentials."""
        params = self._connection_params
        if not params["auth_username"] or not params["auth_password"]:
            msg = "Direct file transfer requires a configured username and password"
            raise DeviceAuthError(msg)
        if not params["auth_strict_key"]:
            transport.connect(
                username=params["auth_username"], password=params["auth_password"]
            )
            return

        host, port = params["host"], params["port"]
        host_id = host if port == 22 else f"[{host}]:{port}"
        configured = params.get("ssh_known_hosts_file")
        known_hosts = (
            Path(configured).expanduser()
            if configured
            else Path.home() / ".ssh" / "known_hosts"
        )
        keys = paramiko.HostKeys()
        if known_hosts.is_file():
            keys.load(str(known_hosts))
        transport.start_client(timeout=params["timeout_socket"])
        if not keys.check(host_id, transport.get_remote_server_key()):
            msg = (
                f"SSH host key for {host_id} is missing or does not match {known_hosts}"
            )
            raise paramiko.SSHException(msg)
        transport.auth_password(params["auth_username"], params["auth_password"])

    @contextmanager
    def open_ssh_transport(self) -> Iterator[paramiko.Transport]:
        """Open a direct SSH transport with the configured file-transfer trust policy."""
        params = self._connection_params
        timeout = params["timeout_socket"]
        with (
            socket.create_connection((params["host"], params["port"]), timeout) as sock,
            paramiko.Transport(sock) as transport,
        ):
            transport.banner_timeout = timeout
            transport.auth_timeout = timeout
            self._authenticate_file_transfer(transport)
            yield transport

    def upload_file(
        self,
        local_path: str | Path,
        remote_filename: str | None = None,
        verify_upload: bool = True,
        verify_checksum: bool | None = None,
    ) -> bool:
        """Upload a file to the device using SFTP.

        Parameters
        ----------
        local_path : str | Path
            Path to the local file to upload
        remote_filename : str, optional
            Name for the file on the remote device. If None, uses the original filename
        verify_upload : bool, default=True
            Whether to verify the upload by checking if the file exists on the device
        verify_checksum : bool, optional
            Whether to verify file integrity using checksums. If None, uses config setting

        Returns
        -------
        bool
            True if upload was successful, False otherwise

        Raises
        ------
        DeviceExecutionError
            If device is not connected or upload fails
        FileNotFoundError
            If local file does not exist
        """
        if not self._connected:
            msg = f"Device {self.device_name} not connected"
            raise DeviceExecutionError(msg)

        local_path = Path(local_path)

        # Check if local file exists
        if not local_path.exists():
            msg = f"Local file not found: {local_path}"
            raise FileNotFoundError(msg)

        if not local_path.is_file():
            msg = f"Path is not a file: {local_path}"
            raise ValueError(msg)

        # Determine remote filename
        if remote_filename is None:
            remote_filename = local_path.name

        # Determine if checksum verification should be used
        if verify_checksum is None:
            verify_checksum = getattr(self.config.general, "verify_checksums", False)

        logger.info(
            f"Uploading file '{local_path}' to {self.device_name} as '{remote_filename}'"
        )

        # Calculate local file checksum if verification is enabled
        local_checksum = None
        if verify_checksum:
            local_checksum = calculate_file_checksum(local_path)
            logger.debug(f"Local file SHA256: {local_checksum}")

        # Get connection parameters for SFTP
        host = self._connection_params["host"]
        port = self._connection_params["port"]

        transport: paramiko.Transport | None = None
        sftp: paramiko.SFTPClient | None = None
        ssh_process = ExitStack()

        try:
            if "ssh_port" in self._connection_params:
                sftp = ssh_process.enter_context(open_sftp(self._connection_params))
            else:
                transport = paramiko.Transport((host, port))
                self._authenticate_file_transfer(transport)
                sftp = paramiko.SFTPClient.from_transport(transport)
            if sftp is None:
                msg = "Failed to create SFTP client"
                raise FileTransferError(msg)

            # Upload the file to root directory
            remote_path = f"/{remote_filename}"

            # Get file size for logging
            file_size = local_path.stat().st_size
            logger.debug(f"Uploading file of size {file_size} bytes")

            # Upload the file
            sftp.put(str(local_path), remote_path)

            logger.info(
                f"File '{local_path.name}' uploaded successfully as '{remote_filename}'"
            )

            # CRITICAL: Wait for device to finish processing the uploaded file
            # SFTP upload completes immediately but MikroTik may still be copying/processing
            logger.debug("Waiting for device to finish processing uploaded file...")
            time.sleep(3.0)  # Give device time to process the file

            # Verify upload if requested
            if verify_upload:
                logger.debug("Starting upload verification...")
                verification_success = verify_file_upload(
                    session=self,
                    remote_filename=remote_filename,
                    expected_size=file_size,
                    expected_checksum=local_checksum if verify_checksum else None,
                    max_retries=5,
                    retry_delay=3.0,
                )
                if verification_success:
                    verification_msg = "Upload verified: file found on device"
                    if verify_checksum:
                        verification_msg += " with matching checksum"
                    logger.info(verification_msg)
                    return True
                else:
                    error_msg = "Upload verification failed after retries"
                    if verify_checksum:
                        error_msg += " (file missing or checksum mismatch)"
                    else:
                        error_msg += " (file not found on device)"
                    logger.error(error_msg)
                    return False

            return True

        except paramiko.AuthenticationException as e:
            logger.error(
                f"Authentication failed during file upload to {self.device_name}: {e}"
            )
            msg = f"Authentication failed during file upload to {self.device_name}"
            raise DeviceExecutionError(
                msg,
                details={"original_error": str(e)},
            ) from e

        except FileTransferError as e:
            raise DeviceExecutionError(str(e)) from e

        except paramiko.SSHException as e:
            logger.error(f"SSH error during file upload to {self.device_name}: {e}")
            msg = f"SSH error during file upload to {self.device_name}: {e}"
            raise DeviceExecutionError(
                msg,
                details={"original_error": str(e)},
            ) from e

        except Exception as e:
            logger.error(f"File upload failed to {self.device_name}: {e}")
            msg = f"File upload failed to {self.device_name}"
            raise DeviceExecutionError(
                msg,
                details={
                    "local_path": str(local_path),
                    "remote_filename": remote_filename,
                    "original_error": str(e),
                },
            ) from e

        finally:
            ssh_process.close()
            if sftp and transport:
                try:
                    sftp.close()
                except Exception as e:
                    logger.warning(f"Error closing SFTP connection: {e}")

            if transport:
                try:
                    transport.close()
                except Exception as e:
                    logger.warning(f"Error closing transport connection: {e}")

    @staticmethod
    def upload_file_to_devices(
        device_names: list[str],
        config: NetworkConfig,
        local_path: str | Path,
        remote_filename: str | None = None,
        verify_upload: bool = True,
        verify_checksum: bool | None = None,
        max_concurrent: int = 5,
    ) -> dict[str, bool]:
        """Upload a file to multiple devices concurrently.

        Parameters
        ----------
        device_names : list[str]
            List of device names to upload to
        config : NetworkConfig
            Network configuration containing device settings
        local_path : str | Path
            Path to the local file to upload
        remote_filename : str, optional
            Name for the file on remote devices. If None, uses the original filename
        verify_upload : bool, default=True
            Whether to verify uploads by checking if files exist on devices
        verify_checksum : bool, optional
            Whether to verify file integrity using checksums. If None, uses config setting
        max_concurrent : int, default=5
            Maximum number of concurrent uploads

        Returns
        -------
        dict[str, bool]
            Dictionary mapping device names to upload success status

        Raises
        ------
        FileNotFoundError
            If local file does not exist
        """
        local_path = Path(local_path)

        # Check if local file exists
        if not local_path.exists():
            msg = f"Local file not found: {local_path}"
            raise FileNotFoundError(msg)

        if not local_path.is_file():
            msg = f"Path is not a file: {local_path}"
            raise ValueError(msg)

        results: dict[str, bool] = {}
        upload_lock = threading.Lock()

        def upload_to_device(device_name: str) -> tuple[str, bool]:
            """Upload file to a single device."""
            try:
                with DeviceSession(device_name, config) as session:
                    success = session.upload_file(
                        local_path=local_path,
                        remote_filename=remote_filename,
                        verify_upload=verify_upload,
                        verify_checksum=verify_checksum,
                    )
                    with upload_lock:
                        logger.info(
                            f"Upload to {device_name}: {'SUCCESS' if success else 'FAILED'}"
                        )
                    return device_name, success

            except Exception as e:
                with upload_lock:
                    logger.error(f"Upload to {device_name} failed: {e}")
                return device_name, False

        # Use ThreadPoolExecutor for concurrent uploads
        max_workers = min(max_concurrent, len(device_names))
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            # Submit all upload tasks
            future_to_device = {
                executor.submit(upload_to_device, device_name): device_name
                for device_name in device_names
            }

            # Collect results as they complete
            for future in as_completed(future_to_device):
                device_name, success = future.result()
                results[device_name] = success

        # Log summary
        successful = sum(results.values())
        total = len(device_names)
        logger.info(f"File upload summary: {successful}/{total} devices successful")

        return results

    def download_file(
        self,
        remote_filename: str,
        local_path: str | Path,
        delete_remote: bool = False,
        verify_download: bool = True,
    ) -> bool:
        """
        Download a file from the device.

        Parameters
        ----------
        remote_filename : str
            Name of the file on the remote device
        local_path : str | Path
            Path where to save the downloaded file locally
        delete_remote : bool, default=False
            Whether to delete the remote file after successful download
        verify_download : bool, default=True
            Whether to verify the download by checking file sizes

        Returns
        -------
        bool
            True if download was successful, False otherwise

        Raises
        ------
        DeviceConnectionError
            If device is not connected
        DeviceExecutionError
            If download fails
        """
        if not self._connected:
            msg = f"Device {self.device_name} not connected"
            raise DeviceConnectionError(msg)

        local_path = Path(local_path)

        # Create parent directories if they don't exist
        local_path.parent.mkdir(parents=True, exist_ok=True)

        logger.info(
            f"Downloading file '{remote_filename}' from {self.device_name} to '{local_path}'"
        )

        # Get connection parameters for SFTP
        host = self._connection_params["host"]
        port = self._connection_params["port"]

        transport: paramiko.Transport | None = None
        sftp: paramiko.SFTPClient | None = None
        ssh_process = ExitStack()

        try:
            if "ssh_port" in self._connection_params:
                sftp = ssh_process.enter_context(open_sftp(self._connection_params))
            else:
                transport = paramiko.Transport((host, port))
                self._authenticate_file_transfer(transport)
                sftp = paramiko.SFTPClient.from_transport(transport)
            if sftp is None:
                msg = "Failed to create SFTP client"
                raise FileTransferError(msg)

            # Download the file from root directory
            remote_path = f"/{remote_filename}"

            # Check if remote file exists
            try:
                remote_stat = sftp.stat(remote_path)
                remote_size = remote_stat.st_size
                logger.debug(f"Remote file size: {remote_size} bytes")
            except FileNotFoundError:
                logger.error(f"Remote file not found: {remote_path}")
                return False

            # Read sequentially to avoid overwhelming network-device SFTP servers.
            sftp.get(remote_path, str(local_path), prefetch=False)

            logger.info(
                f"File '{remote_filename}' downloaded successfully to '{local_path}'"
            )

            # Verify download if requested
            if verify_download:
                local_size = local_path.stat().st_size
                if local_size == remote_size:
                    logger.info("Download verified: file sizes match")
                else:
                    logger.error(
                        f"Download verification failed: size mismatch (remote: {remote_size}, local: {local_size})"
                    )
                    return False

            if delete_remote:
                sftp.remove(remote_path)
                logger.info("Remote file '%s' deleted", remote_filename)

            return True

        except paramiko.AuthenticationException as e:
            logger.error(
                f"Authentication failed during file download from {self.device_name}: {e}"
            )
            msg = f"Authentication failed during file download from {self.device_name}"
            raise DeviceExecutionError(
                msg,
                details={"original_error": str(e)},
            ) from e

        except FileTransferError as e:
            raise DeviceExecutionError(str(e)) from e

        except paramiko.SSHException as e:
            logger.error(f"SSH error during file download from {self.device_name}: {e}")
            msg = f"SSH error during file download from {self.device_name}: {e}"
            raise DeviceExecutionError(
                msg,
                details={"original_error": str(e)},
            ) from e

        except Exception as e:
            logger.error(f"File download failed from {self.device_name}: {e}")
            msg = f"File download failed from {self.device_name}"
            raise DeviceExecutionError(
                msg,
                details={
                    "remote_filename": remote_filename,
                    "local_path": str(local_path),
                    "original_error": str(e),
                },
            ) from e

        finally:
            ssh_process.close()
            if sftp and transport:
                try:
                    sftp.close()
                except Exception as e:
                    logger.warning(f"Error closing SFTP connection: {e}")

            if transport:
                try:
                    transport.close()
                except Exception as e:
                    logger.warning(f"Error closing transport connection: {e}")

    def __enter__(self) -> DeviceSession:
        """Sync context manager entry."""
        self.connect()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Sync context manager exit."""
        self.disconnect()

    @property
    def is_connected(self) -> bool:
        """Check if device is connected."""
        return self._connected

    def __repr__(self) -> str:
        """String representation of the device session."""
        status = "connected" if self._connected else "disconnected"
        return f"DeviceSession(device={self.device_name}, status={status})"
