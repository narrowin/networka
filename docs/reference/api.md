# API reference

Reference for Networka's Python API, generated from the docstrings.
`network_toolkit` exports `NetworkaClient`, `DeviceSession`,
`InteractiveCredentials`, `create_ip_based_config`, `NetworkToolkitError`,
`DeviceConnectionError`, `DeviceExecutionError` and `FileTransferError`.
`network_toolkit.api` exports everything under [Functions](#functions); most
functions take an options object and return a result object. The
[library guide](../library/index.md) shows how to use them.

## Core classes

### NetworkaClient

High-level client for running commands, backups, diffs and file transfers.
Use it as a context manager, or call `close()`, so its pooled sessions close.

::: network_toolkit.client.NetworkaClient
    options:
      show_source: false
      members:
        - __init__
        - config
        - devices
        - groups
        - run
        - backup
        - diff
        - download
        - upload
        - close

### DeviceSession

One SSH session to one device.

::: network_toolkit.device.DeviceSession
    options:
      show_source: false
      members:
        - __init__
        - connect
        - disconnect
        - is_connected
        - execute_command
        - execute_commands
        - send_prompted
        - reboot
        - upload_file
        - download_file

### Credentials and confirmations

These two classes live in `network_toolkit.common`, which the reference
generator cannot read, so they are described here.

`InteractiveCredentials(username, password)` is a named tuple of two
strings. Import it from `network_toolkit`. Passed as `interactive_creds` to
`NetworkaClient.run` or `RunOptions`, it overrides the inventory credentials,
as the [session guide](../library/sessions.md) shows.

`ConfirmationPattern(prompt, response, is_reboot_operation=False)` from
`network_toolkit.common.interactive_confirmation` tells
`DeviceSession.send_prompted` and `DeviceSession.reboot` which `prompt` text
to expect and which `response` to send; an empty `response` sends Enter.
`is_reboot_operation` marks a command that restarts the device.

## Configuration

::: network_toolkit.config.load_config
    options:
      show_source: false

::: network_toolkit.config.create_minimal_config
    options:
      show_source: false

::: network_toolkit.ip_device.create_ip_based_config
    options:
      show_source: false

## Exceptions

All Networka exceptions inherit from `NetworkToolkitError`.

::: network_toolkit.exceptions.NetworkToolkitError
    options:
      show_source: false

::: network_toolkit.exceptions.DeviceConnectionError
    options:
      show_source: false

::: network_toolkit.exceptions.DeviceAuthError
    options:
      show_source: false

::: network_toolkit.exceptions.DeviceExecutionError
    options:
      show_source: false

::: network_toolkit.exceptions.FileTransferError
    options:
      show_source: false

::: network_toolkit.exceptions.ConfigurationError
    options:
      show_source: false

::: network_toolkit.api.run.TargetResolutionError
    options:
      show_source: false

::: network_toolkit.api.platforms.PlatformFilterError
    options:
      show_source: false

## Functions

### Run commands and sequences

::: network_toolkit.api.run.run_commands
    options:
      show_source: false

::: network_toolkit.api.run.RunOptions
    options:
      show_source: false

::: network_toolkit.api.run.RunResult
    options:
      show_source: false

::: network_toolkit.api.run.DeviceCommandResult
    options:
      show_source: false

::: network_toolkit.api.run.DeviceSequenceResult
    options:
      show_source: false

::: network_toolkit.api.run.RunTotals
    options:
      show_source: false

::: network_toolkit.api.run.TargetResolution
    options:
      show_source: false

### Backups

::: network_toolkit.api.backup.run_backup
    options:
      show_source: false

::: network_toolkit.api.backup.BackupOptions
    options:
      show_source: false

::: network_toolkit.api.backup.BackupResult
    options:
      show_source: false

::: network_toolkit.api.backup.DeviceBackupResult
    options:
      show_source: false

### Diffs

::: network_toolkit.api.diff.diff_targets
    options:
      show_source: false

::: network_toolkit.api.diff.diff_files
    options:
      show_source: false

::: network_toolkit.api.diff.DiffOptions
    options:
      show_source: false

::: network_toolkit.api.diff.DiffResult
    options:
      show_source: false

::: network_toolkit.api.diff.DiffItemResult
    options:
      show_source: false

::: network_toolkit.api.diff.DiffOutcome
    options:
      show_source: false

### Downloads

::: network_toolkit.api.download.download_file
    options:
      show_source: false

::: network_toolkit.api.download.DownloadOptions
    options:
      show_source: false

::: network_toolkit.api.download.DownloadResult
    options:
      show_source: false

::: network_toolkit.api.download.DeviceDownloadResult
    options:
      show_source: false

### Uploads

::: network_toolkit.api.upload.upload_file
    options:
      show_source: false

::: network_toolkit.api.upload.UploadOptions
    options:
      show_source: false

::: network_toolkit.api.upload.UploadResult
    options:
      show_source: false

::: network_toolkit.api.upload.DeviceUploadResult
    options:
      show_source: false

### Firmware upgrades

::: network_toolkit.api.firmware.upgrade_firmware
    options:
      show_source: false

::: network_toolkit.api.firmware.FirmwareUpgradeOptions
    options:
      show_source: false

::: network_toolkit.api.firmware.FirmwareUpgradeResult
    options:
      show_source: false

::: network_toolkit.api.firmware.DeviceUpgradeResult
    options:
      show_source: false

### Device, group and sequence details

::: network_toolkit.api.info.get_info
    options:
      show_source: false

::: network_toolkit.api.info.InfoOptions
    options:
      show_source: false

::: network_toolkit.api.info.InfoResult
    options:
      show_source: false

::: network_toolkit.api.info.InfoTarget
    options:
      show_source: false

### Inventory lists

::: network_toolkit.api.list.get_device_list
    options:
      show_source: false

::: network_toolkit.api.list.get_group_list
    options:
      show_source: false

::: network_toolkit.api.list.get_sequence_list
    options:
      show_source: false

::: network_toolkit.api.list.DeviceInfo
    options:
      show_source: false

::: network_toolkit.api.list.GroupInfo
    options:
      show_source: false

::: network_toolkit.api.list.SequenceInfo
    options:
      show_source: false

### Platforms

::: network_toolkit.api.platforms.list_platforms
    options:
      show_source: false

::: network_toolkit.api.platforms.get_platform_details
    options:
      show_source: false

::: network_toolkit.api.platforms.PlatformListOptions
    options:
      show_source: false

::: network_toolkit.api.platforms.PlatformListResult
    options:
      show_source: false

::: network_toolkit.api.platforms.PlatformSummary
    options:
      show_source: false

::: network_toolkit.api.platforms.PlatformDetails
    options:
      show_source: false

### Parallel execution

::: network_toolkit.api.execution.execute_parallel
    options:
      show_source: false
