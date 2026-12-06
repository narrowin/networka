# Stage and verify a Cumulus Linux ONIE upgrade

Use `nw cumulus-upgrade` with an inventory group of x86-64 Cumulus Linux switches. Networka stages and verifies the approved bytes over SSH, binds the exact group and dispatch order to one approval, and checks the recovered devices. The operator installs and restores each switch from its independent serial console.

NVIDIA documents a clean ONIE install for Cumulus Linux 4.4.1 to 5.19.0. The install replaces the existing NOS and local configuration. Keep the target and rollback installers, the backups, and the reviewed restore files off-switch. Prove platform eligibility, Secure Boot requirements, console and installer-server access, config restore, and rollback on matching hardware. [NVIDIA upgrade guide](https://docs.nvidia.com/networking-ethernet-software/cumulus-linux-519/Installation-Management/Upgrading-Cumulus-Linux/#onie-image-upgrade) · [ONIE local file installation](https://docs.nvidia.com/networking-ethernet-software/cumulus-linux-519/Installation-Management/Installing-a-New-Cumulus-Linux-Image-with-ONIE/#install-using-a-local-file)

## Stage

Put the switches in a named inventory group with the `linux` platform and strict SSH host key checking. Use an account with SFTP access, space in its home directory for the installer, and permission to run `sudo -n decode-syseeprom`. Start with the checksum approved against your NVIDIA installer provenance.

The stage JSON contains `group`, `method` (`onie`), `release`, `sha256`, and a `devices` object keyed by the exact inventory names. Each device has a `packages` object mapping Debian package names to exact **target** versions and a `services` list of required systemd `.service` units. For example, `"services": ["switchd.service"]` requires that service to be active after restore. The running package versions and service state are recorded during staging.

Supply an [intent file](intent.md) with configuration checks for every switch and forwarding checks from two or more independent Linux devices. Route the ping checks across the affected network in both directions. Use `expected: {reachable: true}` and set each ping's source `interface`. Include the bond and VLAN checks that matter for the change. The intent file is saved with the report and bound to the approval.

```sh
uv run nw cumulus-upgrade stage evidence stage.json cumulus-linux-5.19.0-mlx-amd64.bin \
  --intent restored-intent.yaml --config inventory.yml
uv run nw cumulus-upgrade status evidence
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

Each dispatch device requires `device`, the staged EEPROM `serial`, its independent `console` route, and file references named `platform_eligibility`, `oob_rehearsal`, `backup`, `restore`, `rollback_image`, and `rollback_rehearsal`. A file reference is an object with `path` and `sha256`. Relative paths are resolved next to the JSON. Record exact chassis, ONIE and Secure Boot status, support eligibility, how to reach every console and both installers after the first device goes down, isolation and restore steps, and rollback rehearsal results. A file's hash identifies the evidence reviewed by the operator. Its findings still need operator review.

```sh
uv run nw cumulus-upgrade plan evidence dispatch.json
uv run nw cumulus-upgrade apply evidence dispatch.json --approve "$APPROVAL_SHA256" \
  --config inventory.yml
```

Review the complete plan and copy its `approval_sha256` into `APPROVAL_SHA256` after the operator authorizes the change. The plan's times must be in the future. Allow time to hash the staged files on all devices before the dispatch window opens. Check every serial console and the independent image path together before beginning the first disruptive step. Proceed in the approved order and only while the remaining consoles and fallback paths are ready. If the CLI is interrupted, read `status` for the durable approval and reconcile console state. An approved report grants one handoff.

## Install, restore, and verify

During the approved dispatch window, follow the site runbook for each console. In ONIE Rescue, stop automatic installer selection, recheck chassis identity and the console, and download the approved target installer from the independent OOB server to a local ONIE path. Compute the SHA-256 on that file in ONIE. Proceed only if it matches the approved hash, then pass that **same local file** to `onie-nos-install`. Capture the UTC dispatch time, hash, command and outcome in the console log. After boot, restore the reviewed configuration, credentials, certificates, and services while isolated as required by the runbook. Confirm any new SSH host key through the console before updating the trusted keys. Rejoin links in the approved order.

Build a receipt JSON containing `approval` (the approved SHA-256) and `devices` keyed by inventory name. Each device has `state` (`installed`, `failed`, `unknown`, or `not_dispatched`) and `console_log` (a file reference). Include `dispatched_at` as an RFC 3339 timestamp and `installer_sha256` from the ONIE log for each confirmed install. Submit available devices as each result is known. Use `unknown` when the console cannot establish the outcome. Confirm `not_dispatched` only with console evidence after the dispatch window. An installer failure or missing evidence requires reconciliation on the affected console before any new dispatch.

```sh
uv run nw cumulus-upgrade verify evidence receipt.json --config inventory.yml
uv run nw cumulus-upgrade status evidence
```

`verify` opens fresh SSH sessions, checks chassis identity, boot ID, installed image and running release, exact package versions and active services, then runs the approved intent. Run it again while restoring devices to update the evidence. The report preserves earlier readings and console receipts. Recorded management times are the time of the successful verification session. They bound when access was observed and depend on how soon verification was run. The dispatch spread comes from the console receipts, so use a common qualified time source. Exit status is 0 for `PASS`, 1 for a confirmed failure, and 2 for missing evidence or errors. Verify before the recovery deadline. Follow the approved rollback plan if recovery is incomplete at the cutoff.

For a Cumulus VX lab, `method: vx` stages a `cumulus-linux-<release>-vx-amd64-qemu.qcow2` disk image for transfer verification. Run `stage` without `--intent`, because VX staging takes only the image and the software requirements. The CLI rejects an ONIE handoff for that report. NVIDIA directs current simulation to DSX Air since standalone VX images are no longer released. [NVIDIA 5.19 release notes](https://docs.nvidia.com/networking-ethernet-software/cumulus-linux-519/Whats-New/#cumulus-vx)
