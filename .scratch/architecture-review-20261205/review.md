# Networka architecture review

Status: needs-triage
Date: 2026-12-05. Reviewed at commits `4371b2c` to `adccc81` (the tree moved during the review).

## Summary

- The architecture is sound in its core: the Scrapli transport, OpenSSH and SFTP modules, the run operation, the intent judge and `lab.Session` are deep modules that should be left alone.
- The lab test engine has the right design (one judge for run and replay, strict test files, owned cleanup) but three structural gaps: no action interface, a judge that calls `tshark`, and evidence without a declared shape or format number.
- About 3,300 lines of source and about 2,900 lines of tests reach no user and can be deleted without a design decision.
- The checks that exist are not applied: CI runs only on pull requests while `main` takes direct pushes, and the two newest, riskiest areas (staged firmware upgrade, lab judge) have almost no tests.

Coverage of this review: four subsystems were read in depth (lab test engine, device/transport/platforms, test suite, dead code and repository clutter). The CLI, the operations API, configuration and inventory, and intent and diff were covered only through the dead-code sweep and the import graph.

## How Networka is built

```mermaid
flowchart TD
  CLI[cli.py and commands/] --> API[api/ operations]
  SDK[NetworkaClient] --> API
  CLI --> ENG[intent.py and lab test engine]
  API --> POOL[SessionPool]
  API --> INV[config.py and inventory/]
  POOL --> DS[DeviceSession]
  API --> PLAT[platforms/ operations and readers]
  ENG --> PLAT
  ENG --> SDK
  PLAT --> DS
  DS --> TR[Scrapli transport]
  DS --> SFTP[OpenSSH and SFTP]
  CLI --> OUT[common/ output and tables]
```

| Layer | Lines | Role | Assessment |
| --- | --- | --- | --- |
| `cli.py`, `commands/` | 7,400 | Typer parsing and Rich presentation | Mostly right. Some commands do device work themselves, and two modules are no longer registered. |
| `api/`, `client.py` | 5,600 | Operations with structured results, SDK facade | Right level. Session handling is copied five times. |
| `config.py`, `inventory/`, `credentials.py` | 4,600 | Inventory, credentials, sequences | Works. Three resolvers for group membership, unread config fields. Not read in depth. |
| `device.py`, `transport/`, `session_pool.py` | 2,600 | Session, command transport, file transfer | Transport is excellent. `DeviceSession` is half dead code and misses two methods platforms need. |
| `platforms/` | 3,700 | Operations, readers, normalizers per platform | Real strategy seam. Six places list which platforms exist. |
| `intent.py` | 1,200 | Intent files, checks, judge, replay | Good. Not read in depth. |
| `labtest.py`, `lab*.py`, `traffic.py` | 7,200 | Lab test engine | Right design, structural gaps below. |
| `common/` | 2,900 | Output, tables, helpers | Carries small dead helpers. |

Growth explains the accumulation. The source was 21,000 lines in August 2025, 25,300 on 26 November 2026 and about 36,500 on 5 December. The lab test engine arrived in two days. The test suite stayed at about 22,900 lines.

## What is well shaped and should stay

- `transport/scrapli_sync.py`: serializes each session, forces close after an unknown state, tells a restart from a lost prompt.
- `transport/openssh.py`, `sftp.py`, `cancellation.py`: one OpenSSH argv for command sessions, SFTP and `nw ssh`; small interfaces with real behaviour.
- `api/run.py:250-294`: per-device lock, retry only for a pooled session, eviction after an unconfirmed command (ADR 0015 done correctly).
- `lab.Session`: captures, streams, cable changes, repair on exit and the event log behind a handful of methods.
- One judge path for run and replay (`labtest.py:962-964`, `2522-2528`), strict closed test file parsing, fail-first rollup.
- `traffic.measure_frames`: pure, deterministic, tested, follows ADR 0005.
- `register(app)` with an explicit list in `cli.py`; ten runtime dependencies that match the imports exactly; no TODO or FIXME markers; 11 `type: ignore` in the whole package.
- `test_api_run.py` and `test_intent.py:148-176` are the model for how tests here should look.

## Lab test engine

```mermaid
flowchart LR
  T[test file and lab file] --> P[parse and validate]
  P --> S[state check]
  S --> Q[quiet window]
  Q --> ST[steps: action, hold, state check]
  ST --> C[closing window]
  C --> E[evidence on disk]
  E --> J[judge]
  J --> R[result.json and report.md]
  E -. replay .-> J
```

| Id | Finding | Evidence | Suggestion | Size |
| --- | --- | --- | --- | --- |
| LAB-1 | Actions have no common interface. `labtest.py` dispatches on the action type in about ten places (43 `isinstance` calls). | `labtest.py:141-148`, `363-473`, `875-906` | One small interface per action family (parse, pairing, capture points, apply, proof, event row, report lines) and a dict from YAML key to family. Start with the pure half. | L |
| LAB-2 | The judge runs `tshark`, so replay depends on the installed tool and a 60 s timeout. | `traffic.py:92-116`, `labtest.py:1537`, `lab_faults.py:574`, `815`, `lab_flood.py:276` | Decode once at the evidence boundary and pass frames to the judge, so everything below is a pure function. | M |
| LAB-3 | Evidence and `result.json` have no declared shape or format number. 49 `mark()` call sites write about 45 event names as free strings. Old runs are kept alive by inline branches. | `lab.py:463-473`, `labtest.py:1365-1378`, `1812-1822` | Write a format number into the evidence, let replay refuse another number with a clear message, name the event kinds in one table. | M |
| LAB-4 | `labtest.py` holds parsing, the live run, the judge and the report in about 2,500 lines. The line between lab-touching code and deterministic code is not visible in imports. | `labtest.py:213-657`, `718-1146`, `1148-1822`, `1825-2509` | Split into four modules along these seams. Keep the other `lab_*.py` files as they are; a package rename would be churn. | M |
| LAB-5 | RouterOS and Cumulus specifics sit in the engine. | `labtest.py:209-210`, `lab_reboot.py:59-63`, `135-171`, `lab_power.py:167-168` | Platforms expose reboot, uptime and marker topic, as markers already do (`labtest.py:736-759`). | M |
| LAB-6 | `tc` and uptime readbacks are parsed from text (ADR 0013). | `lab_faults.py:23`, `120-187`, `lab_mobile.py:367-368`, `lab_reboot.py:158-171` | Read with `tc -j -s`, together with LAB-3. | S |
| LAB-7 | Linux host state is read through `nsenter`, not SSH (ADR 0010). | `lab_faults.py:270-279`, `lab_mobile.py:157-168` | Operator decision: amend the ADR or move the reads. | S |
| LAB-8 | A killed run leaves faults, paused guests and capture processes behind. No SIGTERM or SIGHUP handling. | `lab.py:477-484`, `lab_power.py:384-391` | Route SIGTERM and SIGHUP into the Ctrl-C path for the duration of `run_test`. | S |
| LAB-9 | Modules use each other's private helpers. | `lab_mobile.py:239-352`, `lab_summary.py:103-472` | Make them public where they live. | S |
| LAB-10 | An unclean quiet window is shown as fail while ADR 0012 makes it ERROR. | `traffic.py:392`, `labtest.py:1612-1639`, `2342-2347` | Set the window verdict in the judge. | S |
| LAB-13 | Replay overwrites the saved `report.md` and compares only `result.json`; the glossary promises both byte for byte. | `labtest.py:2528-2529` | Compare the report too; do not overwrite. | S |
| LAB-14 | No test covers parsing, the judge, replay, the report or the summary. Engine coverage is 21.8 %. | `tests/test_lab.py`, `tests/test_traffic.py` | One saved run replayed byte for byte in CI is the cheapest high-value check. Needs LAB-2 or small pcaps. | M |

Reference model: this engine has the same parts as Jepsen (generator, nemesis, client, history, checker). Jepsen's rule is that the checker is a pure function of the saved history, and that each fault type is one object with apply and recover. LAB-1, LAB-2 and LAB-3 close exactly that gap.

## Device session, transport and platforms

| Id | Finding | Evidence | Suggestion | Size |
| --- | --- | --- | --- | --- |
| DEV-1 | 834 lines of RouterOS firmware and reset code in `DeviceSession` have no caller. They are an old copy of the platform operations. | `device.py:651-1484`; only docstrings and tests mention the four methods | Delete with their four tests. | S |
| DEV-2 | `DeviceSession` has no prompted-command or reboot method, so platform code reads `session._transport` and sets `session._connected = False` (19 sites in RouterOS, 9 in IOS-XE, 4 in IOS, 3 in the RouterOS upgrade). The pool cannot see that the session is gone. | `platforms/mikrotik_routeros/operations.py:120-148`, `api/routeros_upgrade.py:1164-1166` | Add `send_prompted` and a reboot-aware variant that closes through `disconnect()`. | M |
| DEV-3 | Pooled get-or-connect is copied five times. Four copies have no device lock and keep an unconfirmed session in the pool (ADR 0015). `_resolve_targets` is copied four times. | `api/backup.py:103`, `upload.py:85`, `download.py:85`, `diff.py:106`; correct version `api/run.py:259-294` | Move the `run.py` logic into `SessionPool` as a context manager and delete the copies. | M |
| DEV-4 | Six places answer "which platforms exist". The factory ignores the registry's `operations_class`. | `platforms/registry.py:1-14`, `92-94`, `platforms/factory.py:50-67`, `intent.py:46-49` | Dispatch through the registry; fold the factory into it. | M |
| DEV-5 | The registry says Linux is planned while Networka ships Linux checks and the Cumulus upgrade. | `platforms/registry.py:203-212`, `platforms/linux/intent.py:340` | Add an intent capability derived from code; set the status the operator promises. | S |
| DEV-6 | Cisco IOS and IOS-XE operations share about 326 identical lines and are drifting. | `cisco_ios/operations.py:33-461`, `cisco_iosxe/operations.py:36-622` | IOS-XE subclasses IOS. Delete the empty `cisco_shared/`. | S |
| DEV-8 | File transfer has three SSH paths in `DeviceSession`, chosen by whether an `ssh_port` key exists. The inline Paramiko path has no banner timeout. | `device.py:450-455`, `1539-1544`, `362-374` | One `open_file_transfer(params)` in `transport/sftp.py`. | M |
| DEV-9 | The Cumulus upgrade runs commands over a Paramiko exec channel with password only, outside the transport, the pool and OpenSSH configuration. | `api/cumulus_upgrade.py:200-203`, `device.py:368` | Build the exec channel from the OpenSSH argv, or use `execute_command`. | M |
| DEV-10 | Leftovers of a multi-driver design after ADR 0017: `_driver`, `ConnectionState`, a factory for one transport, `--transport` with one legal value, the name `ScrapliSyncTransport`. | `device.py:43`, `226-233`, `transport/factory.py:12-50` | Delete and rename, after the operator decides on `--transport`. | S |

## Test suite and checks

Measured on this machine: about 13 s with xdist, no network access, `ruff` and `mypy src/` pass. Line coverage fell from 60.4 % on 27 November to 55.4 % as the upgrade code landed.

| Id | Finding | Evidence | Suggestion | Size |
| --- | --- | --- | --- | --- |
| TST-1 | CI runs tests and type checks only on pull requests; `main` takes direct pushes. | `.github/workflows/ci.yml:3-18` | Add `push: branches: [main]`, or call the checks from the release workflow. | S |
| TST-2 | The staged RouterOS and Cumulus upgrade code has no tests (12.9 % and 18.2 % coverage). It reboots devices in rounds. | no test file names either module | Pure table tests for the plan and comparison helpers, on operator request. | M |
| TST-3 | The lab judge and replay are untested, so ADR 0006 is checked only by hand. | `labtest.py:660`, `2516` | Same as LAB-14. | M |
| TST-4 | Tests read the developer's `.env` and `./config` from the current directory and leak DEBUG logging, so local runs flake. | `config.py:136-139`, `conftest.py:22-34` | `chdir(tmp_path)`, clear `NW_*`, restore logging in the autouse fixture. | S |
| TST-5 | Production code routes `DeviceSession` through `cli.py` by string lookup so tests can patch it. | `cli.py:139-140`, `commands/vendor_config_backup.py:71-75` | Disappears with the removal list below. | S |
| TST-6 | No shared fake at the Transport seam: 72 patches of `DeviceSession` across 5 import sites, 4 copies of `DummyDeviceSession`, 431 `MagicMock()`. | counts from `rg` | One recorded-reply fake implementing `Transport`, on operator request. | M |
| TST-7 | Parallel test files cover the same units. | `test_results_enhanced.py` and `_clean.py`, three config files, three upload files | One file per unit. | M |
| TST-8 | 14 tests assert nothing; 4 are bare `pass`. | `test_platform_registry.py:372-391`, `test_vendor_config_backup.py:25-140` | Delete or give one exact assertion. | S |
| TST-9 | Subprocess tests fail when the installed uv differs from the pin. | `test_integration.py:12-21`, `test_cli.py:719` | Start the child with `sys.executable -m network_toolkit`. | S |
| TST-13 | `scripts/lab_validation.py` contacts every device in the inventory when given no selector. | `scripts/lab_validation.py:117-118` | Require a target, or delete the script. | S |

A sound shape for this project, as a recommendation only: pure tests for judges and parsers, one fake at the Transport seam, CLI contract tests, replay of saved evidence as golden tests, live runs kept in lab repositories.

## What can be removed

Group A needs no design decision. I re-checked each entry against the code.

| Target | Lines | Why |
| --- | --- | --- |
| `device.py:651-1484` (four RouterOS methods) and their tests | 834 + 40 | No caller in src, scripts or docs |
| `commands/vendor_config_backup.py`, `tests/test_vendor_config_backup.py` | 664 + 208 | Not registered in `cli.py` |
| `commands/routerboard_upgrade.py`, `tests/test_routerboard_upgrade.py` | 129 + 247 | Not registered; `nw firmware bios` replaced it |
| `cli.py:139-213` (`DeviceSession` alias, `_handle_file_downloads`), `tests/test_file_downloads.py` | 75 + 648 | Used only by the two modules above and tests |
| `common/errors.py`, `tests/test_common_errors.py` | 130 + 177 | Nothing in src imports it |
| `commands/ssh_engines.py`, `platforms/cisco_shared/`, `schemas/__init__.py`, `tests/test_ssh_engines.py`, `tests/test_sequence_manager_comprehensive.py` | 8 | Empty or pointing at files that do not exist |
| 14 unreferenced helpers in `common/`, `config.py`, `ConnectionState`, `DeviceSession._driver` | about 120 | Zero references |
| `PlatformOperations.backup()`, `download_files` parameter, `get_device_types`, `is_operation_supported` | about 120 | No src caller; parameter documented as ignored |
| Config fields `firmware_dir`, `logs_dir`, `transfer_timeout`, `backup_retention_days`, `max_backups_per_device`, `FileOperationConfig` | about 20 | No code reads them, yet the example config and docs offer them |
| `pytest.ini` markers, Taskfile `test:fast`, sdist paths and ruff `attic` exclude in `pyproject.toml` | about 20 | Unused or naming paths that do not exist |
| 4 `pass` tests, `TestModuleStructure`, `test_config_real_world.py`, `test_results_enhanced_clean.py` after merging | about 570 | Assert nothing or duplicate another file |
| `.specify/`, `.github/agents/`, `.claude/agents/`, `.agents/plans/networka-ideas.md` | 25 files | Referenced by nothing; the `.specify` constitution contradicts AGENTS.md and ADR 0020 |
| 12 plan, report and note pages under `docs/` outside the nav | about 3,200 | Finished plans; git keeps the history |
| 8 scripts with no caller | about 1,470 | No reference from Taskfile, CI, docs |
| Untracked root clutter: `results/`, `test_results/`, `htmlcov/`, `dist/`, `site/`, `artifacts/`, `.benchmarks/`, `test_firmware.bin`, `.swp`, `coverage.xml` | n/a | Generated output. Two test files write `results/` and `test_results/` into the root and must use `tmp_path` first. |

Group B needs an operator answer first: `transport/factory.py` and `--transport`, `DeviceSession.upload_file_to_devices` (documented in `docs/file_upload.md`), `api/routerboard_upgrade.py`, the old-evidence branches in the lab judge, `docs/vendors/mikrotik/chr-upgrade-lab.md`, `.github/prompts/`.

One consistency defect is not a removal: `pyproject.toml`, `LICENSE`, README and `CITATION.cff` say Apache-2.0 while all 90 SPDX headers say MIT.

## Progress

- Step 1 is dropped. The operator pushes to `main` all the time, so CI stays on pull requests; checks run locally before a push.
- Step 2 is done in `93dc9e8`. The operator kept `.claude/agents/`, `.github/agents/`, `docs/pypi-setup.md`, `docs/cisco-ios-platform-mapping.md`, `ordsp` and `bin/task`. On 2026-12-09 the operator had `.claude/agents/` and `.github/agents/` deleted: no saved session had started a persona, and no editor had GitHub Copilot. Thirteen of the deletions landed early inside commit `2c92600`.
- Step 3: DEV-3 is done in `428cc06` (one pooled get-or-connect in `SessionPool.session`, one `resolve_targets`). DEV-2 is open; it touches `platforms/*/operations.py` and `api/routeros_upgrade.py`.
- Step 5: done in `303d2ad` (factory and firmware names from the registry, IOS-XE subclasses IOS). Open: DEV-5, the Linux support level and an intent capability, which need the operator's answer; `intent.PLATFORMS` and the ad hoc Scrapli names in `ip_device.py` stay until then.
- Step 4: LAB-3 is done in `f6298f0`. `test_started` records `format` 1, replay refuses another format by name, and a run without the field counts as format 1. The 26 and 27 November branches are gone (operator, 2026-12-06). The replay test with the saved Small MLAG cable-delay run is in `abe6c07`. LAB-13 is done in `7431385`: replay compares `result.json` and `report.md` and writes nothing, and ADR 0006 says so. LAB-2 (decode once, pure judge) is open.
- TST-13 is done in `a86379d` (`lab_validation.py` needs `--target` or `--tag`). DEV-5 is done in `b054f2e` (Linux shown as experimental, with state checks).
- License headers: Apache-2.0 everywhere (`51639bb`, `14c2f63`, and `9923786` from another session). The copyright holder is still a placeholder.
- DEV-10 and question 4 are done in `73f56ae` (operator, 2026-12-06): Networka connects through Scrapli only; `--transport`, `transport_type`, `general.default_transport_type`, the factory and the transport result fields are gone. `ScrapliSyncTransport` keeps its name.
- Compatibility cleanup is done in `ec5d325` (operator, 2026-12-06: no compatibility for old flags): config models forbid unknown keys, the hidden `nw run --raw` and the test-only upload wrapper are gone, group resolution reads `DeviceGroup` only, and `nw config init` writes its vendor sequences where they load. LAB-10 is done in `5274895`: the judge sets the quiet window verdict, `error` when unclean.
- LAB-8 is done (operator, 2026-12-06): SIGTERM and SIGHUP unwind `nw test run` like Ctrl-C. Cleanups hold a first signal and raise it when they end normally, later signals are ignored until the report is written, SIG_IGN (nohup) is kept, and lab commands and tshark run in their own session so a process-group signal spares them. Verified on the Small MLAG lab in `.scratch/lab8-signal-20261206/`: unchanged `main` left the netem rule, tcpdump and ping behind; the fix removed them for SIGTERM, double SIGHUP, Ctrl-C followed by SIGTERM during fault removal, SIGTERM twice, a process-group SIGTERM, and kept running under nohup. Two review rounds found six gaps, all fixed. The platforms CLI tests now read the test config instead of local files in `config/`; the operator's gitignored inventories there use `username:`, which was never a device key (`user:` is) and is rejected since `ec5d325`.
- DEV-2 is done (operator, 2026-12-06): `DeviceSession.send_prompted` and `reboot` replace every private `_transport`/`_connected` access in RouterOS, IOS, IOS-XE and `stage_routerboot`; `reboot` closes through `disconnect()`, and an unacknowledged restart force-closes. Live on the Small MLAG lab: a CHR reboot closed the old SSH process and the same pool reconnected (uptime 12 s), `.scratch/dev2-lab2-live-20261206/`.
- LAB-2 is done: `evaluate` decodes each ICMP capture once and the fault and flood proofs take frames; a flood decode error still fails only the flood proof. Replays of all format-2 saved runs match byte for byte, and fresh cable-delay and bond-member-loss runs passed and replayed exactly. `lab_mobile` and `lab_distribution` still decode their own ARP and UDP frames; no saved run covers them.
- Firmware paths (question 3): an agent compared both. Recommendation: keep `stage`/`apply` for RouterOS, remove RouterOS from `upgrade`/`downgrade`/`bios` (Cisco keeps them). One-way door, and RouterOS downgrade would go; waits for the operator.
- Next: the firmware decision, the copyright holder, and the operator's local inventories that use `username:`.
- Step 6 is open and waits for the operator's answers to questions 7 and 8.

## Recommended order

Classification: Two-way door for every step; each is a contained change that git reverts.
Problem: accumulated dead code hides the real paths, and the newest code is the least checked.
Desired outcome: a smaller tree where every path is reachable, session and action handling exist once, and the judge can be checked without a lab.

| Step | Impact | Confidence | Ease | ICE | Reason |
| --- | --- | --- | --- | --- | --- |
| 1. Run CI on pushes to `main` (TST-1) | 8: every later step gets checked | 9: trigger read in `ci.yml` | 10: one line | 720 | First, so the deletions are verified |
| 2. Delete group A | 8: about 6,000 lines of code, tests and docs gone | 9: each entry re-checked | 8: deletions only | 576 | Removes three parallel firmware paths down to two |
| 3. Session handling once (DEV-3, DEV-2) | 8: fixes a real ADR 0015 defect | 7: copies diffed, defect not reproduced live | 6: five modules, covered by `test_api_run.py` | 336 | Correctness |
| 4. Evidence format number and pure judge (LAB-3, LAB-2) | 9: makes ADR 0006 enforceable | 7: call sites listed, design not prototyped | 5: touches the judge and evidence | 315 | Precondition for golden replay tests |
| 5. Split `labtest.py`, then the action interface (LAB-4, LAB-1) | 7: extensibility | 7: seams are visible by line range | 4: large, needs step 4 for safety | 196 | Only pays off when another action is planned |
| 6. Platform registry as the one source, Cisco merge (DEV-4, DEV-6) | 5: consistency | 8: duplication measured | 6: contained | 240 | Can run any time |

## Questions for the operator

1. License: Apache-2.0 or MIT?
2. May group A be deleted as listed, including the `DeviceSession` firmware methods that an SDK user could in theory call?
3. RouterOS firmware has two live paths: `nw firmware upgrade/downgrade/bios` through platform operations and `nw firmware stage/apply` through `api/routeros_upgrade.py`. Which one is the keeper for a single device?
4. Should `--transport` and the `transport_type` config keys go, now that ADR 0017 allows one driver?
5. Must lab runs saved on 26 and 27 November still replay byte for byte, or may the old-evidence branches go behind a format number?
6. ADR 0010 against `nsenter` reads of Linux host state: amend the ADR or move the reads to SSH?
7. Is an action interface wanted now, or does the fixed action set of ADR 0001 make the current dispatch acceptable until another action is planned?
8. May saved lab runs be committed as replay evidence, and which are free of customer data?
9. Are tests for the staged upgrade logic wanted, and before which maintenance window?
10. Which support level does Networka promise for Linux and Cumulus?
11. Is backup retention a wanted feature, or do the unread fields go?
12. Should the remaining subsystems (CLI, operations API, configuration and inventory, intent and diff) get the same depth of review?
