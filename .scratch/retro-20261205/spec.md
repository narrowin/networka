# Retro 28 November – 5 December 2026: agent environment and field findings

Sources: 6 Claude Code sessions in this repository and 24 Codex threads from
nw-scicore and mikrotik-mlag-testsuite that used or changed Networka.
A session that takes an item works from this file and records its result here.
An item marked "own spec" gets `.scratch/<feature>/spec.md` when it starts.

## What cost the most

| Cost seen in the sessions | Item |
|---|---|
| Work and four reviews ran on a checkout 32 commits behind `origin/main` | Done (fetch-first rule), D1 |
| Several sessions edited one checkout; hooks stash other sessions' files | D1 |
| `uv run` failed everywhere because of an exact uv pin | Done |
| Agents asked the operator to test; nothing named the local lab or Explorers | Done (local test targets) |
| A feature was built without reading its spec and reversed a decision | Done (spec-first rule) |
| Agents in other repositories learned `nw` from source and wrapped it in scripts | B1, B2 |
| Avoided glossary words were caught only by reviewers | Done (word check), L5 |
| The prompt hook contradicts CLAUDE.md (scores, certainty) | D2 |
| Four `nw firmware apply` defects were found on production switches | Fixed upstream; M2 |
| Review fan-outs cost millions of tokens for one minor finding | D5 |

## Done

- `3335659` uv accepts 0.13 patch releases; ruff skips `.scratch`.
- `0fe61a3` `.agents/local-test-targets.md`, fetch-first and spec-first rules,
  no ticket files, pre-commit check for 33 avoided glossary words.
- `adccc81` port comparison in `nw firmware apply`, joined with upstream; a
  saved result stands after the recovery deadline.
- `ef5754d` eight glossary entries; ADR 0022, 0023, 0024; scope
  of `nw sync explorer` in ADR 0021.
- `df85873` final ToFaRev review of `f6298f0..30cb165` (static, glm-5.3):
  every M, L and B item checked, no blocking defect, two stale comments
  fixed. Full checks on the final tree: 1082 tests pass, ruff, mypy and
  `mkdocs build --strict` clean.

## Decisions

Answered 6 December.

- D1 Parallel sessions: everything stays on `main` in this checkout, no
  worktrees (operator, 6 December; replaces the worktree answer).
- D2 Prompt hook: delete it; move "no AI attribution", the two avoided words
  and KISS into `~/.claude/CLAUDE.md`. Drop the decision framework copy from
  `.agents/AGENTS.md`.
- D3 Lab repositories pin `networka` with `branch = "main"` in
  `pyproject.toml`; `uv.lock` fixes the commit. Record as ADR 0025.
- D4 Verify the merged `apply` with the lab run (M2) only, no new tests.
- D5 Review: open again; the operator wants to trigger reviews.
- D6 Done: the 5 December backups, `ordsp` and the merged worktrees are gone.

## Must do

- **M1 Password in config errors.** A group without `description` stops
  config loading with a raw validation error that prints the group's password
  in clear (Codex 11-30T15-37, 12-02T13-50 twice). Done when no config error
  prints a credential value and a missing `description` is accepted or named
  in one line. Where: `src/network_toolkit/config.py` and the CLI error output.
  Done 6 December. Cause: `DeviceGroup.description` was required, and the
  loader passed Pydantic's error text, which echoes `input_value`, to the CLI.
  A group now loads without `description`, and the config models and
  `ExplorerSettings` hide input values in validation errors; the error still
  names the field (`a10e9f7`, one-line formatter dropped in `0681fb5`).
  Checked with a throwaway config holding device and group passwords
  (`nw list devices`, also with `--verbose`): no password printed.
- **M2 Lab run of the merged `nw firmware apply`.** The port comparison and the
  upstream changes were joined on 5 December and have not run on a device.
  Done when, on the two-switch CHR lab, a disabled port gives FAIL naming the
  port, a rerun after the deadline keeps FAIL, the re-enabled port gives PASS,
  and the upgrade record shows `applied: true` only with PASS. Lab files:
  `.scratch/port-monitor-20261205/apply-lab/`, in the `debian-clab` VM.
  Done 6 December on `main` 2f2e940, no defect found, no code change.
  RouterOS 7.24.7 -> 7.25.2 on two CHR: all ports as before gave PASS with
  `applied: true`; ether3 disabled after the reboot gave FAIL naming ether3,
  the last reading (`no-link`) kept and no `applied`; a rerun 21 s after the
  deadline, with ether3 enabled again, kept that FAIL; a new upgrade then gave
  PASS with `applied: true`. Evidence: `apply-lab/run4/` (`README.md`). Not
  verified: SFP ports and optics, RouterBOOT, physical switches.
- **M3 Flaky `test_root_version`.** `tests/test_focused_coverage.py` fails in
  about half of the full runs and passes alone; it also failed on upstream code
  before the 5 December commits. `nw --version` then prints config DEBUG lines,
  so another test in the same xdist worker leaves debug logging on. Done when
  ten full runs in a row pass. CI on every push to `main` makes this urgent.
  Done 6 December. Cause: every CLI invocation calls `setup_logging`, which
  replaces the root handlers and level for the whole process; eleven
  `--verbose` CLI tests (for example `test_info_verbose_output`,
  `test_list_devices_verbose`, `test_run_with_verbose`) left DEBUG and a
  RichHandler on, so whichever ran before `test_root_version` in the same
  worker decided the result. A `pytest_runtest_protocol` wrapper in
  `tests/conftest.py` now restores root handlers, levels and
  `logging.disable` after each test. A `--verbose` test followed by
  `test_root_version` fails without the wrapper and passes with it; ten full
  runs in a row passed (1070 tests each).
- **M4 Push `ef5754d`.** Held back so the push does not race another
  session's uncommitted work in this checkout.

## Low-hanging

- **L1 Prompt hook.** Apply D2.
- **L2 CLI reference drift check.** A hook or CI step regenerates
  `docs/reference/cli.md` and fails on a difference. Add the same for
  `schemas/*.json` once the other session's schema rework lands.
  Done 6 December (`76e7fdb`): pre-commit hook `generate-cli-docs` reruns
  `scripts/generate_cli_docs.py` when a Python file under
  `src/network_toolkit/`, the script or the reference changes, and fails when
  the file changes (0.5 s). No CI step, as `main` gets no per-push CI.
  `schemas/*.json` still open, waiting for the schema rework.
- **L3 TShark version.** With TShark older than 4.4, `nw test run` reports lost
  traffic instead of an error (`-e @icmp` is rejected). Check the version at
  start and stop with one clear line; name the minimum in `docs/lab-tests.md`.
  Done 6 December (`a4b3242`): `nw test run` and `nw test replay` first read
  `tshark --version` and stop with exit 2 and one line, for example `TShark
  4.2.2 found; nw test needs TShark 4.4 or newer`. Checked with a fake 4.2.2,
  the host's 5.0.0 and debian-clab's `4.4.19.` string; no lab run.
- **L4 `nwosctl`.** `~/.local/bin/nwosctl` points to a removed uv tool
  (`narrowin-fastapi-backend`), so the `nwos-query` skill fails. Reinstall it.
  Done 6 December: the tool was installed from
  `nwos-build-customers/docker/nwos-controller/fastapi`, whose branch
  `feat/assistant-skills-cli` renamed the CLI to `nwos-query` in `ab63bfa24`
  (also `NWOSCTL_*` variables and `~/.config/nwosctl`). The skill and the
  profile still use `nwosctl`, so it was reinstalled with `uv tool install`
  from the commit before the rename, `d85b4fa4f`, exported to a temporary
  directory; `nwosctl --help` and `nwosctl doctor` run (the server at
  localhost:32782 was not reachable). `uv tool upgrade` cannot rebuild it,
  as the receipt names the removed temporary directory. Open: move the skill
  and profile to `nwos-query`, or pin the tool to a branch.
- **L5 Older words.** Docs and help text still say BIOS and pre-check. Replace
  them with the glossary words, then add each cleaned word to the word check.
  Done 6 December (`766a508`, `76e7fdb`; BIOS restored in `84b26c9` on the
  operator's word, and GLOSSARY.md no longer avoids it). The
  `--precheck-sequence`/`--skip-precheck` help and the vendor pages describe
  the sequence run before the firmware change. The word check now also
  catches pre-check, pre-flight check, post-check, bootloader and upgrade
  state. Kept: the command `nw firmware bios`, the flags and the capability
  key `bios_upgrade`; "port check" stays
  out because it matches "bridge-port check" in
  `docs/examples/intent/README.md`.
- **L6 Housekeeping.** Apply D6.

## Bigger items (own spec)

- **B1 Using `nw` from another repository.** One thread opened
  `routeros_upgrade.py` 97 times and `docs/intent.md` never, then wrapped `nw`
  in a script. Done when one page covers installing a pinned Networka, finding
  the inventory and the common commands, and the sibling repositories'
  AGENTS.md point to it. Depends on D3.
  Done `1d8144e`: `docs/other-repositories.md`. Pointer lines: mikrotik-mlag-
  testsuite `0b2d7b8`, nw-scicore `4fa0b73` (committed alone; other
  uncommitted `AGENTS.md` lines there untouched). Both now pin `main`:
  mikrotik-mlag-testsuite `9f180f7` (lock `e46b60b`, `vendor/` dropped; 53 of
  62 saved runs replay as saved, the other 9 were saved as ERROR and stay
  ERROR), nw-scicore `e986083` (lock `0681fb5c`; three saved runs under
  `tmp/networka` replay as saved). No live lab run on either new commit.
  nw-scicore `e44553c`: `make check` and the manual scenarios pass the
  containerlab directory to `--lab`; the `jq` copy that dropped dummy ports is
  gone (Networka skips them since `aced2ac`). Left as is:
  `scripts/upgrade-first-management.sh` keeps its dated `nw` for the live
  8 December maintenance.
- **B2 Install from `main` with a visible commit.** Every build reports 0.5.2;
  operator-host installs were hand-made venvs checked by tree hash. Done when
  `nw --version` names the commit and one documented command installs from
  `main`. Depends on D3.
  Done `1d8144e`: `nw --version` adds `(commit <12 hex>)` from the
  install's `direct_url.json`; checked with `uv tool install` and a
  `branch = "main"` lab pin, both showed `1d8144e93fae`. Editable and
  directory installs show the version alone. ADR 0025 records D3.
- **B3 RouterOS first-login licence prompt** is reported as an authentication
  timeout. Detect the prompt and say so.
  Done `64a8177`: on RouterOS the Scrapli transport keeps what the
  device sent until the session opens; a failed open that shows the licence
  question now says "The device shows its RouterOS first-login licence
  prompt. Log in once with an interactive SSH client and answer it, then
  retry." without retrying. Checked on a fresh CHR 7.24.5 in debian-clab:
  new line and exit 1, then success after answering the prompt.
  Evidence in `.scratch/licence-prompt-b3/`. Follow-up: on the VM's
  OpenSSH 10, `ssh_strict_host_key_checking: false` failed with "host key
  verification failed"; the check used a pinned known_hosts file.
- **B4 Port exclusion** for the port comparison (open in
  `.scratch/upgrade-validation/spec.md`).
  Done `eb43841`: `nw firmware apply --exclude-port DEVICE:PORT`, repeatable.
  A bare port name or a device outside the group stops with exit 2 before the
  approval prompt. An excluded port is still read and saved, never causes
  FAIL, and is listed under `excluded_ports` in the record and in the report
  before the approval prompt and at the end. A changed set on a rerun keeps the old one
  under `superseded`. Unit tests in `tests/test_routeros_upgrade.py`; no lab
  upgrade run. Not covered: no reason is recorded with an exclusion, and a
  port the device lacks is accepted without a warning.
- **B5 CHR `mgmt` VRF loss** during the lab upgrade (open in the same spec).
  Closed 6 December, no code change: the cause is the one in
  `docs/vendors/mikrotik/chr-upgrade-lab.md` (`bd3cf5b`). A fresh CHR image
  lacks its v7 conversion flag, so its first package installation erases its
  VRFs and containerlab's `mgmt` VRF with them; SSH, bound to `mgmt`, stops
  listening. M2's lab rebound SSH to `main` on the console after the reboot.
  `docs/routeros-upgrade.md` now links the investigation under
  Troubleshooting. Hardware was not examined.
- **B6 Check a lab file or intent file without devices.** Agents imported
  private functions (`intent._resolve`, `labtest._fill_hosts`) to validate.
  Done 6 December: `nw test check FILES -c INVENTORY` and
  `nw intent check FILE -c INVENTORY` load the files as `run` does and check
  each check against the inventory (device, `device_type`, platform support)
  with no lab and no device; one `error:` line per problem and exit 1, else
  exit 0. `intent.intent_problems` is the public function. All tests in the
  MLAG repository's labs and the nw-scicore tests pass; a missing device, a
  Linux device given `mlag` and an unknown check each give one line. A schema
  error in a file stops that file at its first error; nodes, cables and
  reboot or power loss targets still need the deployed lab (`nw test run`).
- **B7 Explorer sync names.** A device with the same name in another devices
  file replaces a synced device without a message; no per-device platform
  exception.
  Done `4c95c9e`: config loading fails with `Device '<name>' is defined in both <file>
  and <file>` when two devices files (YAML or CSV) define one name.
  Out of scope: a per-device platform exception for `nw sync explorer`.
  Not covered: an inline device in `config.yml` is still replaced by a devices
  file of the same name, and a name repeated inside one YAML file keeps the
  last entry.
- **B8 Files left in consumer repositories:** `tests/.vscode/` and
  `tests/schemas/` appeared in nw-scicore.
  Seen again 6 December: running `nw` in nw-scicore rewrote its tracked
  `schemas/*.json`; those three files are still modified there.
  Done `be63bea`: `load_config` exported JSON schemas and `.vscode/settings.json` into
  the working directory whenever it looked like a project (`.git`,
  `pyproject.toml`) and the schemas were a day old; that call is removed.
  Editor files are written only by `nw schema install` (working directory)
  and `nw config init --install-schemas` (config directory). nw-scicore's
  modified `schemas/*.json` and stray `tests/.vscode/`, `tests/schemas/` are
  not cleaned up here.
- **B9 Example devices** `router1` and `switch1` in a host's default config.
  Done `cb52f7a`: `nw config init` writes `devices/devices.yml` with `devices: {}`
  and a link to the configuration docs; examples stay in the docs. The
  example groups `office` and `critical` are still written.
- **B10 Late progress line** after a cutoff in `apply` can contradict the ERROR
  already shown; the saved verdict is unaffected.
  Done `abc96b9`: the `apply` progress display ignores a device's events once
  it shows ERROR or FAIL in the current phase, and events from an earlier
  phase. A unit test fails without the change. Only the display filters; other
  progress callbacks still get the late events. Not seen on a real lab cutoff.
- **B11 `ssh_strict_host_key_checking: false` on OpenSSH 10** failed with
  "host key verification failed" (found in B3).
  Done `0b2be3a`: Networka passed `UserKnownHostsFile=none` and
  `GlobalKnownHostsFile=none`, and OpenSSH 10 rejects every key without a
  known-hosts file. Both now point at `/dev/null`, and the Scrapli system
  transport gets no known-hosts file when the check is off. Checked on a
  throwaway CHR 7.24.5 in debian-clab (OpenSSH 10.0p2) with a wrong key in
  known_hosts: `nw run` failed before and succeeded after, and `nw upload`
  succeeded over SFTP. The Scrapli path without OpenSSH options has a unit
  test only.

## In another session now

Uncommitted in this checkout on 6 December, not ours: legacy agent files
removed (`.specify/`, `docs/LLM_TASK_NOTES.md`, `.agents/plans/`, old plans
under `docs/development/`, unused scripts), schema generation reworked, CI on
every push to `main`.
