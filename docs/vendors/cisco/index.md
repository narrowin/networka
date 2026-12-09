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
Username: admin
Password: ********
Executing on 198.51.100.20: show version
Cisco IOS XE Software, Version ...
Command completed successfully
```

### Sequence example

```bash
nw run switch1 interface_status
```

Expected output (trimmed):

```
switch1: step 1/2 ... ok
switch1: step 2/2 ... ok
Sequence completed successfully
```

### Next steps

- Learn more commands → Running commands
- Store outputs → Results and Output modes
- Backups → Backups
- Credentials → Environment variables

### Troubleshooting

- Use `--interactive-auth` for ad-hoc credentials
- Verify the `device_type` of named devices: `cisco_ios` for classic IOS, `cisco_iosxe` for IOS-XE, `cisco_nxos` for NX-OS
- Increase timeouts if devices are slow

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

`nw backup config switch1` captures the selected configuration command
output locally. See [backups](../../backups.md) for the CLI options.

## Built-in command sequences

Inspect the current IOS-XE sequence set and its source.

```bash
nw platforms info cisco_iosxe
nw info system_info --platform cisco_iosxe
```

`cisco_ios` ships `backup_config` and `pre_maintenance`; check them with
`nw platforms info cisco_ios`. The other packaged sequences, such as
`interface_status`, ship for `cisco_iosxe` only. Add your own IOS sequences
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

- Prefer SSH transport.
- To check which platforms support an operation, run:

```bash
nw platforms list --capability config_backup
```
