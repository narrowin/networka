# Stage and verify a Cumulus Linux ONIE upgrade

Reinstall Cumulus Linux on Mellanox x86-64 switches through ONIE. Networka
checks the installer on each switch before the change and checks each switch
after it. An ONIE install replaces the NOS and the local configuration, so
you restore the configuration in both workflows.

| Your change | Workflow |
| --- | --- |
| 5.14.0 to 5.11.5, a downgrade | [SSH reinstall](#ssh-reinstall-from-5140-to-5115): Networka starts ONIE over SSH |
| Any other release change, such as from 5.6.0 | [Serial-console workflow](#serial-console-workflow): you start ONIE on each console |

[Install Networka](getting-started.md) first. From a checkout, prefix the
commands with `uv run --locked`.

When an intent file covers a group member, its device name must select the
same inventory entry as the group. Use unique device names or name the
group's source before the command:
`nw --inventory-prefer <source> firmware stage ...`. Networka stops before
opening a device session if the name is ambiguous or selects a different entry.

## SSH reinstall from 5.14.0 to 5.11.5

Use `nw firmware stage` for the qualified Mellanox AMD64 path. It
backs up SSH keys and copies the payload over strict SSH without invoking
ONIE. A separate `apply` stages, activates and requests a reboot during the
approved window. The first device is an explicit pilot. Each device gets
its own dispatch and confirmations. Cumulus Linux 5.6.0 uses the approved
serial-console procedure. [NVIDIA 5.14 ONIE commands](https://docs.nvidia.com/networking-ethernet-software/cumulus-linux-514/Installation-Management/Installing-a-New-Cumulus-Linux-Image-with-ONIE/)

### Preload the approved device or group

Use inventory entries registered as `cumulus_linux` or `linux`. Set
`general.ssh_strict_host_key_checking: true`, with the switch keys already
trusted in OpenSSH. Preload and dispatch use key authentication as
`cumulus`. Allow `decode-syseeprom`, reading the SSH host key files,
`onie-install` and `reboot` through the approved sudo configuration. In an
interactive terminal, enter the switch's sudo password when prompted.
Unattended preload requires noninteractive sudo for the relevant reads.
Review those permissions before the maintenance window. Keep serial access and the
rollback installer independently reachable while the switches are isolated.
Synchronize the control machine and device clocks for dispatch.

Pass the device or group as `TARGET`. The stage JSON names every approved
device, with the serial number and model from its EEPROM. The `startup` and
`provenance` paths are relative to the JSON. `provenance` identifies the
reviewed NVIDIA download and signature provenance.

```json
{
  "method": "onie-ssh",
  "provenance": {"path": "nvidia-download.txt", "sha256": "<SHA-256 of that file>"},
  "devices": {
    "pilot-device": {
      "serial": "<EEPROM serial number>",
      "model": "<EEPROM part number>",
      "address": "192.0.2.11/24",
      "gateway": "192.0.2.1",
      "startup": "pilot-device.yaml"
    }
  }
}
```

Networka pins the signed `cumulus-linux-5.11.5-mlx-amd64.bin` to SHA-256
`bcae5d6225c42b9044d64d4cf0891eb786327dd59d9bb66528b69ff9077c09e9`.

Use an NVUE startup file with a single `set` entry containing only these
management settings. The address, gateway and hostname must match the stage
JSON. `hashed-password` is the approved SHA-512 crypt hash. An optional
`full-name` is the only other setting Networka accepts.

```yaml
- set:
    interface:
      eth0:
        type: eth
        ip:
          address:
            192.0.2.11/24: {}
          gateway:
            192.0.2.1: {}
          vrf: mgmt
    system:
      hostname: pilot-device
      ssh-server:
        state: enabled
      aaa:
        user:
          cumulus:
            role: system-admin
            hashed-password: "<$6$ hash>"
```

Keep the startup files and bootstrap secrets in private operator storage.
An optional `--intent` file is bound to approval and must cover every
approved device. It can include carrier, bond, VLAN and forwarding checks.

```sh
nw firmware stage upgrade-group preload.json evidence \
  --image cumulus-linux-5.11.5-mlx-amd64.bin --intent restored-intent.yaml \
  --config inventory.yml
nw firmware apply evidence --status
```

Preload checks the running release, chassis, architecture, management
address and route. It saves `ssh-host-keys.tgz` and, if present, the
`cumulus` user's `authorized_keys` under each device in the private
upgrade record directory. It verifies the local copies against the device
checksums and checks the installer, startup YAML and target metadata at
their final device paths. A retry with the same inputs rechecks the backups
and files, and reuses matching uploads. Preserve the existing backups if
the device's keys or boot change and review before starting a fresh preload.

### Dispatch the pilot in the approved window

Use the [dispatch JSON fields below](#review-and-approve-dispatch) and add
`pilot` with the exact first device name. Pass it to `stage --dispatch` to
review it during staging, or run `apply --dispatch` without approval to review
it after preload. The review writes the dispatch plan to the record and
prints its `approval_sha256`. Keep independently reviewed
console access, platform eligibility, backup, restore and rollback evidence
for each device. The approval covers those file hashes, the exact target
and order, the preload and the maintenance window. For an SSH reinstall,
run `apply` inside the approved dispatch window.

```sh
nw firmware apply evidence --dispatch dispatch.json
nw firmware apply evidence --device pilot-device \
  --approve "$APPROVAL_SHA256" --config inventory.yml
```

Before dispatch, drain the device and confirm maintenance Go. Review the
two prompts, both of which default to No. The first stages the checked
installer and startup YAML with `onie-install -i IMAGE -t STARTUP`. The
second activates and reboots only after the ONIE status identifies the exact
release and paths and shows no ZTP script or package overrides. Networka
reads the status again after activation and records the reboot request
before sending it. If SSH disconnects during the reboot request, `apply`
returns exit status 2 with `reboot_outcome_unknown`. Run `apply` for the same
device without `--approve` when it returns, or check the console if recovery
is incomplete.

If you decline the second prompt, rerun the same command to review the
staged payload and its status. If a staging request has an ambiguous
outcome, or an activation request has already been recorded, consult
`apply --status` and reconcile on serial before proceeding. An exact staged
payload from this record can resume without staging it again.

### Verify management and restore forwarding

Watch the reboot on serial. Compare the new SSH host key fingerprint
against the device's console before trusting it. For first-boot access,
use a private inventory configuration with a trusted known-hosts file
for the new key and the approved bootstrap authentication. Keep the same
SSH destination and set `ssh_strict_host_key_checking: true`. Use a fresh
SSH connection to check the recovered chassis, boot ID, running and installed
release, management address and route, and successful NVUE startup.

```sh
nw firmware apply evidence --device pilot-device \
  --config bootstrap-inventory.yml
```

After management passes, restore the full forwarding configuration with
the approved Ansible playbook. Use the trusted session and the off-switch
copies to restore user keys and the original SSH identity according to the
site procedure. Do not reboot the device between the management check and the
final validation: Networka then ends the validation with ERROR. Check fresh
access again after restoring the keys. Compare
interfaces and bonds using the approved intent where supported. To compare
saved replies, collect the same commands before drain and after restoration,
for example `ip -j -d link show` using `nw run --store-results` with JSON
results, and compare them with `nw diff --structured --key ifname`. Review
LACP, MLAG, STP, VLANs and traffic as applicable before recording the verdict.

Prepare a validation receipt with `approval` (the plan SHA-256), `device`,
`operator`, `restored_at` (completion of the Ansible restore in RFC 3339),
`verdict` (`PASS` or `FAIL`), and file references `ansible` and
`validation` for the Ansible output and the reviewed forwarding and service
checks. Keep the receipt and evidence private. Verification checks those
file hashes and confirms management again. When an intent file was provided,
it runs the approved items for this device and external forwarding devices.

```sh
nw firmware apply evidence --device pilot-device \
  --receipt pilot-receipt.json --config inventory.yml
nw firmware apply evidence --status
```

The remaining devices can proceed in approved order after the pilot has a
recorded validation PASS. Dispatch each device before `dispatch_deadline`.
Finish its first-boot management verification, Ansible restore and final
validation before `recovery_deadline`. After that deadline, follow the
approved rollback procedure.

## Serial-console workflow

Use `nw firmware stage` and `nw firmware apply` with an inventory group of Mellanox x86-64 Cumulus Linux switches. Networka stages and verifies the approved bytes over SSH, binds the exact group and dispatch order to one approval, and checks the recovered devices. The operator installs and restores each switch from its independent serial console.

NVIDIA documents a clean ONIE install for Cumulus Linux 4.4.1 to 5.19.0. The install replaces the existing NOS and local configuration. Keep the target and rollback installers, the backups, and the reviewed restore files off-switch. Prove platform eligibility, Secure Boot requirements, console and installer-server access, config restore, and rollback on matching hardware. [NVIDIA upgrade guide](https://docs.nvidia.com/networking-ethernet-software/cumulus-linux-519/Installation-Management/Upgrading-Cumulus-Linux/#onie-image-upgrade) · [ONIE local file installation](https://docs.nvidia.com/networking-ethernet-software/cumulus-linux-519/Installation-Management/Installing-a-New-Cumulus-Linux-Image-with-ONIE/#install-using-a-local-file)

## Stage

Put the switches in a named inventory group with the `cumulus_linux` or `linux` platform and strict SSH host key checking. Use an account with SFTP access, space in its home directory for the installer, and permission to run `sudo -n decode-syseeprom`. Start with the checksum approved against your NVIDIA installer provenance.

The stage JSON contains `group`, `method` (`onie`), `release`, `sha256`, and a `devices` object keyed by the exact inventory names. Each device has a `packages` object mapping Debian package names to exact **target** versions and a `services` list of required systemd `.service` units. For example, `"services": ["switchd.service"]` requires that service to be active after restore. The running package versions and service state are recorded during staging.

Supply an [intent file](intent.md) with configuration checks for every switch and forwarding checks from two or more independent Linux devices. Route the ping checks across the affected network in both directions. Use `expected: {reachable: true}` and set each ping's source `interface`. Include the bond and VLAN checks that matter for the change. The intent file is saved with the report and bound to the approval.

```sh
nw firmware stage upgrade-group stage.json evidence \
  --image cumulus-linux-5.19.0-mlx-amd64.bin \
  --intent restored-intent.yaml --config inventory.yml
nw firmware apply evidence --status
```

Check for a staging `PASS` for the group. Networka verifies the file size and SHA-256 on each device and reads the boot ID, release, identity and required software before and after staging. The same stage command reuses a matching device file and records a new check. A changed group, SHA-256, software requirement, or intent needs a new report. Keep the report and referenced evidence files on the control machine or protected storage through the change.

## Review and approve dispatch

Write the dispatch JSON with these fields:

| Field | Required content |
| --- | --- |
| `change` | Operator-approved maintenance window or change reference |
| `dispatch_start`, `dispatch_deadline` | Earliest and latest permitted dispatch in RFC 3339 with a time zone |
| `recovery_deadline` | Latest time for management, release, software, configuration and forwarding checks to pass |
| `rollback_start_by`, `rollback_complete_by` | Latest rollback start and completion, with the rehearsed time reserved |
| `timing_evidence` | Hash-verified timing record for the exact hardware and recovery plan |
| `devices` | One object per staged device, listed in safe dispatch order |

The times must follow each other in the order of the table; only `rollback_start_by` may equal `recovery_deadline`.

Each dispatch device requires `device`, the staged EEPROM `serial`, its independent `console` route, and file references named `platform_eligibility`, `oob_rehearsal`, `backup`, `restore`, `rollback_image`, and `rollback_rehearsal`. A file reference is an object with `path` and `sha256`. Relative paths are resolved next to the JSON. Record exact chassis, ONIE and Secure Boot status, support eligibility, how to reach every console and both installers after the first device goes down, isolation and restore steps, and rollback rehearsal results. Give each device its own `console` value. The `rollback_image` file must be named `cumulus-linux-<release before the change>-mlx-amd64.bin`. A file's hash identifies the evidence reviewed by the operator. Its findings still need operator review.

```sh
nw firmware apply evidence --dispatch dispatch.json
nw firmware apply evidence --approve "$APPROVAL_SHA256" \
  --config inventory.yml
```

Review the complete plan and copy its `approval_sha256` into `APPROVAL_SHA256` after the operator authorizes the change. Approve before `dispatch_start`: Networka hashes the staged files on all devices again and refuses the approval if the window opens before it is done. Allow time for that. Check every serial console and the independent image path together before beginning the first disruptive step. Proceed in the approved order and only while the remaining consoles and fallback paths are ready. If the CLI is interrupted, use `apply --status` to review the recorded approval and reconcile console state. An approved report grants one handoff.

## Install, restore, and verify

During the approved dispatch window, follow the site runbook for each console. In ONIE Rescue, stop automatic installer selection, recheck chassis identity and the console, and download the approved target installer from the independent OOB server to a local ONIE path. Compute the SHA-256 on that file in ONIE. Proceed only if it matches the approved hash, then pass that **same local file** to `onie-nos-install`. Capture the UTC dispatch time, hash, command and outcome in the console log. After boot, restore the reviewed configuration, credentials, certificates, and services while isolated as required by the runbook. Confirm any new SSH host key through the console before updating the trusted keys. Rejoin links in the approved order.

Build a receipt JSON containing `approval` (the approved SHA-256) and `devices` keyed by inventory name. Each device has `state` (`installed`, `failed`, `unknown`, or `not_dispatched`) and `console_log` (a file reference). Include `dispatched_at` as an RFC 3339 timestamp and `installer_sha256` from the ONIE log for each confirmed install. Submit available devices as each result is known. Use `unknown` when the console cannot establish the outcome. Confirm `not_dispatched` only with console evidence after the dispatch window. An installer failure or missing evidence requires reconciliation on the affected console before any new dispatch.

```sh
nw firmware apply evidence --receipt receipt.json --config inventory.yml
nw firmware apply evidence --status
```

`apply --receipt` opens fresh SSH sessions, checks chassis identity, boot ID, installed image and running release, exact package versions and active services, then runs the approved intent. Run it again while restoring devices to update the evidence. The report preserves earlier readings and console receipts. Recorded management times are the time of the successful verification session. They bound when access was observed and depend on how soon verification was run. The dispatch spread comes from the console receipts, so use a common qualified time source. Exit status is 0 for `PASS`, 1 for a confirmed failure, and 2 for missing evidence or errors. Verify before the recovery deadline. Follow the approved rollback plan if recovery is incomplete at the cutoff.

For a Cumulus VX lab, `method: vx` stages a `cumulus-linux-<release>-vx-amd64-qemu.qcow2` disk image for transfer verification. Run `stage` without `--intent`, because VX staging takes only the image and the software requirements. The CLI rejects an ONIE handoff for that report. NVIDIA directs current simulation to DSX Air since standalone VX images are no longer released. [NVIDIA 5.19 release notes](https://docs.nvidia.com/networking-ethernet-software/cumulus-linux-519/Whats-New/#cumulus-vx)

```sh
nw firmware stage vx-group vx.json evidence \
  --image cumulus-linux-5.11.5-vx-amd64-qemu.qcow2 --config inventory.yml
nw firmware apply evidence --status
```

## Use an existing Cumulus upgrade record

Supply the same private evidence directory, or its `report.json`, as
`RECORD`. The existing manifest, dispatch plan, console receipt and approval
digest keep their formats. For a staged record, review the dispatch plan
with `apply --dispatch`. For an approved console handoff, continue with
`apply --receipt`. To read any saved record, use `apply --status`.
