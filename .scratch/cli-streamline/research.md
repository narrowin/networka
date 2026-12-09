# Streamline the `nw` command set

Research on 9 December 2026 against `main` at `74c1bb9`. Nothing here is
decided; the decisions at the end wait for the operator.

## Summary

- `nw firmware` holds two firmware models. `stage`/`apply` writes an upgrade
  record, checks the group after the reboot and is the only one production
  runbooks call. `upgrade`/`downgrade`/`bios` push one file per device and
  write nothing. The architecture review of 5 December asked which RouterOS
  path to keep (question 3); that question is still open.
- What `stage`/`apply` supports differs by platform: Cumulus can downgrade
  through it, RouterOS cannot; RouterOS and Cumulus ONIE/VX refuse a single
  device although the help says "Named device or inventory group".
- Three commands answer "what is supported": `nw platforms list`,
  `nw firmware vendors` and `nw config supported-types`. Only the first is
  accurate, and none shows that Cumulus supports staged firmware.
- Across the other groups: short flags mean different things per command,
  RouterOS wording sits in generic commands, two schema commands write
  different files from different sources, and three groups have no help panel.

## Firmware commands today

| Command | Platforms | Code path | Check after the reboot | Upgrade record | Callers found |
|---|---|---|---|---|---|
| `upgrade DEV FILE` | RouterOS, IOS, IOS-XE | `api/firmware.py` → platform operations | RouterOS: running version only. Cisco: none | No | Docs only |
| `downgrade DEV FILE` | RouterOS, IOS, IOS-XE | Device work inside `commands/firmware.py` | Same as `upgrade` | No | Docs only |
| `bios DEV` | RouterOS | Device work inside `commands/firmware.py` | RouterBOOT `current-firmware` | No | Docs only |
| `vendors` | Lists the three above | Registry flags | n/a | n/a | Docs only |
| `stage TARGET PLAN RECORD` | RouterOS (group), Cumulus ONIE/VX (group), Cumulus ONIE SSH (device or group) | `api/routeros_upgrade.py`, `api/cumulus_*.py` | n/a | Writes it | `nw-scicore` runbooks and `scripts/upgrade-first-management.sh` |
| `apply RECORD` | RouterOS, Cumulus | Same | Release, packages, port comparison, RouterBOOT, intent | Updates it | Same |

"Callers found" covers `nw-scicore`, `containerlabs`, `mikrotik-mlag-testsuite`,
`nw-customers`, `nwos-ansible`, `ansible-mikrotik` and `mikrotik`: 9 calls of
`apply`, 8 of `stage`, none of the other four. Users of the published v0.7.0
outside these repositories are unknown.

## Firmware findings

| ID | Finding | Evidence |
|---|---|---|
| F1 | RouterOS has two upgrade paths with different safety. `upgrade` uploads one NPK, so extra packages (for example `container`, `wifi-qcom`) stay at the old release; `stage` refuses a package set that omits an installed package. | `platforms/mikrotik_routeros/operations.py:193-239`; `api/routeros_upgrade.py:506-511` |
| F2 | `stage` cannot downgrade RouterOS ("must upgrade the installed release") and has no RouterBOOT-only plan, so `downgrade` and `bios` are the only routes for those two jobs. Cumulus downgrades through `stage`/`apply` (5.14.0 to 5.11.5). | `api/routeros_upgrade.py:498-504`; `docs/cumulus-upgrade.md:3` |
| F3 | `stage` help says "Named device or inventory group", but RouterOS and Cumulus ONIE/VX require a named group. | `commands/staged_firmware.py:39`; `api/routeros_upgrade.py:139-141`; `api/cumulus_upgrade.py:299-301` |
| F4 | `apply` carries two disjoint option sets: `--lead`, `--max-clock-skew`, `--recovery-deadline`, `--intent`, `--exclude-port`, `--yes` for RouterOS; `--dispatch`, `--approve`, `--device`, `--receipt` for Cumulus. The three RouterOS timing values are required at run time yet shown as optional without a default. `--intent` is a Cumulus option on `stage` and a RouterOS option on `apply`. Approval is `--yes` on RouterOS and `--approve SHA256` on Cumulus. `PLAN` and `RECORD` have no help text. | `commands/staged_firmware.py:37-240`; `docs/reference/cli.md:619-671` |
| F5 | IOS and IOS-XE `upgrade`/`downgrade` report success once the reload is accepted, and no run on a Cisco device is recorded: no Cisco lab target, no evidence under `.scratch/`. | `api/firmware.py:166-170`; `.agents/local-test-targets.md` |
| F6 | `upgrade` prints "OK OK Firmware upload initiated…" and "FAIL FAIL Firmware upgrade failed to start…" on Cisco, because the API message and the CLI both add the prefix. | `api/firmware.py:169,181`; `commands/firmware.py:103,115` |
| F7 | `upgrade` goes through the API with a structured result; `downgrade` and `bios` do the device work in the CLI module, against the repository rule. The SDK exposes only `upgrade_firmware`. | `commands/firmware.py:161-580`; `docs/library/index.md:33-34` |
| F8 | `nw firmware vendors` lists only RouterOS, IOS and IOS-XE with the three single-file operations; it never mentions `stage`/`apply` or Cumulus. Its name uses "vendor", an _Avoid_ word for platform. | `commands/firmware.py:582-610`; `GLOSSARY.md:24` |
| F9 | Cumulus has two platform names. ONIE and VX require `linux`; ONIE SSH accepts `linux` or `cumulus_linux`; intent maps `cumulus_linux` to `linux`; the registry has no `cumulus_linux`. | `api/cumulus_upgrade.py:313,412`; `api/cumulus_preload.py:213`; `intent.py:102`; `platforms/registry.py` |
| F10 | Three docs name a "Cumulus `nw firmware upgrade` session"; no such command exists. They mean the ONIE session of `stage`/`apply`. | `docs/configuration.md:70`; `docs/ssh-config-sync.md:137`; `docs/adr/0029-…md:7` |

## Findings in the other command groups

| ID | Finding | Evidence |
|---|---|---|
| C1 | Three "what is supported" commands. `nw config supported-types` prints the same hard-coded "Network / SSH / show commands, config" for every row. `nw firmware vendors` see F8. `nw platforms list` reads the registry and is the accurate one. | `common/table_providers.py:270` |
| C2 | Short flags collide: `-c` is `--config`, but `--capability` on `platforms list` and `--config-dir` on `config update`; `-v` is `--verbose`, but `--vendor` on `list sequences` and `platforms list`; `-s` is `--save`, `--store-results` or `--status`; `-o` is `--output-mode`, but `--output` on `sync ssh-config`. | `docs/reference/cli.md` |
| C3 | RouterOS wording in generic commands. `nw run` help says "RouterOS command to execute". `nw diff DEV config` sends `/export compact` to every platform, including Cisco. | `commands/run.py:48`; `api/diff.py:215,398` |
| C4 | Two schema mechanisms. `nw config init --install-schemas` downloads schemas from GitHub `main` into the config directory, which can disagree with the installed release now that config models reject unknown keys. `nw schema install` generates them from the installed models into the current directory. `nw config update` also lists schemas as framework files. | `commands/config.py:548-625`; `config.py:2000-2015`; `commands/schema.py:98-124` |
| C5 | `nw list` help promises "platform information"; the group has only `devices`, `groups`, `sequences`. | `commands/list.py:95` |
| C6 | `nw backup`, `nw report` and `nw sync` have no help panel, so `nw --help` shows them in an unnamed "Commands" box above the grouped ones. | `commands/backup.py:131`; `commands/report.py:491`; `commands/sync_ssh.py:386` |
| C7 | `nw backup` is a group with one subcommand. It calls `create_backup` (registry capability `comprehensive_backup`); the `config_backup` capability and method have no command, yet `nw platforms list` shows both columns. | `api/backup.py:108`; `commands/platforms.py:67,137` |
| C8 | Options that do the same thing are spelled differently. `nw cli` uses `--auth interactive` where other commands use `-i/--interactive-auth`, and keeps `--use-sshpass` as an alias of `--auth password` (ADR 0024 keeps no alias). `--output-mode` help omits `json` although it is accepted. `-c` has five help texts. Upload, download, backup and the single-file firmware commands have no `--output-mode`. | `docs/reference/cli.md:206-248` |
| C9 | `nw report logs --replay` is an option, while `nw intent replay` and `nw test replay` are subcommands. This is in another session's uncommitted work; raise it there. | `git status` |
| C10 | `nw cli` opens tmux SSH panes; the name reads as "the CLI". Low priority. | `commands/ssh.py` |

## Proposed command tree

```text
nw run | info | diff | upload | download | cli
nw backup     config
nw firmware   stage TARGET PLAN RECORD      RouterOS, Cumulus
              apply RECORD                  RouterOS, Cumulus
              bios TARGET                   RouterOS RouterBOOT only
nw intent     run | check | replay
nw test       run | check | replay | summary
nw report     optics | logs
nw list       devices | groups | sequences
nw platforms  list | info                   the one view of platform support
nw config     init | validate | update      schemas generated from installed models
nw sync       ssh-config | explorer
```

Gone: `firmware upgrade`, `firmware downgrade`,
`firmware vendors`, `config supported-types`, the `nw schema` group.

## Decision 1: one firmware model (superseded by "Firmware design" below)

Classification: One-way door. It removes public commands of the v0.7.0
release, and RouterOS downgrade and Cisco firmware would stop being offered.

Problem: two firmware models, with different safety, cover overlapping jobs.

Desired outcome: an operator learns one firmware workflow, and every firmware
command checks the device after the reboot and writes an upgrade record.

Correction, 9 December: the first version of this file recommended deleting
`bios`. That was wrong; see "RouterBOOT without `bios`" below.

| Option | Impact | Confidence | Ease | ICE |
|---|---|---|---|---|
| A. Keep all six commands; fix help, docs and F6 only | 3: two RouterOS paths stay, the single-file one still leaves extra packages behind | 9: every defect read in the code | 9: text edits | 243 |
| B. Delete `upgrade`, `downgrade`, `bios`, `vendors` and all platform firmware methods | n/a | n/a | n/a | rejected: leaves RouterBOOT jobs with no automated path |
| B2. Delete `upgrade`, `downgrade`, `vendors` and the RouterOS and Cisco upgrade/downgrade methods; keep `bios` as the RouterBOOT-only command | 7: one upgrade workflow; RouterBOOT keeps a checked path | 7: no caller of the deleted commands in seven sibling repositories; unknown external v0.7.0 users | 8: deletions, docs and help regeneration | 392 |
| C. B2, then a same-release RouterBOOT-only plan in `stage`/`apply`, and delete `bios` only after the `apply` RouterBOOT round is proven on a physical RouterBOARD | 9: one workflow, no job lost, RouterBOOT gets an upgrade record | 4: the `apply` RouterBOOT round has no saved hardware run (issue 01) | 3: changes the 1,600-line apply engine | 108 |
| D. Prior review's recommendation: RouterOS on `stage`/`apply` plus `bios`, Cisco keeps `upgrade`/`downgrade` | 6: still two models; Cisco path stays unverified | 7: as B2 | 7: as B2, minus the Cisco part | 294 |

Recommendation: B2. It leaves one upgrade workflow and keeps `bios`, the
only automated RouterBOOT path for the cases `apply` cannot reach. C is the
follow-up once `apply` has upgraded RouterBOOT on a physical RouterBOARD.

## RouterBOOT without `bios`

Verified on 9 December by three investigators and two refuters reading the
code, the docs, `.scratch/` and `nw-scicore`.

- `apply` upgrades RouterBOOT after the RouterOS reboot. A device qualifies
  when RouterOS recovery and its intent checks pass and `current-firmware`
  differs from `upgrade-firmware`. `apply` then checks clocks, runs
  `/system/routerboard/upgrade`, reboots the qualifying devices together and
  requires `current-firmware` to equal the staged version
  (`api/routeros_upgrade.py:1486-1584`, `1028-1034`). Its check is stricter
  than `bios`: it also checks identity, release, packages and ports.
- A rerun of the same record finishes a device after a RouterBOOT clock
  timeout, a failed `stage_routerboot`, a dropped second clock check, a
  confirmed cancellation or an interrupted armed reboot.
- A rerun does not finish a device in these states, and a new `stage`
  refuses it because it already runs the release
  (`api/routeros_upgrade.py:497-504`):
  - RouterOS recovery or intent failed and its deadline passed
    (`933-942`, `1498-1504`);
  - the RouterBOOT reboot ran but `current-firmware` did not reach the staged
    version; the device stays in a saved round and is never staged again
    (`1421-1428`, `1501`);
  - the reboot cancellation ended `unknown`; every rerun stops at "Reboot
    registration needs reconciliation" and no code clears it (`1429-1440`);
  - the record is applied, or its group or addresses changed (`1150-1158`,
    `1182-1183`).
- `stage` cannot plan RouterBOOT alone, so RouterOS installed outside it
  (WinBox, Netinstall, a replacement switch) or a downgrade leaves RouterBOOT
  to `bios`. The `nw-scicore` RT-01/RT-02 runbook does exactly this: WinBox
  RouterOS upload, then a separate RouterBOOT upgrade
  (`nw-scicore/docs/scicore-routeros-rt01-rt02-runbook-2026-12-08.md:81-93`).
  All 57 customer MikroTik configurations set `auto-upgrade=no`.
- `nw run` cannot replace `bios`: it sends commands without answering the
  `[y/n]` prompt (`api/run.py:189,257,306`; `device.py:293-320`). This is read
  from the code, not tried on a device.
- No saved record shows `apply` upgrading RouterBOOT on physical hardware.
  Every saved RouterBOOT verdict is a CHR reading "device has no RouterBOOT".
  Issue `.scratch/upgrade-validation/issues/01-routerboot-round-unexercised.md`
  says the `please reboot` match was never seen in a real reply. Commit
  `ac98a67` says batches 29 and later ran the RouterBOOT continuation in
  production on 8 December; that run's record was not found. No record shows
  `bios` on physical hardware either.
- The CRS326 distribution pair still runs RouterOS and RouterBOOT 7.12
  (`nw-scicore/docs/scicore-dist-mlag-upgrade-research-2026-12-09.md:160`);
  its upgrade can prove issue 01 if its record is saved.

## Firmware design (supersedes Decision 1)

Worked out on 9 December after the operator asked what happens when RouterBOOT
must stay untouched, and how the commands stay consistent across platforms.
Three independent designs and two critics were compared; both critics rejected
a default of "upgrade", because the second reboot would stay implicit.

Facts behind it:

- `apply` has no opt-out. The RouterOS plan holds only `release` and `devices`
  (`api/routeros_upgrade.py:306-343`), and every RouterBOARD that passes
  recovery is planned for RouterBOOT (`1486-1504`).
- The approval prompt says "including needed RouterBOOT reboots" and names no
  device (`commands/routeros_upgrade.py:451-453`).
- Boot firmware is not a RouterOS-only idea: ROMMON (Cisco), Aboot (Arista),
  jfirmware (Junos), BIOS and CPLD on ONIE switches. What differs is who
  changes it: the operator on request (RouterOS, Arista, Junos), or the OS
  image (Catalyst 9000 IOS-XE, SR Linux).

Goal: `nw firmware` brings named devices to the firmware state a plan
declares, shows every change per device before approval, checks each device
after every reboot and writes an upgrade record. Platform differences live in
the plan and the registry, not in command names or flags.

Rules:

1. One workflow, `stage` then `apply`, for every platform.
2. The plan names each firmware component: `release` and `boot_firmware`.
   Where the platform has a boot firmware the operator can change (RouterOS
   today), `boot_firmware` is required, `"upgrade"` or `"keep"`, with no
   default. A plan without it is refused with the two values named. A platform
   without that component refuses the key.
3. `stage` records and prints one line per device, for example
   `sw1  RouterOS 7.12 -> 7.24.7  RouterBOOT 7.12 -> upgrade  2 reboots`, and
   `apply` prints the same list in place of today's prompt.
4. With `"keep"`, `stage` refuses a device whose RouterBOARD setting
   `auto-upgrade` is `yes`, because RouterOS would change RouterBOOT at the
   next reboot. Checking `current-firmware` afterwards cannot catch that.
5. The registry holds one firmware entry per platform (components, values,
   target kinds). `nw platforms info` prints it; `nw firmware vendors` goes.

Order, each later step gated by proof:

| Step | Change | Proof needed |
|---|---|---|
| 1 | Required `boot_firmware` key, the gate at `api/routeros_upgrade.py:1498`, the per-device change list, the `auto-upgrade` refusal, the registry firmware entry; delete `upgrade`, `vendors` and the Cisco firmware code | CHR lab for plan checks, record and output; the `auto-upgrade` read on one RouterBOARD |
| 2 | Save a record of the RouterBOOT round on the CRS326 pair (issue 01); then a same-release plan that runs only RouterBOOT; then delete `bios` | Physical RouterBOARD |
| 3 | RouterOS downgrade through `stage`/`apply`; then delete `downgrade` | CHR lab run of a scheduled `/system/package/downgrade` |

Not now: a `platform` key in the plan (waits for the Cumulus name, F9),
digest approval for RouterOS in place of `--yes`, timing values in the plan,
any change to the Cumulus commands.

Limits: one `boot_firmware` component fits RouterOS and Arista and roughly
Catalyst 9000. Junos and ONIE switches have several firmware layers; the key
would become a map of named layers when a platform needs that. Step 1 makes
every existing RouterOS plan fail until it gains the key, including the plans
in `nw-scicore`.

Classification: One-way door. Step 1 changes the plan format and removes
released commands.

Problem: `apply` changes RouterBOOT without being asked, and the only other
RouterBOOT path is a RouterOS-only command outside the upgrade record.

Desired outcome: the operator states the boot firmware choice in the plan,
sees it per device before approval, and the same key works on every platform.

| Option | Impact | Confidence | Ease | ICE |
|---|---|---|---|---|
| A. Leave as is and document that `apply` always upgrades RouterBOOT | 2: the surprise stays | 9: no code change | 10: docs only | 180 |
| B. An `apply` flag such as `--keep-routerboot` | 4: an opt-out, but outside the reviewed plan; a rerun without it upgrades; one more RouterOS-only flag | 8: one gate, read in the code | 9: one option | 288 |
| C. Required `boot_firmware` in the plan, change list, steps 1 to 3 | 8: explicit, recorded, platform-neutral; `bios` and `downgrade` go once proven | 7: gate and skip path read in the code; the `auto-upgrade` read and RouterBOOT round have no hardware run | 6: step 1 is contained, steps 2 and 3 touch the apply engine | 336 |
| D. Full redesign in one change: `platform` key, digest approval everywhere, timing in the plan, same-release plans, downgrade | 9: most consistent | 4: several unproven engine paths at once | 2: large change to code with little test coverage | 72 |

Recommendation: C, starting with step 1.

## Decision 2: the other removals and renames

Classification: Two-way door. Each is a contained change that git reverts;
`config supported-types` and `nw schema` are public commands but carry no
behaviour another command lacks.

Problem: duplicate and misleading commands and flags hide the real paths.

Desired outcome: one command per job and one meaning per short flag.

| Item | Change |
|---|---|
| C1, F8 | Delete `config supported-types` and `firmware vendors`. `nw platforms list` gains a staged firmware column and shows Cumulus. |
| F9 | One Cumulus platform name in inventory, registry, intent and firmware. Which name is an operator choice: `cumulus_linux` matches Scrapli, `linux` matches the lab inventories. |
| C2 | Drop the colliding short flags `-c` on `platforms list`, `-v` on `list sequences` and `platforms list`, `-s` on `platforms list`, `-o` on `sync ssh-config`; rename `config update --config-dir` to `--config`. |
| C3 | Generic help in `nw run`. `nw diff DEV config` uses the platform's configuration command, or refuses a platform without one. |
| C4 | One schema path: generate from the installed models into the config directory in `config init` and `config update`; delete the GitHub download and the `nw schema` group. |
| F3, F4 | `stage` help says "Named inventory group" (ONIE SSH also takes a device). `apply` options get a RouterOS and a Cumulus help panel; `PLAN` and `RECORD` get help text. |
| F10, C5, C6 | Fix the three docs, the `nw list` help and the help panels. |
| C8 | Drop `--use-sshpass`; state `json` in `--output-mode` help; one `-c` help text. |

## Not covered

- No device was contacted; the findings come from the code, the generated
  CLI reference, saved lab evidence and sibling repositories.
- `nw backup` (C7) needs its own look at what `create_backup` and
  `config_backup` should mean per platform before a change.
