# One meaning per `nw` command and option

Status: settled by the operator on 9 December 2026 (rounds 1 and 2). Rule for
every package: YAGNI and KISS; the smallest change that makes the command do
one thing, and nothing built for later.

Facts: [research.md](research.md) has the first findings,
[fact-check.md](fact-check.md) the independent check of each one with every
place a fix touches. Where they differ, the fact check is right.

## Goal

Every `nw` command and option does one thing, does what its help says, and
means the same on every platform. Firmware has one upgrade workflow, and the
plan states what happens to the boot firmware.

## Settled decisions (round 1)

| ID | Decision |
|---|---|
| D1 | The RouterOS plan gets a required key `"boot_firmware": "upgrade"` or `"keep"`, with no default. A plan without it is refused with a message naming both values. `"keep"` makes `apply` skip RouterBOOT and its reboot. |
| D2 | `nw firmware upgrade` and `nw firmware vendors` are deleted, with `api/firmware.py` and the SDK export `upgrade_firmware`. |
| D3 | Cisco IOS and IOS-XE lose all firmware code, including `downgrade`. `downgrade` and `bios` stay for RouterOS only. This replaces the recommendation in `.scratch/architecture-review-20261205/review.md:163`. |
| D4 | `stage` and the `apply` approval prompt list each device with what changes (RouterOS from and to, RouterBOOT upgrade or keep). |
| D5 | No guard for RouterBOARD `auto-upgrade=yes`; the docs state the limit. |
| D6 | `stage` keeps requiring a named group on RouterOS; only the help text changes. |
| D7 | `nw config supported-types` is deleted. |
| D8 | The short flags `-c`, `-v`, `-s` on `platforms list`, `-v` on `list sequences` and `-o` on `sync ssh-config` are removed; `config update --config-dir` becomes `--config`. |
| D9 | `nw cli` keeps its name; `--use-sshpass` is removed. |
| D10 | `nw backup` is not changed here. |
| D11 | The spec lists the `nw-scicore` plans that need the new key; the operator edits them. |
| D12 | One spec. Firmware first, then the other commands, each as its own commit on `main` after the local checks. No push without the operator's word. |

## Settled decisions (round 2)

| ID | Decision |
|---|---|
| D13 | `apply` treats an upgrade record without `boot_firmware` as `"upgrade"`. |
| D14 | Unit tests for the plan key and the keep path go into `tests/test_routeros_upgrade.py`. |
| D15 | Every check that gates a Cumulus switch accepts `linux` and `cumulus_linux` through one helper. Checks for Linux hosts keep `linux`. |
| D16 | `config init` and `config update` generate the schemas from the installed models into the config directory. The `nw schema` group and the GitHub download are deleted. The repository's `schemas/` directory stays. |
| D17 | `nw diff TARGET config` is refused on a platform other than RouterOS, with an error naming the platform. |
| D18 | `nw diff --store-results/--results-dir` and `nw info --interactive-auth` are removed. |
| D19 | `--vendor` becomes `--platform` on `info` and `list sequences`; ADR 0024 is amended. `platforms list --vendor` stays. |
| D20 | The items under "Fixes that need no decision" are fixed without further questions. |
| D21 | The items under "Not in this spec" stay out. |

## Packages and owners

Five sessions work in parallel, each in its own worktree and branch, each
owning the files below and no others. Shell completion, the `--config` help
text, the help panels, the final CLI reference and the changelog merge are
done at integration, after the branches are merged.

| Package | Decisions | Owns |
|---|---|---|
| A. Boot firmware key | D1, D4, D5, D13, D14 | `api/routeros_upgrade.py`, `commands/routeros_upgrade.py`, `tests/test_routeros_upgrade.py`, `docs/routeros-upgrade.md`, `docs/upgrade-runbook.md`; the CHR lab run |
| B. Firmware removals and platform view | D2, D3, D6 help, the `nw platforms list` flags of D8, filter fix | `commands/firmware.py`, `commands/staged_firmware.py`, `api/firmware.py`, `api/__init__.py`, `platforms/`, `api/platforms.py`, `commands/platforms.py`, `scripts/generate_platform_docs.py`, `docs/vendors/`, `docs/library/index.md`, `README.md`, `docs/configuration.md`, `docs/adr/0029…` and their tests |
| C. Cumulus platform name | D15 | `api/cumulus_*.py`, `commands/cumulus_upgrade.py`, `intent.py`, `labtest.py`, `lab_reboot.py`, `docs/cumulus-upgrade.md` |
| D. Config, schemas, sync | D7, D16, `--config-dir` and `-o` of D8, `sync ssh-config --config`, root help | `commands/config.py`, `commands/schema.py`, `config.py`, `cli.py`, `commands/sync_ssh.py`, `common/table_providers.py`, `docs/ssh-config-sync.md` and their tests |
| E. Run, diff, info, list, cli | D9, D17, D18, D19, `-v` on `list sequences`, help fixes | `commands/diff.py`, `api/diff.py`, `client.py`, `commands/info.py`, `api/info.py`, `commands/list.py`, `api/list.py`, `commands/run.py`, `commands/ssh.py`, `docs/adr/0024…`, `docs/multi-vendor-support.md` and their tests |

## Work packages

### 1. Firmware

- D1: validate the key in `prepare_plan` (`api/routeros_upgrade.py:306-343`),
  save it in the record under `boot_firmware` (`routerboot` is taken), honour
  it in `plan_routerboot` (`1486-1496`) so a kept device is recorded with a
  passing verdict and `applied` still becomes true.
- D4: `stage` output and the prompt at `commands/routeros_upgrade.py:451-453`.
  Before the RouterOS reboot `stage` knows the running RouterBOOT only; the
  line says `RouterBOOT 7.12: upgrade after RouterOS` or `keep`.
- D2, D3: `commands/firmware.py` (upgrade 35-158, vendors 582-610, the
  non-RouterOS branches at 290-294 and 486-490), `api/firmware.py`, the SDK
  exports, `platforms/cisco_ios/operations.py` and
  `platforms/cisco_iosxe/operations.py` firmware methods,
  `platforms/base.py` abstract firmware methods, `MikroTikRouterOSOperations.firmware_upgrade`
  (the helpers stay; `downgrade` and `bios` use them).
- Registry: the `firmware_upgrade` capability goes, because no command uses
  it; `firmware_downgrade`, `bios_upgrade` and `.npk` stay for RouterOS. A
  `staged_firmware` flag marks RouterOS and Cumulus, and `nw platforms list`
  and `info` show it.
- Help: `stage` TARGET says "Named inventory group; Cumulus ONIE SSH also
  takes a device". `apply` options sit in a RouterOS and a Cumulus help
  panel, and the three RouterOS timing options say they are required. `PLAN`
  and `RECORD` get help text.
- Docs: `docs/routeros-upgrade.md` (plan example, command table, the `keep`
  limit with `auto-upgrade=yes`, the one-package limit of `downgrade`),
  `docs/vendors/mikrotik/index.md`, `docs/vendors/cisco/index.md`,
  `docs/library/index.md`, `README.md:65`, the generated platform tables, and
  the three sentences that name a "Cumulus `nw firmware upgrade` session"
  (`docs/configuration.md:70`, `docs/ssh-config-sync.md:137`,
  `docs/adr/0029…:7`). The released `[0.7.0]` changelog line stays.
- Tests that call deleted code are removed or pointed at `downgrade`
  (`fact-check.md`, F1 and F5 list them).
- `nw-scicore` (D11): every RouterOS plan JSON given to `nw firmware stage`
  needs `"boot_firmware"`; the runbooks
  `docs/scicore-routeros-runbook-2026-12-08.md` and
  `scripts/upgrade-first-management.sh` build them.

Check: local checks; CHR lab run of `stage` and `apply` with `"upgrade"`,
with `"keep"`, and with the key missing. The lab shows the refusal, the
record field, the per-device lines and PASS. It cannot show a kept RouterBOOT.

### 2. Removals outside firmware

- D7: `config supported-types`, its table provider and the unused copy in
  `commands/info.py:194-209`.
- D8, D9: the short flags, `--config-dir`, `--use-sshpass`.
- D16, D18, D19.

### 3. Fixes that need no decision

- `nw platforms list` applies every filter given; today only the first counts
  (`api/platforms.py:89-127`).
- Shell completion lists the real commands: `commands/complete.py:24-43` reads
  them from the app; the bash and zsh scripts are corrected; the stale copy in
  the repository root `shell_completion/` is deleted.
- `nw sync ssh-config` takes `--config` and writes where the other commands
  read (`NW_CONFIG_DIR`, then `config/`, then the OS default).
- Root help no longer names a global `--config`; `nw list` help no longer
  promises platform information; `nw run` help no longer says "RouterOS
  command".
- `backup` joins "Remote Operations", `sync` joins "Info & Configuration",
  `report` sits with `intent` and `test` once the other session's uncommitted
  `commands/report.py` has landed; until then `report` is left alone.
- `nw diff FILE FILE` is stated in the help.
- `--config` has one help text that says file or directory.
- `docs/library/index.md` lists every command with its Python entry point or
  "CLI only".

### 4. Not in this spec

Known and left as they are:

- Exit codes differ between commands for the same outcome (N7).
- The target argument accepts different forms per command: comma lists, IP
  addresses, one name (N6).
- `nw list … -o json` prints a table (C8).
- `nw backup` capability flags and what a backup contains (C7).
- `config update --check` against `--dry-run` elsewhere; `--store-results`
  against `--save`.
- Timing values and intent in the plan; digest approval for RouterOS.
- RouterBOOT-only plans, RouterOS downgrade through `stage`, deleting `bios`
  and `downgrade`.
- `nw report logs --replay`, which is another session's uncommitted work.

## How the work lands

- Work happens in a separate worktree of `main`, because this checkout holds
  another session's uncommitted `report.py`, `docs/reference/cli.md` and
  `docs/results.md`; a regenerated CLI reference must not pick up their help.
- Each commit passes `ruff check`, `ruff format --check`, `mypy src/` and
  `pytest`, regenerates `docs/reference/cli.md`, and adds its entry under
  `[Unreleased]` in `CHANGELOG.md` (`### Removed`, `### Changed`, `### Fixed`).
- The removals make the next release 0.8.0. This spec does not release.
