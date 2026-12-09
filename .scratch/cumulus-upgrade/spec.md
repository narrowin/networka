# Staged upgrades through `nw firmware`

The operator chose one vendor-neutral command family. Sources were checked
against Networka main `26919f5` and the operator's local sciCORE runbook.
`nw firmware stage` and `nw firmware apply` are the existing staged upgrade
interface. They will select the platform implementation through the approved
plan and upgrade record. The earlier draft's `preload` subcommand is replaced
by the shared `stage` operation.

## Decision about the existing Cumulus command name

**Classification** Two-way door for local implementation. Removing an
existing public command from a release requires operator confirmation because
external scripts can depend on that spelling.

**Problem** The generic firmware workflow must account for published
`nw cumulus-upgrade` invocations and upgrade records during the transition.

**Desired outcome** Operators learn one command family. Existing RouterOS
invocations and records continue to work. Cumulus SSH, console and VX workflows
have an equivalent path under `nw firmware`.

| Option | Impact | Confidence | Ease | ICE |
| --- | --- | --- | --- | --- |
| Remove the Cumulus command registration when the generic flow passes verification | 9. The operator has one supported entry point for staged firmware across both platforms. | 8. Main has the implementation to reuse, and the repo and sciCORE docs identify concrete invocations to migrate. External callers may use that spelling. | 7. Route old records and the existing console and VX behavior through generic commands, update docs and verify both platform paths. | 504 |
| Keep the Cumulus command temporarily as a compatibility route | 6. Existing invocations continue to run during a transition. Operators still encounter two public spellings. | 8. The current wrapper is isolated and can call the same implementation as the shared commands. The maintained docs would have to describe a transition. | 7. Retain and check the older argument forms alongside the generic ones, then remove them in a separate change. | 336 |

**Operator decision** Remove the existing Cumulus command registration outright.
Keep the console and VX workflows and continue loading their existing records
through the generic CLI. Document how to migrate the old command sequence.
This updates the recommendation in the initial [research note](research.md).

## What the existing commands do

- **MikroTik staged firmware.** `nw firmware stage GROUP PLAN RECORD` checks
  the approved exact group, installed NPK set, newer release, architecture
  and the published SHA-256 values. It leaves RouterOS running, reads back
  the final files, and records the same boot and release. `nw firmware apply
  RECORD` prints the recorded group and asks for approval. It verifies identity,
  inventory, packages, port state and clock skew before a single coordinated
  Scheduler round. It checks a fresh boot, package and release correctness,
  port comparison and optional intent, then repeats recovery for a second
  coordinated RouterBOOT reboot only on affected devices. Its record
  distinguishes a canceled schedule, an unknown reboot result and a reboot
  whose verification can resume. Reuse the contract of checked files,
  explicit approval, verification and durable progress. [RouterOS workflow](../../docs/routeros-upgrade.md)
  · [RouterOS API](../../src/network_toolkit/api/routeros_upgrade.py)
  · [Port comparison ADR](../../docs/adr/0023-nw-firmware-apply-compares-port-state-across-the-reboot-itself.md)
- **MikroTik single-image firmware.** `nw firmware upgrade` and
  `nw firmware downgrade` dispatch to a platform operation. On RouterOS they
  verify the running release after a fresh boot. They have neither the staged
  record nor a pilot validation step. [Firmware CLI](../../src/network_toolkit/commands/firmware.py)
  · [Firmware SDK](../../src/network_toolkit/api/firmware.py)
  · [MikroTik package behavior](https://help.mikrotik.com/docs/spaces/ROS/pages/40992872/Packages)
- **Cumulus today.** `stage` checks and transfers the image. `plan` hashes
  the exact target, order, maintenance and recovery windows, independently
  reachable consoles, platform and rollback evidence, and intent. `apply`
  rechecks the prepared devices and grants a one-time console handoff before
  the dispatch window. `verify` accepts console receipts, reads fresh
  management, chassis, release, packages and services, then runs intent.
  `status` reads the report. The current staging target resolver accepts only
  `linux`. Its direct Paramiko session requires a username and password even
  though `nw run` uses the shared OpenSSH configuration. The SSH ONIE path
  must demonstrate key-only access with the registered `cumulus_linux`
  inventory. [Cumulus CLI](../../src/network_toolkit/commands/cumulus_upgrade.py)
  · [Cumulus API](../../src/network_toolkit/api/cumulus_upgrade.py)
  · [OpenSSH ADR](../../docs/adr/0022-command-sessions-and-file-transfer-follow-one-openssh-configuration.md)

## Shared command interface

| Existing command | Interface |
| --- | --- |
| `nw firmware stage TARGET PLAN RECORD` | Resolve the named target, choose its platform implementation from inventory and approved plan, and write staging evidence. Return the exact reviewed dispatch and its approval digest for SSH ONIE. |
| `nw firmware apply RECORD` | Load the upgrade record and select the platform implementation. Use the recorded phase to decide whether an invocation may dispatch, resumes verification, or records a supplied validation receipt. Present the exact approved device and action before every disruptive step. |
| `nw firmware upgrade` and `nw firmware downgrade` | Keep the existing single-image firmware operations. |

The RouterOS positional arguments, timing flags, approval prompt, port
comparison, `--yes`, exit status and old records keep their behavior. The
Cumulus SSH path uses the same `stage` and `apply` commands, with an explicit
ONIE SSH method in the plan and device selection on `apply`. An approval
token and the interactive confirmations are required before dispatch. A
receipt submitted to `apply` records validation and cannot request a reboot.
The saved record provides status without another subcommand. Legacy console
records keep the console handoff and receipt handling, and VX remains a
transfer-only method. Accept a named device or one homogeneous inventory
group and reject a mixed platform plan during local validation.

Put platform selection in the shared command module. Keep the RouterOS
Scheduler, package checks and RouterBOOT in its implementation, and the
Cumulus ONIE operations and recovery in theirs. Select `stage` from the
validated plan and inventory and select `apply` from the saved record. A
compatible old record keeps its original platform semantics. Share the CLI
operations and evidence contract, with each platform owning its reboot
behavior.

## Implementation steps

1. **Use existing `stage` to preload.** Route an explicit SSH ONIE method
   through `nw firmware stage TARGET PLAN RECORD`. Put the installer path,
   per-device inputs and dispatch evidence in or next to the supplied plan.
   Accept one named device or an exact named group. For a group, declare the
   first pilot in the plan and bind the inventory roster at stage time. A
   group upload can be approved before pilot dispatch. A one-device change
   uses the same workflow. At this
   step execute zero ONIE commands, including status. Check trusted SSH,
   chassis, running 5.14.0, x86-64 hardware, management address and route,
   the signed Mellanox AMD64 5.11.5 installer against its approved
   provenance, and each device's management-only startup YAML. Save the SSH
   host-key archive and the `cumulus` user's `authorized_keys` privately
   off-switch. Check their hashes and record when `authorized_keys` is absent.
   Upload the installer, startup YAML and metadata via private temporary names,
   verify their SHA-256 at the final paths, and recheck matching uploads and
   backups when resumed. Bind the record to identity, payload hashes, SSH
   destinations and optional intent. Before the drain, keep selected
   interface and bond readings for the state comparison after restoration.
   Use the same device, commands and selected fields across both readings.
   [Operator preload reference](../../../nw-scicore/scripts/preload-cumulus-5115.sh)
2. **Preserve the operator's SSH and sudo workflow.** Use Networka's shared
   OpenSSH options and SFTP, including strict trust, key auth mode, jump
   configuration and fresh sessions. The operator reference opens a terminal
   for the switch's current sudo password. Support that path for privileged
   checks and operations, and use noninteractive sudo where already
   provisioned. Keep the password entry on the SSH terminal and keep binary
   backups and startup files on the private transfer path. Lab verification
   must exercise the actual privilege path; production sudo permissions are
   outside this change. [OpenSSH options](../../src/network_toolkit/transport/openssh.py)
   · [Operator sudo procedure](../../../nw-scicore/docs/scicore-cumulus-reinstall-and-downgrade.md#tonight-monday-7-december-upload-and-back-up-keys)
3. **Have `stage` present the reviewable dispatch.** Reuse the existing Cumulus
   plan validation and approval digest. Require an explicit pilot first in
   the reviewed order and bind the approved scope, installer/startup
   hashes, maintenance window, recovery deadline and independent serial and
   rollback evidence. Keep the existing approval digest and preserve console
   and VX record compatibility. Review serial access and proof that the
   recovery image and approved restore files are available independently.
   [Cumulus approval code](../../src/network_toolkit/api/cumulus_upgrade.py)
4. **Use existing `apply` for one device during the window.** Recheck
   source identity, approved payload at final paths, current off-switch SSH key
   backups and ONIE status. Default the staging prompt to No. Use
   `onie-install -i IMAGE -t STARTUP` only after explicit approval. Save and
   judge the reply to `onie-install -s` for the exact release, both paths and
   any pending ZTP, package overrides or unrelated activation. Default the
   activate-and-reboot prompt to No. Activate only after approval, read status
   again and request reboot only after verified activation. Save the
   transition and reply before each next operation. Resume a known staged
   payload without staging it again. Once activation or reboot has been
   requested, use verification or serial reconciliation to resolve the
   outcome. A reboot reply is evidence that the request was sent. Recovery
   requires its own evidence. [Operator ONIE reference](../../../nw-scicore/scripts/upgrade-cumulus-5115.sh)
   · [NVIDIA 5.14 ONIE procedure](https://docs.nvidia.com/networking-ethernet-software/cumulus-linux-514/Installation-Management/Installing-a-New-Cumulus-Linux-Image-with-ONIE/#install-using-a-local-file)
5. **Use `apply` to resume recovery and record acceptance.** After a recorded
   reboot request, the same device can only resume verification. First verify
   the new SSH key through independent serial. Then use fresh trusted SSH with the approved
   bootstrap authentication, the correct chassis,
   new boot, running and installed release, static management address and
   default route, and NVUE startup. Then the approved Ansible playbook
   restores forwarding. Follow the site's procedure for restoring SSH
   identity and confirm fresh key-based access with the restored original
   identity. Use `apply` with the operator's validation receipt to record
   validation PASS with the Ansible evidence, the state comparison against
   the pre-drain readings, forwarding and service checks, and any approved
   Networka intent results. Reuse Linux
   interface, bond, VLAN and forwarding readers for `cumulus_linux` where
   their contracts match. Keep site MLAG, STP and service checks with their
   approved procedure. Block non-pilot dispatch until pilot validation PASS
   is durable. Keep the 5.6.0 source as a console procedure.
   [Operator management and pilot procedure](../../../nw-scicore/docs/scicore-cumulus-reinstall-and-downgrade.md#tomorrow-tuesday-8-december-stage-activate-and-verify)
   · [Linux intent readers](../../src/network_toolkit/platforms/linux/intent.py)
6. **Move the existing workflows to the generic CLI.** Remove the first pass's
   standalone `preload` registration and its docs. Reuse the tested preload,
   receipt, and ONIE handling from the draft. Preserve old upgrade record
   loading, RouterOS inputs and exit statuses, console and VX behavior, and
   the single-image commands. Provide the old-to-new invocation mapping.
   Apply the operator's decision on the old Cumulus name after verification,
   then regenerate CLI documentation.
7. **Verify through commands already used by operators.** Check existing
   command help, repository tests, docs, and exit behavior for RouterOS and
   console/VX Cumulus. Exercise SSH, backups, final-path retry verification
   and intent in the authorized lab. Qualify the exact 5.14.0 ONIE status and
   accepted package metadata, both prompts, pilot gate, interruption and
   resume, verified activation, reboot, first-boot trust and management, and
   full restore on an authorized matching Mellanox device. Check the lab's
   first-boot provisioning too, because NVIDIA documents that automatic ZTP
   can run with NVUE startup staging even with no staged ZTP script. The
   isolated SSH lab from the first pass checked transport, backup, transfer
   and intent.
   [NVIDIA NVUE startup staging and ZTP](https://docs.nvidia.com/networking-ethernet-software/cumulus-linux-514/Installation-Management/Installing-a-New-Cumulus-Linux-Image-with-ONIE/#install-using-a-local-file)
   Its VX guest failed to finish booting under software emulation. Treat the
   physical install and restore as pending until the matching lab run has
   evidence. Keep the sciCORE devices and `network-monitoring` read-only.


## Implementation verification

- The full existing suite passed under Python 3.15.2 (1,087 tests). Ruff lint
  and format checks, mypy, the offline CLI walkthrough, generated help,
  strict MkDocs and `git diff --check` passed.
- The former Cumulus command exits 2 as an unknown command. The generic
  CLI read a previously saved PASS VX record by both directory and
  `report.json` pathname, and refused its ONIE approval without changing
  the record. It also read an existing RouterOS upgrade record.
- A disposable CHR in `debian-clab` upgraded from RouterOS 7.24.7 to 7.25.2
  with the same `firmware stage` and `firmware apply` arguments as before.
  Its first package installation erased the lab management VRF. After the
  documented serial SSH binding workaround, `apply` verified recovery and
  recorded PASS. Reapplying the completed record returned PASS and left
  the record byte-for-byte unchanged. The OrbStack record is in
  `~/networka-shared-fw.bRoDew/upgrade.json`.
- On a disposable SSH node, the sudo terminal prompted for the lab password
  and the off-device archive and user keys passed integrity and mode checks.
  Full ONIE activation, reboot, first-boot management and Ansible restore
  require a matching Mellanox lab device. The console workflow was migrated
  using its existing implementation. A live console install was outside
  this lab verification.
