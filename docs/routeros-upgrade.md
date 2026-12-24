# Upgrade RouterOS on a group of devices

Use `nw firmware stage` and `nw firmware apply` to upgrade every RouterOS
device of an inventory group to one exact release. Networka uploads and
verifies the packages, schedules a common reboot time, and checks that
each device returned with the planned release and the same port state.

## Watch the RouterOS pilot upgrade { #watch }

The inventory groups contain 2, 5 and 39 devices. Watch the two CHR devices
in the pilot upgrade from RouterOS 7.24.7 to 7.25.2. Networka confirms both
reboot schedules while the downstream device is reachable through the
upstream one. Both devices pass recovery and report the target version.

The `ether3` failure and the intent example come from separate runs. The
pilot ran without an intent file. CHR has no RouterBOOT. On physical MikroTik
devices the plan can also request a [RouterBOOT upgrade](#keep-or-upgrade-routerboot).
A hardware run of that second reboot remains to be verified.

<video controls playsinline preload="none" width="1806" height="722" style="max-width:100%;height:auto" poster="/networka/assets/video/routeros-upgrade.png" aria-label="Two CHR devices upgrade to RouterOS 7.25.2. Narrated terminal demo, 1 minute 19 seconds.">
  <source src="/networka/assets/video/routeros-upgrade.mp4" type="video/mp4">
  <track kind="captions" srclang="en" label="English" src="/networka/assets/video/routeros-upgrade.vtt">
</video>

[Open the MP4 (1:19)](assets/video/routeros-upgrade.mp4) ·
[Prepare your own upgrade](#prerequisites)

## Choose the firmware command

On RouterOS, every firmware command checks the device after its reboot, at
different depths. `downgrade` and `bios` work on RouterOS only.

| Task | Command | Checks the device after the reboot |
|---|---|---|
| Upgrade RouterOS on a group to one newer release | `nw firmware stage`, then `nw firmware apply` (this page) | Yes: release, packages, port comparison, RouterBOOT and an optional intent file; writes an upgrade record |
| Downgrade RouterOS | `nw firmware downgrade <device-or-group> <file.npk>` | Running version equals the uploaded package after a fresh boot; no port comparison, no record |
| Upgrade RouterBOOT without a RouterOS upgrade | `nw firmware bios <device-or-group>` | RouterBOARD `current-firmware` equals `upgrade-firmware` after a fresh boot |
| Upgrade Cumulus Linux | `nw firmware stage`, then `nw firmware apply` ([Cumulus Linux upgrade](cumulus-upgrade.md)) | Yes: management, approved intent and operator validation evidence |

`stage` refuses a release that is not newer than the installed one, so it
cannot downgrade; use `downgrade` for that. `downgrade` installs one package
file and does not check the device's extra packages, which stay at their
installed release; remove or downgrade them yourself.

`downgrade` and `bios` reboot without asking for approval. On a group they
change one device after another and go on to the next device after a failure.
Run them on one device first.

## Prerequisites

- Networka [installed](getting-started.md). From a checkout, prefix the
  commands with `uv run --locked`.
- A named inventory group that contains only the RouterOS devices to upgrade.
- The NPK file for each installed package of each device, with its published
  SHA-256.
- RouterOS that supports `:serialize to=json options=json.no-string-conversion`
  (7.17 or later) on every device.
- Optional: an [intent file](intent.md) with the management and forwarding
  checks for every member.
- An account that may use RouterOS Scheduler and reboot the device, and a
  device mode that allows Scheduler (`/system/device-mode/print`).
- Off-device backups and a confirmed
  [configuration restore procedure](backups.md#restore-a-routeros-configuration),
  following your approved maintenance procedure.
- The NPK file of the installed release, in case a device must return to it.

## Write the package plan

The plan names the exact release, what happens to RouterBOOT, every device
of the group, and each package by name.

```json
{
  "release": "7.24.7",
  "boot_firmware": "upgrade",
  "devices": {
    "switch1": {
      "routeros": {"path": "routeros-7.24.7-arm64.npk", "sha256": "<published SHA-256>"}
    }
  }
}
```

| Field | Meaning |
|---|---|
| `release` | The exact RouterOS 7 release to install, newer than the installed one |
| `boot_firmware` | Required: `"upgrade"` or `"keep"` |
| `devices` | Every member of the group, each with its packages by name |
| `routeros`, extra package names | Each with `path`, relative to the plan, and its published `sha256`; include `routeros` and every extra package the device has installed |

### Keep or upgrade RouterBOOT

With `"upgrade"`, `apply` upgrades RouterBOOT after the RouterOS reboot, in a
second reboot of the devices whose RouterBOOT differs from the firmware of the
new RouterOS. With `"keep"`, `apply` leaves RouterBOOT as it is and schedules
no second reboot; the upgrade record notes for each device that RouterBOOT
was kept by the plan, with its `current-firmware` and `upgrade-firmware`.
A device without RouterBOOT, such as CHR, gets no RouterBOOT step with either
value.

`"keep"` has two limits:

- A device whose RouterBOARD settings have `auto-upgrade=yes` upgrades
  RouterBOOT itself at a later reboot. Networka does not read or change that
  setting.
- `stage` refuses a release that is already installed, so after a run with
  `"keep"` use `nw firmware bios` to upgrade RouterBOOT on that release.

## Stage the packages

```bash
nw firmware stage upgrade_group packages.json upgrade.json --config devices.yml
```

Staging leaves the devices running. RouterOS installs the staged packages at
its next reboot. Every file is read back against the SHA-256 in the plan.
`stage` prints one line per device: its address, the RouterOS change and
`RouterBOOT <current>: upgrade after RouterOS`, `RouterBOOT <current>: keep`
or, as for this CHR, `no RouterBOOT`. A device that could not be staged shows
its verdict and error instead. This output comes from a lab run with the group
`keep_group` and the record `keep.json`:

```text
Group keep_group  RouterOS 7.25.2
  switch2  172.30.143.3  RouterOS 7.24.7 -> 7.25.2  no RouterBOOT
PASS  keep.json
```

Continue only when the output ends with `PASS  upgrade.json`. If staging does
not pass, fix the cause and stage again with a new record path; files already
on a device that match the plan are kept.

`stage` refuses the plan before it touches a device when `boot_firmware` is
missing or is neither `"upgrade"` nor `"keep"`:

```text
Set "boot_firmware" to "upgrade" or "keep".
```

Staging refuses a device when:

- the plan's release is not newer than the installed release;
- the plan omits a package the device has installed;
- the device holds an NPK file that the plan does not name;
- the device already has pending package changes.

With an intent file, check it against the inventory before `apply`:

```bash
nw intent check recovery.yml --config devices.yml
```

## Apply the upgrade

```bash
nw firmware apply upgrade.json --config devices.yml \
  --lead 120 --max-clock-skew 5 --recovery-deadline 600
```

Add `--intent recovery.yml` to run recovery checks after each reboot. Without
it, `apply` judges firmware recovery and port state only and prints
`No intent file configured`. The first `apply` fixes that choice for the
record: a rerun needs the same intent file, or none, and a different choice
needs a new staging record.

Each recovery check must select the same inventory entry as the group.
If a device name occurs in several inventories, use unique names or name the
group's source before the command:
`nw --inventory-prefer <source> firmware apply ...`.

| Option | Meaning | Choose |
|---|---|---|
| `--lead` | Seconds from now until the reboot | At least 35, and more than 20 above `--max-clock-skew` |
| `--max-clock-skew` | Largest accepted difference between a device clock and this machine, in seconds | What your time source guarantees |
| `--recovery-deadline` | Seconds allowed for each reboot recovery, intent window and RouterBOOT clock window | The measured boot time of your slowest model, plus the time its ports need |
| `--intent` | Recovery intent file, optional | Checks for every member and for no other device |
| `--exclude-port` | A port the port comparison does not judge, as `DEVICE:PORT`; repeatable | Ports whose state may change during the window, such as a powered device that restarts with the switch |
| `--yes` | Approve the reboot of exactly the recorded group without a prompt | Unattended runs whose group was reviewed beforehand |

`apply` shows the exact group for approval, one line per device as `stage`
prints it, and then:

1. Checks that every recovery check of a supplied intent file can run on its
   device, verifies the staged files and reads the port state of every
   device.
2. Stops before scheduling if a device clock differs by more than
   `--max-clock-skew`.
3. Schedules one reboot of all devices for a common instant. If any device
   cannot be scheduled in time, or holds a reboot from another record, the
   reboot is removed from every device. Pressing Ctrl-C does the same until
   `--max-clock-skew` seconds before the reboot time. Later, the devices
   reboot.
4. Checks each device after the reboot.
5. Runs the applicable items from a supplied intent file on devices that
   pass RouterOS recovery. Each device gets an intent window of
   `--recovery-deadline` seconds when its items are first checked. Networka
   retries pending items every 5 seconds and keeps each device's passing
   results. A resume keeps the start of each saved window and can extend
   it with a longer deadline.
6. With `"boot_firmware": "keep"`, records RouterBOOT as kept and stops.
   With `"upgrade"`, continues to RouterBOOT on devices that pass RouterOS
   recovery and their applicable intent checks. Each device that needs
   RouterBOOT must pass its clock check before preparation and again before
   scheduling. The first
   clock check gets its own window of `--recovery-deadline` seconds, starting
   after RouterOS recovery and intent checks. Devices that pass reboot
   together and are checked again, including their applicable intent items.
   If registration or confirmation fails for a selected device, `apply`
   attempts to cancel that entire scheduled reboot.

An interactive terminal shows live progress on stderr: the step, the reboot
time, device counts and the devices still waiting, such as for SSH. Redirected
stderr gets timestamped progress lines. Each FAIL and ERROR is printed with
the device and its address.

Declining the approval ends the command with exit `1` and reboots nothing.

!!! warning "Stop `apply` only with Ctrl-C"

    Closing the terminal or killing the process leaves the scheduled reboots
    on the devices. Run `apply` in a session that survives a disconnect, such
    as tmux. If the process is gone, run `apply` again with the same record:
    it continues with the scheduled reboot, and Ctrl-C can still cancel it.

## Check the result

```text
PASS  upgrade.json
```

Exit `0` means PASS, `1` means FAIL, an observed mismatch, and `2` means ERROR,
missing evidence or a failed operation. One FAIL makes the group FAIL, even
when other devices complete RouterBOOT. The record gets PASS, with
`applied: true`, only after every required reboot and check has passed.
After each reboot a device passes when it has:

- the same identity and a fresh boot after the scheduled instant;
- the planned release, with every planned package enabled at that release;
- the same state on every Ethernet port as before the first reboot;
- the pending RouterBOOT version, after the RouterBOOT reboot.

Without an intent file, a passing upgrade ends with
`Firmware recovery passed · no intent file configured`.

### Port state

For each Ethernet port, `status`, `rate`, `full-duplex`, `sfp-module-present`
and the SFP part number and serial must equal the reading from before the
first reboot, where the device reports them. Networka reads again until the
recovery deadline. A port that still differs, or is no longer reported, gives
the device the verdict FAIL, and the output names the port and the field:

```text
RouterOS  switch2  172.30.142.3  FAIL  Port state differs from before the reboot: ether3 status "link-ok" -> "no-link"; ether3 rate "10Gbps" -> not reported; ether3 full-duplex true -> not reported.
```

`sfp-rx-power` and `sfp-tx-power` are saved in the record with the reading
before the reboot and the last reading after it, in thousandths of a dBm, and
are not judged.

To leave a port out of the comparison, name it with its device:

```bash
nw firmware apply upgrade.json --config devices.yml \
  --lead 120 --max-clock-skew 5 --recovery-deadline 600 \
  --exclude-port switch1:ether5 --exclude-port switch2:ether5
```

An excluded port is still read and saved with every reading, and it never
causes FAIL, also when the device no longer reports it. The device must be a
member of the group. `apply` prints the excluded ports before the approval
and at the end, and the record names them under `excluded_ports`, also in
each reading after the reboot. Exclusions apply to the RouterOS and the
RouterBOOT reboot. A rerun judges with the exclusions given to it; a saved
result stands as described below.

Keep `upgrade.json` with the change record. It holds the verdict of each
device and of the group, the plan's `boot_firmware`, the port readings, the
schedule replies, the package state, the excluded ports and the RouterBOOT
results. A record without `boot_firmware`, written before plans had it, is
applied as `"upgrade"`. Intent results are
saved as `os_checks` and `boot_checks`, or as `status: not_configured`
without an intent file. Each holds the results of the accepted readings
under `items` and, under `evidence`, each device's readings with the
replies, as under `devices` in the `evidence.json` of `nw intent run
--save`. A rerun keeps each result it replaces under
`superseded`. When a rerun prepares another RouterBOOT reboot for newly
eligible devices, the preceding round and its checks are saved under
`previous_routerboot_reboots`. Older records keep their original
full-group RouterBOOT intent checks. New RouterBOOT rounds record the
membership of their intent checks.

## Next steps

- Compare the complete device state before and after:
  [upgrade comparison runbook](upgrade-runbook.md).
- Write the recovery checks: [intent verification](intent.md).

## Troubleshooting

- **A port gives FAIL on a device that works.** Every difference counts,
  including a powered device that restarts with the switch and a cable that
  was connected or removed during the window. Choose a recovery deadline that
  covers the time such ports need, keep the ports unchanged during the
  window, and name a port whose state may change with `--exclude-port`.
- **ERROR with "Device did not return before the recovery deadline" or a
  failed session.** Once the device answers, run `apply` again with the same
  record and a `--recovery-deadline` that is longer than the time since the
  reboot. It continues the verification of the reboot that already happened.
  With a deadline that has already passed, the saved result stands. A device
  without a saved result, as after an interrupted `apply`, is verified within
  a new deadline from the start of the rerun. Newly eligible devices can
  proceed to RouterBOOT. Devices with a confirmed RouterBOOT schedule
  continue verification of that reboot from the record. Recovery checks
  for saved reboots run in scheduling order.
- **ERROR with "Timed out waiting for RouterBOOT clock checks".** The device
  clock did not return within `--max-clock-skew` before the clock check
  deadline. Fix time synchronization and run `apply` again with the same
  record. Devices whose clocks passed can complete RouterBOOT in the meantime.
- **`apply` was interrupted or a device stopped answering while scheduling.**
  `apply` removes the reboot from every device before the reboot time and
  prints `Reboot ... canceled on every device`; run `apply` again with the
  same record to schedule a new one.
- **The output says `reboot unknown`.** Networka could not confirm the removal
  on every device, so a device may still reboot. On each device, list the
  entries with `/system/scheduler/print detail where name~"^nwupgrade"` and
  remove them with `/system/scheduler/remove [find where name~"^nwupgrade"]`.
  Then read the running release of each device. This record schedules no
  further reboot: stage the devices that still run the old release again, as a
  group of their own and with a new record path.
- **A device must return to its earlier release.** Run `nw firmware downgrade`
  with the NPK file of that release while the device answers SSH. It does not
  restore the configuration. If the configuration changed, follow the
  [restore procedure](backups.md#restore-a-routeros-configuration) on the
  release that created the backup.
- **"Another upgrade has a reboot scheduled".** A device still holds a reboot
  from another record. Finish or cancel that upgrade first.
- **A fresh CHR in a lab stops answering SSH after its first upgrade.** A
  fresh CHR image lacks its v7 conversion flag, so its first package
  installation erases its VRFs, and a service bound to a removed VRF such as
  containerlab's `mgmt` stops listening. Prepare the image as described in the
  [CHR upgrade investigation](vendors/mikrotik/chr-upgrade-lab.md) before you
  configure the lab, or bind the service to `main` on the console after the
  reboot.
