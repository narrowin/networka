# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- Lab evidence is format 3. Replay no longer proves a `cables: down` reboot whose cables followed the switch's SSH greeting, and a run saved with format 2, as every run of 0.7.0 is, replays only with the nw that recorded it; replay names both formats and stops.

### Fixed

- When the recovery deadline of a `cables: down` reboot passes after QEMU reported the reset, the error names the cables without a port start; before, it could still say `no reset of <switch>` while the cables were being taken down.

## [0.7.0] - 2026-12-09

### Added

- A device may carry `ssh_config_host`, its entry in the user's SSH config, beside its `host` address. Every command that reaches a device through OpenSSH hands that name to `ssh` wherever the user's own SSH config states the entry, included files counted, so the device's route and key come from the SSH config and a `ProxyJump` jump host is followed; elsewhere the address is dialled, so the same inventory still connects. A user and a port Networka resolves stay on the command line and win over the entry. The address stays what the `ssh2` and `telnet` transports, a file transfer under `transport: scrapli`, the Cumulus `nw firmware upgrade` session, a lab reboot and the firmware group guards dial. `nw sync ssh-config` writes both fields for an entry OpenSSH itself reads, asks the OpenSSH client for the values instead of parsing the file, follows an `Include` that stands before the first `Host` or `Match` block, records a user or port only where a `Host` block states it, and warns when `general.ssh_config_file` is false or the synced file is one OpenSSH does not read. `nw info` shows the field.

### Changed

- A reboot with `cables: down` takes the switch's cables down when its QEMU guest resets and brings each cable back when the booted RouterOS starts that port, instead of at the first missing SSH greeting and at its return. On hardware (MikroTik forum topic 274744, post #76) an MLAG pair handles the peer's reboot notice with carrier still up, and the ports go down only when the switch restarts; the greeting stopped before that and returned after the ports had started. Networka holds one connection to the switch's QEMU monitor from before the reboot command, takes the cables down at the `RESET` event and brings each cable up at its NIC's first `NIC_RX_FILTER_CHANGED` event after the reset. The events `reboot_reset`, `reboot_ports_watched` and `reboot_port_started` save QEMU's events and replace `reboot_silent` and `reboot_answering`. `result.json` gives `reset_s`, `down_s`, `up_s` and per cable `started_s` and `up_s`, and the report gives one line per cable. Replay proves the order: command, reset, each cable down, its port start, the cable up, the new uptime. A reset or port start that QEMU does not report ends the step with `error` at the recovery deadline. The test file is unchanged, and a saved run with the greeting timing replays as before.
- A path check stream takes a `locate` list of points that are captured for the whole test and counted in every outage's `seen_at`, but not judged, so a peer link that the stream normally does not cross can locate its lost pings. A test without `locate` is unchanged, and saved runs replay as before.
- Each outage locates its lost pings at the points of the test's path checks, whose captures run for the whole test: `result.json` gives `seen_at` with, per point other than the stream's ends, how many of the lost requests and replies the point saw, and What happened ends the outage's row with the same counts. A test without a path check is unchanged; a saved run with a path check and a lost ping replays with the new field and text.
- Each host-bond watch change ends with its bounds, rounded outward to the millisecond, from the start of the last sample that saw the old value to the end of the sample that saw the new one, so a change can be ordered against an outage when a read takes most of a short `interval_s`. A member change counts from the last sample that read that member, so a failed read in between widens the bounds, and a member's first value has none.

## [0.6.1] - 2026-12-09

### Changed

- `nw firmware apply` continues each device to RouterBOOT once that device passes RouterOS recovery, its applicable intent checks and its clock check, instead of waiting for the whole group. Eligible devices still register, confirm and cancel the RouterBOOT reboot together, and one failed device still makes the group FAIL. A rerun schedules newly eligible devices, keeps earlier RouterBOOT results under `previous_routerboot_reboots` and revisits saved recoveries in scheduling order. Older records keep their full-group RouterBOOT intent checks.
- `--recovery-deadline` sets each reboot recovery window, each device's intent window and the RouterBOOT clock window; a resume keeps the start of each saved window.
- When registration or confirmation of a RouterBOOT reboot fails for a selected device, `apply` cancels that whole scheduled reboot and reports `Reboot <job> canceled on every device`; the reboot summary includes the error.

### Fixed

- The lab test guide, the glossary and ADR 0011 no longer say that a reboot with `cables: down` behaves as on hardware. They say that the cables go down at the first missing SSH greeting, right after the reboot command returns and while the shutdown still runs, and come back at the greeting, which can be seconds away from when RouterOS starts its ports. The path check text says that it proves presence at the listed points, not absence elsewhere.

## [0.6.0] - 2026-12-09

### Added

- A `reboot` action takes `cables: down`: once the switch stops answering its SSH greeting, Networka takes every data cable of the switch down at once and brings them back when the greeting returns, as a switch on hardware loses carrier between shutdown and boot. Replay proves each cable change between the two greeting checks and the new boot, and the report gives when the switch went silent, when its cables were down, when it answered and when they were up.
- An `observe` step takes `path`, naming for each stream the points its echo requests and echo replies must cross. Networka captures at those points and, for every ping delivered in time during the step, checks that the request or reply appears in each listed capture; a missing one fails the step, and an incomplete capture or no delivered ping gives `error`. The report lists per stream and point how many delivered pings crossed it.
- `nw test` takes two diagnostic watches: `watch_mlag_state` samples each switch's `mlag-state` and `mlag-active-role`, and `watch_host_bonds` samples each host bond member's carrier, aggregator, eligibility, partner system and packet counters. Both sample from the start of the streams. The report lists every change in What happened, the tx and rx packets of each switch interface and host member for the quiet window and each step, and for each reboot or power step whether the switches reported a state other than connected before traffic came back; neither watch changes a verdict.
- Allow omitting `--intent` from `nw firmware apply` while keeping automatic preflight and firmware recovery checks.
- Compare the link and SFP module state of every Ethernet port across each reboot in `nw firmware apply`, and save optical power without judging it.
- Refuse to schedule a firmware reboot while another upgrade record has one scheduled, and cancel a scheduled reboot when `apply` is interrupted during the countdown.
- Compare native JSON in saved `nw run` results with `nw diff --structured`, using DeepDiff's compact colored display with optional unique row keys and explicit path exclusions. JSON output retains structured changes.
- `nw firmware apply --exclude-port DEVICE:PORT` keeps a named port out of the port comparison; the port is still read and saved, and the record lists it under `excluded_ports`.
- `nw test check` and `nw intent check` check lab and intent files against the inventory without a lab or a device.
- `nw --version` names the commit of an install from a Git source.
- `DeviceSession.send_prompted` answers one confirmation prompt, and `DeviceSession.reboot` does the same for a restart command and then closes the session.

### Changed

- The lab start state checks read all devices at once, as the fault recovery checks do, so first logins of a freshly deployed lab overlap instead of adding up.
- A missed `start_deadline_s` is `fail` when the devices answered every check of the last finished try and each check that did not pass shows another value than expected; it stays `error` when no try finished, a device could not be reached or answered with an error, or a check has no observed value. The run records a `start_deadline_missed` event, the reasons name each check that did not pass with its device and the expected and observed values or the reason, and `result.json` keeps the try under `state.start`. Saved runs have no such event and keep their verdict on replay.
- A run that stops before the switch log start markers reports that the switch log window never started instead of "the switch log was not saved", and `result.json` adds `"started": false` to its `switch_log`. A saved run that stopped there replays with the new reason and field.
- A step whose steadily sent pings already show an outage above its limit fails with that lower bound, even when the sender paused afterwards or the run stopped, for example when fault recovery exceeded its deadline. Such a run is `fail` instead of `error` when every validity check passed; replay of a saved run with such a step reports the new verdict.
- `nw config init` writes an empty device inventory instead of the example devices `router1` and `switch1`.
- Config loading fails when two devices files define the same device name, and names the device and both files.
- `nw test run` and `nw test replay` require TShark 4.4 or later and stop at once with an older TShark.
- Lab evidence records its `format` in the `test_started` event. Replay of another format stops with exit 2 and names both formats; a run saved without the field counts as format 1.
- `nw test replay` compares `report.md` as well as `result.json` byte for byte, names the file that differs and writes nothing to the evidence folder.
- `nw platforms` shows Linux as experimental, with state checks.
- A group's `description` is optional.
- Config loading rejects unknown keys in `config.yml`, devices, groups and sequences files, both at the top level of each file and inside each entry, and names each key and file, for example a leftover `transport_type`, `default_user` or `transport_options`. A sequence file with an unknown key or an invalid definition now stops every command that loads sequences, such as `nw run` and `nw list sequences`; before, the file or definition was skipped with a warning. Delete the `sequences/mikrotik/` and `sequences/cisco/` folders that an older `nw config init` wrote into the config directory; Networka never loaded them, and their files have no `sequences:` key.

### Removed

- The `--transport`/`-t` option of `nw run` and `nw cli`, the `transport_type` device key and `general.default_transport_type`, the `transport_type` argument of `NetworkaClient.run`, the `transport` field of device list, backup and firmware results and of the backup `manifest.json`, and the transport table in `nw config supported-types`. Each accepted only `scrapli`; Networka connects through Scrapli only. `general.transport` keeps selecting the connection backend.
- The hidden `--raw txt|json` option of `nw run`. Use `--output-mode raw` or `--output-mode json`.
- The `upgrade_routerboard` SDK function and its result types. Use `nw firmware bios`.

### Fixed

- `nw test run` and `nw test replay` feed each pcap to TShark through a pipe instead of naming the file. Ubuntu 26.04's AppArmor profile for TShark denied reading the tcpdump-owned pcaps in the evidence folder, so every stream read as having no reply. A capture that TShark still cannot read when the first-reply wait ends is named with TShark's error.
- `nw config update --config-dir` with a path to a file prints `Config directory is not a directory: <path>` instead of `Unexpected error: [Errno 20] Not a directory`. The exit code stays 1.
- A failed `nw firmware upgrade`, `downgrade` or `bios`, and `nw cli` with an IP address but no `--platform`, no longer print a stray `Unexpected error: 1` or `Failed to load config or resolve target: 1` after the real reason. Ctrl-C or end of input at a prompt of `nw config init`, `nw config update` or `nw info --interactive-auth` prints `Aborted.` instead of an empty `Unexpected error:` or `Update failed:`. Exit codes are unchanged.
- A missing, unreadable or invalid configuration prints `Error: <reason>` instead of `Unexpected error: <reason>` in `nw info`, `download`, `config validate` and `firmware upgrade`, `downgrade` and `bios`, and instead of a traceback in `nw run` and `nw upload`; `list devices` and `list groups` print the reason without the `Unexpected error` label. `load_config`, `load_inspection_config`, `load_modular_config` and `NetworkaClient.config` raise `ConfigurationError` with the same message where they raised `FileNotFoundError` or `ValueError`; an unreadable `.env` file raises `ConfigurationError` instead of `OSError`. An `NW_CONFIG_DIR` that is not a directory now fails every command with `NW_CONFIG_DIR must name a configuration directory: <path>` instead of being ignored by commands that fell back to the default path. Exit codes are unchanged.
- Ctrl-C or end of input at the username or password prompt of `nw intent run --interactive-auth` and `nw test run --interactive-auth` prints `Aborted.` and exits 2 instead of `error: Abort`, `error: EOFError` or a silent exit 130. Ctrl-C after the prompts still exits 130. Ctrl-C or end of input at the password prompt of `nw run --interactive-auth` and `nw info --interactive-auth` prints `Aborted.` and exits 1, as at the username prompt.
- `nw sync ssh-config` writes the devices under `devices:` and lists the devices it manages under `ssh_config_devices:`, so the file loads as a devices file; before, it wrote the devices at the top level with `_ssh_config_source` and `_ssh_config_provenance` keys, and Networka loaded none of them. It stops without writing when the file holds other top-level keys, and prints `Error:` with the reason instead of a traceback.
- `nw config init` lists the transports `system`, `ssh2` and `telnet` in the `config.yml` it writes, instead of `paramiko` and `ssh`.
- `nw firmware upgrade`, `downgrade` and `bios` on RouterOS report success only after the device accepts SSH on a fresh boot within a 600-second reconnect window and runs the uploaded package version, or for `bios` RouterBOARD `current-firmware` equals `upgrade-firmware`. Before, they reported success once the reboot was sent. A file RouterOS does not read as a package, or a package built for another architecture, now stops the operation before the reboot. Group summaries say `succeeded` instead of `initiated`.
- After a firmware reboot or Cisco reload, the session is closed instead of only marked closed, so a reused session opens a new SSH connection and the old one no longer stays open. A restart the device did not acknowledge ends with a forced close instead of waiting for a logout.
- `nw test run` stopped by SIGTERM or SIGHUP undoes its lab changes, writes the evidence and report, and exits `143` or `129`. Before, the run died at once and left faults, paused guests, captures and senders behind. A signal that arrives during a cleanup waits for it, later signals are ignored until the report is written, and a SIGHUP ignored under `nohup` stays ignored.
- A lab test report shows an unclean quiet window as `error` instead of `fail`, as the test verdict already was.
- `nw config init` writes its MikroTik and Cisco example sequences to `sequences/mikrotik_routeros/` and `sequences/cisco_ios/` with a `sequences:` key, so Networka loads them; before, they went to `mikrotik/` and `cisco/` and were never used.
- `ssh_strict_host_key_checking: false` skips the known-hosts check on OpenSSH 10 for command sessions and file transfer.
- A RouterOS device waiting at its first-login licence prompt is reported as such instead of as an authentication timeout. Networka answers `n` to the licence question in the opening session as soon as the question arrives, so the open no longer waits for its timeout. If the open still fails at the question, over the `system` transport Networka answers it in one interactive OpenSSH login and opens the session again; otherwise it reports the prompt.
- A signal deadline or Ctrl-C during a session open stops and closes the native open before it propagates. Before, `nw test run` could exit with a segmentation fault (exit 139) when the `start_deadline_s` of a test ran out while a login was still in progress.
- `nw firmware apply` prints no progress for a device after its ERROR or FAIL is shown.
- Loading a config no longer writes `schemas/` or `.vscode/settings.json` into the working directory; only `nw schema install` and `nw config init --install-schemas` write editor files.
- Save firmware apply PASS after all required reboots and checks complete.
- Report FAIL before ERROR for a firmware apply group, and keep a saved device result after its recovery deadline has passed.
- Verify the original intent file before asking for reboot approval on a firmware apply resume.
- Show transient SSH handshake failures in the RouterOS firmware recovery row.
- Preserve existing base configuration with `nw config init --yes`; require overwrite confirmation or `--force`.
- Resolve required firmware and RouterBOARD prechecks through the configured sequence hierarchy and fail when a required sequence is missing.
- Report backup download failures and use consistent download fields for MikroTik backups.
- Honor configured upload checksum defaults across the CLI and SDK, and display the effective setting.
- Require every group-matching tag and retain meaningful changes when comparing unequal text blocks or normalizing uptime.
- Recognize RouterOS parameter errors, correct maintenance log commands, and report Cisco IOS built-in sequences accurately.
- Keep distinct IPv6 targets separate, reject incomplete saved sequence collections, report skipped targets in JSONL output, and accept JSON output mode in configuration.

- Separate deliberate host silence and host power loss from failover measurements in lab reports and summaries, retaining every numerical limit and verdict check. Report MAC relearning and power recovery against their existing separate limits.
- Lead site power-loss reports with forwarding and failover on surviving streams, and show restart and rejoin after power returns separately.
- `nw test summary` highlights outages that exceed their configured limits before longer outages that remain within their limits.
- `nw test summary` counts a saved run whose starting state check did not pass, instead of exiting 2 because it has no traffic.

## [0.5.2] - 2026-11-27

### Added

- Power off several lab nodes together and measure streams to a fixed IP address, including VRRP addresses.
- Generate a lab results section with `nw test summary` from saved run evidence.

### Fixed

- Measure recovery deadlines from action dispatch and judge ping send pauses against each step's limit.
- Bound one-way cable cuts by their action markers and require delivered pings around the cut.
- Measure host silence and relearning from the filter action marker.

## [0.5.1] - 2026-11-26

### Added

- Extend `nw test run` and `nw test replay` for the Small MLAG lab. Lab plans can exercise traffic delay and loss, one-way calibration, silent LACP, abrupt CHR power loss, and active-backup host movement and silence. Saved action, recovery, capture, and host-table evidence lets replay evaluate these steps offline.

### Fixed

- Record how to restore lab state before starting fault actions so cleanup can recover from an interruption. Report cleanup failures in the run result.
- Mark traffic rows as unverified when a step stops early or the evidence cannot support a verdict. Keep measured bounds visible as diagnostics when available.

## [0.5.0] - 2026-11-26

### Added

- Run containerlab tests with `nw test run FILE... --lab DIR --save DIR`. Tests check device state before and after cable changes or RouterOS CHR reboots. They measure outages on named IPv4 ping streams and check switch logs against test- and step-level rules. A reboot step verifies a new boot and waits for lab state to recover.
- Replay lab evidence offline with `nw test replay DIR`. Replay rebuilds the Markdown report from saved test inputs, device observations, packet captures, logs, and action events, and checks the result against the saved JSON verdict. See the [lab test guide](docs/lab-tests.md) for the Small lab examples and evidence format.
- Check device state with `nw intent run FILE [--save DIR]` and replay saved readings with `nw intent replay DIR`. The Python API in `network_toolkit.intent` provides the same validation, collection, and replay, and `intent.parse_item` loads one check from a mapping. Checks return `pass`, `fail` or `error` with exit statuses 0, 1 or 2.
- Add vendor-neutral intent checks for bridge and spanning-tree state, MLAG, LACP, bond membership, host entries, interface state, and ping reachability. RouterOS checks consume native JSON. Linux bond checks consume iproute2 JSON. The [intent guide](docs/intent.md) describes the checks and shows how to add a platform.

### Changed

- The offline intent example uses the library check to replay one RouterOS evidence file per port with `--routeros-stp-port BRIDGE INTERFACE EVIDENCE_JSON`.

### Fixed

- `nw run` prints the command error before exiting 1 for a failed single command. Raw output is unchanged.
- LACP member checks fail when no partner is present. Linux LACP partner-system checks return `error` if the expected priority is unavailable in iproute2 JSON or the member is outside the active aggregator.

## [0.4.1] - 2026-11-25

### Added

- Replay native RouterOS JSON in the experimental offline intent example. Verify bridge-port forwarding from saved statistics and monitor replies, including results from the read-only Medium lab check on RouterOS CHR 7.26beta7.

## [0.4.0] - 2026-11-25

### Added

- Inspect the commands and source selected for a sequence with `nw info <sequence> --device <device>`. Packaged sequences are also discoverable without a local config.
- List active Scrapli definitions and their packaged or override source with `nw platforms list`. Use `nw platforms info` to inspect a definition, registered operations, and the selected sequence sources.
- Add an experimental offline example that compares intended interface and MLAG state against archived lab evidence.

### Changed

- Require Python 3.15 or later. Use one locked uv workflow for development and CI, and update libtmux to the 0.68 series.
- Align the installation, CLI, platform, results, and SDK guides with the current workflows.

### Fixed

- Resolve applicable sequences consistently across execution, diff, inspection, and completion. Keep an inline sequence on its owning device and reject inapplicable sequence names before connecting.
- Accept exact active Scrapli definition names for ad hoc targets and preserve explicit platform names in CSV inventory.
- Restore inherited CLI help, validate SSH CLI ports, and validate upload parallelism in the CLI and SDK.

### Removed

- Remove unused legacy transport code and the internal Textual interface. The `nw` CLI, Rich output, and Python SDK remain available.

## [0.3.0] - 2026-11-25

### Changed

- `nw run` on a group or a device list exits with code 1 when the command or sequence failed on any device. Single-device runs already did. Scripts that run groups now see device failures.
- RouterOS replies that start with `syntax error`, `bad command name`, `expected end of command`, `input does not match any value`, `failure:` or `no such item` count as failed commands in the CLI and the library.
- When a pooled library session loses its connection during a command, Networka closes the session, removes it from the pool and reports the error. It does not send the command again, because the device may already have run it. The next call opens a new session.
- Importing `network_toolkit` no longer configures logging in the calling program. Networka and Scrapli log records go only to the handlers the application sets up. Programs that relied on the default printing of these warnings need to configure logging, for example with `logging.basicConfig()`. The `nw` CLI still prints warnings to stderr.
- `NetworkaClient.run()` reuses the client's sequence manager instead of building a new one for each call.

### Added

- `general.ssh_known_hosts_file` sets the known-hosts file for CLI SSH sessions. The `system` transport always uses it and the `ssh2` transport uses it in strict mode. SFTP transfers still check `~/.ssh/known_hosts`.

### Fixed

- A failed sequence command keeps the outputs of the commands that ran before it in `DeviceSequenceResult.outputs`.
- Connection errors include the reason. A rejected login raises `DeviceAuthError`, a subclass of `DeviceConnectionError`. The device password is masked in the message and the logs.
- Command errors include the device's reply, for example `bad command name bogus (line 1 column 12)`.
- A new pooled session that cannot connect is connected once per call, with the configured `connection_retries`, instead of twice.
- Concurrent library calls to the same device open at most one pooled session. Calls to other devices do not wait.
- Containerlab `mikrotik_chr` nodes map to `mikrotik_routeros` with `platform_mapping: netmiko_to_networka`.
- Name clash errors between inventories name the `--inventory-prefer` option. The documentation no longer describes the unused `inventory.merge_mode` setting.

## [0.2.0] - 2026-11-24

### Changed

- Use Scrapli 2.0.4 for device CLI sessions. The `scrapli` distribution replaces the legacy driver in place during dependency resolution.
- Support OpenSSH, native SSH2, and Telnet for device CLI sessions. Keep Paramiko for SFTP.
- Update uv, CI, and tmux. Target Linux and Apple Silicon macOS.

### Added

- Read the optional Cisco IOS and IOS-XE enable secret from `NW_ENABLE_PASSWORD_<DEVICE>` or `NW_ENABLE_PASSWORD_DEFAULT`.

### Fixed

- Keep RouterOS replies aligned with their commands and collect monitoring output for every configured bridge.
- Verify SFTP host keys in strict mode, verify uploads to remote directories, and remove requested files through SFTP.
- Limit pooled retries to connection setup and restore output from backup summaries.
- Track restart replies before accepting a session disconnect.

## [0.1.13] - 2025-12-04

### Added
-

### Changed
-

### Fixed
-


## [0.1.13] - 2025-12-04

### Fixed

- Fixed tmux availability checking to verify binary existence before attempting libtmux import
- Fixed IP address resolution to properly pass platform/port/transport_type parameters
- Improved graceful fallback to sequential SSH when tmux is unavailable
- Resolved issue where IP-based device connections failed despite providing --platform flag

## [0.1.12] - 2025-10-30

### Added
-

### Changed
-

### Fixed
-


## [0.1.11] - 2025-10-27

### Added
-

### Changed
-

### Fixed
-


## [0.1.10] - 2025-09-01

### Added
-

### Changed
-

### Fixed
-


## [0.1.9] - 2025-08-29

### Added
-

### Changed
-

### Fixed
-


## [0.1.8] - 2025-08-29

### Added
-

### Changed
-

### Fixed
-


## [0.1.8] - 2025-08-29

### Added
-

### Changed
-

### Fixed
-


## [0.1.7] - 2025-08-28

### Added
-

### Changed
-

### Fixed
-


- Renamed project from "netkit" to "networka"
- Changed CLI command from "netkit" to "nw"
- Updated all documentation and examples to use new command name
- Maintained backward compatibility for environment variables (NETKIT\_\*)
- Maintained backward compatibility for config directory (~/.config/netkit/)

### Added

- Professional CI/CD pipeline with multi-platform testing (Linux, Windows, macOS)
- Automated PyPI publishing with trusted publishing
- Comprehensive security scanning and quality checks
- **Automatic .env file loading**: Added support for loading credentials from `.env` files automatically
  - Supports multiple .env file locations with proper precedence (environment variables > config dir .env > cwd .env)
  - No need to manually source .env files - they're loaded automatically when running commands
  - Updated documentation and examples to showcase new .env workflow
  - Maintains full backward compatibility with existing environment variable usage
- Shell completion for bash, fish, and zsh with new "nw" command
- Modern packaging standards with uv build system
- Automated release workflows with GitHub Actions
- Global `--version` flag to display version information
- CLI now properly handles top-level flags without requiring a subcommand

### Technical

- Enhanced pyproject.toml with modern Python packaging standards
- Multi-platform test matrix (Python 3.11, 3.12, 3.13)
- Security scanning with TruffleHog and Bandit
- Test coverage reporting with Codecov
- Proper artifact management and retention policies

### Fixed

- GitHub Actions CI test failure for version command support
