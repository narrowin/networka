# File upload

Copy a file to one device or to every device of a group with `nw upload`. The
device must run an SFTP server, your user must be allowed to write files, and
the device must be in your [inventory](configuration.md).

Networka writes the file to the root directory `/` of the device, under the local
file name or the one from `--remote-name`. On a Linux system, that needs a user
who may write to `/`.

Networka uses the Paramiko SFTP client for file transfers. On the default `system` backend it runs over the OpenSSH executable, so SSH keys and `~/.ssh/config` apply. See [transport settings](transport.md) for connection and host-key settings.

## Verify uploaded files

With `switch1` in your inventory and the package in the current directory:

```bash
nw upload switch1 routeros-7.25.2-arm64.npk --verify --checksum-verify
```

The command prints `Upload successful` and exits with status 0. `--verify` is on
by default, and `--checksum-verify` follows `general.verify_checksums`, which is
also on by default.

Verification downloads the uploaded file into a temporary file, checks its size
and SHA-256 against the local original, then removes the temporary file. The
upload command finishes after that read-back completes. Add `--verbose` to see
the read-back and checksum details.

The shared download method reads sequentially, with Paramiko's `prefetch=False`.
This also applies to upload verification and firmware transfers that call it.
[Paramiko enables read-ahead by default](https://docs.paramiko.org/en/stable/api/sftp.html#paramiko.sftp_client.SFTPClient.get),
without a concurrent-request limit. Disabling it avoids queuing those reads and
does not start a background prefetch worker. Sequential reads can be slower on
links with high round-trip latency.

Free CHR has a [1 Mbit/s outbound limit per interface](https://manual.mikrotik.com/docs/getting-started/routeros-licensing/chr/chr-licensing/).
Reading a 13,988,453-byte package back therefore needs at least about 112 seconds,
plus protocol overhead. Allow for this when checking whether a lab transfer has
stopped progressing.

### Check the verified lab result

On 27 November 2026, the disposable `nw-sftp-verify-20261127` lab used a
RouterOS 7.24.5 ARM64 CHR image.
The uploaded file was the complete 13,988,453-byte RouterOS 7.25.2 package,
saved remotely as `sftp-check.bin`; no RouterOS upgrade was requested.

- With unlimited read-ahead, verification reached the 240-second guard with
  12,713,984 bytes read back. The command exited `124`, and a subsequent SSH
  session failed while waiting for the SSH banner.
- With sequential reads, the same upload and full size/SHA-256 verification
  completed with exit `0` in 123 seconds. A subsequent SSH command succeeded,
  and RouterOS was still 7.24.5 afterward.

The verified SHA-256 was
`376117314e47159c615397a2087b5eaf596947bc144aeaa98cacbb49494a54dc`.
These are disposable-lab results; physical-device behavior was not measured.

## Upload to a group

```bash
nw upload office_switches new_firmware.npk --max-concurrent 3
```

`--max-concurrent` limits how many devices receive the file at the same time; the
default is 5. The command lists the result for each device and exits with status
1 when one fails.

## Usage

Use Python when the upload is part of a larger program. `NetworkaClient.upload`
takes a device or a group and reports every device in its result:

```python
from network_toolkit import NetworkaClient

with NetworkaClient() as client:
    result = client.upload(
        target="office_switches",
        local_file="new_firmware.npk",
        max_concurrent=3,
    )

for device in result.device_results:
    print(device.device, "uploaded" if device.success else device.error)
```

### Upload in a session of your own

`DeviceSession.upload_file()` uploads over one session that you control:

```python
from network_toolkit import DeviceSession, NetworkaClient

with NetworkaClient() as client:
    config = client.config

with DeviceSession("router1", config) as session:
    uploaded = session.upload_file(
        local_path="config_backup.rsc",
        remote_filename="uploaded_config.rsc",
    )

print("Uploaded" if uploaded else "Verification failed")
```

It returns `False` when the verification fails. It raises `DeviceExecutionError`
when the transfer fails, `FileNotFoundError` when the local file does not exist
and `ValueError` when the path is not a file.

`DeviceSession.upload_file_to_devices()` uploads to a list of device names and
returns `True` or `False` for each. It logs the reason of a failure instead of
returning it.

## Next steps

- [`NetworkaClient.upload`](reference/api.md#network_toolkit.client.NetworkaClient.upload),
  [`DeviceSession.upload_file`](reference/api.md#network_toolkit.device.DeviceSession.upload_file) and
  [`DeviceSession.upload_file_to_devices`](reference/api.md#network_toolkit.device.DeviceSession.upload_file_to_devices)
  in the API reference
- [Upgrade RouterOS](routeros-upgrade.md), which uploads the packages itself
