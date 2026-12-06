# Cisco IOS / IOS-XE

This guide explains how Networka works with Cisco IOS and IOS-XE devices: identifiers, supported operations, firmware upgrade/downgrade handling, backups, and sequences.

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
- Backups and firmware → Backups
- Credentials → Environment variables

### Troubleshooting

- Use `--interactive-auth` for ad-hoc credentials
- Verify the `device_type` of named devices: `cisco_ios` for classic IOS, `cisco_iosxe` for IOS-XE, `cisco_nxos` for NX-OS
- Increase timeouts if devices are slow

## Platform identifiers

| device_type | Platform | Status in Networka |
|---|---|---|
| `cisco_ios` | Cisco IOS (classic) | Implemented: firmware, backup and two packaged sequences |
| `cisco_iosxe` | Cisco IOS-XE | Implemented: firmware, backup and packaged sequences |
| `cisco_nxos` | Cisco NX-OS | Packaged sequences only; no firmware operations |
| `cisco_iosxr` | Cisco IOS-XR | Planned |

`cisco_ios` connects through Scrapli's IOS-XE definition, because Scrapli has
no separate IOS definition. Its firmware operations and sequences are its own:
set `cisco_ios` for classic IOS so that firmware uses the `boot system`
workflow below.

## Supported operations

- Firmware upgrade: yes (`nw firmware upgrade`) — IOS ext: `.bin`, `.tar`; IOS-XE ext: `.bin`, `.pkg`
- Firmware downgrade: yes (`nw firmware downgrade`) — same as upgrade workflow
- BIOS upgrade: not applicable for IOS/IOS-XE (`nw firmware bios` not supported)
- Configuration backup: yes (`nw backup config`)

## Firmware management

IOS (classic, monolithic image):

- Upload the image to flash using SFTP.
- Configure `boot system flash:<image>` after clearing existing `boot system` lines.
- Save config and `reload` with interactive confirmation.

IOS-XE INSTALL mode (preferred):

- Upload image to flash.
- `install add file flash:<image>`
- `install activate file flash:<image>` (device reloads)
- After verifying, `install commit` to make permanent; `install rollback` is available for downgrade when supported.

Networka chooses the proper workflow based on device capabilities. If INSTALL commands are not available, IOS-XE falls back to the traditional boot system method.

CLI shortcuts:

- Upgrade: `nw firmware upgrade <device|group> <path/to/image.bin>`
- Downgrade: `nw firmware downgrade <device|group> <path/to/older.bin>` (or `install rollback` for IOS-XE when available)

Both report success once the device accepts the reload. Networka does not
check that the device came back with the new image; run
`nw run <device> "show version"` after the reload. RouterOS and Cumulus Linux
have upgrade commands that check the device afterwards; see
[which firmware command fits which task](../../routeros-upgrade.md#choose-the-firmware-command).

Before firmware actions, Networka runs the `pre_maintenance` sequence by default. Override with `--precheck-sequence` or skip via `--skip-precheck`.

## Backups

`nw backup config switch1` captures the selected configuration command
output locally. See [backups](../../backups.md) for the CLI options.

## Built-in command sequences

Inspect the current IOS-XE sequence set and its source.

```bash
nw platforms info cisco_iosxe
nw info system_info --vendor cisco_iosxe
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

Firmware and backups:

```bash
nw firmware upgrade switch1 ~/images/cat9k_iosxe.17.6.5.SPA.bin
nw firmware downgrade switch1 ~/images/cat9k_iosxe.17.3.7.SPA.bin
nw backup config switch1 --no-download
```

## Notes and tips

- Ensure there’s enough flash space before uploads; Networka doesn’t remove old images automatically.
- After IOS-XE `install activate`, use `install commit` when satisfied; `install rollback` can revert.
- Prefer SSH transport; interactive reload confirmations are handled by Networka.
- To discover vendor operation support across platforms, run:

```bash
nw firmware vendors
nw platforms list --capability config_backup
```
