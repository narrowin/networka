# Fact check of the CLI findings

Run on 9 December 2026 by seven independent checkers against `main` at `b7df68f`.
Each tried to refute a finding of `research.md` and listed every place a fix touches.
N1 to N13 are findings the research missed. Nothing was edited and no device was contacted.


# CLUSTER ['C4']

## C4 [partly]
CORRECTION: The core claim holds: there are two schema writers, `config init` downloads from GitHub main, and `nw schema install` generates from the installed models into the current directory. Four corrections. (1) The `config.py` citation should be `src/network_toolkit/config.py:1971-1991` (generate_json_schema) and `1994-2104` (export_schemas_to_workspace), not 2000-2015. The `schema.py` citation of 98-124 covers only the implementation; the group itself is lines 16-83. (2) `nw config update` does not write schemas at all. Only its help text (`commands/config.py:1401-1402`) lists `schemas/*` as framework files. `_config_update_impl` (854-1083) shallow-clones GitHub main and compares `config/sequences/**/*.yml` only. The first-run baseline (`rglob("*.yml")`, line 918) never picks up the JSON schemas. `classify_file` (`common/file_utils.py:58,87-92`) marks `schemas/**` and `.vscode/**` as FRAMEWORK, but no code path ever updates them. So the help text promises something the command does not do. (3) The repo's `schemas/` on main is not out of date today: I generated a fresh set in a temp directory and all three files are byte-identical to HEAD (b7df68f) and origin/main. They are kept current by hand only, with no hook, script or test. (4) The drift risk is real and already happened. The schemas at v0.6.1 differ from HEAD, and HEAD adds `ssh_config_host`, which the 0.6.x models (extra-key rejection since ec5d325, in v0.6.0) refuse. So a 0.6.x user running `config init --install-schemas` today gets schemas that disagree with their release. The finding also misses these: `nw schema info` tells users to run `nw schema update`, which does not exist (`schema.py:147`). The bash and zsh completions offer `schema update info`, but the real subcommands are `install` and `info` (bash_completion_nw.sh:335-348, zsh_completion_nw.zsh:103-106). The `schema install` handler is a function named `update` (`schema.py:25`). The VS Code globs written by both paths (`config/config.yml`, `config/devices/*.yml`, `config/groups/*.yml`) fit the repository checkout layout (repo has `config/`). They do not fit the layout `nw config init` creates and docs/configuration.md:9-28 documents (`config.yml`, `devices/`, `groups/` directly in the networka config dir). I infer from the layout that the `.vscode/settings.json` that `config init` writes into the config dir associates no file; I did not test this in VS Code. `devices.yml` is also mapped to the full network-config schema in both writers.
EVIDENCE: What each path writes:
- `nw config init --install-schemas` (`commands/config.py:548-632` install_editor_schemas, called at 817-831; option 1214-1220; interactive prompt defaults to yes at 772-777). It downloads 3 files via urllib from `https://github.com/narrowin/networka/raw/main/schemas` (line 569) into `<config dir>/schemas/`. A failed download is only logged at debug level (588-590). It merges `yaml.schemas` into `<config dir>/.vscode/settings.json` even if every download failed, and returns the download count.
- `nw schema install` (`commands/schema.py:24-53` -> `_schema_update_impl` 86-104 -> `config.export_schemas_to_workspace` `config.py:1994-2104`). It generates from `NetworkConfig.model_json_schema()` (`config.py:1991`). It writes `./schemas/{network,device,groups}-config.schema.json` and `./.vscode/settings.json` in the CURRENT directory and makes no network call.
- `nw schema info` (`schema.py:56-80,107-147`) checks those 4 files in the current directory only. In the repo root it printed "All schema files present and configured".
- `nw config update` writes sequences only (`config.py:932-1071`).

Source of the repo's `schemas/`:
- Generated output in a temp dir matched `schemas/*.json` at HEAD and origin/main.
- `git diff v0.6.1 HEAD -- schemas` shows `ssh_config_host` added.
- `git log -- schemas` shows hand-committed updates (38f83f7, 204ab67, ec5d325, ...).
- No pre-commit hook or script regenerates them; `.pre-commit-config.yaml` only has generate-cli-docs.
- `schemas/` is not in the wheel (`pyproject.toml:97-104`).

Registration: `cli.py:35,165`; `rich_help_panel="Info & Configuration"` at `schema.py:83`. `uv run --locked nw schema --help` lists install and info.

Docs:
- docs/configuration.md:256-257 tells users to run `nw schema install` and `nw schema info`.
- docs/development.md:55,70 passes `--no-install-schemas`.
- docs/reference/cli.md:47 (group list), 355 and 385 (init), 735-795 (`nw schema`). This file also has uncommitted edits from another session.
- CHANGELOG.md:122 (0.6.0) names both writers.
- No hits in GLOSSARY.md, docs/adr, docs/library, api/__init__.py or api/client.py.
- `.github/CODEOWNERS:15-17` owns `/schemas/`.
- `.agents/skills/networka-review/references/correctness.md:19` mentions "generated schemas".
- The repo's tracked `.vscode/settings.json:41-54` uses the same globs.

Tests:
- tests/test_config_init_impl.py:21 (import), TestSchemaInstallation 243-296 (test_install_editor_schemas_success, test_install_editor_schemas_existing_settings; both mock urllib.request.urlopen), and 465-478 test_config_init_impl_with_schemas (mocks install_editor_schemas).
- tests/test_complete.py:72-89 test_list_commands_returns_expected_commands expects "schema".
- No test covers `nw schema install`/`info`, export_schemas_to_workspace or generate_json_schema.
- tests/test_config_update.py has no schema assertions.
FIX SCOPE: Source:
- Delete `src/network_toolkit/commands/schema.py` (1-147).
- `src/network_toolkit/cli.py:35,165`: drop the import and register call.
- `src/network_toolkit/commands/complete.py:30-45` (`_list_commands`): drop "schema".
- `src/network_toolkit/config.py:1994-2104`: export_schemas_to_workspace takes a target directory instead of `Path("schemas")`/`Path(".vscode")` in the current directory. Rename it, since "workspace" no longer fits. Fix the globs to the config-dir layout (`config.yml`, `devices/*.yml`, `groups/*.yml`) and drop the `devices.yml` -> network schema mapping.
- `config.py:1971-1991` generate_json_schema stays.
- `src/network_toolkit/commands/config.py`:
  - 548-632: replace the urllib download with a call to the generator; drop `import urllib.request` and the GitHub URL at 569.
  - 772-777: prompt text.
  - 817-831: messages, including "No schema files could be downloaded".
  - 1214-1220 and 1233: init help.
  - 854-1083 (`_config_update_impl`): add schema regeneration. It must run before the early returns at 911-930 (no manifest), 963-966 (no repo sequences) and 1014-1018 (no updates). It must not depend on the git clone, and it must not write under `--check` (1025-1027) or `--list-backups`.
  - 1388-1403: update help, so the `schemas/*` line becomes true.
- `src/network_toolkit/common/file_utils.py:58,87-92`: the `schemas/**` and `.vscode/**` FRAMEWORK patterns can stay, or be removed if regeneration is unconditional. `.vscode/settings.json` holds user keys too; the merge must keep preserving them, as both writers do now.

Shell completion:
- `src/network_toolkit/shell_completion/bash_completion_nw.sh:64` ("schema" in the top-level list) and 335-348 (the case block).
- `src/network_toolkit/shell_completion/zsh_completion_nw.zsh:103-106`.

Tests:
- tests/test_config_init_impl.py:21 import (if the name changes).
- TestSchemaInstallation 243-296: both tests patch `urllib.request.urlopen` and need rewriting to assert generated content, or removal.
- 465-478 test_config_init_impl_with_schemas survives if the name `install_editor_schemas` is kept.
- tests/test_complete.py:87: remove "schema".
- tests/test_config_update.py: no change is required unless regeneration changes the output those tests assert ("No updates available", "Created baseline manifest"). Per the user's rule, add no new test infrastructure unless asked.

Docs:
- docs/configuration.md:254-257: replace the `nw schema` lines with `nw config init --install-schemas` / `nw config update`.
- docs/development.md:55,70: flag unchanged.
- docs/reference/cli.md: regenerate with `uv run --locked python scripts/generate_cli_docs.py` (pre-commit hook generate-cli-docs). The file carries another session's uncommitted edits, so regenerate after they land or commit from a separate index.
- CHANGELOG.md [Unreleased]: a Removed entry for `nw schema install`/`nw schema info`, plus a Changed entry saying `config init --install-schemas` and `config update` write schemas generated from the installed version into the config directory with no download. CHANGELOG.md:122 is shipped history; leave it.

Other:
- Repo `schemas/` and `.vscode/settings.json:41-54`, `.github/CODEOWNERS:15-17` and `.agents/skills/networka-review/references/correctness.md:19`: only if the operator drops the repo copy.
- No SDK exports (api/__init__.py, client.py, docs/library), GLOSSARY.md or ADR mention schemas, so nothing to change there.
- scripts/: only generate_cli_docs.py runs; no schema script exists.
RISKS: Lost with `nw schema`:
- The only way to regenerate schemas without rerunning `config init`. The planned `config update` regeneration replaces it, but today `config update` needs git and network for sequences, so regeneration must be split from the clone.
- Writing schemas into the current directory. This is the only placement whose globs match a project checkout with a `config/` subdirectory, which is the repository's own layout. Developers likely regenerate the repo's tracked `schemas/` with `nw schema install` from the repo root.
- `nw schema info`. Low value: it checks the current directory only and points to a nonexistent command.

After the change, nothing regenerates the repo's `schemas/`. If those files stay, they go stale silently. Old releases already download them (released versions fetch from main), so their content still matters to 0.6.x/0.7.0 users until those versions age out.

Where files should land: docs tell users to keep `config.yml`, `devices/`, `groups/` and `sequences/` in the platform config dir (docs/configuration.md:9-28; getting-started.md:44-48) and pass `--config` for other dirs. So the config directory is the right target, with globs rewritten to that layout (`config.yml`, `devices/*.yml`, `groups/*.yml`). VS Code applies that `.vscode/settings.json` only when the config dir itself is opened as the workspace root. A user who keeps an inventory in a git repo and opens that repo gets nothing. For `config update -c <dir>` and `config init <dir>` the target should be that directory.

Behaviour changes:
- `config init --install-schemas` stops making a network call, and the result count no longer depends on downloads.
- Regenerating on every `config update` rewrites `.vscode/settings.json` `yaml.schemas` and drops any user edit to that key; other keys are preserved.
- The CLI reference regeneration collides with another session's uncommitted cli.md edits.
DECISIONS: 1. Remove `nw schema install`/`info` with no alias (ADR 0024 keeps no alias for renamed terms; this is a removal, so a CHANGELOG Removed entry is enough), or keep `install` one release.
2. Keep the repo's `schemas/` directory and its tracked `.vscode` mapping (then add a regeneration step, such as a pre-commit hook like generate-cli-docs, or accept manual upkeep), or delete it. Released 0.6.x/0.7.0 clients still download from `raw/main/schemas`, so deleting it makes their `--install-schemas` write only `.vscode/settings.json` with a debug-level failure.
3. Should `config update` regenerate schemas always, only when `schemas/` already exists, or only when they were installed (manifest)? Should it skip under `--check`?
4. Should the default for the interactive `config init` schema prompt stay yes?
5. Glob targets: the config-dir layout only, or both the config-dir and `config/` checkout layouts.

EXTRA: Commands run (all read-only for the repo): `nw schema --help`, `nw config update --help`, `nw schema info` (repo root). I ran export_schemas_to_workspace in a mktemp directory to compare generated schemas with `schemas/` at HEAD, origin/main and tags v0.5.2-v0.7.0. HEAD equals origin/main (b7df68f). I ran `git fetch origin main` (a network read; no local change except remote refs). I did not consider other sessions' uncommitted changes in docs/reference/cli.md, docs/results.md, commands/report.py and api/logs*.py. The C4 fix row in research.md line 254 matches this plan, except that `config update` currently has no schema step to keep; it must be added. The temp dir /var/folders/x7/k427cybs6w5ct2yzf3p4wkjm0000gn/T/tmp.cXUELXNtXi holds the generated comparison files and can be deleted.


# CLUSTER ['F2', 'F3', 'F4']

## F2 [confirmed]
CORRECTION: Line range is api/routeros_upgrade.py:497-504 (the require sits at 499-504, message at 503). The check is a strict tuple `<`, so it refuses both a downgrade and a same-release plan; that is why no RouterBOOT-only plan exists. Nothing in prepare_plan (306-343) reads any key other than `release` and `devices`, and unknown keys are silently ignored. That matters for the planned fix: nw 0.7.0 would accept a plan carrying "boot_firmware": "keep" and still upgrade RouterBOOT. The Cumulus models already refuse unknown keys (cumulus_upgrade.py:40, `extra="forbid"`), so Cumulus already refuses a stray boot_firmware. The Cumulus downgrade claim is confirmed (docs/cumulus-upgrade.md:3, 'SSH reinstall from 5.14.0 to 5.11.5').
EVIDENCE: api/routeros_upgrade.py:497-504 requires `tuple(current) < tuple(release)`. prepare_plan 306-343 reads only plan["release"] and plan["devices"]. The RouterBOOT round has no opt-out: plan_routerboot 1486-1496, the gate comprehension 1498-1503, candidates 1504-1508, prepare 1528-1558, reboot 1559-1586, and `applied` set at 1587-1589. The approval prompt names no device: commands/routeros_upgrade.py:451-454. read_device 252-281 sets routerboard={"routerboard":"no"} for CHR before any RouterBOARD read and otherwise saves fields() of `/system/routerboard/print`. fields() (170-171) drops non key:value lines, so the ';;; ... please reboot' note is not kept in the record. `auto-upgrade` lives under `/system routerboard settings` (confirmed in customer exports, e.g. nw-organizational/.../h11-deploy/config.rsc:701-702) and is not read anywhere in src. tests/test_routeros_upgrade.py has 9 tests (port_changes, excluded_ports, recover port comparison, _ApplyDisplay progress); all pass; none touch prepare_plan, stage, apply or RouterBOOT.
FIX SCOPE: Planned fix (required plan key boot_firmware = "upgrade" | "keep"):
1. Validate in api/routeros_upgrade.py prepare_plan (306-343), next to the release check at 308-312: `require(plan.get("boot_firmware") in ("upgrade", "keep"), 'Set "boot_firmware" to "upgrade" or "keep".')`. Use require, not plan[...]: a missing key would otherwise surface as the bare KeyError text "'boot_firmware'" through commands/routeros_upgrade.py:411-414, which is how a missing "release" fails today.
2. Save in stage(): add "boot_firmware": plan["boot_firmware"] to the record dict at 477-488. Use a top-level key; "routerboot" (per-device apply results, 1552-1557) and "previous_routerboot_reboots" are already taken.
3. Single gate: plan_routerboot (1486-1496). After the `board["routerboard"] == "no"` return and after reading current/wanted, add `if record.get("boot_firmware", "upgrade") == "keep": return {"status": "kept", "current-firmware": current, "upgrade-firmware": wanted}`. _outcome wraps this as verdict pass, so the device never enters candidates (1504-1508). That skips the clock wait (1509-1526), prepare (1528-1551) and the reboot (1559-1586). record["routerboot"][name] is saved as {verdict: pass, evidence: {status: kept, ...}} through the existing replace at 1552-1557. decisions["routerboot_prepare"] becomes pass at 1558. before_boot stays empty, so record verdict = verdict(decisions) = pass and applied=true at 1587-1589. No other decision key is added for a kept device; RouterOS and RouterOS intent decide.
4. An old record without the key must be treated as "upgrade" in apply. That is the semantics the 0.7.0 prompt approved, and a record whose RouterOS reboot already ran cannot be restaged: stage refuses the same release at 497-504. Refusing old records would strand those devices with bios as the only exit. The `.get(..., "upgrade")` default applies only to records, never to plans.
5. Stage output: commands/routeros_upgrade.py stage (408-415) prints only `PASS path` today. Add one line per device from result["staging"][name]["evidence"]["before"]: version -> release and routerboard. Per device, stage can know before the RouterOS reboot: routerboard yes/no (CHR = no); model, serial, current-firmware and upgrade-firmware from /system/routerboard/print. On an un-upgraded device, upgrade-firmware equals the bundled firmware of the running RouterOS, not of the target. So stage can print 'RouterBOOT <current> -> firmware of RouterOS <release>' or 'RouterBOOT <current> kept', and for CHR 'no RouterBOOT'. It cannot print the exact target RouterBOOT version, which is read after the OS reboot (1491-1492). It also cannot print '2 reboots' with certainty: a device whose current-firmware already equals the post-upgrade upgrade-firmware gets status current and no second reboot.
6. Apply prompt: commands/routeros_upgrade.py:443-454 replaces the device list and the generic confirm text with the same per-device lines, built from staged["staging"] and staged.get("boot_firmware"). For an old record, print 'RouterBOOT upgrade (record has no boot_firmware)'.
7. Optional display: STEPS (27) and PHASES["routerboot_prepare"] (40) still show 'Preparing RouterBOOT where required' for kept devices. This is cosmetic.
8. Extra holes for "keep" not covered by the planned check: (a) `auto-upgrade` must be read from `/system/routerboard/settings/print`, a new read in stage_device (493-556), because read_device does not have it; (b) a device whose RouterBOOT was already flashed and waits for a reboot ('please reboot') would change RouterBOOT at the RouterOS reboot. fields() drops that note, so stage must check the raw print reply, as stage_routerboot (1594-1613) does.
Tests: no existing test breaks; tests/test_routeros_upgrade.py has no test of prepare_plan, stage or apply. Adding tests needs the operator's explicit request (user rule).
Docs: docs/routeros-upgrade.md. That means the plan example at 45-53 needs the key, the stage refusal list at 64-68, the apply steps at 104-131 and step 6 at 120-127, the check list at 146-151, the record field list at 188-197 and the task table at 14-21, whose row 19 says RouterBOOT-alone needs bios. Also docs/vendors/mikrotik/index.md:62 and 68-79 ('upgrade RouterBOOT' is unconditional at 70), and GLOSSARY.md:110-112 ('upgraded in a second reboot'). docs/upgrade-runbook.md has no RouterBOOT or plan text and needs no change. docs/vendors/mikrotik/chr-upgrade-lab.md has no plan. No ADR mentions RouterBOOT (grep of docs/adr). docs/reference/cli.md does not change, because the key is in the plan, not a CLI option. Shell completion: no change; the completion files do not know stage or apply at all. SDK: no change, because routeros_upgrade is not exported (api/__init__.py, docs/library/index.md:35 'CLI only'). CHANGELOG.md: an Unreleased '### Changed' entry stating that RouterOS plans now require boot_firmware and that a plan without it is refused. scripts/: nothing in this repo.
Plan files that start failing: none tracked in this repo. Ignored historical plans are under .scratch/port-monitor-20261205/apply-lab/run*/packages.json. Sibling repo nw-scicore: containerlab-scicore-testbed/routeros-rehearsal/packages.json; scripts/upgrade-first-management.sh around line 131, whose jq builds {release, devices} and needs boot_firmware "upgrade" because the script checks current-firmware == release at 172-178; and the runtime-generated batch-*-packages.draft.json of docs/scicore-routeros-runbook-2026-12-08.md:67,94,124.
RISKS: An old nw (0.7.0) silently ignores boot_firmware, because prepare_plan accepts unknown keys, so a "keep" plan run with an old install upgrades RouterBOOT. After apply marks a keep record applied, stage refuses the same release (497-504), so RouterBOOT can later only be upgraded with `bios`. Keep therefore blocks deleting bios until step 2. The auto-upgrade read and the 'please reboot' pre-check have never run on a RouterBOARD. The auto-upgrade field location comes from exports, not from a device reply. auto-upgrade can be flipped between stage and apply; the preflight (apply 1226-1246) does not re-read it.
DECISIONS: Should an old record without boot_firmware be treated as "upgrade" (recommended: an in-flight record cannot be restaged) or be refused when its RouterOS round has not started? Should "keep" refuse a device with a RouterBOOT already flashed and pending a reboot, in addition to auto-upgrade=yes? Should apply preflight re-read auto-upgrade? Should a CHR device accept both values (both are no-ops, recorded as 'device has no RouterBOOT')? Should old nw versions be guarded, for example with a plan format marker, given 0.7.0 ignores the key? Tests for prepare_plan and the keep gate need an explicit request.

## F3 [confirmed]
CORRECTION: The research's own proposed wording is right: RouterOS and Cumulus ONIE/VX need a named group, and Cumulus ONIE SSH (preload) also takes a named device. Evidence lines are correct. The RouterOS refusal is api/routeros_upgrade.py:138-141 ('Select a named group.'), Cumulus ONIE/VX is api/cumulus_upgrade.py:297-301, and ONIE SSH is api/cumulus_preload.py:202-204 ('Expected a named inventory device or group').
EVIDENCE: `uv run --locked nw firmware stage --help` shows 'target <str> Named device or inventory group'. commands/staged_firmware.py:39. select_named_target (inventory/resolve.py:42-67) returns "device" for a device name, and RouterOS and Cumulus ONIE/VX reject anything but "group".
FIX SCOPE: src/network_toolkit/commands/staged_firmware.py:39 help text. Regenerate docs/reference/cli.md (line 631) with `uv run --locked python scripts/generate_cli_docs.py`. That file has another session's uncommitted edits (the report logs section); regenerate after that work lands or keep its hunk. No test asserts the text (grep of tests). docs/routeros-upgrade.md:25 already says 'A named inventory group'. No completion, SDK, GLOSSARY or ADR change. CHANGELOG: an Unreleased entry under Fixed or Changed for the help text.
RISKS: Low; text only.
DECISIONS: None beyond the wording.

## F4 [confirmed]
CORRECTION: Every listed item was seen in the code and in `nw firmware apply --help`. The finding omits that `--status` is shared by both platforms. The timing values are enforced at commands/staged_firmware.py:210-220 and only on the RouterOS path. The help shows them with no default and no 'required' marker. The ranges are correct: staged_firmware.py:37-240, and docs/reference/cli.md:619-671 at HEAD; the working copy has the same lines for these sections.
EVIDENCE: staged_firmware.py:96-136 holds the RouterOS options (--lead, --max-clock-skew, --recovery-deadline, --intent help 'RouterOS recovery intent file', --exclude-port, --yes). Lines 137-158 hold the Cumulus options (--dispatch, --approve, --device, --receipt). Line 159 is --status, and 165-202 reject a mix of the two sets. The stage --intent help is 'Cumulus recovery intent file' (49-57). PLAN (40), RECORD (41 stage, 94 apply) have no help, and the --help output shows '[required]' only. RouterOS approval is --yes with typer.confirm (commands/routeros_upgrade.py:450-454); Cumulus approval is --approve SHA-256.
FIX SCOPE: Per the research's proposal, add rich_help_panel='RouterOS' and 'Cumulus' to the options at commands/staged_firmware.py:96-158. Add help to plan (40) and record (41, 94). Optionally put 'required for RouterOS' in the help of --lead, --max-clock-skew and --recovery-deadline. Regenerate docs/reference/cli.md (619-671). Typer's markdown generator (scripts/generate_cli_docs.py, `typer ... docs`) likely lists the options flat without panels, so only the new help strings would show there. This was not run, so it is not verified. docs/routeros-upgrade.md:84-99 option table: no change needed unless the wording changes. No test asserts these strings. No completion change; completion lacks stage and apply entirely. CHANGELOG Unreleased entry.
RISKS: Help-only change; the routing logic at 165-220 stays. The cli.md regeneration collides with the other session's uncommitted cli.md edits.
DECISIONS: Keep panels only, or also move the timing values into the plan (research lists that as 'not now')? Unifying the approval (--yes vs --approve SHA) is out of scope for step 1.

EXTRA: CHR lab feasibility for a "keep" plan: partial. read_device (api/routeros_upgrade.py:256-259) sets routerboard={"routerboard":"no"} for any board-name starting with CHR and never queries /system/routerboard, and plan_routerboot returns 'device has no RouterBOOT' before any keep gate. So on CHR "keep" and "upgrade" behave identically. The CHR lab can prove the plan refusal (missing or invalid value, with the message naming both values), the boot_firmware field in the record, the per-device stage and apply lines, and that apply reaches PASS with applied=true without a RouterBOOT round. It cannot prove the 'kept' branch, the auto-upgrade read or the 'please reboot' check, because x86 CHR has no RouterBOARD menu. Those need a physical RouterBOARD, or a unit test that fakes os_result, and a test needs an explicit request. Local lab access is via the OrbStack VM per .agents/local-test-targets.md; earlier CHR apply runs are saved under .scratch/port-monitor-20261205/apply-lab/. The 9 existing tests in tests/test_routeros_upgrade.py pass (run read-only with -p no:cacheprovider). Shell completion files (src/network_toolkit/shell_completion/*) list only upgrade, downgrade, bios and vendors for firmware, not stage or apply: a separate gap. The single gate the research names ('api/routeros_upgrade.py:1498') is the comprehension. The cleaner single place is plan_routerboot at 1486-1496, because it records the kept device's readings with verdict pass and needs no change to candidates or verdict logic.


# CLUSTER ['F1', 'F5', 'F6', 'F7', 'F8']

## F1 [confirmed]
CORRECTION: Line refs are right (operations.py:193-238 is firmware_upgrade; routeros_upgrade.py:506-511 is the 'package set omits an installed package' check, with the 'must upgrade the installed release' check at 498-504). The finding understates one thing. `nw firmware downgrade`, which the plan keeps, has the same single-NPK limitation: operations.py:240-284 uploads one file through _upload_package (61-115), and _confirm_package (169-191) checks only that one package. Deleting `upgrade` therefore does not remove the extra-package gap. That extra packages stay at the old release on real hardware is not shown by any recorded run. The live CHR run (.scratch/routeros-firmware-live-20261206/results.json) has no extra packages.
EVIDENCE: src/network_toolkit/platforms/mikrotik_routeros/operations.py:193-238 (upgrade), 240-284 (downgrade), 61-115 (_upload_package, one file), 169-191 (_confirm_package, one package name); src/network_toolkit/api/routeros_upgrade.py:498-511. Live evidence: upgrade 7.24.7->7.25.2 OK, downgrade 7.25.2->7.24.7 OK, and 'upgrade' with an older package failed correctly ('omitting package system-7.24.7').
FIX SCOPE: Planned fix: delete MikroTikRouterOSOperations.firmware_upgrade (operations.py:193-238). Keep _check_package_file, _upload_package, _send_reboot, _wait_for_fresh_boot and _confirm_package, because downgrade and bios use them. The imports from api/routeros_upgrade.py (BOOT_MARGIN, FILE, NS, PACKAGE_ARCHITECTURE, UPTIME, fields, ros_json) all stay in use, and that module is not deleted. `time` stays (bios_upgrade sleeps). Docs: docs/routeros-upgrade.md:17 (the 'Install one RouterOS package file' row) goes, and lines 10-12 plus 24-25 need rewording; docs/vendors/mikrotik/index.md:3, 60, 69-77 ('Upgrade:' bullet), 81-93 ('upgrade and downgrade' wording) and 125 (example). For the remaining downgrade, the docs should state the one-package limitation.
RISKS: Without `upgrade`, a RouterOS upgrade needs `stage`/`apply`, which requires a named inventory group (F3; api/routeros_upgrade.py:139-141). A single-device upgrade then needs a one-device group. The upgrade path with live evidence (step 1b) is removed.
DECISIONS: Should downgrade also check, or refuse, installed extra packages, as stage does? Is a one-device group acceptable as the only RouterOS upgrade route?

## F5 [confirmed]
CORRECTION: Correct as stated. Two details are missing. The CLI downgrade and bios paths print 'initiated; device rebooting' for non-RouterOS platforms (commands/firmware.py:290-294, 486-490). Cisco also reports success when the reload raises any error containing 'connection', 'disconnect', 'timeout', 'closed' or 'eof' (cisco_ios/operations.py:196-211; iosxe 209-229, 281-300).
EVIDENCE: api/firmware.py:164-170. .agents/local-test-targets.md has no Cisco/IOS entry (grep is empty). clabs/ has no Cisco node. No .scratch run of Cisco firmware exists; .scratch only has RouterOS firmware logs. docs/development/networka-release-qualification.md:41 says router firmware upgrades and downgrades remain untested. The Cisco code dates from 2025-08-20 (af838c5, 7ea51e1).
FIX SCOPE: Source:
- cisco_ios/operations.py: delete firmware_upgrade 42-219, firmware_downgrade 221-258 and bios_upgrade 260-267. CISCO_RELOAD (26-29) and the imports `time`, `Path`, ConfirmationPattern and UnsupportedOperationError then become unused; ruff will flag them. Keep DeviceConnectionError, DeviceExecutionError and normalize_command_output_filename, which config_backup uses. get_supported_file_extensions (401-407) goes if the base drops it. The class docstring (33-38) says 'Implements firmware operations'.
- cisco_iosxe/operations.py: delete firmware_upgrade 37-308 and firmware_downgrade 310-410. All imports except ClassVar and CiscoIOSOperations become unused (time, Path, DeviceConnectionError, DeviceExecutionError, OperationUnconfirmedError, CISCO_RELOAD). The class shrinks to device_type, and the docstring 28-33 needs a rewrite. OperationUnconfirmedError itself stays (session_pool.py, transport).
- platforms/base.py: firmware_upgrade 59-91, firmware_downgrade 93-122, bios_upgrade 124-147 and get_supported_file_extensions 190-200 are abstract. Either remove them from the ABC so only MikroTikRouterOSOperations defines them, or make them concrete defaults that raise UnsupportedOperationError. If removed, commands/firmware.py calls platform_ops.firmware_downgrade and bios_upgrade on a PlatformOperations-typed value (factory.get_platform_operations), so mypy needs a narrowing to MikroTikRouterOSOperations. The base then requires only create_backup, config_backup and get_platform_name.
- registry.py: cisco_ios 122-129 and cisco_iosxe 140-147 set firmware_upgrade and firmware_downgrade to False and drop firmware_extensions. validate_registry (344-365) still passes, because config_backup is True.
- commands/firmware.py: drop the non-RouterOS branches at 290-294 and 486-490.

Tests:
- tests/test_platforms_cisco.py: delete test_firmware_upgrade_disconnected_device, test_firmware_downgrade_disconnected_device and test_bios_upgrade_not_implemented in both classes (31-61, 99-129). Edit test_platform_metadata (24-29, 92-97), which asserts .bin, .tar and .pkg.
- tests/test_unsupported_operations.py: test_check_operation_support_cisco_firmware_upgrade (14), ..._cisco_iosxe_firmware_upgrade (23), test_get_platform_file_extensions_cisco (67), test_all_unsupported_cisco_operations (143-171; it asserts that Cisco firmware is supported), test_cisco_file_extensions (200), test_file_extension_validation_workflow (208-216+).
- tests/test_platform_registry.py: test_cisco_ios_platform (170-180).
- tests/test_api_platforms.py: test_get_cisco_ios_details (193-200).
- tests/test_platforms_cli.py: test_info_cisco_ios line 232 asserts .bin/.tar.

Docs:
- docs/vendors/cisco/index.md: 3, 65-71, 'Firmware management' 72-101, examples 133-134, 146 (`nw firmware vendors`).
- docs/routeros-upgrade.md: 11-12 and the Cisco row at 20. That row links to cisco#firmware-management, which disappears.
- Regenerate docs/.generated/platform_support_table.md and platform_capabilities.md with scripts/generate_platform_docs.py (docs.yml CI runs it too).
- README.md:65.
RISKS: This is a one-way door for Cisco users. A released command loses its Cisco support, with no replacement in nw.
DECISIONS: Is dropping Cisco firmware support entirely, rather than keeping it marked as unverified, the decision? Note that .scratch/architecture-review-20261205/review.md:163 recommended the opposite: keep Cisco on upgrade/downgrade/bios and move RouterOS to stage/apply only. Confirm that this plan supersedes it.

## F6 [partly]
CORRECTION: 'OK OK' is real and reachable on Cisco. 'FAIL FAIL' is only theoretical. That branch runs only when platform_ops.firmware_upgrade returns a falsy value, and neither the RouterOS nor the Cisco implementation ever returns False: every path returns True or raises (RouterOS 193-238; cisco_ios 177-219; iosxe 185-308). Line refs are correct (api/firmware.py:169,181; commands/firmware.py:103,115).
EVIDENCE: An in-memory CliRunner with upgrade_firmware patched (no device, no file writes) printed 'Platform: Cisco IOS | OK OK Firmware upload initiated; device rebooting: sw1' and, for a forced False, 'FAIL FAIL Firmware upgrade failed to start on sw1'. A grep found no 'return False' in either Cisco firmware method.
FIX SCOPE: This disappears completely when `nw firmware upgrade` and api/firmware.py are deleted. Nothing else to change.
RISKS: None beyond F7/F8.
DECISIONS: None.

## F7 [confirmed]
CORRECTION: Correct. The 'repository rule' is the AGENTS.md repository map ('commands/ implements commands… api/ implements operations and returns structured results', AGENTS.md lines 9-12, plus 'Keep command parsing and presentation in the CLI'), not a separately worded prohibition. Ranges: downgrade 161-383 and bios 386-579 in commands/firmware.py. docs/library/index.md:33-34 is right, and the table has no downgrade row at all.
EVIDENCE: commands/firmware.py:161-579 opens DeviceSession, runs SequenceManager prechecks and calls platform_ops directly. api/__init__.py:24-28 and __all__ 84, 94, 95, 128 export only DeviceUpgradeResult, FirmwareUpgradeOptions, FirmwareUpgradeResult and upgrade_firmware. client.py has no firmware method (grep is empty).
FIX SCOPE: Planned deletion:
- src/network_toolkit/api/firmware.py: the whole file, 197 lines.
- api/__init__.py: 24-28 and the __all__ entries at 84, 94, 95 and 128.
- docs/reference/api.md: 230-247 ('Firmware upgrades' with four ::: blocks).
- docs/library/index.md: row 33. Row 34 is correct as 'Not supported'; a downgrade row can be added.
- tests/test_api_firmware.py: the whole file (test_upgrade_firmware_device_success, test_upgrade_firmware_not_supported, test_upgrade_firmware_file_not_found).
- tests/test_unsupported_operations.py::test_firmware_upgrade_fails_fast_for_unsupported_platform (89-141) patches network_toolkit.api.firmware.check_operation_support and invokes `firmware upgrade`: delete it or retarget it to downgrade.

Once the deletion lands, the SDK has no firmware function. downgrade and bios stay in the CLI module unless moved. If they are moved to api/, the tests/test_cli.py tests test_firmware_downgrade_device (236), test_firmware_downgrade_group (270), test_bios_upgrade_device (300) and test_bios_upgrade_group (332) patch network_toolkit.commands.firmware.get_platform_operations and would need new patch targets. docs/vendors/mikrotik/index.md:89-90 says SDK callers can pass recovery_timeout to the RouterOS platform operations, so direct platform-ops use is a documented SDK path.
RISKS: Removing upgrade_firmware and its three dataclasses from network_toolkit.api is a breaking SDK change and needs a changelog Removed entry.
DECISIONS: Move downgrade and bios into api/ with structured results (and optionally the SDK), or leave them in the CLI module, accepting the layering gap? Is an SDK without any firmware entry point acceptable?

## F8 [confirmed]
CORRECTION: Correct; line range 582-610 matches. Its output lists only the three platforms that have an operations class (factory.get_supported_platforms). It never mentions stage, apply or Cumulus. GLOSSARY.md:24 lists 'vendor' under _Avoid_ for Platform. AGENTS.md exempts only the `--vendor` flag.
EVIDENCE: `uv run --locked nw firmware vendors` printed MikroTik RouterOS (upgrade, downgrade and BIOS supported), Cisco IOS and Cisco IOS-XE (upgrade and downgrade supported, BIOS not supported). commands/firmware.py:582-610.
FIX SCOPE: Source: delete commands/firmware.py:582-610. factory.get_supported_platforms stays, because common/table_providers.py:25 uses it.

Shell completion: src/network_toolkit/shell_completion/zsh_completion_nw.zsh:122 and bash_completion_nw.sh:271 list 'upgrade downgrade bios vendors'. Drop upgrade and vendors and add stage and apply, which are missing today. Line 124 (zsh) and 272 (bash) test for 'upgrade'. The firmware_upgrade_opts at bash 168 and 278 can go. The tracked duplicate copies in the top-level shell_completion/ (bash 157-159, 250-259; zsh 121-125) carry the same entries and already differ from the packaged copy. The bash `__complete --for vendors` at 119-123 and 195-200 completes --vendor, which is unrelated; keep it.

Docs: docs/vendors/index.md:16, docs/vendors/mikrotik/index.md:138, docs/vendors/cisco/index.md:146 and docs/vendors/nokia/index.md:33 all show `nw firmware vendors`. Replace them with `nw platforms list --capability ...`. Regenerate docs/reference/cli.md (sections at HEAD 529-553 for upgrade and 603-618 for vendors) with scripts/generate_cli_docs.py. That file has another session's uncommitted edits, so regenerate after they land.

CHANGELOG.md: under ## [Unreleased], ### Removed, record `nw firmware upgrade`, `nw firmware vendors`, Cisco IOS/IOS-XE firmware upgrade and downgrade, and the SDK names, each with what to use instead (stage/apply; `nw platforms list --capability`). The commit is breaking, so check_changelog.py requires the entry.
RISKS: Scripts that call `nw firmware vendors` or `upgrade` break. AGENTS.md says APIs and flags may change freely unless the operator asks otherwise.
DECISIONS: None beyond the deletion itself.

EXTRA: Further facts for the plan:

Registry capability decision (operator):
- Once `upgrade` is gone, no command uses the firmware_upgrade capability. Keeping RouterOS firmware_upgrade=True would advertise a command that does not exist.
- Dropping the field touches:
  - registry.py:41-50 and validate_registry 344-365
  - factory.py:125-127
  - api/platforms.py: the SDK-visible PlatformSummary.firmware_upgrade field (36), plus 116 and 142
  - commands/platforms.py: the info labels 64-66, the --capability help 137, the 'Firmware' column 168-180
  - scripts/generate_platform_docs.py:53, 105-107 and docs/.generated/*.md
  - docs/multi-vendor-support.md:27 (`--capability firmware_upgrade`)
  - tests/test_platform_registry.py: test_default_capabilities_all_false, test_can_set_individual_capabilities, test_all_capabilities_enabled, test_full_platform_info, test_mikrotik_routeros_platform, test_get_platforms_with_firmware_upgrade (322), test_validation_checks_firmware_capabilities (384), test_firmware_extensions_match_capabilities (431), test_operations_platforms_have_capabilities (442)
  - tests/test_api_platforms.py: test_filter_by_firmware_upgrade_capability (122), test_platform_summary_has_all_fields (172), test_get_mikrotik_routeros_details (189-190)
  - tests/test_platforms_cli.py: test_list_firmware_upgrade_capability (145), test_info_mikrotik_routeros (213), test_info_shows_all_capabilities (263-264)
  - tests/test_unsupported_operations.py::test_mikrotik_operations_supported (173)
- firmware_downgrade and bios_upgrade stay meaningful for RouterOS, and firmware_extensions stays for RouterOS (.npk), which downgrade uses (commands/firmware.py:245).

RouterOS tests:
- tests/test_platforms_mikrotik.py::test_firmware_upgrade_success (67), _invalid_extension (111), _file_not_found (124), _not_connected (137), _upload_failed (148) and test_firmware_upgrade_with_delays (281) call the method that goes away.
- Four of them exercise helpers downgrade still uses: extension check, missing file, not connected, upload failure. Retarget those to firmware_downgrade or the coverage is lost.
- test_firmware_downgrade_success (166) and the bios tests (189, 204) stay.
- tests/test_platforms.py:51 (get_supported_file_extensions on RouterOS) stays.

Docs pages named in the task with no firmware content: docs/index.md, docs/getting-started.md and docs/platform-compatibility.md need no change. README.md:65 needs a rewrite ('Upgrade, downgrade, and BIOS operations').

Other places:
- GLOSSARY.md has no entry for upgrade, vendors or Cisco firmware.
- No ADR depends on Cisco firmware or `upgrade`. ADR 0029:7, docs/configuration.md:70, docs/ssh-config-sync.md:137 and CHANGELOG 0.7.0 line 22 mention a 'Cumulus `nw firmware upgrade` session'. That is F10, outside this cluster.
- Released CHANGELOG lines 95, 108, 109 and 113 mention `nw firmware upgrade` and must stay unchanged.
- scripts/: only generate_platform_docs.py is affected. test-local-install.sh:65 checks builtin_sequences only and is unaffected.
- config.py:332-336: the DeviceConfig.platform docstring says the field is 'only required for firmware upgrade operations'; no firmware code reads that field. This is stale, and an F9-area item.
- tests/test_cli.py and tests/test_complete.py tests that use the `firmware` group, plus tests/test_commands_integration.py, stay valid, because the group remains.

Classification: one-way door for released commands, the SDK and Cisco users. The edits themselves are git-revertible.

Verification was read-only:
- `uv run --locked nw firmware --help` and `nw firmware vendors`
- a mocked in-memory CliRunner for F6
- greps across src, tests, docs, scripts, shell_completion and .scratch

Nothing was edited.


# CLUSTER ['C3', 'F10']

## C3 [confirmed]
CORRECTION: The cited lines are right. The finding leaves out several facts. (1) A Cisco IOS/IOS-XE/NX-OS/EOS/JunOS device does not produce a silent wrong diff. The Scrapli failure_indicators ('% Invalid input detected' and similar) mark the reply as failed, so DeviceSession.execute_command raises 'Command failed on X: /export compact' and diff reports a per-device error. A device_type linux or cumulus_linux device is different. Its Scrapli definitions (default.yaml has no failure_indicators; cumulus_linux.yaml only has 'Permission denied' and 'ERROR:') accept the shell's '/export: No such file or directory' as output, so diff reports a CHANGED result against the saved file. That is the actually dangerous case. (2) The RouterOS bias goes beyond 'config'. is_command needs a leading '/' (api/diff.py:357), so `nw diff cisco1 "show version" -b f` is treated as a sequence name and fails with "Sequence 'show version' empty or not found". (3) No existing per-platform command prints the config to stdout, so option (b) cannot reuse anything as-is. platforms/registry.py has only a boolean config_backup (True for mikrotik_routeros, cisco_ios, cisco_iosxe; no linux/cumulus entry). MikroTikRouterOSOperations.config_backup defaults to '/export file=nw-export', which writes a file on the device and prints nothing (mikrotik_routeros/operations.py:425-470). Cisco config_backup defaults to 'show running-config' plus 'show startup-config' (cisco_ios/operations.py:294-320). The builtin backup_config sequences are not usable either. The RouterOS one has side effects ('/system/backup/save name=nw-backup', '/export compact file=nw-export'; builtin_sequences/mikrotik_routeros/common.yml:74-81). The cisco_ios, cisco_iosxe, cisco_nxos and arista_eos ones mix 'show running-config' with other show commands, and the JunOS one has 'show configuration' plus 'show version'/'show system uptime'. None exists for linux or Cumulus.
EVIDENCE: src/network_toolkit/api/diff.py:215 (single-device s.execute_command("/export compact")), :223 label, :217 artifact name export_compact, :356-357 is_config/is_command, :397-398 device-to-device, :409/:415 artifact names. Errors are caught per device at diff.py ~:324 and ~:442. Transport: transport/scrapli_sync.py:79-84 maps linux/generic to None (Scrapli 'default'), and :452-462 uses result.failed plus RouterOS prefixes. .venv scrapli/definitions/cisco_iosxe.yaml:45-50 has failure_indicators '% Invalid input detected'. default.yaml has none. cumulus_linux.yaml:21-23 has only 'Permission denied' and 'ERROR:'. DeviceConfig.device_type defaults to 'mikrotik_routeros' (config.py:360-362), but CSV import defaults to 'linux' (config.py:739). Help text seen in `uv run --locked nw diff --help` and `nw run --help`. RouterOS-only wording in generic help: commands/run.py:48 'RouterOS command to execute or name of a configured sequence'; commands/diff.py:4 'compares current RouterOS export (compact)', :11 'special keyword for /export compact', :12 '"/..." (a RouterOS command)', :67-69 subject help "'config' for /export compact, a RouterOS command starting with '/'", :159-163 examples (/system/resource/print, export_compact.txt); cli.py:68 top-level QUICK START `nw run sw-acc1 '/system/clock/print'`; commands/download.py:33 'Remote filename on the device (e.g. export.rsc)'. commands/info.py:209 is acceptable because it pairs a RouterOS command with --platform mikrotik_routeros. commands/config.py:260-306 are RouterOS/Cisco sequence templates under vendor headings, which is acceptable. Generated docs/reference/cli.md:103 (run) and :188 (diff subject) repeat the help. docs/library/recipes.md:177-200 'Configuration Diff' uses subject='/export' with ./saved/router1.rsc, which is a RouterOS command rather than the 'config' keyword. client.py:161-178 diff docstring says 'subject: Command or sequence to run and compare', with no mention of 'config'.
FIX SCOPE: Option (a), refuse config off RouterOS: src/network_toolkit/api/diff.py. Before line 215 in _perform_device_diff (~:183-229) and in _fetch_device_output (:392-399), or once after target resolution (~:370-380), check options.config.devices[dev].device_type == 'mikrotik_routeros' and otherwise give a DiffItemResult error or a NetworkToolkitError such as "'config' is RouterOS only; diff a command or sequence instead". Help: commands/diff.py:1-21 module docstring, :64-71 subject help, :156-164 examples. Option (b), take the command from the platform: the same api/diff.py lines plus a new per-platform mapping. Either add a field such as config_command to PlatformInfo in platforms/registry.py (~:55-70 and the entries at :98-222, adding cumulus_linux, which is absent today), or add a builtin sequence per platform under src/network_toolkit/builtin_sequences/*/common.yml. Also the labels at diff.py:223 and :217/:409/:415 ('export_compact'), and api/platforms.py:30-145 plus commands/platforms.py:55-70 if the capability should show in `nw platforms`. Both options: commands/run.py:48 generic wording ('Command to execute or name of a configured sequence'); cli.py:64-70 top-level QUICK START (keep the example but label it RouterOS, or use a generic sequence); commands/download.py:33 example; client.py:173-179 diff docstring (document 'config' and its platform rule); docs/library/recipes.md:177-200; README.md:67 ('compares a device's config'); regenerate docs/reference/cli.md with scripts/generate_cli_docs.py (lines 103 and 188 change). That file carries another session's uncommitted edits, so regenerate only after those land. CHANGELOG.md: add an [Unreleased] 'Changed' or 'Fixed' entry for the diff behaviour change. A fix commit type needs one under scripts/check_changelog.py; docs-only commits are exempt (NO_ENTRY_TYPES line 25). Tests: tests/test_api_diff.py (test_diff_device_to_device_config, test_diff_saved_output_config, test_diff_saved_output_no_change) and tests/test_diff.py (test_diff_config_requires_saved_output :101, test_diff_config_export_with_saved_output :191, test_diff_invalid_arguments :280). All of them use mikrotik_routeros devices: the DeviceConfig default and tests/conftest.py:102. Under (a) they keep passing. Under (b) they pass as long as RouterOS keeps '/export compact'. No test asserts the exact command string. Not affected: shell completions (bash_completion_nw.sh:281-290 and zsh_completion_nw.zsh:154-162 complete only targets and options), src/network_toolkit/api/__init__.py exports (DiffOptions/DiffResult unchanged), GLOSSARY.md (:35 'saved output' is generic), ADRs, scripts/. tests/test_filename_utils.py references '/export compact file=nw-export' for filename normalisation only, which is unrelated.
RISKS: Under (a), an inventory that omits device_type gets mikrotik_routeros by default, so a mislabelled Linux or Cisco device still sends /export compact. A CSV import defaults to linux and would now be refused, which is the intended outcome. Under (b), 'show running-config' includes volatile lines ('Building configuration', '! Last configuration change at ...', 'Current configuration : N bytes'). Saved-output diffs would then show noise unless --ignore or --heuristic is used. A Cumulus command depends on the release: 'nv config show' on 5.x/NVUE versus 'net show configuration' on 4.x/NCLU. A generic Linux host has no config command. Device-to-device across two different platforms would compare unrelated formats and should be refused. The is_command '/' rule stays RouterOS-only under either option unless it is fixed as well. Regenerating cli.md would collide with the other session's uncommitted edits.
DECISIONS: Choose (a), refuse 'config' unless the device is mikrotik_routeros, or (b), a per-platform config command. If (b): (1) which platforms get which command (IOS/IOS-XE/NX-OS/EOS 'show running-config', JunOS 'show configuration', Cumulus 'nv config show'?), (2) whether a platform without one is refused, (3) whether that data lives in PlatformInfo or in a builtin sequence, (4) whether device-to-device across platforms is refused. Separately, decide whether a non-'/' subject that is not a known sequence should be treated as a command on non-RouterOS platforms (api/diff.py:357). Also decide whether the top-level QUICK START keeps a RouterOS example.

## F10 [partly]
CORRECTION: The finding says the command does not exist, which is wrong: `nw firmware upgrade` exists (seen in `uv run --locked nw firmware --help`). It handles single-file firmware for RouterOS, IOS and IOS-XE only, and it has no Cumulus path. registry.py has linux as EXPERIMENTAL with no operations class, so check_operation_support in api/firmware.py:108 refuses it. The connection that dials `host` directly and ignores the SSH config is the paramiko Linux session `_linux_session` (api/cumulus_upgrade.py:209-212 -> DeviceSession.open_ssh_transport, device.py:393-405, socket.create_connection((params['host'], params['port']))). It is used by `nw firmware stage` for the ONIE and VX methods (stage_group, cumulus_upgrade.py:467), by `nw firmware apply` approval (approve, :640) and by its recovery check (_check_recovered_device, :738). The SSH-ONIE preload path goes through the SSH config (cumulus_preload.py:244), which ssh-config-sync.md:139 already says correctly. The wrong sentence appears in four places, not three: CHANGELOG.md:22 has it too, inside the released [0.7.0] section, which came from commit 38f83f7. A full scan of README.md, GLOSSARY.md and docs/**/*.md (excluding the generated cli.md) against the real Click tree found no other nonexistent command or option. Every `nw <group> <sub>` mentioned exists. The only options not on any nw command are intentional: docs/development.md:84 `--not-an-option` (negative test), development.md:134-197 script options, adr/0024:4 `--baseline` (rename history), results.md:178 nwosctl. One extra stale mention: docs/shell-completion.md:13 'All nw subcommands (info, run, list-\*, etc.)', where list-* commands no longer exist (it is now `nw list devices|groups|sequences`). Also, docs/results.md:184 (HEAD) `nw diff before.txt after.txt` is valid: commands/diff.py:240-257 has a file-to-file mode, but `nw diff --help` does not document it.
EVIDENCE: Real tree from the Click command (network_toolkit.cli:cli): firmware has upgrade, downgrade, bios, vendors, stage, apply. Wrong sentences: docs/configuration.md:69-70 ('host stays the address, which telnet, the ssh2 transport and the Cumulus `nw firmware upgrade` session dial'); docs/ssh-config-sync.md:136-138 ('the Cumulus `nw firmware upgrade` session'); docs/adr/0029-inventory-keeps-the-address-and-the-ssh-config-host-beside-it.md:7; CHANGELOG.md:22 (under '## [0.7.0] - 2026-12-09' at line 18). Code: api/cumulus_upgrade.py:209-212, :467, :640, :738; device.py:393-405; commands/staged_firmware.py:72 dispatches onie/vx/ssh-onie to commands/cumulus_upgrade.py.
FIX SCOPE: docs/configuration.md:69-70, docs/ssh-config-sync.md:136-138 and docs/adr/0029-inventory-keeps-the-address-and-the-ssh-config-host-beside-it.md:7: replace 'the Cumulus `nw firmware upgrade` session' with e.g. 'the Cumulus ONIE and VX sessions of `nw firmware stage` and `nw firmware apply`'. ADR 0029 already lists 'the group guards of nw firmware stage and nw firmware apply' in the same sentence, so merge the two. docs/shell-completion.md:13: replace 'list-\*' with 'list devices|groups|sequences'. Optional: document the file-to-file mode in commands/diff.py help (:156-164), then regenerate docs/reference/cli.md. CHANGELOG.md:22 is shipped 0.7.0 text. Commit 26d95f1 and scripts/check_changelog.py:116 refuse to rewrite a released section ('differs from the text ... shipped'), so leave it unless the operator decides otherwise. A docs-only commit needs no changelog entry (check_changelog.py NO_ENTRY_TYPES, line 25). Nothing in source, tests, shell completions, SDK exports or scripts/ changes.
RISKS: Low. Docs only. The replacement wording must not name the SSH-ONIE preload path, which does read the SSH config. Editing CHANGELOG.md [0.7.0] would fail the release changelog check.
DECISIONS: Whether the shipped CHANGELOG.md [0.7.0] line 22 stays as released (recommended, and enforced by check_changelog.py) or gets an erratum in [Unreleased]. The wording of 'ONIE and VX sessions' depends on whether F9 (cumulus_linux versus linux) changes the platform names.

EXTRA: Method: built the real command tree from network_toolkit.cli:cli, a TyperGroup whose list_commands/get_command calls give the subcommands and their options, and wrote it to /tmp/nwtree.txt. Then scanned README.md, GLOSSARY.md and docs/**/*.md for `nw ...` mentions and `--options`. The working tree's `nw report logs` comes from another session's uncommitted report.py/logs.py, and no finding relies on it. C3 also touches docs/results.md: the committed text (HEAD :165-185) uses RouterOS commands in the generic diff walkthrough, which is accurate as an example but not labelled as RouterOS. results.md also has 109 uncommitted lines from another session, so leave it alone. scripts/generate_cli_docs.py writes docs/reference/cli.md, which also has uncommitted edits from another session. Under the user's no-new-test-infrastructure rule, a refusal test for option (a) needs the operator's explicit OK. The existing tests would keep passing because every diff fixture is mikrotik_routeros.


# CLUSTER ['C1', 'F9', 'C7']

## C1 [partly]
CORRECTION: The core claim holds: `nw config supported-types` prints the same hard-coded "Network / SSH / show commands, config" row for every registry key, including the planned `generic`, `cisco_iosxr` and `nokia_srlinux`. The "Device Type" column holds the word "Network" instead of a device type. The finding overstates in two ways. First, `nw platforms list` already shows `cumulus_linux`, in its "Active Scrapli definitions" section; it is missing only from the registry table. Second, Networka has four platform lists, not three: the registry (`config.get_supported_device_types` -> `platforms/registry.py:291`, used by supported-types and the `nw sync explorer` warning); the Scrapli catalog plus aliases (`ip_device.get_supported_device_types`, `ip_device.py:205-236`, used to validate `--platform` for IP targets, which accepts `cumulus_linux`); `factory.get_supported_platforms` (implemented platforms only, used by `firmware vendors`); and `intent.PLATFORMS`. There is also dead code: `commands/info.py:194-209` `_show_supported_types_impl` and `DeviceTypesInfoTableProvider` (`table_providers.py:351-391`) have no caller outside `tests/test_table_providers.py:320`. The cited line is `table_providers.py:251-287`; the hard-coded row is at line 270. The command shipped in released v0.7.0 (`git grep v0.7.0 -- docs/reference/cli.md`: lines 342 and 406).
EVIDENCE: `uv run --locked nw config supported-types` shows 10 rows, all `Network | SSH | show commands, config`, with no cumulus_linux. `nw platforms list` shows the registry table, which has `linux` and no `cumulus_linux`, followed by the Scrapli definitions, which include `cumulus_linux` and `cumulus_vtysh`. `nw platforms info cumulus_linux` (run in an empty directory) prints "Scrapli definition: cumulus_linux" and "Registered vendor operations: None". Code: `commands/config.py:28,1156-1159,1335-1350`; `common/table_providers.py:251-287`; `config.py:2108-2120`. Running inside the repo fails because `./config` has devices with the `username` key, which validation now rejects.
FIX SCOPE: Delete:
- `src/network_toolkit/commands/config.py`: import at line 28, `_show_supported_types_impl` at 1156-1159, the `supported-types` command at 1335-~1355.
- `src/network_toolkit/common/table_providers.py:251-287` (`SupportedPlatformsTableProvider`). Optionally also the dead `DeviceTypesInfoTableProvider` at 351-391, with `commands/info.py:25` (import) and `:194-209`. Then check the imports at `table_providers.py:19,22`.

Tests:
- `tests/test_list_subcommands.py`: `test_list_supported_types_basic` (161-168), `test_list_supported_types_verbose` (170-176), `test_list_supported_types_integration` (281-288). The negative assertion at lines 28-29 can stay.
- `tests/test_table_providers.py`: import at 13, `TestSupportedPlatformsTableProvider` (230-265), `test_supported_platforms_provider_completeness` (381+). Also line 10 and `test_device_types_info_provider` (320+) if the dead provider goes.

Docs:
- Regenerate `docs/reference/cli.md` (lines 342 and 406-~425) with `uv run --locked python scripts/generate_cli_docs.py`.
- `docs/shell-completion.md:108`.

Completions:
- `src/network_toolkit/shell_completion/bash_completion_nw.sh:178,319-320,328`.
- `src/network_toolkit/shell_completion/zsh_completion_nw.zsh:100`.
- The stale root copies `shell_completion/bash_completion_nw.sh:167,300-301,309` and `shell_completion/zsh_completion_nw.zsh:101` (last changed 2025-10-29).

CHANGELOG.md: add `[Unreleased] ### Removed`, naming `nw config supported-types` and its replacement `nw platforms list`.

For "platforms list shows staged firmware and Cumulus":
- `src/network_toolkit/platforms/registry.py`: add a `cumulus_linux` entry near 203-212 with status EXPERIMENTAL. Give staged firmware its own field: `check_operation_support` (`factory.py:92-145`) requires IMPLEMENTED status, and `get_platform_operations` requires an operations class, so setting `firmware_upgrade=True` would mislead `nw firmware upgrade`.
- `api/platforms.py`: `PlatformSummary` (~line 30-40), valid capabilities (113-118), summary build (135-145).
- `commands/platforms.py`: columns 157-197 and the capability help at 137.
- `ip_device.py:214-225` descriptions.
- `scripts/generate_platform_docs.py`, then regenerate `docs/.generated/*.md`.
- `docs/intent.md:366-378,526-532` (says `cumulus_linux` is unregistered; it also wrongly says the registry feeds IP-target types, which come from the Scrapli catalog).
- `docs/adding-platforms.md`.

Tests for those changes:
- `tests/test_platform_registry.py`: `expected_platforms` 135-147, `test_get_experimental_platforms` 283-287 (`== ["linux"]`), `TestGetSupportedDeviceTypes` 345-360.
- `tests/test_platforms_cli.py:30-60`: uses `cumulus_linux` as the unregistered example and asserts "Registered vendor operations: None".
- `tests/test_api_platforms.py:116-173`.
- `tests/test_ip_device.py:82-95`.

SDK: `api/__init__.py` exports `PlatformSummary` and `list_platforms` (lines 49-51 and 106,125). A new field is additive.
RISKS: The command is public in v0.7.0. Scripts that call `nw config supported-types` will fail with a usage error. Adding `cumulus_linux` to the registry changes the `nw sync explorer` "No Networka platform" warning (`commands/sync_explorer.py:167-174`) and the sets that tests assert. It does not change IP-target validation, which already accepts `cumulus_linux` through the Scrapli catalog.
DECISIONS: 1. Delete outright, or keep one release with a pointer to `nw platforms list`.
2. Whether to delete the stale root `shell_completion/` copy along with the packaged one.
3. Whether to also remove the dead `DeviceTypesInfoTableProvider` and `info._show_supported_types_impl`.
4. How to show staged firmware: a new registry field, or a column derived from the staged-firmware dispatch, which selects by plan `method` (`commands/staged_firmware.py:70`), not by device_type.

## F9 [confirmed]
CORRECTION: The cited lines are correct: `cumulus_upgrade.py:313,412`, `cumulus_preload.py:213`, `intent.py:102-103`, and no `cumulus_linux` in the registry. The finding needs three refinements.

(1) Line 313 (`_targets`) gates both `onie` and `vx` stage methods. Line 412 gates forwarding sources, which are usually real Linux traffic hosts and not Cumulus switches. The SSH ONIE apply and verify paths (`api/cumulus_ssh_upgrade.py`) check no device_type at all.

(2) The finding misses `labtest.py:886`, which reads `intent.PLATFORMS.get(device.device_type)` directly. A `cumulus_linux` switch therefore gets no automatic log-marker selection, although `intent.platform()` at line 906 maps it. It also misses `lab_reboot.py:25,64` (`GUEST_PLATFORMS` requires `linux` for `nvidia_cumulusvx` reboot and power targets), `lab_watch.py:106,242` (the bond watch requires `linux`, for hosts), and the inventory defaults `config.py:739` (CSV) and `config.py:1147` (device YAML files), both of which default to `linux`, while `DeviceConfig` itself defaults to `mikrotik_routeros` (`config.py:360`).

(3) `docs/cumulus-upgrade.md:14` says entries may be `cumulus_linux` or `linux`. That is true only for SSH ONIE preload; `stage` with `onie` or `vx` refuses `cumulus_linux`. A real production inventory (nw-scicore notes, 2026-12-07) has 16 Cumulus switches as `cumulus_linux` and planned a sed to `linux` to pass `_targets`.
EVIDENCE: Every device_type comparison involving linux or cumulus_linux:
- `api/cumulus_upgrade.py:313` (`!= "linux"`, stage onie and vx) and `:412` (`!= "linux"`, forwarding source).
- `api/cumulus_preload.py:213-216` (accepts both).
- `intent.py:47-49` (`PLATFORMS` has only `linux` and `mikrotik_routeros`) and `:102-103` (maps `cumulus_linux` to `linux`).
- `labtest.py:886` (`PLATFORMS.get`, no mapping).
- `lab_reboot.py:25,49-64`.
- `lab_watch.py:106,242`.
- `platforms/linux/intent.py:441` (`claim("linux")`).
- `platforms/registry.py:203-212` (`linux` only).
- `transport/scrapli_sync.py:80-84` (`SCRAPLI_PLATFORM_ALIASES`: `linux` -> None, which means Scrapli `default.yaml`).
- `credentials.py:489,540-558` (device_type -> Scrapli `definition_file_or_name`, `scrapli_sync.py:334`).
- `ip_device.py:224` (description), `:229-236` (accepted IP platforms = Scrapli catalog, which includes `cumulus_linux`).
- `config.py:739,1147` (default `linux`).
- `scripts/lab_validation.py:29` (substring `"linux" in platform`, matches both).
- `scripts/lib_demo_networka_programmatic.py:74` (default `linux`).

Not device_type at all: the containerlab node `kind == "linux"` checks in `lab_distribution.py:131`, `lab_faults.py:295,479`, `lab_flood.py:106`, `lab_mobile.py:156,210`, `lab_power.py:134,144,543` and `labtest.py:1052`.

No `linux` or `cumulus_linux` directories exist in `builtin_sequences/`. The Nornir `_map_platform` (`inventory/nornir_simple.py:574-585`) has no Cumulus mapping and passes `cumulus_linux` or `linux` through unchanged. The Explorer import uses the user's `platform_map` (`inventory/explorer.py:172`). Staged firmware selects Cumulus by plan `method` (`commands/staged_firmware.py:70`), not device_type.

Scrapli (scrapli==2026.11.12) ships `cumulus_linux.yaml`:
- exec prompt `^\S+@\S+:\S+:\S+[$|#]`, which is the `user@host:vrf:path$` form;
- a root mode entered with `sudo su` and the `enable` lookup;
- `on_close_instructions` that enter root, then write `exit`.

`linux` maps to `default.yaml`: generic prompt, no modes. Neither the console session (Paramiko) nor ONIE SSH (OpenSSH) uses Scrapli; only `nw run` and intent reads (`client.run`) do.

Tests that pin the names:
- `tests/test_intent.py:66-70`: `test_platform_lookup_names_supported_platforms`, "supported: linux, mikrotik_routeros".
- `tests/test_ip_device.py:94-95`.
- `tests/test_enhanced_config.py:44,58`.
- `tests/test_platforms_cli.py:41-60`.
- `tests/test_platform_registry.py:135-147,283-287`.
- `tests/test_nornir_simple_inventory_import.py:94`.

There is no unit test for `cumulus_upgrade`, `cumulus_preload` or `cumulus_ssh_upgrade`; `git grep -il cumulus tests` returns only the three files above.
FIX SCOPE: Option (a), `cumulus_linux` for Cumulus switches, `linux` kept for real Linux hosts:
- Change `cumulus_upgrade.py:313` to require `cumulus_linux`. Line 412 needs a decision on whether forwarding sources can be switches.
- `cumulus_preload.py:213-216` drops `linux`.
- `intent.py:47-49`: add `cumulus_linux` (pointing to the linux module), or keep the mapping at 102 and fix `labtest.py:886` to call `intent.platform()`.
- `lab_reboot.py:25`: `nvidia_cumulusvx` -> `cumulus_linux`.
- Registry entry, `ip_device.py` descriptions.
- `docs/cumulus-upgrade.md:14`, `docs/intent.md:327-378,526-532`.
- Tests: `tests/test_platforms_cli.py:41-60`, `tests/test_intent.py:66-70`, `tests/test_platform_registry.py:135-147,283-287`.
- Every lab inventory with `nvidia_cumulusvx` nodes (outside this repo) and the docs that give inventory examples.
- CHANGELOG `### Changed`, named as breaking.

Option (b), `linux` everywhere:
- `cumulus_preload.py:213-216` drops `cumulus_linux`.
- Delete `intent.py:102-103`.
- `docs/cumulus-upgrade.md:14`, `docs/intent.md` Cumulus sections.
- `tests/test_platforms_cli.py` stays valid.
- `--platform cumulus_linux` for IP targets would still be accepted through the Scrapli catalog (`ip_device.py:229`) unless it is excluded there.
- The production sciCORE inventory and Explorer `platform_map` (`cumulus_linux: linux`) must change.

Option (c), one helper such as `is_cumulus(device_type)` or `intent_platform(device_type)`, used at:
- `cumulus_upgrade.py:313,412`;
- `cumulus_preload.py:213`;
- `intent.py:102`;
- `labtest.py:886`;
- `lab_reboot.py:64`;
- `lab_watch.py:242`;
- plus a `cumulus_linux` registry entry and doc updates in `docs/cumulus-upgrade.md:14` and `docs/intent.md`.
RISKS: (a) `cumulus_linux` everywhere:
- Every intent read and `nw run` on a Cumulus switch goes through Scrapli's `cumulus_linux` definition. Its close sequence runs `sudo su` with the `enable` lookup, which needs `auth_enable_password` or passwordless sudo.
- Its exec prompt pattern expects the VRF-style `user@host:mgmt:~$` prompt.
- Neither behaviour is verified on a switch here. `docs/intent.md:334` claims one live read "using `cumulus_linux` inventory on a Linux lab node".
- Breaks existing `linux` Cumulus inventories, including lab VX nodes through `lab_reboot`.
- Matches Scrapli and the production inventory.

(b) `linux` everywhere:
- Keeps Scrapli's generic `default` definition, with no privilege mode and no on-close sudo. This is the proven path for `stage`, `lab_reboot` and the Linux readers.
- Breaks the 16-switch production inventory and preload users with `cumulus_linux`.
- Cumulus becomes indistinguishable from a Linux host, so future Cumulus-only checks or NVUE readers cannot dispatch by device_type.
- The Scrapli `cumulus_linux` definition remains selectable and untested.

(c) accept both through one helper:
- No inventory breaks, and it is the smallest change.
- Two names persist. They select different Scrapli definitions, so the same switch behaves differently at session open and close depending on the name.
- The "which one" question stays open for the registry table.
DECISIONS: 1. Which name, (a), (b) or (c). Option (a) or a `cumulus_linux` session also needs one approved live check on a Cumulus switch that open, read and close work with the Scrapli `cumulus_linux` definition (sudo/enable on close).
2. Whether forwarding sources (`cumulus_upgrade.py:412`) may be Cumulus switches or only Linux hosts.
3. Whether lab inventories (`nvidia_cumulusvx`) and the production sciCORE inventory change in step.
4. Whether the inventory-file default `linux` (`config.py:739,1147`) should differ from the model default `mikrotik_routeros` (`config.py:360`). This is a separate inconsistency.

## C7 [confirmed]
CORRECTION: All cited facts hold:
- `nw backup` has one subcommand, `config`.
- `api/backup.py:108` calls `create_backup`.
- `config_backup()` has no caller outside tests.
- `nw platforms list` shows both columns.

The cited lines `commands/platforms.py:67,137` are the info line and the filter help; the list columns are at 163-197. There is also a naming mismatch: `nw backup config` on RouterOS runs `create_backup`, which always queues `nw-backup.backup` (binary system backup) and `nw-export.rsc` for download, so the "config" command takes a comprehensive backup.

Other facts that matter for the decision:
- The backup API never checks either capability flag. It only requires an operations class (`get_platform_operations`, `api/backup.py:88-94`) and a non-empty `backup_config` sequence (`:97-103`).
- The methods' default sequences are therefore unreachable from the CLI and SDK `client.backup()`.
- The completions offer `backup comprehensive` and `backup vendors`, which do not exist (`src/network_toolkit/shell_completion/bash_completion_nw.sh:257-266`, `zsh_completion_nw.zsh:108-111`).
EVIDENCE: Per platform:
- RouterOS (`platforms/mikrotik_routeros/operations.py`):
  - `create_backup` (352-422) runs the sequence and always lists `nw-backup.backup` and `nw-export.rsc` for download.
  - `config_backup` (425-470) runs the sequence and lists only `nw-export.rsc`.
  - The defaults on an empty sequence differ (backup save + export, vs export only), but the API never passes an empty sequence.
  - The packaged RouterOS `backup_config` (`builtin_sequences/mikrotik_routeros/common.yml:74-81`) does `/system/backup/save name=nw-backup` and `/export compact file=nw-export`, matching `create_backup`'s download names.
  - The `config init` global template (`commands/config.py:263-266`) writes `/export file=backup`, which matches neither name. If a device used it, the downloads would fail. The packaged vendor sequence normally wins.
- Cisco IOS and IOS-XE (`platforms/cisco_ios/operations.py:269-395`; IOS-XE inherits): `create_backup` delegates to `config_backup`. The only difference is the empty-sequence default (`show running-config` vs `show running-config` + `show startup-config`). Both probe `flash:/vlan.dat`, `config.text` and `private-config.text` for download.
- Registry: `config_backup` and `comprehensive_backup` are both True on all three platforms with an operations class (`registry.py:105-109,123-127,141-145`) and False everywhere else.
- `factory.py:128-130` maps `create_backup` -> `comprehensive_backup`, but `check_operation_support` is called only from firmware code.
- `scripts/generate_platform_docs.py:53-58` already ORs the two flags.
FIX SCOPE: Merge the two flags into one `backup` flag:
- `platforms/registry.py`: 37-53, 105-109, 123-127, 141-145, 351-360.
- `platforms/factory.py:125-131`.
- `api/platforms.py`: `PlatformSummary` fields ~35-37 (a public SDK type exported in `api/__init__.py:49,106`), valid capabilities 113-118, build 141-143, and the `PlatformDetails` capabilities.
- `commands/platforms.py`: 59-68, 137, 163-197.
- `scripts/generate_platform_docs.py`: 53-58, 100-115, then regenerate `docs/.generated/platform_capabilities.md`.
- Docs with `--capability config_backup`: `docs/backups.md:21`, `docs/multi-vendor-support.md:27-28`, `docs/vendors/index.md:17`, `docs/vendors/cisco/index.md:147`, `docs/vendors/mikrotik/index.md:139`.
- `README.md:64`.
- Tests: `tests/test_api_platforms.py:116-173` (including `test_filter_by_comprehensive_backup_capability`), `tests/test_platform_registry.py:43-66,336,452`, `tests/test_platforms_cli.py:136-160` (`test_list_comprehensive_backup_capability`).

Merge the two methods (keep one, for example `backup`):
- `platforms/base.py:149-190`.
- `platforms/cisco_ios/operations.py:269-395`.
- `platforms/mikrotik_routeros/operations.py:352-470`. The download list should follow the sequence and not be hard-coded.
- `api/backup.py:108`.
- Tests: `tests/test_backup_integration.py` (about 20 `config_backup` and `create_backup` calls, 65-444), `tests/test_cisco_backup_operations.py:28-88`, `tests/test_mikrotik_backup_operations.py:30-98`, `tests/test_platforms_cisco.py:70,138`, `tests/test_platforms_mikrotik.py:225-273`.

If `nw backup config TARGET` becomes `nw backup TARGET`:
- `commands/backup.py:69-130`.
- `tests/test_focused_coverage.py:29`.
- `docs/backups.md:5-8`, `docs/vendors/mikrotik/index.md:98`, `docs/vendors/cisco/index.md:104`, `docs/library/index.md:31`.
- Regenerate `docs/reference/cli.md:464-500`.
- Completions: `src/network_toolkit/shell_completion/bash_completion_nw.sh:167,257-266`, `zsh_completion_nw.zsh:108-111`, and the root `shell_completion/` copies at 156 and 238-247.
- CHANGELOG `### Removed` / `### Changed`.

SDK `client.backup()` (`client.py:129-159`) and `run_backup` and `BackupOptions` are unaffected by a flag merge.
RISKS: Merging the flags changes public SDK fields (`PlatformSummary.config_backup` and `.comprehensive_backup`) and the `--capability` values documented in five pages. Flattening `nw backup config` breaks a released command spelling. Changing RouterOS downloads to follow the sequence changes which files a backup writes and the manifest's `downloaded_files`. Nothing here was run against a device.
DECISIONS: 1. Whether one backup flag replaces `config_backup` and `comprehensive_backup`. The code supports this: they are equal on every platform and nothing gates on them.
2. What "backup" means on RouterOS: binary `.backup` plus export (the current behaviour through `create_backup`), or export only.
3. Whether to keep the released `nw backup config TARGET` spelling or flatten it to `nw backup TARGET`.
4. Whether the `config init` template's `/export file=backup` should match the RouterOS download names.

EXTRA: - **Instructions file path:** `CLAUDE.md` points to `.agents/AGENTS.md`, but the file is `AGENTS.md` at the repo root.
- **CLI runs:** running `nw` from the repo root fails, because `./config` contains devices with a `username` key that validation now rejects. I ran the CLI from an empty temp directory with `--project`.
- **Stale completion copy:** the root `shell_completion/` directory is an old copy, last changed 2025-10-29; the packaged copy is under `src/network_toolkit/shell_completion/`. Both offer nonexistent `backup comprehensive` and `backup vendors` subcommands.
- **No Cumulus tests:** the Cumulus firmware modules (`api/cumulus_upgrade.py`, `cumulus_preload.py`, `cumulus_ssh_upgrade.py`) have no unit tests. Any rename in F9 is unverified by the existing suite on that path.
- **Changelog:** `CHANGELOG.md` uses Keep a Changelog with `[Unreleased]` and `### Removed`. `scripts/check_changelog.py` requires an entry, or a `Changelog: none` line, for any commit that is not docs, style, test, chore, ci or build.
- **ADRs and glossary:** neither mentions supported-types, `cumulus_linux` or comprehensive backup.


# CLUSTER ['C2', 'C5', 'C6', 'C8']

## C2 [partly]
CORRECTION: The four real collisions hold: -c=--capability, -v=--vendor (twice), -s=--status, -o=--output. Two parts overstate. (1) config update -c is --config-dir, which still means a config location; the long names differ but the short flag does not collide in meaning. (2) -s as --save (intent run, test run, report) and --store-results (run, diff) is the same idea, saving results, spelled two ways, not a collision. Only --status is foreign. The evidence column cites only docs/reference/cli.md; the source lines are listed below. All of these flags shipped in v0.7.0 (checked with git show v0.7.0), so removing them breaks users.
EVIDENCE: Source, working tree = HEAD for these files: platforms.py:118-121 (--status,-s), 126-129 (--vendor,-v), 134-137 (--capability,-c); list.py:203-208 (list sequences --vendor,-v; --verbose at 222-224 has no -v as a result); sync_ssh.py:203-209 (--output,-o); config.py:1362-1366 (--config-dir,-c). Other -s: run.py:60-63 --store-results; diff.py:145-148 --store-results; intent.py:91-95 --save; test.py:131 --save; report.py HEAD:177 --save (working tree 378/430 is another session's edit). A click-tree dump of every option (typer.main.get_command) confirms the option lists. v0.7.0 has every one of these (platforms.py:120,128,136; sync_ssh.py:206; config.py --config-dir). A search of the source, tests, scripts and docs found no use of the short forms -c/-v/-s on platforms list or -v on list sequences. The only -o use for sync ssh-config is docs/ssh-config-sync.md:23 and the docstring sync_ssh.py:272. No hits in the containerlabs, mikrotik-mlag-testsuite, nwos-build or FHNW-OT-Courses repos.
FIX SCOPE: Source: platforms.py:120,128,136 (delete "-s","-v","-c"); list.py:207 (delete "-v"; optional: add "-v" to --verbose at list.py:223 to match list devices/groups); sync_ssh.py:206 (delete "-o") and the docstring example sync_ssh.py:272 ("-o routers.yml" -> "--output routers.yml"); config.py:1365 ("--config-dir" -> "--config", keep -c; optionally reword help to the shared --config text; the parameter config_dir and _config_update_impl(config_dir=...) at config.py:855-883 can stay). Tests: tests/test_config_update.py uses --config-dir 13 times (lines 118,142,161,193,227,262,310,351,378,411,434,463) in test_list_backups_empty, test_list_backups_with_backups, test_update_no_manifest_creates_baseline, test_update_check_with_changes, test_update_check_no_changes, test_update_applies_changes_with_backup, test_update_skips_user_modified_files, test_update_force_updates_modified_files, test_update_protects_custom_directory, test_update_manifest_tracking, test_update_nonexistent_config_dir, test_update_confirmation_prompt. All must switch to --config. tests/test_platforms_cli.py and tests/test_list_subcommands.py use long forms only, so no change. Docs: docs/ssh-config-sync.md:23. Regenerate docs/reference/cli.md. No other doc uses the short forms or config update flags. Shell completion: neither copy (src/network_toolkit/shell_completion/bash_completion_nw.sh and repo-root shell_completion/bash_completion_nw.sh) lists platforms/sync options or -v for list sequences (src bash:173 already offers only --vendor). Bash `config update` offers $common_opts (--config -c), which matches the rename. zsh offers generic -o/-v/-c for every command (zsh_completion_nw.zsh:11,15) and needs no change. SDK: PlatformListOptions (api/__init__.py:47,104) has no short flags, so no change. CHANGELOG.md: add a `### Removed` section under [Unreleased] (only Changed/Fixed exist now) listing the dropped short flags and `--config-dir`. Leave CHANGELOG.md:107 (the released 0.6.0 text naming --config-dir) as it is; check_changelog.py rejects edits to released sections without `Changelog: amends`. No GLOSSARY or ADR mentions these flags. scripts/: none.
RISKS: Breaking for anyone who scripted the short forms or --config-dir (released in 0.7.0). ADR 0024 sets the no-alias rule for renamed glossary terms; --config-dir is not a glossary term, but removing it without an alias follows the same logic. docs/reference/cli.md already has another session's uncommitted changes, so regenerating it now would commit their report.py help too.
DECISIONS: Whether to break released flags in the next release without an alias (ADR 0024 style) and whether that is a minor bump. Whether list sequences --verbose takes the freed -v. Whether platforms list --status should also be renamed, since firmware apply --status means 'print the saved record' (see extra).

## C5 [confirmed]
CORRECTION: Line is correct. The group has exactly devices, groups and sequences (nw list --help and the click-tree dump).
EVIDENCE: src/network_toolkit/commands/list.py:95 help="List network devices, groups, sequences, and platform information"; unchanged since v0.7.0 (git show v0.7.0 list.py:95). nw --help shows it in the Info & Configuration panel. No test asserts the text (grep 'platform information' in tests: none). Same stale phrase in config.py:1341, the supported-types docstring, which C1 deletes.
FIX SCOPE: list.py:95 only, e.g. 'List devices, groups and sequences'. Regenerate docs/reference/cli.md. No test, completion, SDK, docs page or script mentions it. CHANGELOG: help-text-only changes normally need no entry; use a docs/style-type commit or `Changelog: none`.
RISKS: None beyond the shared cli.md regeneration conflict.
DECISIONS: None.

## C6 [confirmed]
CORRECTION: backup.py:131 and sync_ssh.py:386 are correct. report.py:491 is the working-tree line from another session's uncommitted work; in HEAD the call is report.py:215.
EVIDENCE: nw --help (working tree) shows an unnamed 'Commands' panel with backup, report and sync above 'Info & Configuration' and 'Remote Operations'. backup.py:131 `app.add_typer(backup_app)`; sync_ssh.py:386 `app.add_typer(sync_app)`; report.py HEAD:215 / working tree:491 `app.add_typer(report, name="report")`. All other groups pass rich_help_panel (config.py:1431, list.py:252, firmware.py:618, intent.py:176, platforms.py:261, schema.py:83, test.py:265, and the single commands run/upload/download/diff/info/cli). No test or doc asserts panel names (grep 'Remote Operations|Info & Configuration' in tests, docs, scripts: none).
FIX SCOPE: backup.py:131 and sync_ssh.py:386 get rich_help_panel=...; report.py add_typer (HEAD:215) too, but that file is being edited by another session, so coordinate or let that session add it. Regenerate docs/reference/cli.md (typer's markdown may not show panels, so the diff may be empty). No tests, completions, SDK or scripts affected. CHANGELOG: none needed for a help layout change.
RISKS: A merge conflict with the uncommitted report.py work.
DECISIONS: Which panel each goes in: backup contacts devices (Remote Operations); sync writes inventory without contacting devices (Info & Configuration?); report reads saved evidence offline (Info & Configuration, or a new panel shared with intent/test replay?).

## C8 [partly]
CORRECTION: (a) `--auth interactive` is not the same thing as `-i/--interactive-auth`. The first lets OpenSSH choose methods and prompt (docs/tmux-ssh.md:55). The second makes Networka prompt for a username and password (info/run/intent/test help). The two spellings mirror different mechanisms. (b) ADR 0024 covers glossary-settled renamed terms. --use-sshpass is not one, so the ADR does not strictly require its removal; it is a plain redundant alias (ssh.py:432 `mode = AuthMode.PASSWORD if use_sshpass else auth`). (c) json is accepted by every --output-mode (OutputMode enum, common/output.py:29), but `nw list devices|groups|sequences -o json` prints a Rich table, because common/table_generator.py:82 handles only RAW and JSON falls through. Run against a temporary config with one device: list printed tables, while config validate, info and run emit JSONL. Adding 'json' to the help of all seven sites would document output the list commands do not produce. (d) The five --config help texts are confirmed, and 'Configuration file path' is wrong, since a directory is accepted (tests/test_cli_real_config.py:19,28 pass -c ./config). (e) The missing --output-mode on upload, download, backup and the single-file firmware commands is confirmed. intent, test, cli, sync, platforms, schema and config init/update lack it too.
EVIDENCE: ssh.py:320-326 (--use-sshpass), 432 (only use). Present in v0.7.0. No test or doc uses --use-sshpass. Bash completion lists it in both copies: src/network_toolkit/shell_completion/bash_completion_nw.sh:174 and shell_completion/bash_completion_nw.sh:163. Both also offer `--reuse`, which nw cli does not have. --output-mode help without json: config.py:1295, list.py:109,158,218, diff.py:136, info.py:66. With json: run.py:73. report.py --output-mode has no help at all (HEAD:181; working tree 382,438). JSON handling exists in run.py:127, diff.py:191-224, report.py and the output.py:68-298 message methods, but not in table_generator.py:81-82. --config help texts: 'Configuration file path' (backup.py:87, complete.py:109, config.py:1288, diff.py:129, download.py:60, firmware.py:52,178,402, list.py:102,151, upload.py:71); 'Configuration directory or file path' (info.py:46, intent.py:99,140, list.py:201, run.py:54, test.py:136,189); 'Path to config dir or YAML' (ssh.py:281); 'Configuration path' (staged_firmware.py:19); 'Configuration directory or config.yml path (default: ...)' (sync_explorer.py:101-106). A sixth with -c: config.py:1365 'Configuration directory to update'.
FIX SCOPE: --use-sshpass: delete ssh.py:320-326 and simplify ssh.py:432 to `mode = auth`. Remove --use-sshpass (and the nonexistent --reuse) from src/network_toolkit/shell_completion/bash_completion_nw.sh:174 and shell_completion/bash_completion_nw.sh:163. Regenerate docs/reference/cli.md. Add a CHANGELOG [Unreleased] ### Removed entry. No tests use it (tests/test_ssh.py uses --auth only). docs/tmux-ssh.md has no change. json in help: either add a JSON branch to common/table_generator.py near line 81 (so list devices/groups/sequences emit JSON), then add 'json' at config.py:1295, list.py:109,158,218, diff.py:136, info.py:66 and give report.py its help; or state json only where it works (diff, info, config validate, run). Completion already offers json (bash:148, zsh:15). One --config help: change the 21 sites above (or define one shared Annotated alias, as staged_firmware.py:19 does) to e.g. 'Configuration directory or file path'. Regenerate cli.md. No tests assert the help text (grep found none). SDK (api/__init__.py, client.py, docs/library): not affected by any C8 item.
RISKS: Changing report.py help collides with the other session's uncommitted report.py work. A JSON branch in table_generator changes output that scripts may parse with -o json today (they currently get a table, so the risk is low).
DECISIONS: Whether list commands should emit real JSON (code change) or whether the help should promise json only where it works. Whether `--auth interactive` and `-i/--interactive-auth` stay as two concepts (I recommend yes; they differ) or nw cli gains -i. Whether to add --output-mode to upload/download/backup/firmware (scope expansion, not in the planned fix).

EXTRA: Further option inconsistencies I proved with a click-tree dump of every option plus source reads (working tree; report.py excluded where it is another session's edit):
1. Same spelling, different meaning. `--vendor` takes a platform name on info (info.py, 'e.g. cisco_iosxe') and list sequences (list.py:205-207), but a vendor name on platforms list (platforms.py:126-129, 'cisco, mikrotik'). ADR 0024:18 explicitly keeps `--vendor`, so renaming it to --platform needs an operator decision that amends ADR 0024. GLOSSARY.md:24 says to avoid 'vendor' for platform.
2. Same spelling, different meaning. `--status` filters on platforms list (platforms.py:118) but prints the saved record on firmware apply.
3. Same spelling, different meaning. `--yes/-y` means 'accept defaults' on config init (config.py:1184), 'skip confirmation prompts' on config update (config.py:1382), and 'approve the reboot' on firmware apply, which has no -y. The last is probably deliberate for safety.
4. Same meaning, different spelling. config update `--check` (config.py:1369) is a dry run, while config init, sync explorer and sync ssh-config use `--dry-run`.
5. Same meaning, different spelling. The config location is a positional `target_dir` on config init but an option (--config-dir, -c) on config update.
6. Same meaning, different spelling. Results directory: `--store-results` (bool) plus `--results-dir` on run and diff, vs `--save DIR` on intent run, test run and report. diff also has `--save-current`.
7. Same meaning, different spelling. sync ssh-config `--default-device-type` vs `--platform/-p` on run and cli ('device type' is a glossary-avoided word in prose).
8. Missing where siblings have it.
   - `-f` exists on config init --force but not on config update --force.
   - `--max-concurrent/-j` and `--checksum-verify` exist on upload but not on download, which also takes groups.
   - `-i/--interactive-auth` exists on info, run, intent run and test run but not on diff, upload, download, backup or firmware, which also log in to devices.
   - `--platform/--port/--no-strict-host-key-checking` exist only on run and cli.
   - `--verbose` is missing on intent, test, report, sync explorer, platforms list and firmware stage/apply.
   - sync ssh-config has no `--config` (sync_ssh.py:150-152 always uses the default config dir unless --output is given).
9. Help text drift. `--verbose` has five texts ('Enable verbose logging/output', 'Enable debug logging', 'Show detailed information', 'Show detailed validation information'). schema info/install --verbose and report --output-mode have empty help.
10. `-b` is the short form of diff `--saved-output` (diff.py:78), a leftover of `--baseline`, which ADR 0024 renamed.
11. Both bash completion copies are stale: the nonexistent `nw cli --reuse`, `--config -c` offered for config init (no such option), and no entries for platforms, sync, intent, test or report. zsh lists `schema update`, `backup comprehensive` and `firmware vendors` subcommands that do not exist as named. There are two divergent copies: repo-root shell_completion/ and src/network_toolkit/shell_completion/, the packaged one that config.py:397 installs, with a repo fallback at config.py:363-401.
12. The repo's own config/ (user files are untracked; only config.yml and examples are tracked) fails validation with 'username' extra keys. This is unrelated to this cluster and is a local untracked state.

Coordination facts:
- docs/reference/cli.md is generated (scripts/generate_cli_docs.py). The pre-commit hook in .pre-commit-config.yaml:48-54 fails when it differs from the help.
- It currently holds another session's uncommitted changes, and report.py is also being edited there. Any regeneration from this plan will pull their help text in unless it is committed from a separate index or done after they land.
- Every flag slated for removal shipped in v0.7.0. CHANGELOG [Unreleased] has no ### Removed section yet. scripts/check_changelog.py requires an entry for any non-docs/test/chore commit.


# CLUSTER ['N1', 'N2', 'N3', 'N4', 'N5', 'N6', 'N7', 'N8', 'N9', 'N10', 'N11', 'N12', 'N13']

## N1 [confirmed]
CORRECTION: 
EVIDENCE: commands/complete.py:24-43 hard-codes the top-level commands as info, run, upload, download, backup, firmware, cli, diff, list, config, schema, complete. `uv run --locked nw __complete --for commands` printed exactly that list. It misses platforms, intent, test, report and sync, and `complete` is not a command (the real one is the hidden `__complete`). bash_completion_nw.sh:64 has the same fallback list. bash :271 and zsh :122 offer only firmware `upgrade downgrade bios vendors`, never `stage`/`apply`. bash :335-350 and zsh :105 offer `schema update`, which does not exist. zsh :110 offers `backup comprehensive` and `backup vendors`, which do not exist. bash :174 offers `nw cli --reuse`; running `nw cli x --reuse` gives 'No such option: --reuse'. tests/test_complete.py:72-91 (test_list_commands_returns_expected_commands) pins the stale list; test_cli_completes_commands at :93 compares against it.
FIX SCOPE: src/network_toolkit/commands/complete.py:24-43: derive the list from the registered Typer app (lazy import inside the function, which avoids the circular import its docstring mentions) or update it by hand. src/network_toolkit/shell_completion/bash_completion_nw.sh:64, 160-180 (option lists), 269-281 (firmware), 311-350 (config, schema). src/network_toolkit/shell_completion/zsh_completion_nw.zsh:97-123. tests/test_complete.py:72-91: update expected_commands. docs/shell-completion.md:13 and :101-158 examples. Any deletion from the research plan (firmware upgrade/downgrade/vendors, config supported-types, nw schema) must also edit these three files. commands/config.py installs these scripts through `config init --install-completions`, so no code change is needed there. CHANGELOG.md [Unreleased] ### Fixed.
RISKS: Users who already installed the scripts keep the old copies until they rerun `nw config init --install-completions`. A dynamic list would also expose any future hidden command unless it filters `hidden`.
DECISIONS: Choose between a dynamic list from the app and a hand-kept one. Decide whether the static bash/zsh subcommand lists stay or move to `__complete --for subcommands`.

## N2 [confirmed]
CORRECTION: 
EVIDENCE: `nw diff --store-results/-s` and `--results-dir` store nothing. api/diff.py:361-367 builds `_ = ResultsManager(...)` and discards it, and no store_* call follows. ResultsManager.__init__ (results_enhanced.py:60-64) still creates a session directory. Running `nw diff nosuch /x -b /etc/hosts -s --results-dir /tmp/nwres -c /tmp/nwcfg` exited 2 and left an empty /tmp/nwres/20261209_165006_diff_nosuch_command_x. NetworkaClient.diff exposes the same no-op parameters (client.py:169-183). A related gap: config key `general.store_results` (config.py:221) is never honoured. commands/run.py:59-64 and RunOptions (api/run.py:88) default to False and pass it explicitly, and ResultsManager falls back to the config only for None (results_enhanced.py:46-48). No doc mentions that key.
FIX SCOPE: Either implement storage in api/diff.py:361-420 (write current and diff outputs through ResultsManager.store_command_result) or delete the options: commands/diff.py:143-155, 179-180 and 273-274; api/diff.py:36-37 and 361-367; client.py:169-183 and the corresponding DiffOptions fields. For general.store_results, make --store-results tri-state (None default) in commands/run.py:59-64 and api/run.py:88, or remove the key from GeneralConfig (config.py:221; config models reject unknown keys, so removal breaks configs that set it). Regenerate docs/reference/cli.md (scripts/generate_cli_docs.py); it carries another session's uncommitted edits, so coordinate. Check docs/results.md (also uncommitted by another session). bash_completion_nw.sh:177 `diff_opts`. CHANGELOG.md [Unreleased]. No existing test covers diff store_results (grep found none).
RISKS: Removing released options breaks scripts that pass `-s` to `nw diff`, although those scripts get nothing from it today. Implementing storage changes which directories appear under results_dir.
DECISIONS: Implement or remove `nw diff -s/--results-dir` and `NetworkaClient.diff(store_results=...)`. Keep or drop `general.store_results`.

## N3 [confirmed]
CORRECTION: 
EVIDENCE: api/platforms.py:89-127 applies `status`, `vendor` and `capability` as an if/elif chain, so only the first filter given takes effect. `uv run --locked nw platforms list --status implemented --vendor mikrotik` listed cisco_ios and cisco_iosxe beside mikrotik_routeros, with no warning. PlatformListOptions in the SDK behaves the same.
FIX SCOPE: src/network_toolkit/api/platforms.py:89-127: intersect all given filters, or raise PlatformFilterError when more than one is given. commands/platforms.py:114-145 needs no change unless help text is added. Existing tests (tests/test_api_platforms.py, tests/test_platforms_cli.py) use one filter at a time and stay green. Regenerate docs/reference/cli.md if help changes. CHANGELOG.md ### Fixed.
RISKS: Low. A caller relying on the ignored filter would see fewer rows.
DECISIONS: Choose between intersecting the filters and refusing combinations.

## N4 [confirmed]
CORRECTION: 
EVIDENCE: commands/schema.py:147 prints "Run 'nw schema update' to generate missing files". The command is `install` (schema.py:24-25 registers Python function `update` as "install"). Running `nw schema info` in /tmp printed that line, and `nw schema update` gave 'No such command'. schema.py:130-142 counts .vscode/settings.json among the files and reports 'Missing 4 schema files' for 3 schemas. `--verbose/-v` on both subcommands has no help text (schema.py:26, 58). The completion scripts also offer `schema update` (N1).
FIX SCOPE: If C4 deletes `nw schema`, this goes with it: commands/schema.py, cli.py:34 and :165, complete.py:41, both completion files, tests/test_complete.py:87, docs/configuration.md:256, CHANGELOG.md:122 history stays. If `nw schema` is kept: schema.py:147 message, :140-142 count wording, :26 and :58 help text, and regenerate docs/reference/cli.md.
RISKS: None beyond C4's.
DECISIONS: Depends on C4: keep or delete `nw schema`.

## N5 [confirmed]
CORRECTION: 
EVIDENCE: `nw sync ssh-config` has no `--config` (sync_ssh.py:194-253; confirmed by --help). Its default output is `_get_default_output_path()` = `default_modular_config_dir()/devices/ssh-hosts.yml` (sync_ssh.py:150-152, 282; common/paths.py:63-69), the OS default directory. It ignores NW_CONFIG_DIR and the `config/` upward search, which docs/other-repositories.md:38-45 and docs/environment-variables.md:177 promise for every command without --config. The sibling `nw sync explorer` takes `--config` (help output). Help and docs/ssh-config-sync.md:16,58 say the default is `<config>/devices/ssh-hosts.yml`.
FIX SCOPE: commands/sync_ssh.py:150-152 and 194-282: add `--config/-c` and resolve the default through the same lookup as load_config (NW_CONFIG_DIR, then config/ discovery, then the OS default). If C2 drops `-o` there, combine both changes. docs/ssh-config-sync.md:14-27 and 55-65. tests/test_ssh_config_inventory.py exercises sync with an explicit output_file, so it stays green. Regenerate docs/reference/cli.md. bash/zsh completion have no sync entry at all (N1). CHANGELOG.md ### Fixed.
RISKS: Users with NW_CONFIG_DIR set who rely on today's write to the OS default directory would see the file land elsewhere.
DECISIONS: Decide whether the default output follows NW_CONFIG_DIR and config/ discovery, as other commands do.

## N6 [confirmed]
CORRECTION: 
EVIDENCE: The target argument accepts different grammars under different names. `nw run` (`target`) takes comma lists and IP lists with --platform (api/run.py:130-145, 383). `nw backup config` (`target_name`) goes through the same resolve_targets (api/backup.py:208), so it silently accepts comma lists and IPs. An IP always fails: running run_backup with target 192.0.2.77 returned "Device 'ip_192_0_2_77' not found in configuration" because backup never calls create_ip_based_config. CLI `upload` and `download` (`<device|group>`) and `firmware upgrade/downgrade/bios` (`target_name`) accept one name only through select_named_target (commands/upload.py:106, download.py:79, api/firmware.py:62). `nw upload "sw1,g1"` printed "'sw1,g1' not found as device or group", but the SDK upload_file/download_file use resolve_targets (api/upload.py:130, api/download.py:135) and accept comma lists. NetworkaClient.run/diff/download/upload/backup docstrings say 'Device name, group name, or IP address' (client.py:100, 141, 177, 219, 258). client.upload and client.download with 192.0.2.77 both returned 'not found in configuration', and diff resolves names only (api/diff.py:369). `nw backup config nosuch` reports 'Total: 1, Succeeded: 0, Failed: 1' for a target that was never a device, while upload lists the known devices and groups. Positional names differ: `targets` (info), `target` (run, diff, cli, stage), `target_name` (backup, firmware), metavar `<device|group>` (upload, download).
FIX SCOPE: Pick one resolver per command class. In commands/backup.py:70-71 either use select_named_target like upload or add --platform/--port. api/backup.py:203-237 should build the IP config as api/run.py:383-392 does, or reject IPs. Fix the client.py docstrings at 100, 141, 177, 219 and 258 (or add platform parameters). Align the argument names and help in commands/info.py:38-42, run.py, upload.py:25-31, download.py, backup.py:71, firmware.py (upgrade, downgrade, bios), staged_firmware.py:39, diff.py and ssh.py. docs/ip-address-support.md:39-50 should list which commands accept IPs. docs/library/index.md and recipes.md:107. Regenerate docs/reference/cli.md. Check tests: tests/test_api_backup.py, tests/test_backup_integration.py, tests/test_api_upload.py, tests/test_upload_basic.py and tests/test_file_upload.py for comma or IP expectations before narrowing the SDK. CHANGELOG.md.
RISKS: Narrowing the SDK to one name breaks library callers that pass comma lists to upload_file/download_file/run_backup. Widening the CLI makes upload and firmware act on more devices per call.
DECISIONS: Decide whether every device command accepts the `nw run` grammar (comma lists, IPs with --platform) or only one device or group name, and whether the SDK follows the CLI. Choose one argument name (for example TARGET) and one help text.

## N7 [confirmed]
CORRECTION: 
EVIDENCE: Exit codes differ for the same outcome. Unknown target (observed): `nw diff` exits 2 and `nw firmware stage` exits 2 ('Select a named group.'), while run, upload, download, backup config, firmware upgrade/downgrade/bios, info and cli exit 1. Unusable YAML file (observed): `nw intent check` and `nw test check` exit 1, `nw intent run` and `nw test run` exit 2 (documented in each help text, but opposite). Filter matching nothing (observed): `nw list sequences --vendor mikrotik` warns and exits 0, `nw platforms list --vendor zz` exits 1 (pinned by tests/test_platforms_cli.py:127-131). In device mode `nw diff` exits 1 for both differences and device errors (commands/diff.py:336-348) and exits 0 on 'No results produced' (:289-293). Structured mode exits 2 for unusable input (:185, 235).
FIX SCOPE: Adopt one convention, for example 0 = ok or pass, 1 = fail or differences, 2 = usage error, unusable input or not verified (already used by intent, test, firmware stage/apply, diff --structured and report). Touch the Exit(1) sites for unknown targets and usage errors in commands/run.py, upload.py, download.py, backup.py, firmware.py, info.py, ssh.py, list.py, platforms.py and config.py; intent.py:68-74 `_check_exit` and test.py check; diff.py:289-293 and 336-348. Tests that assert exit_code == 1 for these cases need updating: tests/test_platforms_cli.py:127-131 and grep tests/ for `exit_code == 1` in test_cli.py, test_commands_integration.py, test_upload_basic.py, test_download.py and test_diff.py. Docs: docs/results.md:90-91 (uncommitted by another session), help texts of intent/test check, docs/lab-tests.md. Regenerate docs/reference/cli.md. CHANGELOG.md ### Changed, because scripts check exit codes.
RISKS: Changing exit codes breaks scripts that branch on them, including nw-scicore runbooks if they test `nw run` or `nw diff` status. This is a released-behaviour change.
DECISIONS: Decide whether to unify exit codes, which convention to use, and whether `check` subcommands (exit 1 for a bad file) align with `run` (exit 2).

## N8 [partly]
CORRECTION: C2 covers the `-v` short-flag collision and F8 the word 'vendor'. The new point is that `--vendor` takes two different kinds of value.
EVIDENCE: In `nw info --vendor` and `nw list sequences --vendor/-v` the value is a platform id: `nw list sequences --vendor mikrotik_routeros` listed sequences, while `--vendor mikrotik` printed 'No sequences found for vendor mikrotik' and exited 0. In `nw platforms list --vendor/-v` the value is a vendor name: `--vendor mikrotik` matched and `--vendor mikrotik_routeros` failed with 'No platforms found for vendor'. The same platform id is `--platform/-p` in `nw run` and `nw cli`, and `device_type` in the inventory.
FIX SCOPE: Rename to `--platform` in commands/info.py:48-53 and commands/list.py (sequences, ~197-215), keeping `--vendor` only on platforms list, or the reverse. Also InfoOptions.vendor and the get_sequence_list vendor parameter in api/info.py and api/list.py (SDK exports). complete.py `--for vendors` naming. bash_completion_nw.sh:172-173 (`--vendor` in list_sequences_opts and info_opts). docs/multi-vendor-support.md, docs/vendors/*.md and docs/getting-started.md where `nw info ... --vendor` or `nw list sequences --vendor` appear. GLOSSARY.md (vendor is an Avoid word for platform). Regenerate docs/reference/cli.md. CHANGELOG.md ### Changed.
RISKS: Renaming a released option breaks scripts. The user rule says to keep no alias (ADR 0024 per C8).
DECISIONS: Choose the name for the platform-id filter (`--platform` matches run and cli) and decide whether `platforms list --vendor` stays as a true vendor filter.

## N9 [confirmed]
CORRECTION: 
EVIDENCE: `nw diff` has an undocumented fifth mode, at commands/diff.py:240-258. When TARGET and SUBJECT are both existing files it diffs them locally and ignores --config, --saved-output, --save-current, --store-results and --results-dir. `nw diff /tmp/f1 /tmp/f2 -c /nonexistent -b /nonexist` printed a unified diff and exited 1 without complaining about the missing config. The help (`Diff config, a command, a sequence, or two saved JSON collections`) and the SUBJECT help do not mention it. The SDK exports diff_files for the same purpose (api/__init__.py).
FIX SCOPE: Either document the mode in commands/diff.py:156-166 (docstring) and the TARGET/SUBJECT help at ~60-80, and reject the device-only options in it as the --structured branch does at :173-185; or remove the branch at :240-258 and leave diff_files to the SDK. Regenerate docs/reference/cli.md. Check tests/test_diff.py and tests/test_api_diff.py for a file-pair CLI case before removal. CHANGELOG.md.
RISKS: Removal breaks anyone using `nw diff a.txt b.txt`. Keeping it means a device name that also exists as a file in the current directory switches mode silently.
DECISIONS: Document and guard the mode, or remove it.

## N10 [confirmed]
CORRECTION: 
EVIDENCE: The root help text (cli.py:71) says 'Default config directory: system app config (use --config to override)', but the root callback (cli.py:104-131) has only --version, --inventory and --inventory-prefer. `nw --config /tmp/nwcfg list devices` failed with 'No such option: --config'. --config exists only per subcommand, and `nw report`, `nw platforms`, `nw schema` and `nw sync ssh-config` have none.
FIX SCOPE: cli.py:60-72 help text: say that each command takes --config and mention NW_CONFIG_DIR. Regenerate docs/reference/cli.md, whose top section is generated from this. The quick-start examples there are RouterOS-only, which overlaps C3.
RISKS: None.
DECISIONS: None, unless the operator prefers adding a real global --config, which would be a larger change.

## N11 [partly]
CORRECTION: The option is not wholly ignored: it changes the displayed Username row and its source label. It never authenticates anything, because `nw info` does not contact devices.
EVIDENCE: commands/info.py:81-88 and 117-126: `nw info -i` prompts for a username and password. The credentials go only to DeviceInfoTableProvider, where they replace the shown username and mark the source 'interactive input' (common/table_providers.py:467-481, 534-541). The password is shown only with NW_SHOW_PLAINTEXT_PASSWORDS. No connection is made. The other `-i` commands (run, intent run, test run) use the credentials to log in.
FIX SCOPE: Remove the option from commands/info.py:81-88, 117-126 and 151 and the interactive_creds parameter of _show_device_info (:213-229), or keep it with help text saying it only previews resolution. tests/test_info_credentials.py and tests/test_interactive_auth_integration.py probably exercise it; check and remove the matching cases. bash_completion_nw.sh:175 `info_opts`. Regenerate docs/reference/cli.md. CHANGELOG.md.
RISKS: Low. A script passing -i to info would fail with 'No such option'.
DECISIONS: Remove the option, or keep it as a credential preview.

## N12 [confirmed]
CORRECTION: 
EVIDENCE: commands/info.py:194-209 defines `_show_supported_types_impl` with no caller in info.py. `grep -rn _show_supported_types_impl src` shows the only call at commands/config.py:1347, which uses config.py's own copy at :1156. The cli.py registry is otherwise complete: every module under commands/ is registered or imported. cumulus_upgrade and routeros_upgrade are imported by staged_firmware.py:15, ssh_fallback and ssh_platform by ssh.py:32-33, and sync_explorer through a side-effect import at cli.py:17.
FIX SCOPE: Delete commands/info.py:194-209, plus the DeviceTypesInfoTableProvider import in info.py if it becomes unused. If C1 deletes `config supported-types`, also delete config.py:1156 and :1335-1358 and DeviceTypesInfoTableProvider in common/table_providers.py (~270).
RISKS: None.
DECISIONS: None.

## N13 [partly]
CORRECTION: F7 already notes that the SDK lacks downgrade and bios. This finding covers the remaining gaps and the inaccurate library table.
EVIDENCE: docs/library/index.md:24-37 has no row for `nw info`, `nw platforms`, `nw intent`, `nw test`, `nw report` or `nw sync`. It says `nw list` is available only through 'client.devices', yet network_toolkit.api exports get_device_list, get_group_list, get_sequence_list, get_info, list_platforms and get_platform_details (api/__init__.py). These are CLI-only and absent from network_toolkit.api: `nw intent run/check/replay` (network_toolkit/intent.py), `nw report optics` (api/optics.py:470 build_optics_report exists but is not exported), `nw diff --structured` (api/structured_diff.py:173 compare_saved_json not exported), `nw firmware stage/apply` (the table says CLI only). NetworkaClient has methods only for run, backup, diff, download and upload (client.py:84-284).
FIX SCOPE: docs/library/index.md:24-37: list every command with its SDK entry point or 'CLI only'. Optionally export build_optics_report and compare_saved_json from src/network_toolkit/api/__init__.py and document them in docs/reference/api.md. Avoid touching api/logs*.py, which is another session's uncommitted work.
RISKS: Exporting more functions widens the public API surface that later releases must keep.
DECISIONS: Decide which CLI-only features (intent, report, structured diff, staged firmware) should have a public Python API, or record them as CLI-only.

EXTRA: I found 13 inconsistencies the research file misses (N1-N13). All were proven by reading the code or running `nw` offline against a throwaway config in /tmp/nwcfg. No device was contacted and no repository file was changed.

The three to prioritise:
- **N2:** `nw diff -s` stores nothing.
- **N3:** `nw platforms list` silently ignores every filter after the first.
- **N1:** shell completion lists commands that do not exist and misses five that do.

Weaker suspicions, not reported as findings:
- **Port option:** `nw cli --port` has no 1-65535 range (commands/ssh.py:341-347), while `nw run` enforces one (run.py:93-101).
- **Ignored on named devices:** `nw run --platform/--port` are dropped without a warning for a named device or group. The help does say "when using IP addresses".
- **Missing standard options:** `nw firmware stage/apply` have no `--verbose` and no `--interactive-auth`, although they connect to devices. `nw intent run` and `nw test run` have no `--verbose` and no `--output-mode`.
- **Registration style:** `nw sync explorer` registers through a side-effect import (cli.py:17), while every other module uses `register(app)`.
- **No `--config`:** `nw config supported-types` and `nw schema install/info` take none. `nw schema` reads and writes the current directory, which C4 already covers.
- **Misleading stage error:** `nw firmware stage <unknown name>` answers "Select a named group." instead of "not found", which adds to F3.
- **Not inspected:** I did not review `nw report` (report.py, api/logs*.py) because another session has uncommitted changes there. Its `--output-mode` has no help text.

Cross-cutting fix scope:
- **Generated CLI reference:** any help change needs docs/reference/cli.md regenerated with scripts/generate_cli_docs.py; .github/workflows/docs.yml also runs it. That file carries another session's uncommitted edits, so regenerate after that work lands.
- **Changelog:** entries go under `## [Unreleased]` in CHANGELOG.md, in Keep a Changelog sections. scripts/check_changelog.py refuses a release whose changelog misses changes.
- **Completion files:** both scripts under src/network_toolkit/shell_completion must change alongside every command deletion in the research plan.
