# Lab A: `boot_firmware` in the RouterOS plan (9 December 2026)

Package A of [../spec.md](../spec.md) (D1, D4, D13). Two CHR switches
(`topology.clab.yml`, lab `nw-laba-20261209`), RouterOS 7.24.7 -> 7.25.2, in
the OrbStack VM `debian-clab`. `nw` installed from this worktree's files
(`run.sh`). One deploy, two one-device groups (`run/devices.yml`):
`upgrade_group` (switch1) and `keep_group` (switch2), so both plans run at once.

```bash
orb -m debian-clab bash run.sh > run.out 2>&1
```

Full output: `run.out`. The plans (`run/plan-*.json`: release 7.25.2, the
`boot_firmware` value or none, and the arm64 NPK with its published SHA-256)
and the records (`run/upgrade.json`, `run/keep.json`) stay local: the
repository's secret scan flags the package digests in them.

## Outcome

| Plan | Command | Result |
|---|---|---|
| `run/plan-missing.json`, no `boot_firmware` | `stage` | `Set "boot_firmware" to "upgrade" or "keep".`, exit 2, no record written |
| `run/plan-upgrade.json`, `"upgrade"` | `stage`, `apply` | per-device line, PASS; record `boot_firmware: upgrade`, `applied: true` |
| `run/plan-keep.json`, `"keep"` | `stage`, `apply` | per-device line, PASS; record `boot_firmware: keep`, `applied: true`; progress title `RouterBOOT kept by the plan` |

Pasted from `run.out`:

```text
$ nw firmware stage upgrade_group plan-missing.json missing.json --config devices.yml
Set "boot_firmware" to "upgrade" or "keep".
exit 2
missing.json exists: no
$ nw firmware stage keep_group plan-keep.json keep.json --config devices.yml
Group keep_group  RouterOS 7.25.2
  switch2  172.30.143.3  RouterOS 7.24.7 -> 7.25.2  no RouterBOOT
PASS  keep.json
exit 0
record boot_firmware: keep
```

Approval prompt and end of `apply` for the keep plan (stdout and stderr):

```text
Group keep_group  RouterOS 7.25.2
  switch2  172.30.143.3  RouterOS 7.24.7 -> 7.25.2  no RouterBOOT
No intent file configured
Approve the coordinated reboots of these devices? [y/N]:
...
17:17:40Z  RouterBOOT kept by the plan · 03:36 elapsed · 1 queued
17:17:40Z  RouterBOOT kept by the plan · 03:36 elapsed · 1 passed
RouterOS: 1/1 verified · last verified switch2  172.30.143.3 +00:39 from schedule
Firmware apply elapsed 03:36 · Record keep.json
Firmware recovery passed · no intent file configured
PASS  keep.json
keep.json verdict pass | applied True | boot_firmware keep
  routerboot {"switch2": {"verdict": "pass", "evidence": {"status": "device has no RouterBOOT"}}}
```

## Not shown here

CHR has no RouterBOOT, so `"keep"` and `"upgrade"` act the same on it: the lab
shows the refusal, the record field, the per-device lines and PASS, not a kept
RouterBOOT. The `kept by the plan` result and the `RouterBOOT <current>: keep`
line are covered by unit tests in `tests/test_routeros_upgrade.py` only; they
need a physical RouterBOARD. An old record without `boot_firmware` is covered
by a unit test, not by this lab.

## Lab handling, not product behaviour

- The VM's `/etc/ssh/ssh_config` includes a file another lab left unreadable
  (`/etc/ssh/ssh_config.d/clab-ot-diode-breakout-01.conf`), so libssh refused
  every session with `bad configuration`. `run/devices.yml` sets
  `ssh_config_file: false`.
- containerlab writes `clab-nw-laba-20261209/` next to the topology, and nw
  read it as a second inventory; the run uses `run/` as its config directory.
- After the reboot the clab CHR serves SSH in the `mgmt` VRF; `fixer` in
  `run.sh` sets `/ip/service/set ssh vrf=main` on the console
  (`run/*-console.log`), as in `.scratch/port-monitor-20261205/apply-lab/run4`.
- The lab is destroyed after the run.
