# Backups

Save the configuration of a device or a group before you change it. You need the
devices in your [inventory](configuration.md) and their
[credentials](environment-variables.md).

```bash
nw backup config router1
nw backup config office_switches
```

Each device that succeeds prints `Backup completed for <device>`. If one device
fails, the command names it with the reason and exits with status 1.

Networka writes each device backup to a new timestamped directory accessible
only to your account on Linux and macOS. If `general.backup_dir` is omitted,
Networka uses `backups` under its per-user `networka-output` data directory.
You can set `general.backup_dir` to a different location that other users
cannot modify. The command prints the directory where it saved the backup. That directory holds
the downloaded files, the output of each backup command and `manifest.json`.

Backup downloads are enabled by default. Use `--no-download` to leave files
on the device, or `--delete-remote` to remove generated files after successful
download.

With the `system` transport, downloads use OpenSSH with the same identity,
route, and host-key settings as command sessions. Configured passwords can
also be used without sshpass. See [transport settings](transport.md).

See which registered platforms implement configuration backup.

```bash
nw platforms list --capability config_backup
```

The device platform determines the backup behavior. See the
[RouterOS guide](vendors/mikrotik/index.md#backups) or
[Cisco guide](vendors/cisco/index.md#backups) for details.

## Output directories

On Linux the default output root is `$XDG_DATA_HOME/networka-output`
(usually `~/.local/share/networka-output`). On macOS it is normally
`~/Library/Application Support/networka-output`. An explicit setting such as
`./backups` in the example configuration takes precedence. Earlier backups
remain where they were written (`/tmp/backups` with the previous default).

On both platforms, the base directory must be a directory owned by you or
root, with group and other write bits clear. A symlink as the base directory
is refused. The same ownership and write checks apply to its resolved parent
directories, with a sticky directory such as `/tmp` allowed as an ancestor.
If you see `Unsafe output directory`, check the path named in the error and
choose a private location under your home directory. Each backup gets a
fresh directory with owner-only permissions, even when two names would
otherwise coincide.

## Restore a RouterOS configuration

MikroTik tested its binary backup and restore procedure on a hAP ax² running
RouterOS 7.26beta1. Networka has no recorded end-to-end restore of a backup
downloaded by `nw backup config`. [MikroTik lab-test record](https://manual.mikrotik.com/changelog/changelog-2026-10-16/)

1. Select the binary `.backup` file for the original device. Confirm it is
   running the RouterOS version used to create the backup and arrange console
   access before restoring.
2. Upload the file from its backup directory with
   `nw upload router1 nw-backup.backup`, then run
   `/system/backup/load name=nw-backup` in the RouterOS console. The
   packaged backup sequence creates an unencrypted backup. At the prompt,
   RouterOS accepts any password for that file. For an encrypted backup,
   enter the password used to save it. Confirm
   the restore and reboot during the maintenance window. For
   recovery on replacement hardware, see the
   [MikroTik backup procedure](https://manual.mikrotik.com/docs/getting-started/configuration-management/backup/).
3. After the reboot, confirm management access and run the forwarding checks
   recorded for the device or group.
