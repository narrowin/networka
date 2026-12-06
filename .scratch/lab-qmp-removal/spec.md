# Drop Networka's QMP link workaround for mikrotik_chr

Status: **waiting**. Start only when the trigger below holds.

## Trigger

A containerlab release contains
[srl-labs/containerlab#3671](https://github.com/srl-labs/containerlab/pull/3671),
and the labs run that release. Check it with:

```bash
gh pr view 3671 --repo srl-labs/containerlab --json state,mergedAt,mergeCommit
```

```bash
gh release list --repo srl-labs/containerlab --limit 5
```

The PR is released once a release tag contains its merge commit. If the PR
was closed without merging, this spec is void.

## Why

- QEMU keeps the guest NIC up whatever happens to the container veth.
  Networka therefore sends QMP `set_link` itself so that RouterOS sees a cable
  or power action.
- #3671 makes the `mikrotik_chr` launcher do this on every carrier change: a
  peer `containerlab stop`, admin down at either end, or a missing veth. It
  checks every 100 ms.
- For `mikrotik_chr` ends, Networka's QMP call then duplicates the launcher's
  work. It also competes with the launcher for QMP port 5001, which the
  launcher holds for 0.1 s per change.

## Scope

The cleanup applies to `mikrotik_chr` (bridge-wired) ends only.

- vrnetlab VM kinds are wired with tc redirects, for example `mikrotik_ros` in
  `clabs/s3n.clab.yml`. #3671 does not cover them, so they keep the QMP path.
- `Lab.qemu()`, `qemu_layout`, `qmp_command` and `qmp_exchange` in `lab.py`
  stay as long as any tc-wired QEMU lab is in use.

Call sites to change or check:

| Where | Now | After |
| --- | --- | --- |
| `lab.py` `set_link` (about line 740) | `ip link set` plus QMP `set_link` for each QEMU end | For a `mikrotik_chr` end, `ip link set` on the container interface alone. QMP stays only for tc-wired ends. |
| `lab_power.py` `_nic` and `_facing` (lines 106 and 280) | QMP `set_link` on the guest NICs that face a powered-off node | Check how power-off parks the node's veths. If they lose carrier, as with `containerlab stop`, drop QMP for `mikrotik_chr` peers. |
| `lab_mobile.py` (line 183) | `qemu()` finds the capture TAP; no QMP | No change. |
| `tests/test_lab.py` | QEMU layout and QMP cases | Keep the tc cases. Adjust the `set_link` expectations for `mikrotik_chr`. |
| `docs/vendors/mikrotik/chr-upgrade-lab.md` | mentions QMP controls | Update the text on cable and power actions. |

## Decisions for the operator at that time

- **Release check:** how Networka confirms that a lab runs a containerlab
  with the fix. Options:
  - a minimum containerlab version, checked or documented;
  - reading the launcher in the node;
  - only documenting the requirement.
- **Old releases:** whether to keep the QMP fallback for `mikrotik_chr` on
  older containerlab releases, or to drop it outright.

## Timing to keep

- RouterOS's `running` flag, and pings to the port's address, still follow
  0.1–1.0 s after the carrier change. RouterOS refreshes the flag once per
  second.
- This lag was the same with Networka's own QMP, so outage limits keep their
  existing margin.

## Verification

Use a lab on the released containerlab:

- A cable down/up from either end, and a neighbour power-off/on: RouterOS
  shows the link change, and outage limits hold. Use the lab requalification
  runs.
- The tc-wired (`mikrotik_ros`) lab still gets its QMP `set_link`.
- Run the Networka test suite.

## Background

The containerlab change, its measurements and the ToFaRev review are in the
notes of the session that built #3671:
`chr-carrier-containerlab-change.md` and `chr-carrier-evidence/`.
