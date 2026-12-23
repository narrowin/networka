# Cisco CVD campus lab, tested with Networka

Status: built and measured on 2026-12-11, for the operator's review. The
lab repository has round 2 committed (`63cabfe`) and the review fixes after
it; nothing is pushed. The
lab is `cisco-iol-labs/tests/cvd/`; its README holds the results. Networka
N1 to N4 (`e8e9a95`, `b7c2bcd`, then the fix `474c138` and the docs commit
`811d180`) were local commits when this was written. [Status and findings](#status-and-findings) below
records what changed from this draft. The work order `plan.md`, the
iteration log `progress.md` and the four `research-*.md` files named below
are kept locally beside this spec and are not in git.

Update, 2026-12-23: N1 to N4 are on `origin/main` and were released in
Networka 0.9.0 on 2026-12-15, with the check names `gateway_group` and
`routing_neighbour`. Statements below that these commits are local, not
pushed or not on GitHub, and that the check names are provisional,
describe 2026-12-11.

## Problem Statement

The operator's Ansible collection `cisco-ios-intent` implements a Cisco
Validated Design (CVD) campus as the `ios-cvd` lab: one distribution switch
with the SVI gateways, one access switch, a two-member LACP trunk between
them, rapid-PVST with the root at distribution, and edge ports with BPDU
guard. That lab never passed forwarding: both LACP members stayed suspended
and inter-VLAN pings failed, on the old-iouyap image. No Cisco design in that
repository has gateway redundancy (HSRP or VRRP), routed uplinks with a
routing protocol beside the L2 access, or a measured failure of a
distribution switch, and Cisco publishes no acceptance suite to reuse.

Networka can check the layer 2 half of such a campus on IOL today (LACP,
VLANs, STP roles, MAC entries, pings, cable faults with measured outages,
log rules, path checks; the `campus` lab in `cisco-iol-labs` shows it). It
cannot state which distribution switch is the active gateway, whether OSPF
neighbours are up, or whether a port has its guard, and it cannot take a
`cisco_iol` switch through a power loss. The last blocks the fault Cisco
measures first: losing the active distribution switch.

## Solution

A second lab in `~/git/narrowin/cisco-iol-labs`, `tests/cvd/`, built the way
`tests/campus/` is (lab, intent, tests, runs, README), that follows the
operator's CVD where IOL allows and Cisco's traditional campus design
(Campus HA Design Guide, loop-free L2 access with an HSRP distribution pair)
where the operator's simplified distribution cannot run on IOL. One intent
file states the design's state; five lab tests measure the outages of
Cisco's own fault list, each with a limit calibrated on IOL and Cisco's
hardware target written beside it.

Networka gains four small, local additions, each only because a CVD check
cannot be expressed without it: guard fields on `bridge_port`, an HSRP
gateway check, an OSPF neighbour check, and power loss of a `cisco_iol`
switch.

```mermaid
flowchart TB
    srv1["srv1 10.77.100.10"] --- core1
    core1 ---|"routed /31, OSPF"| dist1
    core1 ---|"routed /31, OSPF"| dist2
    dist1 ---|"routed /31, OSPF"| dist2
    dist1 ===|"Po1, LACP, VLAN 10"| acc1
    dist2 ===|"Po1, LACP, VLAN 10"| acc1
    dist1 ===|"Po2, LACP, VLAN 20"| acc2
    dist2 ===|"Po2, LACP, VLAN 20"| acc2
    acc1 --- host1["host1 VLAN 10"]
    acc2 --- host2["host2 VLAN 20"]
```

`dist1` is STP root and HSRP active for VLAN 10, `dist2` for VLAN 20.
Each VLAN lives on one access switch, so no port blocks and both uplinks of
an access switch forward (the loop-free design); spanning tree stays on as
the failsafe.

## User Stories

1. As an operator, I want a lab built from the CVD my collection implements, so that a Networka run proves the design I deploy.
2. As an operator, I want every deviation from that CVD named with its reason, so that I know what the lab does not prove.
3. As an operator, I want one intent file that states the CVD state of every switch, so that one `nw intent run` answers "is the campus as designed".
4. As an operator, I want to check that each access uplink is a two-member LACP port-channel with the fast timeout, in sync on both ends.
5. As an operator, I want to check that each VLAN's STP root is the distribution switch that is its HSRP active gateway, so that root and gateway stay aligned as Cisco requires.
6. As an operator, I want to check which distribution switch is HSRP active and which is standby per VLAN, with the virtual address and priority.
7. As an operator, I want to check that OSPF is FULL on every routed uplink and on the link between the distribution switches.
8. As an operator, I want to check that edge ports have PortFast and BPDU guard, distribution downlinks root guard, and access uplinks loop guard.
9. As an operator, I want to check that each switch reaches the gateway address, the server and the collector from the right VRF and source.
10. As a lab author, I want a test that takes one member of an access uplink down and back, so that I see the port-channel absorb it.
11. As a lab author, I want a test that takes a whole access uplink down and back, so that I see the gateway move to the other distribution switch and return after the preempt delay.
12. As a lab author, I want a test that takes a distribution switch's core uplink down and back, so that I see OSPF reroute over the link between the distribution switches.
13. As a lab author, I want a test that powers off the active distribution switch and powers it on, so that I see the standby take over both gateway and root, and the returning switch take them back.
14. As a lab author, I want state checks inside each fault step, so that the test shows the gateway, root and OSPF state during the fault, not only the outage.
15. As a reader, I want each limit written with the IOL timer that sets it, the runs that measured it, and Cisco's hardware target beside it.
16. As a reader, I want saved runs and intent evidence that replay without IOL, as in the campus lab.
17. As a reader, I want the README to show the topology, addressing and design table on one page, so that I can follow the design without the Cisco PDFs.
18. As a maintainer, I want each Networka addition tested on recorded IOL replies and documented with its glossary term.

## Implementation Decisions

### Which CVD shape (operator review)

Two-way door: lab files only, nothing deployed outside the VM.

- **Problem:** the operator's CVD is simplified distribution (one logical distribution switch built from StackWise Virtual or VSS); IOL has neither, and one IOL switch cannot show a distribution fault.
- **Desired outcome:** a lab that is still the operator's CVD in every switch's configuration and also runs Cisco's measured fault list.
- **A, `ios-cvd` as it is** (one distribution, one access): I 4, only member faults are testable and there is no gateway redundancy; C 8, the shape is in the collection; E 9, two switches. ICE 288.
- **B, loop-free HSRP pair with a routed core** (Campus HA Design Guide fig. 58, the design Cisco measured): I 9, every fault in Cisco's table except a core switch loss; C 7, every feature was accepted and run on IOL-L2 17.18.2 in the `cvd-feat` probe, the combination was not; E 5, five switches and four Networka additions. ICE 315.
- **C, looped HSRP pair** (VLANs span both access switches): I 6, Cisco calls it suboptimal and the campus lab already shows the looped case; C 7; E 6. ICE 252.
- **Recommendation: B.** It keeps the operator's switch configuration (VLANs, native and parking VLAN, LACP uplinks, rapid-PVST, BPDU guard, SVI gateways at distribution) and adds only what IOL needs to stand in for the missing stack.

### Topology and addressing

- Lab name `cvd`, management `cvd-mgmt` `172.30.165.0/24` (162 `campus`, 160 `iol-probe`, 164 the destroyed `cvd-feat`; 30, 40 and 20 the old `ios-*` labs).
- Nodes: `core1`, `dist1`, `dist2`, `acc1`, `acc2` on `vrnetlab/cisco_iol:L2-17.18.02` (`type: l2`); `host1`, `host2`, `srv1` on the campus host image; the `syslog` collector from `tests/shared`.
- Addressing follows `ios-cvd`: VLAN 10 USERS `10.77.10.0/24` and VLAN 20 DEVICES `10.77.20.0/24`, gateway `.1` (HSRP virtual), `dist1` `.2`, `dist2` `.3`, hosts `.101`; native VLAN 998 UNUSED-NATIVE, parking VLAN 999 PARKING. Routed links `/31` from `10.77.255.0/24`, loopbacks `/32` from `10.77.254.0/24`, server LAN `10.77.100.0/24` on a `core1` routed port. Hosts route `10.77.0.0/16` through the gateway, as in `ios-cvd`.
- Cables: each access switch has a two-member LACP port-channel to each distribution switch (`acc1` Po1 to `dist1` and Po2 to `dist2`, the same on `acc2`), trunk allowed to its one VLAN, native 998, `switchport nonegotiate`; one routed cable from each distribution switch to `core1`; one routed cable `dist1`–`dist2`; one host cable per access switch on a PortFast edge port with BPDU guard; unused ports in VLAN 999 and shut down.

### Switch configuration (startup files only)

| Feature | Setting | Source |
| --- | --- | --- |
| VTP | `vtp mode off` as in `ios-cvd`; `transparent` if IOL ignores `vlan` lines under `off` (the campus lab needed `transparent` instead of server mode) | `ios-cvd` group_vars |
| STP | rapid-PVST; `dist1` priority 4096 for VLAN 10 and 8192 for VLAN 20, `dist2` the reverse; access switches 61440 | Campus HA guide (root aligned with HSRP active per VLAN); `ios-cvd` uses 4096/8192 |
| Edge ports | `spanning-tree portfast`, `spanning-tree bpduguard enable` | `ios-cvd`, L2-SD |
| Guards | loop guard on access uplinks; root guard on distribution downlinks was dropped (L0: it blocks the other distribution switch's VLAN in the loop-free design) | `ios-l2` (measured pass), Campus HA STP toolkit |
| LACP | `channel-group N mode active`, `lacp rate fast` | `ios-cvd`, `ios-l2` |
| HSRP | version 2, group = VLAN, priority 150 on the VLAN's root, `preempt delay minimum 60` from the measured IOL boot (1.5x, Cisco's rule), timers `msec 250 msec 800` (IOL accepts them) | Campus HA guide and recovery analysis |
| OSPF | process 1, area 0, `network point-to-point` on routed cables, hello 1 dead 3, `passive-interface default`, SVIs passive | Campus HA guide; `ios-cvd-fabric` (hello 1 dead 4) |
| UDLD | `udld port` (normal mode) on inter-switch cables; aggressive mode err-disabled a silent IOL cable 38 s after it went down (L3 `explore-1`), normal mode left one alone for 223 s (L4) | L2-SD sets aggressive; `cvd-feat` shows it Bidirectional |
| Logging | `logging trap debugging`, `logging origin-id hostname` to the collector | campus lab |

### Deviations from the operator's CVD

| Deviation | Reason |
| --- | --- |
| Two distribution switches with HSRPv2 instead of one logical switch | IOL has no StackWise Virtual or VSS; Cisco's traditional design is its stated alternative and the one its fault table measured |
| One LACP port-channel per distribution switch instead of one multichassis port-channel | Multichassis EtherChannel needs a stack |
| One VLAN per access switch instead of VLANs 10 and 20 both on `access1` | Loop-free design: no blocked port and no spanned VLAN between independent distribution switches |
| Access switches priority 61440 instead of 8192 | With two distribution switches the secondary root must be the other distribution switch |
| A routed core switch, `core1`, on IOL-L2 with routed ports | `ios-cvd` has no core; the IOL L3 image in the VM carries the old iouyap, which stops forwarding after a cable goes down; IOL-L2 ran routed ports and OSPF in `cvd-feat` |
| One core switch, not a pair | Keeps the lab at five switches; a core switch loss is out of scope |
| HSRP preempt delay shorter than 180 s | Cisco sets it to 1.5x the boot time; IOL boots faster than a Catalyst |
| No storm control | IOL-L2 rejects every `storm-control` line |
| No DHCP snooping, DAI, IP source guard or port security | Not in `ios-cvd`; in `ios-l2` DHCP snooping and DAI failed on IOL; hosts use static addresses as in `ios-cvd` |
| No BFD, no `carrier-delay` | Not verified on IOL-L2; IOL sees a lost carrier 3.85 to 4.85 s late, so protocol timers set every outage |
| Limits from IOL runs, not Cisco's sub-second targets | IOL emulates no hardware carrier loss; Cisco's number is written beside each limit |

### Intent file

One file, `tests/cvd/intent/cvd.yaml`, on the five switches:

- `version` 17.18.2 on each switch;
- `bond_members`, `lacp_member`, `lacp_actor` (fast timeout), `lacp_partner_system` on every uplink port-channel;
- `vlan_membership`: VLAN 10 tagged on `acc1`'s and the distribution switches' VLAN 10 port-channels, absent on the VLAN 20 ones, and the reverse; untagged on the host ports;
- `stp_mode` `rstp`; `stp_bridge` root per VLAN on the aligned distribution switch; `bridge_port` roles (root, designated, edge) and the guard fields;
- `host_entry` for each host's MAC address on its access port and the distribution downlink;
- `ping` from each switch to the gateway address, `srv1` and the collector (`vrf clab-mgmt`);
- the HSRP check per SVI and group, and the OSPF neighbour check per routed cable;
- `interface_up` on routed cables and port-channels.

### Lab tests

`lab.yaml` has three stream pairs, all IPv4 pings every 100 ms:
`host1`↔`host2` (inter-VLAN), `host1`↔`srv1` and `host2`↔`srv1`
(north-south), plus `host1` to the VLAN 10 gateway address. Its state checks
are the intent file's LACP, STP-root, HSRP and OSPF items.

| Test | Fault | Expected | IOL timer that sets the outage | Cisco target (hardware) |
| --- | --- | --- | --- | --- |
| `baseline` | none, 10 s | no lost ping | – | – |
| `uplink-member-loss` | one member of `acc1` Po1 to `dist1` down and back | Po1 keeps one member; gateway stays on `dist1` | LACP fast timeout, 3 s (campus measured 2.1 to 2.6 s) | sub-second |
| `access-uplink-loss` | both members of `acc1` Po1, one step each, then back | `dist1` Vlan10 goes down, `dist2` HSRP active for VLAN 10 and root; back after the preempt delay | LACP 3 s, then HSRP takeover | 900 ms up, 1650 ms down; restore 0 to 180 ms |
| `core-uplink-loss` | `dist1`–`core1` cable down and back | OSPF reroutes `dist1` over `dist2`; gateways do not move | OSPF dead 3 s | 200 ms |
| `dist-switch-loss` | power loss of `dist1`, then power on | `dist2` active and root for both VLANs; `dist1` takes both back after the preempt delay | HSRP hold, LACP 3 s, OSPF dead 3 s | 800 ms up, 200 ms down; restore up to 6 s |

Log rules per test: `%HSRP-5-STATECHANGE` only on the distribution switch
expected to change, `%OSPF-5-ADJCHG` only on the faulted cable's ends, no
line protocol change on switches outside the fault. Limits come from two
calibration runs each and give their reason, as the campus tests do.

### Networka additions (local until the operator approves)

Smallest first; each only where the intent file or a test needs it.

| Addition | Size | Why the CVD needs it | Reader |
| --- | --- | --- | --- |
| Guard fields on `bridge_port`: `bpdu_guard`, `root_guard`, `loop_guard` | S | Guards are CVD configuration with no other state check | the existing `show spanning-tree vlan <n> detail` template, which already accepts the lines |
| HSRP gateway check, proposed `gateway_group` (params `interface`, `group`; fields `state` `active`/`standby`/`other`, `address`, `priority`) | M | "which switch is the gateway" has no other check | `show standby <interface> <group>`, ntc `show_standby` if the template evaluation's rule finds it good, with a guard that the reply names the interface and group |
| OSPF neighbour check, proposed `routing_neighbour` (params `protocol: ospf`, `neighbour`; fields `up`, `state`, `interface`) | M | OSPF adjacency on routed uplinks has no other check | `show ip ospf neighbor`, ntc `show_ip_ospf_neighbor` (correct on the `cvd-feat` replies); absence proven by the OSPF process line |
| Power loss of `cisco_iol` | M | the distribution switch loss | `containerlab stop/start --node`; `cisco_iol` accepted as powered node and as neighbour; uptime from `show version` |

The check names and the power-loss fresh-boot rule are the operator's
decision (GLOSSARY has no term; IOS uptime has minute resolution). The work
builds them under the proposed names and the rule "uptime after the power
loss, rounded up to the minute, is at most the time since power on",
recorded here and in ADR 0011's amendment, so that a rename or another rule
costs one commit.

Not added (YAGNI): `route`, `ip_interface`, `err_disabled`, reboot of
`cisco_iol`, a configuration-line check, an ARP check.

## Testing Decisions

- Networka additions: per-check cases on recorded IOL-L2 17.18.2 replies in `tests/ios_replies.py` and `tests/test_platforms_cisco_iosxe.py`, with the four ERROR replies ADR 0031 asks for (empty, `% Invalid input`, cut short, another command's reply). Power loss: the existing `lab_power` tests, extended for the `cisco_iol` kind and neighbour. No new harness.
- Live proof: each lab test runs twice to calibrate and twice live on one deployment in `debian-clab`, every run replays to the same verdict with byte-equal `result.json` and `report.md`; the intent run replays to the same table.
- Checks from CLAUDE.md (ruff, format, mypy, pytest, `git diff --check`) and `networka-verify` before each Networka commit.

## Out of Scope

- Core switch loss, a core pair, routed access, StackWise Virtual, SSO and NSF.
- BPDU guard, port-security and loop-guard faults (each needs a host or a one-way link to misbehave, which no `nw test` action does).
- DHCP, DHCP snooping, DAI, storm control, QoS, voice, multicast, wireless, IPv6.
- Reboot of `cisco_iol` (power loss covers the switch loss).
- Pushing Networka, publishing `cisco-iol-labs`, pushing images, a release.

## Further Notes

### Research used

- `research-design.md`: `ios-cvd` is the operator's CVD (L2-SD, CiscoDevNet templates `55894ce`); its VLANs, native and parking VLAN, LACP uplink, STP priorities and BPDU guard are kept; `ios-l2` supplies the guards and `lacp rate fast`; no repository design has HSRP, a pair or a routed uplink.
- `research-iol-features.md`: IOL-L2 17.18.2 runs SVIs, routed ports, OSPF, HSRPv2 with preempt, rapid-PVST root and secondary, BPDU, root and loop guard, UDLD aggressive and LACP fast; it rejects storm control; HSRP needs about a minute after boot; the IOL L3 image is not iouyap-fixed; ntc reads `show standby` and `show ip ospf neighbor` correctly.
- `research-networka-gaps.md`: the four additions above are its items 1, 2, 3 and 6; its items 4, 5, 7 to 10 are not taken.
- `research-cvd-practice.md`: the fault list, Cisco's targets, the timers, the root and HSRP alignment, and the rule to calibrate limits on IOL with Cisco's numbers beside them.

### Open questions, answered by the first deploy (plan step L0)

- Does IOL-L2 accept `standby timers msec 250 msec 800`?
- Does `vtp mode off` keep the `vlan` lines of the startup file?
- How long from container start to HSRP active and OSPF FULL (sets the preempt delay and `recovery_deadline_s`)?
- Does `containerlab stop` and `start --node` of a `cisco_iol` switch restore its cables and startup configuration with the iouyap-go image?
- Does IOS print nothing for a guard that is off in `show spanning-tree vlan <n> detail`?

## Status and findings

Built and measured on 2026-12-11 in OrbStack VM `debian-clab`, IOL-L2 17.18.2,
image ID `sha256:12829819c5f9…`, containerlab `b58232c`. Details and every
figure with its run folder: `cisco-iol-labs/tests/cvd/README.md`;
the iteration log: `progress.md`.

### What was built

- The lab: shape B as specified, five switches, three hosts and a collector.
- The intent file: 132 items, all pass on Networka `811d180`. Its saved run
  replays to the same table on macOS.
- Five tests with limits from IOL timers and Cisco's figures beside them.
- 37 saved runs, all replaying to their saved verdict with byte-equal files
  on macOS with `811d180` (explore-1's four added afterwards). The 20 first-round runs, explore-1
  included, also replay with the pinned `ffa5e7c`; the second-round runs, the intent evidence and
  `nw test check` need `811d180`, which is not on GitHub (its `main` is `ffa5e7c`). With `ffa5e7c`
  they exit 2 because the test file or intent file does not load.
- Networka N1 to N4 as local commits; the check names stay provisional.

### Results

- `baseline`, `uplink-member-loss` and `core-uplink-loss` passed both live
  runs (live-3, live-4). `uplink-member-loss` failed 2 of its 7 runs from
  calibration-1 on (calibration-2, calibration-3) on duplicated pings;
  explore-1 failed on `dist2`'s HSRP change.
- `access-uplink-loss` failed all 7 runs (calibration-1 to calibration-3,
  live-1 to live-4) and
  `dist-switch-loss` every run (calibration-4, calibration-5, live-5,
  live-6). Both failed only on duplicated pings when `dist1`'s
  `Port-channel1` was back (explore-1 and live-4-stall aside). Every outage, state check, path check and log
  rule passed. "What done looks like" asked for two live passes per test;
  these two tests cannot pass on IOL-L2 17.18.2.
- The `core-uplink-loss` limit moved from 3 s to 3.3 s, worked out from the
  OSPF timers, after live-1 measured 2.95 s.

### Decisions changed from the draft (defaults for the operator's review)

- Root guard on the distribution downlinks: removed (L0, measured block).
- UDLD: normal mode instead of aggressive (L4, ICE 576 against 240 and 180).
- Stand-in for SVI autostate: none possible. IOL-L2 17.18.2 rejects `track`
  (L3) and EEM (L4, all 24 applet lines `% Invalid input`).
- `access-uplink-loss` expects `dist1` to stay HSRP active during the loss
  (IOL has no autostate), and no preempt delay applies when the cables return.
- HSRP preempt delay 60 s (1.5 times the 28 s from power on to OSPF FULL in
  `dist-switch-loss`, 42 s, rounded up).

### Findings on IOL-L2 17.18.2

- Every port-channel must come before its members in the startup file, or
  the members stay suspended (`%ETC-5-CANNOT_BUNDLE2`). This is very likely
  why `ios-cvd` never bundled.
- No carrier loss: protocol timers set every outage. A single member loss
  makes `dist2` VLAN 10 active for about 2 s; no ping came twice while it
  was.
- No SVI autostate, no `track`, no EEM. `dist1` stays active with no
  VLAN 10 port (state checks show it), but that is not what makes most
  duplicates.
- IOL-L2 routes a flooded frame on every switch whose VLAN interface
  receives it, whatever the destination MAC address (captures and a
  fault-free ping, `tests/cvd/evidence/flooded-unicast-routed.log`). That
  fits all 107 duplicates from calibration-1 on, live-4-stall aside
  (requests 259 and 260 reached host2 from both switches in calibration-3
  `access-uplink-loss`). Timed in the switches' own timestamps: `dist2`'s
  clock is not ahead of the hosts' and lags by at most 0.03 to 0.16 s per
  run (the collector lags about 1 s): all 22 of `uplink-member-loss` came 1.7 to 3.9 s after
  `dist2` left active, after `acc1`'s loop guard blocked and unblocked
  `Port-channel1`; 27 of the 49 of `access-uplink-loss` came 0.15 to
  2.83 s after `dist2` left active; all 36 of `dist-switch-loss` came
  with `dist2` the only active gateway. Only the other 22 of
  `access-uplink-loss`, 0.01 to 0.16 s before `dist2` left active, came
  while both gateways were active; the clock lag cannot move them after. The first round's double-active
  explanation is corrected.
- A lab machine stall broke one run (`live-4-stall`): it failed three log
  rules and its validity checks, so it does not count. Networka caught it.

### Open for the operator

- The CVD shape B and the IOL fresh-boot rule.
- Done (2026-12-15): the check names `gateway_group` and
  `routing_neighbour` shipped in Networka 0.9.0, which contains `811d180`,
  so `uv.lock` can pin it.
- Withdrawn (2026-12-11): raising the HSRP hold time. It would end
  `dist2`'s brief takeover but not the `uplink-member-loss` duplicates,
  which came after that takeover.
- Decided (operator, 2026-12-11, plan A of the `nw test`/`nw intent`
  review): `routing_neighbour` accepts `expected: null`, which passes when
  the switch does not list the neighbour while OSPF runs. An empty
  neighbour table still gives `error`, so null passes only while the switch
  lists another neighbour. Before, the tests checked the way around the
  fault and used log rules instead.
- Decided (operator, 2026-12-11, A2): a step may state duplicate limits
  under `max_duplicates` (glossary: duplicate limit, ADR 0032); a stream
  the step does not name allows none. Judged again with a limit of 3 on
  the steps where IOL-L2 duplicates, 10 of the 12 failing runs of
  `access-uplink-loss` and `dist-switch-loss` pass; the CVD test files
  can use it once `uv.lock` pins a Networka that has it.
- Decided (operator, 2026-12-11, plan A): `report.md` shows the duplicate
  count of a stream that has duplicates; before, a step that failed on
  duplicates showed `fail` with 0 lost and the count only in `result.json`.
- Done (2026-12-15): Networka 0.9.0 is published and contains `811d180`.
  Still open: pin it in the lab repository's `uv.lock`, so a fresh clone
  can check and replay the second-round runs.
