# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and version numbers follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html)
as [ADR 0030](docs/adr/0030-the-operator-decides-when-to-release-and-the-changelog-decides-the-version.md) applies it to 0.x releases.

## [Unreleased]

## [0.11.0] - 2026-12-31

### Added

- **Measure failover and rejoin separately during a reboot.** Use [`max_rejoin_outage_s`](https://narrowin.github.io/networka/lab-tests/#measure-failover-and-rejoin-during-a-reboot) on a reboot with `cables: down` to add limits for ping outages after the last cable comes back. The whole step's limits still apply.
- **Measure failover when a switch stops processing frames.** Pair [`pause_guest` and `resume_guest`](https://narrowin.github.io/networka/lab-tests/#pause-a-guest-with-carrier-up) in a RouterOS CHR lab. The report checks that the guest stopped sending, its data cables kept carrier and the same guest resumed without a reboot.
- **Compare VRRP roles with virtual MAC placement.** Use [`watch_vrrp` and `watch_host_entries.ports`](https://narrowin.github.io/networka/lab-tests/#track-vrrp-roles-and-virtual-mac-placement) to see when a router changed roles and when a switch learned an address on another port. The optional port check flags unexpected placements. Add [`ingress` and `sync_points`](https://narrowin.github.io/networka/lab-tests/#identify-frames-around-a-host-entry-move) to compare incoming source frames with RouterOS MLAG sync records around a move.

### Fixed

- **Breaking:** **Fail more commands that RouterOS rejects.** [`nw run`](https://narrowin.github.io/networka/running-commands/#exit-status) now exits with 1 for the messages that the RouterOS console prints for a rejected command, such as invalid argument values, missing permissions, a refused backup, script errors and a missing import file. It covers RouterOS 6.49.24, each v7 long-term release from 7.20.7 to 7.24.8, 7.25.3 and 7.26rc4. It also reads the last line of the reply, so an import that stops partway and a failure after earlier output count too. These exited with 0 before, and a sequence went on to its next command. Check scripts that relied on the old exit code. A script that handles an error and prints only its message, as in `:put $e`, now exits with 1 too; add your own words, as in `:put "handled: $e"`. A script that stops with `:error` still exits with 0 unless its text reads like such a message, for example `failure: no uplink`. Raw output now prints the error of a failed run on standard error. It printed nothing before.
- **Avoid a crash when opening a session.** Networka now installs Scrapli 2.0.5 with libscrapli 0.0.10. The previous native driver could [free the same memory twice](https://github.com/scrapli/libscrapli/pull/51) if it ran out of file descriptors during setup. No configuration change is needed.
- **Breaking:** **Verify impairment traffic at each selected cable end.** [Impairment checks](https://narrowin.github.io/networka/lab-tests/#verify-an-impairment) now require traffic at every selected cable end during the hold. At 100% loss each end must drop packets and send none. Previously one end could prove loss for both. The report shows the counters for each end separately. Replay affected runs with the version that recorded them.
- **Breaking:** **Stop showing a pass for a cable you cut on purpose.** The row of a step that takes down the last path of an [`outage_after_cable_up`](https://narrowin.github.io/networka/lab-tests/#measure-ping-recovery-after-a-cable-comes-back) stream now says how many pings were lost with carrier down and which step judges the recovery. It said 0 pings lost and pass before, although no ping got through. The verdict of the test does not change. In `result.json` this stream now has `verdict: null`, null outage bounds and the step in `recovery_step`; allow for the null in tooling that reads these fields. Replay of a run saved with 0.10.2 or 0.10.3 that has such a step exits 2 because the row differs; replay it with the build that recorded it.
- **Breaking:** **Stop passing comparisons of two empty tables.** [`nw intent compare`](https://narrowin.github.io/networka/intent/#compare-planned-changes-in-two-saved-runs) gives ERROR when both tables are empty and no required change is missing. A missing required change still gives FAIL. Replay of a saved PASS for empty tables now exits 2 because the verdict differs. Use the version that saved the comparison for historical replay, or compare the original runs again to get the current verdict.
- **Open RouterOS x86 sessions during the trial period.** Networka acknowledges the trial notice when RouterOS asks for Enter. Previously the session could time out before the command prompt. [RouterOS session behavior](https://narrowin.github.io/networka/transport/)
- **Read each state command once per device per try.** [Intent checks](https://narrowin.github.io/networka/intent/#design-decisions) share replies even when different readers or selectors request the same command. Retries and watch samples still read fresh data. Saved readings keep their existing keys for replay.

## [0.10.3] - 2026-12-29

### Fixed

- **Keep more frames during bursts.** `nw test run` now requests a larger capture buffer at each [frame-rate point](https://narrowin.github.io/networka/lab-tests/#frame-rate-check). Allow 64 MiB per point. Run the test again if a previous capture dropped packets. Replay cannot recover missing frames.

## [0.10.2] - 2026-12-29

### Added

- **Measure recovery when the first cable comes back.** Set [`outage_after_cable_up`](https://narrowin.github.io/networka/lab-tests/#measure-ping-recovery-after-a-cable-comes-back) to list ping streams that deliberately lose their last path in the previous step. The report measures the time with carrier down separately and applies the up step's outage limit from confirmed carrier up. Steps without this option apply their limits to the full outage.

- **Check where TCP and UDP cross a lab.** Set [`transport_path`](https://narrowin.github.io/networka/lab-tests/#transport-path-check) on an observe step to name the capture points that each direction of a transport stream must cross. The report shows the addresses, ports and payload seen at each point, and `nw test replay` checks those captures again.

- **Time flood delivery during reboot.** Set [`flood.measure_delivery: true`](https://narrowin.github.io/networka/lab-tests/#time-flood-delivery-during-a-reboot) to measure when frames return to the sender, when extra copies reach the receiver and which frames have no delivery observed. The report aligns those times with the saved reboot, carrier and MLAG evidence. The capture completeness verdict tells you whether the counts are reliable. The existing flood check still judges sender returns and delivery in the quiet window.

- **Check what crosses a cable after a sender stops.** On an observe step, use [`frame_counts`](https://narrowin.github.io/networka/lab-tests/#count-frames-during-one-step) to count frames by source MAC or EtherType. In a distribution check, add `companion` to send pings from another host during the UDP burst. Set `continue_companion: true` to keep that host sending after the burst.

## [0.10.1] - 2026-12-28

### Added

- **Check planned RouterOS changes.** Use [`nw intent compare`](https://narrowin.github.io/networka/intent/#compare-planned-changes-in-two-saved-runs) to check two saved runs against required additions and removals. A missing change, an unexpected peer, a changed field you marked as unchanged or a decrease in uptime can now fail the comparison. Save it with `--save` to replay it later.

- **Choose a RouterOS ping source and packet size.** Set `src_address`, `size` in IP bytes and the IPv4 `do_not_fragment` flag on a `ping` item. A fragmentation refusal from an intermediate router counts as a lost ping. Omit the options to keep the existing command.

- **Check RouterOS rows together.** Use `property_count` for an exact number of matches and `property_all` for one required value across matching rows. Use [`property_number` and `property_duration`](https://narrowin.github.io/networka/intent/#check-a-number-or-a-duration-on-routeros) for numeric limits and ages such as `below: 3m`. All property checks accept literal dotted keys such as `remote.address`. The original `property` check still requires one matching row.

- **Wait for stable device state.** Use [`nw intent run --until-pass 90 --interval 2 --consecutive 3`](https://narrowin.github.io/networka/intent/#wait-for-consecutive-passes) to require three consecutive passes of the whole file within 90 seconds. Saved waits replay from the recorded tries. Without these options a run still reads the file once.

- **Check the measurement path.** In standalone intent, give an item a [`control`](https://narrowin.github.io/networka/intent/#check-the-measurement-path) by naming another item on the same device. A failed or unreadable control gives the dependent item ERROR and keeps the original readings. The control’s own verdict still counts.

- **Catch temporary MLAG and RSTP changes.** On RouterOS, compare the MLAG role, RSTP root bridge ID or root port with an earlier reading. A change during the watch gives FAIL even if the last reading matches. Use `watch` with a saved run in [`nw intent`](https://narrowin.github.io/networka/intent/#watch-a-bridge-and-compare-with-a-saved-run) or `watch_state` with `test_start` in [`nw test`](https://narrowin.github.io/networka/lab-tests/#watch-bridge-state-during-a-fault).

- **Check the active gateway.** Use [`active_gateway`](https://narrowin.github.io/networka/intent/#check-the-active-gateway) in `nw intent` or [watch the gateway in `nw test`](https://narrowin.github.io/networka/lab-tests/#watch-the-active-gateway). Specify the RouterOS routing table, destination prefix and expected gateway. A different gateway or a confirmed absence of an active route gives FAIL. An unknown table, an unreadable reply or multiple active gateways give ERROR. Existing `property` checks keep their behaviour.

- **Detect excessive traffic on a cable.** A [frame-rate check](https://narrowin.github.io/networka/lab-tests/#frame-rate-check) can catch an MLAG sync flood even when every ping arrives. Add `frame_rate` to the lab file and set `ethertype`, `points`, `max_frames` and `window_s`. A count above the limit in any window gives FAIL even if the run stops early. Live checks so far used MikroTik CHR.

- **Check ping outages against an independent stream.** In `nw test`, set [`control`](https://narrowin.github.io/networka/lab-tests/#check-a-ping-outage-with-a-control-stream) on a step to name a ping stream that avoids the fault. If the control misses its outage limit or cannot be measured reliably, the step’s ping outages give ERROR instead of counting as network failures. The report preserves counts and bounds. Independent failures still count.

- **Find Cumulus Linux commands.** The [Cumulus Linux guide](https://narrowin.github.io/networka/vendors/nvidia/) brings together optics sequences, intent checks, ONIE upgrades and lab power loss. `nw platforms info cumulus_linux` now points to the guide.

### Fixed

- **Stop after a rejected RouterOS login.** When a bridge read cannot connect or authenticate, Networka now skips the follow-up port statistics read. Previously it could try the same login again.

- **Detect rejected RouterOS values.** [`nw run`](https://narrowin.github.io/networka/running-commands/#exit-status) now exits 1 when RouterOS rejects a value outside a numeric range, such as an MLAG priority of 200. Previously it reported success even though the setting stayed unchanged.

## [0.10.0] - 2026-12-24

### Added

- **Continuous TCP and UDP through lab faults.** `nw test run` can keep TCP
  and UDP transport streams running through every step of a lab test. Before,
  only pings ran through every step. List each one under
  `transport_streams` in the lab file, with its two points and ports. Every
  step of that lab's tests then gives it a limit under `max_outage_s`, beside
  the ping limits. Networka checks that the original TCP socket survives and
  measures the outage of late TCP records and lost UDP datagrams against that
  limit; `nw test replay` judges the saved records again. Allow TCP more time
  than the pings on the same path, because it waits for its next
  retransmission. So far it has run only on labs with MikroTik CHR, and no
  qualification run on a quiet lab machine exists: compare a FAIL with the
  ping streams of the same path.
  [Continuous TCP and UDP](https://narrowin.github.io/networka/lab-tests/#continuous-tcp-and-udp),
  [Cover every member of an LACP bond](https://narrowin.github.io/networka/bond-member-coverage/)
- **MTU check.** Prove how a lab path treats packets larger than its MTU with
  an `mtu` check on an `observe: true` step: give each path its `mtu`, and
  Networka checks that DF packets of that size arrive whole, one byte more gets
  ICMP fragmentation needed carrying the MTU, optionally from a `router`, and
  one byte more without DF arrives in fragments. Add `mss` to check that SYNs
  arrive clamped in both directions, and `udp: true` to send UDP datagrams as
  well as echo requests. Keep the hosts at their real MTU, such as 1500.
  [MTU check](https://narrowin.github.io/networka/lab-tests/#mtu-check)
- **Optics collection.** Run the packaged `optics_state` and `optics_counters`
  sequences on RouterOS and Cumulus Linux, and `optics_phy` for additional
  NVUE PHY counters. `nw report optics` reads the saved replies for module
  identity, optical power, available diagnostics and counter changes.
  [Optics report guide](https://narrowin.github.io/networka/results/#rank-optical-links-from-saved-replies)
- **Optics inventory.** Write an `inventory.json` from saved replies with
  `nw report optics-inventory REPLIES --save DIRECTORY`. Look up installed
  modules by cage, part, serial or media standard, for example with `jq`, and
  trace each measurement and counter to the reply it came from.
  [Optics inventory guide](https://narrowin.github.io/networka/results/#build-an-optics-inventory-from-saved-replies)
- **Optics comparison.** Compare two saved optics inventories with
  `nw report optics --compare BEFORE AFTER`: physical module changes, optical
  power and counter deltas, and changes in findings, with the elapsed time and
  coverage of both passes. The report lists counter resets and conflicting
  readings instead of comparing across them.
  [Optics comparison guide](https://narrowin.github.io/networka/results/#compare-optics-readings-across-two-collection-passes)
- See occupied ports grouped by transceiver standard or cable assembly in
  `report.md` and `details.md`, with a note on how to identify the modules
  that could not be classified.
- See whether each optical limit in a finding came from module diagnostics or
  from receiver metadata you entered.
- Select the commands of a sequence by Cumulus Linux release with
  `commands_by_version`, as on RouterOS. `nw run` reads `/etc/os-release` in
  the same session and saves that reply with the others. Before, such a
  sequence stopped with `Versioned sequences are not supported on platform
  'cumulus_linux'`.
  [Select commands by version](https://narrowin.github.io/networka/configuration/#select-commands-by-routeros-version)
- Send the echo requests of a `ping` check on MikroTik RouterOS faster
  with `interval_ms`, from 10 to 5000 milliseconds between echo requests.
  Without it, RouterOS still sends one per second, so `count: 3` takes
  about 2 s; with `interval_ms: 200` it takes about 0.6 s. Linux, Cumulus
  Linux and Cisco IOS XE reject `interval_ms`.
  [Checks](https://narrowin.github.io/networka/intent/#checks)

### Changed

- **Breaking:** `nw report optics` writes a new report and a new `result.json`.
  `report.md` holds the findings and fleet totals, each finding with its
  priority, reason and next check. The new `details.md` holds the source
  readings, module specifications and the part and serial number of each port.
  To upgrade:
    - **`result.json`:** read `findings[].priority`, which is `High`, `Medium`
      or `Low`. `links[].rank` is now 1, 2 or 3 for those and 9 for no finding;
      before, it ran from 1 to 9 by kind of finding. `links[].expected_up` is
      `null` instead of `false` when your metadata does not state it. The link
      speed moved from `module.rate` to `speed_bps` of the same endpoint.
    - **`--output-mode raw`:** expect one tab-separated row per finding with
      priority, port and direction, finding and readings. Before, it had one
      row per link with rank, ports and finding codes.
    - **`--save`:** choose a directory whose parent other users cannot modify.
      Any other is now refused with `Unsafe output directory`.

  [Optics report guide](https://narrowin.github.io/networka/results/#rank-optical-links-from-saved-replies)
- **Breaking:** `nw report optics` ranks a counter increase only when an
  earlier, dated module state reply shows which module was in the port. Run
  `optics_state` before the first `optics_counters` and pass both to the
  report. Before, two counter replies alone gave a finding; the same files now
  give none, and `report.md` says `Module occupancy is unconfirmed`.
  [Optics report guide](https://narrowin.github.io/networka/results/#rank-optical-links-from-saved-replies)
- `nw run` keeps the replies of the commands that succeeded when a later
  command of a sequence fails: in the files of `--store-results`, and in JSON
  and raw stdout. Before, one device saved nothing and printed no reply,
  and a group saved only the error of that device. The exit status stays 1.

### Fixed

- `nw firmware apply` now works for a RouterOS group with a device that has
  `ssh_config_host`, which `nw sync ssh-config` writes. Before, it stopped
  before any reboot with `too many values to unpack`.
- A device that rebooted during a test or between two client calls no
  longer fails the next command with "Device did not acknowledge the
  command". Before reusing a session that has been idle for 5 s or more,
  Networka now reads the prompt and opens a new session when the device no
  longer answers. Before, it sent the command on the dead session, so a
  state check after an external reboot reported an error although the
  device was up.
- A `ping` check on MikroTik RouterOS now counts answered IPv6 echo requests.
  RouterOS 7.25 marks each of them `echo reply`, and Networka counted every
  echo request with a status as lost, so an IPv6 check failed although the
  router got its replies.
- A traffic fault that follows a power loss of the same node in one test
  is now applied in the node's current network namespace. Before, the run
  stopped with `nsenter: cannot open /proc/<pid>/ns/net`, because Networka
  still used the namespace the node had before it was switched off.
- The `.env` file that `nw config init` writes now names the variables for one
  device as Networka reads them, `NW_USER_ROUTER1` and `NW_PASSWORD_ROUTER1`.
  Before, it suggested `NW_ROUTER1_USER` and `NW_ROUTER1_PASSWORD`, which
  Networka ignores. Rename them if you filled in that template.
- `nw report optics` reads the result directories that `nw run` saves for a
  sequence with `--store-results`. Before, it stopped at the sequence summary
  with `saved reply requires a command and output`.
- `nw report optics` lists a reply it cannot read as a collection issue. Before,
  it skipped some without a message, such as an error text in place of the
  `ip -br link show` rows.

## [0.9.0] - 2026-12-15

Use `nw intent checks --device switch1` to see which checks your device
supports before opening a session. Version 0.9.0 also adds Cisco IOS XE
intent checks and validates lab state checks before a test starts.
[Intent authoring and migration guide](https://narrowin.github.io/networka/schema-driven-intent/)

### Added

- **Add a check name to `nw intent checks` to see its inputs and a copyable
  YAML example.** Use `--platform` to browse without inventory and `--json`
  to get machine-readable detail.
- Use `nw intent schema`, `nw test schema lab`, and `nw test schema test` to
  export schemas for offline YAML completion. Add `--platform` to the intent
  export when all items target one platform.
- Use `device_type: cisco_iosxe` to check interfaces, VLANs, spanning tree,
  LACP, HSRP gateways, and OSPF neighbours on IOS XE. Write full interface
  names such as `Ethernet0/1` in expected values. For `bridge_port` and
  `stp_bridge`, use a VLAN with PVST or Rapid PVST. An OSPF absence check
  with `expected: null` needs a readable table that lists another neighbour.
  [IOS XE checks and their requirements](https://narrowin.github.io/networka/intent/#cisco-ios-xe-commands)
- Use Cisco IOL switches in lab power-loss tests. Networka now maps
  containerlab's `cisco_iol` kind to `cisco_iosxe`. Set
  `logging trap debugging` to collect the switch's start and end markers.
  Budget at least a minute for the uptime check after power returns.
  [Cisco IOL power loss in labs](https://narrowin.github.io/networka/lab-tests/#typed-actions)
- Allow a set number of duplicated pings in a lab step with
  `max_duplicates: {host1-to-host2: 3}`. Write the reason in a comment.
  The quiet window, the closing window, and streams you leave out still
  allow zero duplicates.
- Check whether BPDU guard, root guard, or loop guard is enabled on an
  IOS XE bridge port. RouterOS supports BPDU guard.

### Changed

- **Breaking:** **Keep the Networka build that recorded any older run you
  need to replay.** This release writes intent evidence in format 2 and lab
  evidence in format 4. Replay exits 2 for earlier formats. An intent
  run without a format field counts as format 1. In Python,
  `intent.replay_intent` raises `IntentError` on older evidence.
  [Replay with the recording build](https://narrowin.github.io/networka/intent/#replay-with-the-build-that-made-the-run)
- **Breaking:** **Declare `device_type` in inventory or its applicable defaults
  for every device used in intent.** File validation now rejects unsupported
  inputs before connecting, including items in later lab steps. Remove
  `root_guard` and `loop_guard` from RouterOS `bridge_port` expectations and
  `priority` from Linux and Cumulus Linux `lacp_partner_system` expectations.
  Use the listed spanning-tree roles on IOS XE.
- **Breaking:** A blank or omitted CSV `device_type` now inherits the
  platform in `devices/_defaults.yml` for ordinary commands as well as
  intent. Write `linux` explicitly where a row should keep using Linux
  and the defaults name another platform.
- **Breaking:** `nw intent replay` now checks `results.json` byte for byte
  and exits 2 if the file is missing or differs. Python callers of
  `intent.replay_directory` must unpack the report and the list of changed
  files.
- **Breaking:** A missing capture, reported kernel drops, or two disagreeing
  captures give an `error` for the affected stream's lost-ping result. The
  old judge could report `fail` on the same measurement. Lab reports also show the
  duplicate count and limit in the verdict cell. Update any tooling that
  reads those cells.
- **Breaking:** For a link-local IPv6 `ping`, remove the scope suffix from
  `dest` and set `interface` explicitly. For example, replace
  `fe80::1%eth0` with `dest: "fe80::1"` and `interface: eth0`.
- **Breaking:** Write `lacp_partner_system.expected.mac` in lowercase colon
  form, such as `02:00:00:00:00:01`. MAC lookup in `host_entry.params.mac`
  still accepts either case.
- Intent runs and lab state checks now read up to 32 devices in parallel.
  Each device's commands still run in order. Python callers can pass
  `parallel=False` to `intent.run_intent`.
- RouterOS `nw firmware apply` saves the device replies behind its OS and
  boot checks in `upgrade.json`. You can inspect what the device reported
  after the upgrade.
- Networka now requires Pydantic 2.14.4 or later and pins `ntc-templates` to
  9.4.1 for IOS XE. Update any conflicting dependency constraints before
  upgrading.

### Fixed

- **Cumulus ONIE and RouterOS upgrades stop before connecting** when an intent
  item is ambiguous or selects a different inventory entry from the upgrade
  group. Use unique names or set `--inventory-prefer` to the group's source.
- Intent reads the inventory device selected by validation even when its
  name contains a comma. A device named `first,second` previously could
  send commands to two separate devices named `first` and `second`.
- Backups and saved command output now get separate private directories.
  When `general.backup_dir` or `general.results_dir` is unset, the default
  is the per-user `networka-output` data directory. Use an output location
  that other users cannot modify.
  [Find the new output directories](https://narrowin.github.io/networka/backups/#output-directories)
- Unattended OpenSSH sessions try a configured password before offering
  agent keys. This avoids exhausting a device's login attempts before the
  password is tried. Remove stale passwords from devices that use a key.
- Run an IP address without a configuration directory using `--platform`
  and the credentials in `NW_USER_DEFAULT` and `NW_PASSWORD_DEFAULT`.
  `nw run` uses those credentials without prompting.
- A failed device login now ends that device's reads for the run. Its
  remaining intent items report the same login error.

## [0.8.2] - 2026-12-09

### Changed

- Networka installs on Python 3.12 and later, and the install command is `uv tool install networka`. Before, it required Python 3.15, and without `--python 3.15` uv installed Networka 0.3.0 on a machine whose default Python was 3.11 to 3.14. `uv tool upgrade networka` moves an existing installation to this version. On a machine whose default Python is 3.11, uv still installs 0.3.0; install there with `uv tool install --python 3.12 networka`.

## [0.8.1] - 2026-12-09

### Changed

- The README, which PyPI shows as the project page, opens with "Network automation CLI" and the line "The `Eierlegende Wollmilchsau` of network operations", and its first sentence names commands, checks of the intended state, a change tried in a lab, and checked upgrades. In 0.8.0 it opened with a slogan. The commands are the same as in 0.8.0.

## [0.8.0] - 2026-12-09

### Added

- `nw report logs` ranks saved Log Analytics replies against a `--metadata` file of log rules: per rule the matched rows, the outages paired from down and up rows per device and port, and whether a saved reply held fewer rows than the server reported. `--save` writes `report.md` and `result.json`, and `--replay` rebuilds the report from the evidence and compares it with a saved one. It opens no session.

### Changed

- **Breaking:** A RouterOS plan for `nw firmware stage` must state `"boot_firmware": "upgrade"` or `"keep"`; a plan without it, or with another value, is refused with `Set "boot_firmware" to "upgrade" or "keep".` Before, every plan upgraded RouterBOOT in a second reboot. With `"keep"`, `apply` leaves RouterBOOT and schedules no second reboot; each device's RouterBOOT result passes with status `kept by the plan` and its `current-firmware` and `upgrade-firmware` readings. The upgrade record saves the value as `boot_firmware`, and `apply` treats a record from before this change as `"upgrade"`. Add the key to every plan before you stage. A device with RouterBOARD `auto-upgrade=yes` still changes RouterBOOT at its next reboot.
- `nw firmware stage` and the `nw firmware apply` approval prompt print one line per device with its address, `RouterOS <installed> -> <release>` and `RouterBOOT <current>: upgrade after RouterOS`, `RouterBOOT <current>: keep` or `no RouterBOOT`; `stage` also prints each device it could not stage with its verdict and error. Before, `stage` printed only its verdict and `apply` listed names and addresses.
- A RouterOS plan without `release` or `devices` is refused with `Use an exact RouterOS 7 release.` or `Provide a package set for every group member.`; before, `nw firmware stage` printed only the missing key's name, such as `'release'`.
- `nw firmware stage` and `apply` help says that `stage` takes a named inventory group (Cumulus ONIE SSH also takes a device), describes the plan and the upgrade record, groups the `apply` options into a RouterOS and a Cumulus panel, and marks `--lead`, `--max-clock-skew` and `--recovery-deadline` as required for RouterOS.
- **Breaking:** The platform registry has a `staged_firmware` capability in place of `firmware_upgrade`, and a `cumulus_linux` entry. The capability marks `mikrotik_routeros`, `cumulus_linux` and `linux`, the platforms `nw firmware stage` and `apply` support; `linux` covers a Cumulus switch registered under that name. `nw platforms list` shows it in the Staged Firmware column, `nw platforms info` lists it, and `--capability` accepts every capability. `nw sync explorer` no longer warns that `cumulus_linux` has no Networka platform. The SDK's `PlatformSummary.firmware_upgrade` is now `staged_firmware`.
- **Breaking:** `nw info --vendor` and `nw list sequences --vendor/-v` are renamed `--platform/-p`, because their value is a platform name such as `mikrotik_routeros`; `nw platforms list --vendor` keeps its name and takes a vendor name. On `nw list sequences`, `-v` is now the short form of `--verbose`, as on the other commands. Both commands print Platform where they printed Vendor: the title `Platform Sequence: ...`, the `Platform` row, the verbose lines, and `platform=` in raw output. The SDK follows: `InfoOptions.vendor` is `InfoOptions.platform`, and `get_sequence_list(vendor=...)` is `get_sequence_list(platform=...)`. Replace `--vendor` with `--platform` in scripts that call these two commands, and `vendor=` with `platform=` in scripts that read their raw output.
- `nw diff TARGET config` is refused for a device whose platform is not `mikrotik_routeros`, before any command is sent, with an error that names the device and its platform. Before, the RouterOS `/export compact` went to every device, and a Linux or Cumulus shell's error reply was compared as if it were the config. Device-to-device and group diffs apply the rule to each device. Diff a command or a sequence on other platforms.
- `nw config init --install-schemas` and `nw config update` write `schemas/` and the `yaml.schemas` key of `.vscode/settings.json` into the configuration directory, generated from the installed Networka version, with no network access; `config update` does so before it fetches sequences and not under `--check`. Before, `config init` downloaded the schemas from the `main` branch on GitHub, which could disagree with the installed version, and `config update` wrote no schemas although its help said so. The settings now map `config.yml`, `devices/` and `groups/` in that directory; before, they named `config/config.yml` and the like, which matched no file of the layout `config init` creates.
- **Breaking:** `nw config update --config-dir` is now `--config` (`-c` stays) and takes a configuration directory or a `config.yml` path. Without it the command uses the directory the other commands read: `NW_CONFIG_DIR`, then the nearest `config/` directory, then the OS default; before, it always used the OS default. Replace `--config-dir` in scripts.
- `nw sync ssh-config` takes `--config/-c`, and without `--config` or `--output` it writes `devices/ssh-hosts.yml` into the directory the other commands read: `NW_CONFIG_DIR`, then the nearest `config/` directory, then the OS default. `nw sync explorer` without `--config` uses the same directory. Before, both always used the OS default directory.
- Every `--config` option has the help text `Configuration directory or config.yml path`; before, the commands described the same option in four ways.
- **Breaking:** Lab evidence is format 3. Replay no longer proves a `cables: down` reboot whose cables followed the switch's SSH greeting, and a run saved with format 2, as every run of 0.7.0 is, replays only with the nw that recorded it; replay names both formats and stops.

### Removed

- **Breaking:** `nw firmware upgrade` is gone. Upgrade RouterOS with `nw firmware stage` and `nw firmware apply` on a named inventory group; a single device needs a group of one.
- **Breaking:** `nw firmware vendors` is gone. `nw platforms list --capability staged_firmware` (or `firmware_downgrade`, `bios_upgrade`) shows which platforms a firmware command supports.
- **Breaking:** Cisco IOS and IOS-XE have no firmware commands any more. `nw firmware downgrade` and `nw firmware bios` now refuse any platform other than `mikrotik_routeros` before connecting; before, Cisco upgrades and downgrades reported success once the reload started, without checking the image the device came back with.
- **Breaking:** The SDK no longer exports `upgrade_firmware`, `FirmwareUpgradeOptions`, `FirmwareUpgradeResult` and `DeviceUpgradeResult`, and `PlatformOperations` no longer declares the firmware methods; only `MikroTikRouterOSOperations` has `firmware_downgrade` and `bios_upgrade`.
- **Breaking:** `nw config supported-types` is gone. `nw platforms list` shows the platforms.
- **Breaking:** `nw schema install` and `nw schema info` are gone. Use `nw config init --install-schemas` or `nw config update` to write the schemas.
- **Breaking:** `nw diff --store-results/-s` and `--results-dir` are removed, with the `store_results` and `results_dir` parameters of `NetworkaClient.diff` and `DiffOptions`. They created an empty results directory and stored nothing; use `--save-current` to keep the fetched output. Drop the options from scripts that pass them.
- **Breaking:** `nw info --interactive-auth/-i` is removed. It prompted for a password and never logged in, because `nw info` contacts no device. Drop the option from scripts that pass it.
- **Breaking:** `nw cli --use-sshpass` is removed; use `--auth password`, which did the same.
- **Breaking:** `nw platforms list` drops the short flags `-s`, `-v` and `-c`, and `nw sync ssh-config` drops `-o`; write `--status`, `--vendor`, `--capability` and `--output`.
- The completion scripts in the repository's root `shell_completion/` directory, with `install_completion.sh`, are gone; they were a stale copy. `nw config init --install-completions` installs the scripts packaged with Networka.

### Fixed

- Shell completion offers only commands, subcommands and options that exist. Before, it offered the removed `nw schema` and `nw firmware upgrade`, `nw firmware vendors`, `nw backup comprehensive` and options such as `--reuse` that never existed, and left out `sync`, `platforms`, `intent`, `test` and `report`. In bash, devices and groups complete without `--config`; in zsh, targets, sequences and subcommands complete after the command, where nothing completed before. `--platform` values complete from every platform that has sequences. Where `nw` is not on `PATH`, bash completion runs `python -m network_toolkit`; its fallback printed nothing before. Run `nw config init --install-completions` again to replace an installed script.
- A Cumulus Linux switch registered as `cumulus_linux` now works wherever one registered as `linux` does: `nw firmware stage` with the `onie` and `vx` methods, and lab power operations on a Cumulus VX node. Before, those refused `cumulus_linux`, and only the SSH ONIE preload took both names. Forwarding sources of an intent file and host-bond watches still require `linux`, as they are Linux hosts and not switches.
- `nw platforms list` and `list_platforms()` apply every filter given; before, only the first of `--status`, `--vendor` and `--capability` counted and the others were ignored.
- A `nw diff` error line names its subject as `[config] Error: ...`; before, it showed a stray backslash, `\[config] Error: ...`.
- When the recovery deadline of a `cables: down` reboot passes after QEMU reported the reset, the error names the cables without a port start; before, it could still say `no reset of <switch>` while the cables were being taken down.
- A Nornir simple inventory whose groups give a device ambiguous env credentials stops with one error that names the device, the groups and the `NW_USER_<DEVICE>` and `NW_PASSWORD_<DEVICE>` variables to set; before, the error named none of them without `--verbose`, and a separate warning line carried the device and groups.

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

- `nw firmware stage` and `nw firmware apply` upgrade every RouterOS device of a named inventory group to one exact release. `stage` uploads each package while the devices run, reads it back against the size and SHA-256 of the plan and writes a new upgrade record; staging again with a new record path keeps the packages that already match the plan and uploads a partial one again in full. `apply` runs the preflight, reboots the devices at one scheduled instant, checks the release and the packages, and runs any intent file every 5 s until it passes or the recovery deadline passes. Where a board needs RouterBOOT, it waits until those devices' clocks are within `--max-clock-skew`, then upgrades RouterBOOT in a second coordinated reboot. In a terminal it shows the phase, the countdown, the device counts, each device's recorded address and what still holds up recovery; redirected stderr gets plain progress lines. A rerun keeps every result it replaces under `superseded` in the upgrade record. The same two commands stage and activate a Cumulus Linux ONIE reinstall on a named device or group over strict SSH, with key backups, verified payloads, an explicit pilot device and separate staging and activation confirmations.
- With the `system` transport, command sessions authenticate with OpenSSH keys, so a key-only device needs no placeholder password, and leave an omitted username and port to `~/.ssh/config`, so the inventory `host` can be an SSH alias. Uploads and downloads use OpenSSH SFTP, so they also reach devices through `ProxyJump`. The Cumulus Linux reinstall of `nw firmware stage` and `apply` still connects directly with a password.
- Intent checks run on `cumulus_linux` devices with the Linux readers, and `interface_up` works on Linux and Cumulus Linux devices, reading carrier from `ip -j link show dev <interface>`.
- `nw sync explorer` copies the login devices of a Narrowin Explorer into `devices/explorer.yml` and `groups/explorer.yml`, one group per Explorer network, so every command can target them by name. It reads `inventory.explorer` from `config.yml` and `NW_EXPLORER_USER` and `NW_EXPLORER_PASSWORD` from the environment or `.env`, replaces both files together, and writes nothing when Explorer returns no devices or with `--dry-run`. No other command contacts Explorer.
- `nw report optics` ranks links from saved RouterOS and Cumulus Linux replies by carrier state, counter deltas between timed readings and optical power against thresholds, with `--metadata` naming each link's peer, aliases and published part limits. `--save` writes `report.md` and `result.json`. It opens no session.
- A sequence can set `commands_by_version` to pick RouterOS commands by the running release: `nw run` reads the release in the same session, sends the commands of the highest minimum the device meets, or `commands` below every minimum, and saves the version reply with the output. `nw info` lists every branch.
- Test and lab files take `${NAME}` and `${NAME:-default}` from the environment, as containerlab topology files do. An unset variable without a default stops `nw test check` and `nw test run` with the variable, the file and the line. The evidence keeps the expanded files, so replay needs no variable.
- A lab file may set `start_deadline_s`, the longest time that `nw test run` retries every lab state check, 5 s apart, before the test starts, for a freshly deployed lab whose bonds and protocols are still forming.
- An `observe: true` step takes a `distribution` check with the keys `from`, `to`, `member_groups`, `ports` and `min_percent`: `ports` numbered UDP flows from each Linux `from` point, at most 256 in all, go to `to` on another Linux node, and each member of every `member_groups` pair must carry at least `min_percent` (1 to 50) of its group's packets. `min_percent: null` makes the step a control in which one member carries them all. Replay judges it from the saved captures.
- The intent check `vlan_membership` reads whether a port is a `tagged`, `untagged` or `absent` egress member of a VLAN, from RouterOS and Linux bridge tables.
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

- With the `system` transport, an omitted `general.ssh_strict_host_key_checking` leaves the host-key policy to OpenSSH and an omitted `general.port` leaves the port to OpenSSH, instead of turning host-key checking off and dialling port 22. A session to a device whose key OpenSSH does not trust yet can now be refused; set `ssh_strict_host_key_checking: false` to keep the permissive checking of a lab. `nw cli` builds its `ssh` command the same way on every transport: it follows both settings, `true` refuses a key that is not trusted yet where it used to accept and store a new key, and `--auth key-first` without a password uses keys only.
- Names follow the glossary, with no alias for the old name. In test and lab files, a state check entry's `statement` is `name` and a step's `wait_healthy_s` is `recovery_deadline_s`; rename them in your files. `nw diff --baseline` is `--saved-output` (`-b` stays) and `NetworkaClient.diff(baseline=)` is `diff(saved_output=)`. In `result.json`, `statements[].statement` is `state_checks[].name`, `healthy_s` is `recovered_s`, the flood check's `probes`, `baseline_sent` and `baseline_exceptions` are `frames`, `quiet_sent` and `quiet_exceptions`, the mobile host's `taps`, `old_tap` and `new_tap` are `points`, `old_point` and `new_point`, and the delay's `baseline_ms` and `restored_ms` are `before_ms` and `after_ms`. Evidence events `link_*` are `cable_*`, `*_health` are `*_state_checked`, `attempt` is `try_number` and a fault's `baseline` is `qdisc_before`. Each intent reading names its `reader` (was `collector`) as `read_*` (was `collect_*`); in the SDK, `intent.Check(collector=)` is `Check(reader=)` and `intent.probes` is `intent.ping_count`. Reports and `nw test summary` say outage, error and ping where they said stop, unverified and probe. Lab runs saved before 0.6.0 replay and appear in `nw test summary` only with the Networka that saved them, and `nw intent replay` cannot judge intent evidence saved before 0.6.0.
- A power loss stops and starts each named switch, RouterOS CHR or Cumulus VX, with `containerlab stop` and `containerlab start`, instead of pausing and resetting a CHR guest through its QEMU monitor; containerlab parks the switch's data interfaces, and the switch boots fresh. A RouterOS neighbour ignores carrier on its container interface, so Networka still takes carrier down on each facing RouterOS guest NIC through that neighbour's QEMU monitor. A named Linux node keeps running with its data cables down. Networka reads containers with `containerlab inspect --all --details` instead of `docker inspect`. Cumulus VX nodes take power actions too.
- Cable actions find the QEMU NIC behind tc redirects, so they work on CHR images that connect their NICs through a startup hook, and an impairment with a delay hands on its queued frames before it is removed. The state checks after a traffic fault ends read all devices at once; those after a reboot or a power loss still read one device after another.
- `--output-mode json` writes one JSON object per line for everything in a run: command output as `{"type": "output"}`, text, results with a `device` key and a closing `summary` record. Before, device output appeared as plain text next to the JSON status records.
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
- The `general` keys `firmware_dir`, `logs_dir`, `transfer_timeout`, `backup_retention_days` and `max_backups_per_device`, a device's `overrides.transfer_timeout`, and the `file_operations` section of `config.yml`. None of them did anything, and config loading now rejects them as unknown keys, so delete them from your config files.
- The `DeviceSession` methods `deploy_config_with_reset`, `upload_firmware_and_reboot`, `downgrade_firmware_and_reboot` and `routerboard_upgrade_and_reboot`. For the firmware methods, use `nw firmware upgrade`, `downgrade` and `bios`; `deploy_config_with_reset`, which uploaded a RouterOS configuration and reset the device to it, has no replacement.
- The SDK names `DeviceTimeoutError` and `ConnectionState`, the `PlatformOperations` methods `backup`, `get_device_types` and `is_operation_supported` and their `download_files` parameter, and the `NetworkConfig` methods `get_transport_type`, `list_command_sequence_groups` and `get_global_sequence_source_path`.

### Fixed

- A lab test whose starting state check does not pass is `error` with exit 2, because its steps never ran, even when a log rule fails. Before, a starting state check that failed gave `fail` with exit 1, and so did one with `error` when a log rule failed. Replay of such a saved run reports the new verdict.
- Configuration validation errors no longer repeat the rejected value, so a password in a devices or groups file stays out of the message.
- SFTP downloads read without read-ahead, so a large download such as a firmware read-back from a RouterOS CHR completes and the next SSH session still gets its greeting.
- In `NetworkaClient`, backup, upload, download and diff keep one pooled session per device, as run does: a session whose command got no reply is closed when that operation fails, and the next operation opens a new one instead of failing again.
- Cisco IOS-XE backups name their files as Cisco IOS backups do, for example `dir_flash.txt` instead of `dir_flash:.txt`.
- A lab topology with containerlab dummy interfaces loads; a dummy interface has one end and is not a cable.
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
