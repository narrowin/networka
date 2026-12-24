# Cisco IOS / IOS-XE

This guide explains how Networka works with Cisco IOS and IOS-XE devices: identifiers, supported operations, backups, and sequences. Networka has no firmware commands for Cisco.

## Quickstart

### Run

```bash
nw run --platform cisco_iosxe 198.51.100.20 "show version" --interactive-auth
```

### Validate (expected output, trimmed)

```
Interactive authentication mode enabled
Enter username for devices [admin]: admin
Enter password for devices:
OK Will use username: admin
...
Run Summary
  Target: ip_198_51_100_20
  Type: Command
  Operation: show version
  Status: Success
```

The reply of the device stands above the summary.

### Sequence example

```bash
nw run switch1 interface_status
```

Expected output (trimmed):

```
[switch1] Commands executed: 4
...
Run Summary
  Target: switch1
  Type: Sequence
  Operation: interface_status
  Status: Success
```

### Next steps

- [Running commands](../../running-commands.md)
- [Results](../../results.md) and [output modes](../../output-modes.md)
- [Backups](../../backups.md)
- [Credentials](../../environment-variables.md)

### Troubleshooting

- Use `--interactive-auth` for ad-hoc credentials
- Verify the `device_type` of named devices: `cisco_ios` for classic IOS, `cisco_iosxe` for IOS-XE, `cisco_nxos` for NX-OS
- Raise `general.timeout` for slow logins and `general.command_timeout` for slow commands

## Platform identifiers

| device_type | Platform | Status in Networka |
|---|---|---|
| `cisco_ios` | Cisco IOS (classic) | Implemented: backup and two packaged sequences |
| `cisco_iosxe` | Cisco IOS-XE | Implemented: backup and packaged sequences |
| `cisco_nxos` | Cisco NX-OS | Packaged sequences only |
| `cisco_iosxr` | Cisco IOS-XR | Planned |

`cisco_ios` connects through Scrapli's IOS-XE definition, because Scrapli has
no separate IOS definition. Its sequences are its own: set `cisco_ios` for
classic IOS so that the IOS sequences apply.

## Supported operations

- Configuration backup: yes (`nw backup config`)
- Firmware: no; see [Firmware management](#firmware-management)

## Firmware management

Networka has no firmware commands for Cisco IOS and IOS-XE.
`nw firmware downgrade` and `nw firmware bios` refuse Cisco devices before
connecting, and `nw firmware stage` and `apply` cover RouterOS and Cumulus
Linux only. Upgrade Cisco images with Cisco's own tools.

## Backups

`nw backup config switch1` runs the `backup_config` sequence and saves each
output, such as `show_running-config.txt`, in a local directory.

By default it then downloads `vlan.dat`, `config.text` and
`private-config.text` over SFTP, when they are in `flash:`. If a download fails,
the command reports the backup as failed, although the saved command outputs
stay in the directory. On a device without an SFTP server, skip the downloads:

```bash
nw backup config switch1 --no-download
```

See [backups](../../backups.md) for the directory and the other options.

## Built-in command sequences

Inspect the current IOS-XE sequence set and its source.

```bash
nw platforms info cisco_iosxe
nw info system_info --platform cisco_iosxe
```

`cisco_ios` ships `backup_config` and `pre_maintenance`; check them with
`nw platforms info cisco_ios`. The other packaged sequences, such as
`interface_status`, ship for `cisco_iosxe` and `cisco_nxos`, not for `cisco_ios`. Add your own IOS sequences
under `sequences/cisco_ios/` in your configuration directory.

## Examples

Run commands and sequences:

```bash
nw run switch1 "show version"
nw run switch1 interface_status
```

Backups:

```bash
nw backup config switch1 --no-download
```

## Notes and tips

- To check which platforms support an operation, run:

```bash
nw platforms list --capability config_backup
```
