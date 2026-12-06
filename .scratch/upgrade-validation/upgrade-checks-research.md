# RouterOS upgrade checks: what to read after the reboot

Status: Research, 5 December 2026. Devices were read, none was changed. Sources:

- Networka code on `main` at `8030cfd` plus the uncommitted working tree.
- [post-upgrade-checks-industry-research.md](post-upgrade-checks-industry-research.md):
  what Cisco, Juniper, Arista, NAPALM and SuzieQ check, with source links.
- [routeros-post-upgrade-readings-research.md](routeros-post-upgrade-readings-research.md):
  what RouterOS 7 reports, property by property, with source links.
- A saved console log from a physical CRS switch with 10G SFP+ optics
  (RouterOS 7.1.3, text output), found on the operator's machine.

## The question

After an upgrade, did the device reboot properly, and is its state back where
it was? Interfaces up again is the starting point. Which further readings are
worth adding, optical power included, without overcomplicating the check?

## What Networka reads today

| Path | Before the reboot | After the reboot |
|---|---|---|
| `nw firmware stage` / `apply` ([routeros_upgrade.py](../../src/network_toolkit/api/routeros_upgrade.py)) | Identity and serial, running release, installed packages, no pending package change, NPK size and SHA-256, clock offset, scheduler allowed | Same identity, a fresh boot, target release, every planned package enabled at that release, RouterBOOT version, then the operator's intent file |
| `nw run upgrade_state` then `nw diff --structured` ([upgrade-runbook.md](../../docs/upgrade-runbook.md)) | `/interface/print detail`, `/ip/vrf/print detail`, `/routing/table/print detail`, `/system/resource/print` | The same four queries; every changed field is shown |
| `nw firmware upgrade` ([firmware.py](../../src/network_toolkit/api/firmware.py)) | Runs three commands and discards the replies | Nothing |

The interface query returns `running`, `disabled`, `mtu`, `mac-address`,
`vrf`, `link-downs` and the last link up and down times. It does not return
speed, duplex, negotiation or anything about the SFP module.

Intent checks that already exist for RouterOS, each with an expected value:
`interface_up`, `bridge_port`, `bridge_ports`, `stp_bridge`, `stp_mode`,
`mlag`, `bond_members`, `lacp_member`, `lacp_actor`, `lacp_partner_system`,
`host_entry`, `ping`, `property`, `version`
([intent.md](../../docs/intent.md)).

## What others check

Every source checks interface state per port. Routing neighbour state is the
only other item all of them share. At least three independent sources also
check: no new crash files, error lines in the log, CPU and memory under a
limit, power supplies, fans and temperature, running release, LAG members,
speed and duplex, LLDP neighbours, and a ping.

How they judge:

- Cisco NX-OS GIR, Genie and most JSNAPy samples compare before with after
  and require equality on state fields. Genie excludes counters, error
  counts, uptime and the release from the comparison.
- Arista ANTA and pyATS health judge one reading after the reboot against an
  expected value or a limit (CPU below 75 or 90 percent, zero crash files,
  zero error counters).
- MikroTik's own upgrade page asks for three things after the reboot:
  `/system/package/print`, the log lines matching `install`, and a RouterBOOT
  upgrade.

Optical power is rare in upgrade checks. Cisco GIR, Genie's interface model
and Juniper's own upgrade procedure do not read it. Two sources do:

- ANTA `VerifyInterfacesOpticsReceivePower` fails a port whose Rx power is
  below the module's own low-alarm limit plus 2 dB. It reads Rx only.
- One JSNAPy sample requires the Rx low-alarm flag to be unchanged and the Rx
  power to stay within 1 percent of the reading before.

No manufacturer document found states a rule of the form "flag a change
larger than N dB". Cisco, Juniper, LibreNMS and Zabbix judge optics against
the limits stored in the module (SFF-8472, A2h bytes 0 to 39), which the
module's manufacturer sets per model.

## What RouterOS can report

`/interface/ethernet/monitor` returns, per port, in one reply:

| Property | Example from the physical switch | Stable across a reboot |
|---|---|---|
| `status` | `link-ok`, `no-link` | Yes |
| `rate`, `full-duplex`, `auto-negotiation` | `10Gbps`, `yes`, `done` | Yes |
| `sfp-module-present`, `sfp-rx-loss`, `sfp-tx-fault` | `yes`, `no`, `no` | Yes |
| `sfp-vendor-name`, `sfp-vendor-part-number`, `sfp-vendor-serial`, `sfp-wavelength` | `10G-SFP-300-CI`, `850nm` | Yes |
| `sfp-rx-power`, `sfp-tx-power` | `-2.185dBm`, `-1.313dBm` | Nearly; small analogue drift |
| `sfp-temperature`, `sfp-supply-voltage`, `sfp-tx-bias-current` | `51C`, `3.286V`, `6mA` | No; they vary |
| `eeprom-checksum`, `eeprom` | `good`, hex dump | Yes |

Facts that shape the options:

- An empty cage returns `sfp-module-present: no` and no power properties.
- RouterOS has no property for the module's alarm and warning limits. They
  are inside the `eeprom` hex dump. Decoding offset 0x80 of the dump from the
  physical switch gives Rx power limits of +5, -17, +3 and -15 dBm (high
  alarm, low alarm, high warning, low warning). The same decoding of
  MikroTik's documented example reproduces its printed live values.
- SFF-8472 requires an accuracy of only ±3 dB for the power readings. Two
  reads of the same port in the saved log gave the identical value.
- RouterOS changed its optics reading between releases: 7.12 "fixed missing
  rx-power monitor with certain modules (introduced in v7.10)" and "convert
  configuration to support new link modes for SFP and QSFP"; 7.15 "improved
  sfp-tx-power value monitoring". A reading can therefore move because of
  the new release, not the fibre.
- QSFP modules report one power value; per-lane values are not documented.

Other readings relevant after a reboot:

| Area | Query | What it shows | Caveat |
|---|---|---|---|
| Hardware health | `/system/health/print` | One row per sensor; states `ok`, `fail`, `not-present` for power supplies and fans, temperatures | Rows differ per board and were renamed in 7.5, 7.12, 7.13 and 7.17, so judge the state, not equality |
| Log since boot | `/log/print where topics~"critical\|error"` | Errors during and after boot | The default log is in memory and is lost at reboot, so everything in it is from this boot |
| Hardware offload | `/interface/bridge/port/print detail` | Read-only `hw-offload` per bridge port | Without it traffic is forwarded by the CPU while every port still shows up |
| Bonds and MLAG | `/interface/bonding/monitor-slaves`, `/interface/bridge/monitor` | LACP members and partner, MLAG state | Intent checks exist already |
| Neighbours | `/ip/neighbor/print detail` | Which device is on which port | Announcements come every 30 s, so read after a wait |
| Packages and RouterBOOT | `/system/package/print`, `/system/routerboard/print` | Release per package, `current-firmware` against `upgrade-firmware` | `apply` judges these already |

## What needs one physical switch to confirm

Confirmed on 5 December 2026 on a local CHR 7.25.2 container, read over its
console: `monitor [find] once as-value` returns one JSON array with one
object per port, holding `.id`, `name`, `status`, `rate` (a string such as
`10Gbps`), `full-duplex` (a Boolean) and `supported`. A disabled port returns
`status: no-link` without `rate` and `full-duplex`. The replies and the
`nw diff --structured` output are in `.scratch/port-monitor-20261205/`.

Confirmed on 5 December 2026, read-only through Networka, on three
CRS326-24G-2S+ management switches running RouterOS 7.24.7 (upgraded on
4 December). Replies are in `.scratch/port-monitor-20261205/hardware/`.

- One JSON array with 26 objects, one per port.
- Optical values arrive as integers, not strings: `sfp-rx-power: -3473`
  (thousandths of a dBm), `sfp-supply-voltage: 3287` (mV),
  `sfp-temperature: 51`, `sfp-tx-bias-current: 7`, `sfp-wavelength: 85000`.
- `sfp-module-present`, `sfp-rx-loss`, `sfp-tx-fault` and `full-duplex` are
  Booleans. `rate` and `auto-negotiation` are strings.
- A copper module (S-RJ01) and an empty cage return no optical keys.
- `eeprom` is part of the reply. On an optical module it changes between
  readings, because its second page holds the live values, so it must be
  excluded from the comparison.
- Two readings a few minutes apart: one switch had no power change, the other
  moved Rx by 42 and Tx by 68 thousandths of a dB. Voltage moved by 10 mV.
- With `eeprom`, temperature, voltage and bias current excluded, the first
  switch compares as unchanged and the second shows only the two power values.

Still unread: `/system/health` rows on these models, and a reading pair
across a real reboot. A fourth switch did not answer (SSH exit 255).

## Options

ICE = Impact × Confidence × Ease, each 1 to 10.

| Option | What is added | I | C | E | ICE |
|---|---|---|---|---|---|
| A. Ports, properly | Ethernet monitor per port: link, speed, duplex, negotiation, module present, Rx loss, Tx fault, module identity must equal the reading before. Rx and Tx power shown before and after, not judged. | 7 | 7 | 8 | 392 |
| B. A plus device health | Health states, error lines since boot, bridge-port hardware offload, bond and MLAG state, neighbours. | 8 | 6 | 6 | 288 |
| C. B plus judged optics | Rx and Tx power judged: change beyond a tolerance, and distance to the module's own low limit decoded from `eeprom`. | 8 | 4 | 3 | 96 |

- **A.** Impact 7: finds a port that is up at the wrong speed or with an
  unrecognised module, which up/down misses. Confidence 7: property names
  confirmed on a physical switch and in MikroTik's reference; the JSON shape
  for several ports is unconfirmed. Ease 8: one query and a runbook change,
  plus a way to keep the analogue values out of the list of state changes.
- **B.** Impact 8: covers the checks Cisco, Juniper and Arista share, and the
  CRS-specific offload risk. Confidence 6: names come from documentation;
  health rows differ per board and are unseen on our hardware. Ease 6: five
  more queries, and health and log lines need a rule other than equality.
- **C.** Impact 8: finds weak links, but a reboot does not change the fibre,
  so it adds little beyond B after an upgrade. Confidence 4: no published
  rule for a dB change, an unknown JSON form, and the limit decoding is our
  own derivation. Ease 3: needs numeric tolerance and hex decoding in code.

## Recommendation

Start with A, then add the items of B one at a time. Keep optical power as a
shown before-and-after value until readings from our own switches across a
real reboot tell us how much it normally moves.

The most useful optical check is before the upgrade, not after: a port whose
Rx power is close to its module's low limit is the one most likely not to
come back, and the operator wants to know that before the window opens.
