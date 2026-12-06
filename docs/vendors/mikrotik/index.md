# MikroTik RouterOS

This guide explains how Networka works with MikroTik RouterOS devices: identifiers, supported operations, firmware upgrade/downgrade/RouterBOARD (BIOS) handling, backups, and built-in sequences.

## Quickstart

### Run

```bash
nw run --platform mikrotik_routeros 192.0.2.10 "/system/identity/print" --interactive-auth
```

### Validate (expected output, trimmed)

```
Interactive authentication mode enabled
Username: admin
Password: ********
Executing on 192.0.2.10: /system/identity/print
name="MikroTik"
Command completed successfully
```

### Sequence example

```bash
nw run router1 system_info
```

Expected output (trimmed):

```
router1: step 1/3 ... ok
router1: step 2/3 ... ok
router1: step 3/3 ... ok
Sequence completed successfully
```

### Next steps

- Learn more commands → Running commands
- Store outputs → Results and Output modes
- Backups and firmware → Backups
- Credentials → Environment variables

### Troubleshooting

- Use `--interactive-auth` for ad-hoc credentials
- Verify `device_type: mikrotik_routeros` when using named devices
- Increase timeouts if devices are slow

## Platform identifiers

- device_type: `mikrotik_routeros`
- Platform name: MikroTik RouterOS

## Supported operations

- Group upgrade with checks after the reboot: yes (`nw firmware stage`, then `nw firmware apply`) — see [RouterOS upgrade](../../routeros-upgrade.md)
- Firmware upgrade of one package file: yes (`nw firmware upgrade`) — file extension: `.npk`
- Firmware downgrade: yes (`nw firmware downgrade`) — file extension: `.npk`
- RouterBOOT upgrade: yes (`nw firmware bios`)
- Configuration backup: yes (`nw backup config`)
- A named RouterOS CHR switch can be rebooted as a [containerlab test step](../../lab-tests.md#files-that-define-a-test).

## Firmware management

Upgrade a group with `nw firmware stage` and `nw firmware apply`. They verify
the packages against their SHA-256, reboot the group at one instant, upgrade
RouterBOOT, and check each device's release, packages and port state after
each reboot. [RouterOS upgrade](../../routeros-upgrade.md) describes them and
[which command fits which task](../../routeros-upgrade.md#choose-the-firmware-command).

`stage` refuses a release that is not newer than the installed one. For a
downgrade, or for RouterBOOT alone, use the older commands:

- Upgrade: `nw firmware upgrade <device|group> <path/to/firmware.npk>` uploads the package over SFTP and reboots.
- Downgrade: `nw firmware downgrade <device|group> <path/to/older.npk>`
- RouterBOOT: `nw firmware bios <device|group>` runs `/system/routerboard/upgrade`, reboots, and after the fresh boot requires RouterBOARD `current-firmware` to equal `upgrade-firmware`.

Before the reboot, `upgrade` and `downgrade` read the package name and version
RouterOS reports for the uploaded file (`/file/print detail`), not the file
name, and stop when RouterOS does not read it as a package for the device's
architecture. Each command reports success only when the device accepts SSH on
a fresh boot, judged by its uptime, and runs the uploaded version. Reconnect
attempts start for up to 600 seconds after the restart command; otherwise, or
when the device runs another version, it fails with the reason. An attempt
started just before the deadline runs to its end, which with the default
`connection_retries` and SSH timeouts can add about two minutes. SDK callers
can pass `recovery_timeout` to the RouterOS platform operations. Devices are
handled one after another. Unlike `apply`, these commands compare no port
state and keep no record.

Before firmware actions, Networka runs the `pre_maintenance` sequence by default. Override with `--precheck-sequence` or skip via `--skip-precheck`.

## Backups

Use `nw backup config router1` to run the selected backup sequence and
download its generated files. Configure storage with `general.backup_dir`.
With `--delete-remote`, Networka removes generated files after download.
See [backups](../../backups.md) for options.

## Built-in command sequences

RouterOS includes built-in sequences you can reference via `nw run <device> <sequence-name>` or include in your configuration. Examples include:

- `system_info`, `health_check`, `interface_status`, `routing_info`, `security_audit`

See file: `src/network_toolkit/builtin_sequences/mikrotik_routeros/common.yml`

Project configuration examples for global or device-level sequences live under: `config/sequences/mikrotik_routeros/common.yml`.

## Examples

Run commands and sequences:

```bash
nw run router1 "/system/identity/print"
nw run router1 system_info
```

Firmware and backups:

```bash
nw firmware upgrade router1 ~/firmware/routeros-7.16.2-arm64.npk
nw firmware bios router1
nw backup config router1 --download --delete-remote
```

## Notes and tips

- Set `general.backup_dir` in `config/config.yml`.
- Transport: SSH is recommended; interactive confirmations are handled by Networka.
- Results and logs can be stored under `results/` and `logs/` if enabled.
- To check vendor operation support across platforms, run:

```bash
nw firmware vendors
nw platforms list --capability config_backup
```
