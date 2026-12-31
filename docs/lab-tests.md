# Lab tests

Use a lab test to find out whether traffic survives a cable cut, a reboot or a power loss, and for how long it stops. `nw test run` checks a containerlab lab before, during, and after the actions of a test. It measures IPv4 ping streams and TCP and UDP transport streams, and checks switch logs against the test’s log rules. `nw test replay` judges the saved evidence again without the lab.

## Run and replay

Start the lab using its own startup instructions. Run `nw test run` as root on the lab machine, the Linux machine that runs the lab's containers. The lab machine needs `containerlab` 0.75 or newer, `ip`, `nsenter`, `tcpdump`, `tshark` 4.4 or newer, and `ping` from iputils for explicit ICMP identifiers; `nw test run` and `nw test replay` stop at once with an older `tshark`, which cannot read the ping payloads. Impairments and other traffic faults also need `tc` from iproute2 in root’s `PATH`, commonly under `/usr/sbin`. The MikroTik labs also need a containerlab build with the `mikrotik_chr` kind, as their repository's [Containerlab version](https://github.com/narrowin/mikrotik-mlag-testsuite#containerlab-version) describes. Pass the directory containing the generated `topology-data.json` to `--lab`. All nodes must be running, and the Networka inventory must supply SSH access for state checks, switch recovery, and log markers. An inventory device named after a lab node can omit its `host` field to use the node's management address.

Start the [Small lab](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/main/tests/small/README.md) with the `start.sh` command of the lab repository's [Run a lab](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/main/docs/tests/README.md#run-a-lab) section, which also runs the same tests with the `nw` its `uv.lock` pins. With an installed `nw`, run these commands from the lab repository root. If `sudo` does not find `nw`, write `sudo "$(command -v nw)"` instead of `sudo nw`. For a reboot run, change the first line to `test_name=switch-reboot`.

```sh
test_name=bond-member-loss
out=$(mktemp -d)
sudo nw test run "tests/small/tests/$test_name.yaml" \
  --lab tests/small/lab/clab-small-mlag --config tests/small/lab/devices.yml --save "$out"
sudo nw test replay "$out/$test_name"
```

Use `nw test check` to validate test files before deploying a lab. It loads each test and its lab file, resolves every state-check item against inventory, and validates the fields and values against the selected platform. It checks the lab's starting and final state items as well as items in steps. An invalid file produces a diagnostic on stderr and exit 1. All valid files give exit 0. `nw test run` performs this validation for all supplied files before starting the first test. Only a live run resolves deployed nodes and cables and measures device state and traffic.

```sh
nw test check tests/small/tests/*.yaml --config tests/small/lab/devices.yml
```

Use [`nw test schema`](reference/cli.md#nw-test-schema) to export editor schemas for lab and test files. [YAML editor associations and validation limits](intent.md#complete-yaml-in-an-editor)

Each input test gets a directory named after its filename without the extension under `--save`. An existing nonempty evidence directory is refused. Pass multiple test files to run them in order. Use `--interactive-auth` to prompt for SSH credentials. Replay needs `tshark` 4.4 or newer and permission to read the evidence. [CLI reference](reference/cli.md#nw-test) · [Measured Small lab runs](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/main/docs/walkthrough-networka-tests.md)

## Files that define a test

A lab file holds its stream directions, state checks, optional switch log and optional start deadline. A point is a containerlab node and its interface, written `node:interface`.

| Lab field | Meaning |
| --- | --- |
| `streams` | Each entry gives a unique `name`, a `from` point and a `to` point. Pings target the destination interface's IPv4 address. A `to` written as an IPv4 address, such as a VRRP address on a router, is the fixed ping target and has no capture point. File order assigns the ICMP identifiers. |
| `transport_streams` | Optional continuous TCP and UDP traffic between Linux lab points. [Continuous TCP and UDP](#continuous-tcp-and-udp) |
| `frame_rate` | Optional frame-rate checks: the most frames of one EtherType that a cable may carry, judged in every test of the lab. [Frame-rate check](#frame-rate-check) |
| `state` | Each entry is a state check with a `name`, optional `source` and device `checks`. [Intent check format](intent.md) |
| `switch_log` | The file the collector writes, relative to the deployed lab directory. Each line starts with an RFC 3339 receive timestamp and the switch name, followed by the message. Required for log rules. The collector config in [`rsyslog.conf`](examples/lab/rsyslog.conf) writes that format; mount it as `/etc/rsyslog.conf` of an `rsyslog/rsyslog` node, bind the lab's `switch_log` directory to `/logs`, and point each switch's remote logging at that node on UDP port 514. |
| `start_deadline_s` | The start deadline: the longest time in seconds that `nw test run` retries every lab state check, 5 s apart, before the test starts. Set it for a freshly deployed lab whose bonds and protocols are still forming. A lab that misses it gives `fail` when the devices answered every check of the last finished try and each check that did not pass shows another value than expected, and `error` otherwise ([ADR 0028](adr/0028-a-missed-start-deadline-fails-when-the-devices-showed-a-wrong-state.md)). Without it the starting state check runs once. |

A test file gives its `name`, `purpose`, `lab` file path relative to the test and ordered `steps`. It may include a `source` and whole-test `log` rules.

| Step field | Meaning |
| --- | --- |
| `name`, `expected` | Step title and expected behaviour. |
| `cable`, `state` | For a cable change, supply one point and its required state, `down` or `up`. |
| `action` | One of the typed actions below. |
| `recovery_deadline_s` | The recovery deadline: a positive number of seconds for every state check to pass again after a reboot, the end of a power loss or a guest resume. Optional when clearing a traffic fault. |
| `hold_s` | The hold: seconds to keep measuring after the action and, when the action needs them, after the state checks pass again. |
| `check_state` | Named state checks read after the hold. A RouterOS bridge check can [compare with the test start](#watch-bridge-state-during-a-fault). |
| `watch_state` | Check [bridge state](#watch-bridge-state-during-a-fault) or [the active gateway](#watch-the-active-gateway) during this action and hold. Put the group at test level to cover every step. |
| `max_outage_s` | The longest allowed outage in seconds. Give a nonnegative limit for every entry in `streams` and in `transport_streams`. |
| `max_rejoin_outage_s` | Optional additional ping outage limits for [rejoin after a reboot](#measure-failover-and-rejoin-during-a-reboot). |
| `outage_after_cable_up` | Optional list of ping streams whose outage limit starts at confirmed carrier up after a [deliberate interruption](#measure-ping-recovery-after-a-cable-comes-back). |
| `control` | Optional [control stream](#check-a-ping-outage-with-a-control-stream) for this step. Name one ping stream that the action should leave unaffected. |
| `max_duplicates` | Optional duplicate limits: the most duplicated pings a named stream, or duplicated datagrams a named UDP transport stream, may have in this step, such as `{host1-to-host2: 3}`. A stream not named allows none. Give the reason in a comment, as for a limit ([ADR 0032](adr/0032-a-step-may-state-a-duplicate-limit-and-without-one-a-duplicated-ping-fails.md)). |
| `log` | Optional step-specific log rules. |
| `frame_counts` | Optional on an observe step. [Count frames by source MAC or EtherType](#count-frames-during-one-step) and check a minimum or maximum. |
| `distribution` | Optional on an `observe: true` step: a distribution check of how the members of a bond carry UDP flows. [Distribution check](#distribution-check) |
| `path` | Optional on an `observe: true` step: a path check of the points that the pings of named streams cross. [Path check](#path-check) |
| `mtu` | Optional on an `observe: true` step: an MTU check of how the path treats packets larger than its MTU. [MTU check](#mtu-check) |

If the final state requires a cable to be up, add an explicit `up` step to measure the cable coming back before the final state check. The Small lab's [cable YAML](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/main/tests/small/tests/bond-member-loss.yaml) and [reboot YAML](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/main/tests/small/tests/switch-reboot.yaml) show complete steps and explain the holds and limits.

### Check a ping outage with a control stream

If a lab host stalls, both the path under test and an unaffected path can lose pings. To distinguish this from an outage on the path under test, choose an existing ping stream that avoids the fault. Check the path in the lab before choosing it. Networka checks the stream name and the measurements, but cannot infer whether the path is independent.

In the Small lab’s [cable-delay test](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/c0c909ccd5c7df70abeec62daa216736e91c90cd/tests/small/tests/cable-delay.yaml), the first step delays traffic leaving `host1:eth2`. The stream from host2 to host3 avoids that cable. Add `control` beside `hold_s` in that step and keep all three limits.

```yaml
control: host2-to-host3
max_outage_s:
  host1-to-host2: 0
  host2-to-host3: 0
  host1-to-host3: 0
```

With the zero limit here, the control must deliver every ping on time. If it does, Networka judges the other two outages against their limits. If it exceeds its limit, the bounds straddle the limit or its evidence is missing or unreliable, all three outage measurements give ERROR. The report names the control and the reason. Counts and bounds remain available for diagnosis. The [results summary](#results-summary) excludes the control itself and any outages it could not validate.

The control applies only to ping outages in this step. A duplicate above its limit, a failed state check or a failed transport stream can still give FAIL. Each step can name one control and must have at least one other ping stream when it does. Steps without `control` keep their existing behaviour. See [ADR 0034](adr/0034-a-control-stream-validates-ping-outages-in-one-step.md).

### Measure ping recovery after a cable comes back

When a test deliberately removes the last cable carrying a stream, set `outage_after_cable_up` on the step that brings that cable back. The previous step must take down the same cable. Name the ping streams that have no path while the cable is down. Keep a limit for every stream in both steps.

```yaml
steps:
  - name: Take down the last uplink cable
    cable: access-switch:eth2
    state: down
    hold_s: 6
    max_outage_s: {host1-to-host2: 0}
    expected: The last cable is down and the interrupted stream loses its path.
  - name: Bring back the first uplink cable
    cable: access-switch:eth2
    state: up
    hold_s: 8
    outage_after_cable_up: [host1-to-host2]
    # The stream has 4 seconds to recover from confirmed carrier up.
    max_outage_s: {host1-to-host2: 4}
    expected: The stream recovers on this cable and stays reachable.
```

For the listed streams, the down step's outage limit applies to pings sent before the down action. An outage above that limit gives FAIL. When the measurement is sound and no limit is exceeded, the stream gets no verdict in the down step: its row says “deliberate interruption”, counts the pings lost with carrier down and names the up step that judges the recovery. On the up step, the limit applies from confirmed carrier up and covers both initial recovery and any later outage during the step. The recovery interval runs from confirmed carrier up to the last lost ping for its lower bound and to the first delivered ping's request for its upper bound. An immediate delivery gives a lower bound of zero.

The report gives the interval from confirmed carrier down to the start of the up action, and it counts pings sent and delivered during that interval. Missing carrier confirmation, no captured pings during the confirmed interruption, delivery during that interval or unsound measurements give ERROR for the affected streams. Duplicate limits still apply. Replay uses the saved cable events and captures.

In Networka 0.11.0, a deliberate interruption row in `result.json` has `verdict: null`, null outage bounds and the recovery step in `recovery_step`. Allow for the nulls when reading results. Replay affected runs saved with 0.10.2 or 0.10.3 with the version that recorded them.

### Measure failover and rejoin during a reboot

Add `max_rejoin_outage_s` to a reboot step with `cables: down` to catch a shorter outage when the rebooted switch rejoins the lab. Map one or more ping streams to their rejoin limits in seconds. Keep `max_outage_s` for the whole step.

```yaml
- name: Reboot the secondary switch
  action: {reboot: switch-a2, cables: down}
  recovery_deadline_s: 60
  hold_s: 15
  max_outage_s: {host1-to-host2: 5}
  # Allow up to 1 second for traffic to settle when the switch rejoins.
  max_rejoin_outage_s: {host1-to-host2: 1}
  expected: The surviving switch carries traffic during reboot, and the pair resumes forwarding.
```

The report and `result.json` give each named stream's lost pings and longest outage separately for failover, from reboot dispatch to confirmed carrier up on the last cable, and for rejoin, from that confirmation to the end of the step. An outage spanning the boundary contributes only its portion on each side. The rejoin verdict uses the same ping bounds as the full step, including zero lost pings for a 0 s limit. Missing or unreliable carrier timing or ping evidence gives ERROR. Replay uses the saved cable confirmations and captures.

### Continuous TCP and UDP

A ping shows that a path forwards. A transport stream shows what an application on that path sees. Add `transport_streams` to the lab file to send numbered TCP records and UDP datagrams in both directions through every step. Both ends must be named IPv4 points on hosts. A worker process at each end sends and receives the records and datagrams while the test takes its actions. Transport streams need a Networka newer than 0.9.0. To run transport streams alone, set `streams: []` in the lab file. Ping streams can run alongside them.

```yaml
transport_streams:
  - name: meter-tcp
    protocol: tcp
    from: client:eth1
    to: meter:eth1
    from_port: 41061
    to_port: 41000
  - name: meter-udp
    protocol: udp
    from: client:eth1
    to: meter:eth1
    from_port: 41061
    to_port: 41000
```

Each step of the test file gives every transport stream a limit under `max_outage_s`, beside the limits of the ping streams. One limit covers both directions of the transport stream.

```yaml
steps:
  - name: Take the active uplink down
    expected: Traffic recovers on the standby uplink.
    cable: hub-a:eth2
    state: down
    hold_s: 8
    max_outage_s:
      client-to-meter: 0.99
      meter-to-client: 0.99
      meter-udp: 0.99
      # TCP delivers again at its first retransmission after the path returns.
      meter-tcp: 1.9
```

Both ends send one record or datagram every `interval_ms` on a fixed schedule and stamp it before the write. A sender that falls behind skips the slots it missed. A record or datagram is delivered in time when the receiving application reads it within `arrival_ms` of that stamp. An outage is a run of consecutive records or datagrams that were not delivered in time. It is judged against the limit [as a ping outage is](#verdict). The quiet window and the closing window allow none.

TCP uses one connected socket for both directions, from before the quiet window to the end of measurement. The receiving application verifies the identity, order and payload of each record. A reset or early close of the original socket fails the step in which it happens. TCP loses no record. It delivers the record late, and a record read after its arrival deadline is a late record.

A TCP outage outlasts the fault behind it. TCP sends an unacknowledged record again at intervals that double, and the queued records arrive only when one retransmission gets through. In the Hub C run of the four-hub lab on 24 December 2026, on MikroTik CHR 7.25.3, the power-off that cost `s2-acme-udp` 0.45 to 0.80 s cost `s2-acme-tcp`, on the same path, 1.56 to 1.74 s. The power-on that cost `s2-acme-udp` 11.4 to 11.6 s cost `s2-acme-tcp` 13.8 to 18.9 s. Give a TCP transport stream a limit with room for the next retransmission.

UDP sends numbered datagrams in both directions without a connection handshake. A datagram that misses its arrival deadline counts as lost. A datagram that the sending host refuses, because its interface is down or it has no route, counts as lost too, and the report gives the number and the reason. A duplicated datagram fails the step unless `max_duplicates` allows it.

The default interval is 50 ms. Set `interval_ms` from 20 to 1000 ms. The default size is 1024 bytes for TCP and 256 bytes for UDP, including the record header. Set `size` from 24 to 1200 bytes. The default arrival deadline is 500 ms, the reply deadline of a ping. Set `arrival_ms` from 1 to 5000 ms. Set the source and destination ports explicitly from 1024 to 65535. A lab file takes up to 16 transport streams. Use a fresh source port for back-to-back TCP tests if the previous connection still occupies the tuple.

The run saves numbered worker records under `transport/`. The outage verdict of a transport stream comes from these records. `nw test replay` judges the records again with the saved times of the quiet window and the steps. Use a [transport path check](#transport-path-check) to prove where TCP or UDP crossed the lab.

The report has one table for each direction of a transport stream: `forward` is `from` to `to`, and `reverse` is the way back. In the same Hub C run, `s2-acme-udp` forward stayed within its limit when the hub lost power and exceeded it when the hub returned:

| Step | Limit | Sent | Delivered | Measured | Verdict |
| --- | --- | --- | --- | --- | --- |
| Power off Hub C | 0.99 s | 314 | 299 | 15 datagrams lost at one every 50 ms, an outage of 0.701 to 0.8 s, within 0.99 s · 0 late, 0 duplicated, 0 reordered | pass |
| Restore power to Hub C | 0.99 s | 1221 | 990 | 229 datagrams lost at one every 50 ms and a worker ran late, an outage of 11.504 to 11.6 s, above 0.99 s · 0 late, 0 duplicated, 0 reordered · 2 unobserved | fail |

`Delivered` counts what was delivered in time. `Measured` gives the late records or lost datagrams of all the outages that overlap the step, then the largest lower and upper bound among those outages, so the number can be more than the outage beside it holds. A cause that it names, such as `sending paused` or `a worker ran late`, can belong to any of those outages. A UDP row ends with the datagrams that arrived late, which are among the lost ones, and those duplicated or reordered.

Evidence that cannot decide gives ERROR, such as a sender that paused, a late record in the quiet window, a run that stopped early or missing worker records. A worker stops by itself after one hour, so a test with transport streams has to end within the hour. [Transport stream verdicts](reference/transport-stream-verdicts.md) gives every rule, and how an outage gets its lower and upper bound.

### Variables

A test file or lab file can take a value from the environment, as a containerlab topology file does. `${NAME}` becomes the value of the environment variable `NAME`, and `${NAME:-default}` becomes `default` when `NAME` is unset or empty. Other `$` text stays as written. An unset variable without a default stops `nw test check` and `nw test run` with an error that names the variable, the file and the line. Networka replaces the text before it reads the YAML, so quote a value that YAML would otherwise read as a number, such as `expected: "${ROUTEROS_VERSION}"` for a version like `7.21`.

```yaml
state:
  - name: Both switches run the campaign RouterOS version.
    checks:
      - device: switch1
        check: version
        expected: "${CHR_VERSION}"
```

`sudo` drops most of the caller's environment, so pass the variable through it, for example `sudo env CHR_VERSION="$CHR_VERSION" nw test run ...`. A run saves both files with the values filled in, so `nw test replay` and `nw test summary` read the saved files as they are and need no variable.

### Typed actions

Use one action per step. A traffic fault or other change that a later step must end needs that step within the same test. One power loss can be active at a time, and `power_on` must name the same node, list or group as its `power_off`.

A power loss stops every named switch, RouterOS CHR, Cumulus VX or Cisco IOL, with `containerlab stop --name LAB --node NODE` and starts it with `containerlab start --name LAB --node NODE`. Containerlab parks the switch's data interfaces admin down, so every neighbour loses carrier, and the switch boots fresh on start. A RouterOS guest ignores carrier on its container interface, so Networka also sets the guest NIC of each RouterOS neighbour that faces a powered node through that neighbour's QEMU monitor. Keep capture points off the powered switches. A queue or filter on a powered switch's interfaces is lost when containerlab parks them.

A `cisco_iol` switch needs a `cisco_iosxe` inventory entry and can also be the neighbour of a powered node. It keeps its startup configuration, including what `write memory` saved, because containerlab starts the same container again. Networka proves its fresh boot from the `uptime is` line of `show version`, which IOS gives in whole minutes, cut down: a reply of N minutes means less than N + 1 minutes, so the boot is proven once N + 1 minutes fit within the time since `power_on` started. IOS starts counting about 15 s after containerlab starts the switch, so the proof comes about 60 s after `power_on` at the earliest; give `recovery_deadline_s` room for it. In a lab of two IOL-L2 17.18.2 switches the switch's cables had carrier again 1.0 to 1.1 s after `power_on` started, its SSH greeting returned after 23.3 s, a Linux bond to it bundled after 19.6 s, and the uptime proof and every state check passed after 64 s. A switch whose uptime is 0 minutes when the power loss starts gives `error`, as no lower uptime can follow.

| Keys inside `action` | Effect and evidence |
| --- | --- |
| `observe: true` | Measure traffic and any step checks in the current state. |
| `reboot: switch1` | Request a RouterOS reboot over SSH, verify a fresh boot and wait for every lab state check to pass. The switch's cables keep carrier, as a CHR's do. |
| `reboot: switch1` with `cables: down` | Reboot with carrier loss, in the order of a switch on hardware: the switch shuts down with its cables up, every data cable of the switch goes down at once when its QEMU guest resets, and each cable comes back when the booted RouterOS starts that port. Then verify a fresh boot and wait for every lab state check to pass. Networka reads both moments from the switch's QEMU monitor; [What the run measures](#what-the-run-measures) says how, and what the step does not show. |
| `power_off: switch1`, then `power_on: switch1` | Stop the named switch with containerlab and start it on `power_on`. Verify a fresh boot and wait for every lab state check to pass. |
| `power_off: [switch1, switch2, client1]`, then `power_on` with the same list | Power off several nodes in one step, such as a whole site. The value can also name an inventory group that is not a lab node. Containerlab stops the switches, and Networka takes carrier down on the RouterOS guest NICs that face them. A Linux node keeps running with all its data cables down, so its kernel keeps state such as bond and neighbour entries. On `power_on`, Networka brings the nodes and cables back, verifies a fresh boot of each switch and then waits for every lab state check to pass. |
| `pause_guest: switch1`, then `resume_guest: switch1` | Pause the QEMU guest of a RouterOS CHR while its data cables keep carrier. The pause needs `hold_s` from 1 to 120 seconds and the very next step must resume the same switch. Put `recovery_deadline_s` and any step state checks on the resume step. |
| `impair: client1:eth1` with `loss_percent`, `delay_ms`, or both | By default (`direction: out`), add an impairment to traffic leaving the given point. Use `in` for traffic leaving the far end or `both` for both ends. Set optional `jitter_ms` with delay. Verify the installed values and read its counters. Repeat `impair` with `clear: true` to remove the impairment and put back the default queue. |
| `cut_ping: stream-name` with `at: client2:eth3` | Drop the named stream’s IPv4 echo requests at the cable ingress. Repeat `cut_ping` with `clear: true`. Replay checks the filter counters and whether the capture brackets the cut as one continuous outage. |
| `silence_lacp: client1:eth1` with `bond: bond0` | Drop outbound LACP slow-protocol frames at the named Linux bond member. Repeat `silence_lacp` with `clear: true`. Verify the drops, that the member loses eligibility while carrier stays up, and that eligibility comes back. |
| `active_member: client3:bond0` with `member: eth2` | Select a member of an active-backup Linux bond. Repeat the action with the original member. Replay uses the bond state and the captures on the switches' TAP interfaces to verify movement. |
| `silence_host: client3:bond0` with `relearn_s: 1` | Suppress egress from both members of an active-backup Linux bond. Repeat `silence_host` with `clear: true`. Replay checks wire silence, flooding and resumed delivery against the stated relearn deadline. |

#### Verify an impairment

With `direction: both`, send traffic in both directions. Networka checks the queue settings at each end of the cable and compares the packet counters after installation and before removal. The report lists each end separately. A silent end, a missing reading or a counter that went backwards gives the impairment check ERROR.

At `loss_percent: 100`, each selected end must drop at least one packet and send none while the impairment is in place. At lower percentages, a short run can drop no packets. The counters must still show traffic at each selected end.

For a ping-level delay check, add `delay_stream: stream-name` to the action that sets `delay_ms`. Replay compares the median round-trip time in the source capture before, during and after the delay.

#### Pause a guest with carrier up

Use a guest pause to measure forwarding when a RouterOS CHR stops processing packets with carrier still up. Add observe steps with [path checks](#path-check) before and after the pause to identify which streams pass through the guest. Keep an independent stream active to observe forwarding elsewhere in the lab.

Add these consecutive steps to a test. Give `max_outage_s` a limit for every stream in your lab.

```yaml
- name: Pause the MLAG primary
  action: {pause_guest: switch-a1}
  hold_s: 20
  max_outage_s: {host1-to-host2: 5}
  expected: The surviving peer carries the stream while switch-a1 is paused.
- name: Resume the same guest
  action: {resume_guest: switch-a1}
  recovery_deadline_s: 90
  hold_s: 16
  max_outage_s: {host1-to-host2: 5}
  expected: The guest resumes without rebooting and the state checks pass.
```

Queued frames can arrive in a burst when the guest resumes. Allow 64 MiB per capture point for a test with a guest pause. Networka still rejects path evidence from a capture that dropped packets.

The guest pause controller resumes QEMU when the test requests it, when the test process closes its pipe or exits, or when the hold plus 5 seconds expires. The extra time allows Networka to read the local interfaces while the guest is paused. If the controller fails, Networka tries to resume the guest before the test ends. The report names the failure and says if the guest may still be paused.

The run saves QEMU's running and paused state, STOP and RESUME events, and RouterOS uptime on both sides of the pause. It saves kernel carrier-change counters at both ends of each data cable and on its QEMU TAP interface. The packet counters must show traffic arriving on the paused guest's data cables, zero packets from its TAP interfaces while paused and packets from them after resume. Replay checks these readings and the recovery state checks. Missing or conflicting action evidence gives ERROR.

### Check flood delivery

Use the test's optional `flood` mapping to add a flood check, which verifies that broadcast and unknown-unicast frames do not return to their sender. It names `from` (the Linux LACP bond), `to` (a receiver point), the IPv4 `broadcast` and `unicast` destinations, and the reserved `unicast_mac`. The source must start with a permanent neighbor for the unicast destination. Networka verifies that each frame sent during the quiet window reaches the receiver once and counts repeats across the source's two physical bond members through the sender cutoff.

#### Time flood delivery during a reboot

Set `measure_delivery: true` in the test's existing `flood` mapping. Run the test, then read **Timed flood delivery** in its report. Networka saves outbound frames on the sender's bond and inbound frames at the receiver and the sender's bond members. Save the entire run to replay it, including these directional captures and their tcpdump logs.

For each reboot step the report counts sender returns and receiver duplicates by when a copy arrived. It counts frames with no delivery observed by when the sender sent them, using the receiver capture through 500 ms after sender cutoff. A receiver can miss some frames and receive extra copies of others in the same step. The result gives each frame's sequence and times. A missing, incomplete or dropped capture makes the measurement ERROR and leaves the counts that the remaining captures can show. The flood check still judges sender returns and the quiet window.

The report aligns capture times with reboot dispatch, QEMU's reset and guest port start records, and any confirmed carrier return. Carrier stays up in a reboot without `cables: down`. With a switch log, the report times `peer rebooted` when the collector receives it. Add `watch_mlag_state` for the peers to see the interval from a reading that saw a non-connected state to a subsequent connected reading. If the watch only reads connected, the report shows when it read that state and leaves the rejoin time open.

### Watch device state during a test

The optional `watch_host_entries` mapping names an `interval_s`, RouterOS `bridge`, `devices` and `macs`. Networka samples those bridge entries during the steps and reports the measured sampling interval. Each step needs an in-window sample and each watched entry must remain present in every sample used to judge that step.

Add `ports` under `watch_host_entries` when a MAC address should stay on one port on every watched switch. A sample on another port fails the watch. The report lists each selected address's first placement and changes in **What happened**. The **Bridge host entries** section gives the last placement per step and counts missing entries, entries on unexpected ports and moves between successive observed ports. A move requires an observed port on both samples. Faster changes can occur between samples.

The diagnostic watches sample their devices every `interval_s` seconds from the start of the streams through the end of the last step. The report gives each device's sample count, unreachable samples and longest interval between samples.

- `watch_mlag_state` names an `interval_s`, a RouterOS `bridge` and `devices`, the switches. Each sample reads the bridge print, `/interface/bridge/monitor <bridge> once` and `/interface/print stats`. What happened shows each switch's first `mlag-state` and `mlag-active-role` and every change, with the time the sample started. The MLAG state section gives, for the quiet window and each step, the tx and rx packets of every switch interface that counted any, so a reader sees which ports carried the streams. For each reboot or power step it gives one line: the first sample in the step in which a watched switch reported a state other than `connected`, the first unreachable sample, when each stream's traffic came back (the end of its longest outage in the step, or no outage), whether a state other than `connected` appeared before traffic came back, and whether every watched switch reported `connected` in its last sample of the step. The line takes all watched switches together, so watch one MLAG pair per test to read it per pair. A sample whose read fails, as while the switch reboots, shows as unreachable and the watch keeps sampling; after a failed read the next one waits for the switch's SSH greeting, so a booting switch gets no login attempts from the watch.
- `watch_host_bonds` names an `interval_s`, a Linux `bond` and `devices`, the hosts. Each sample reads `/proc/net/bonding/<bond>` and, for each member, `carrier` and `statistics/tx_packets` and `rx_packets` under `/sys/class/net/<bond>/lower_<member>/`. What happened shows each member's first carrier, aggregator, eligibility and partner system MAC and every change, at the time the sample started. Each change ends with its bounds, rounded outward to the millisecond: between the start of the last sample that saw the old value and the end of the sample that saw the new one. For a member that is the last sample that read the member, so a failed read in between widens the bounds; a member's first value has none. Order a change against an outage by these bounds, not by the row time. Each host keeps one SSH session for the watch, and one read takes tens of milliseconds, so an `interval_s` of 0.1 gives about ten samples a second; a read that outlasts the interval delays the next sample instead of queueing it, and the longest interval shows that. Eligible has the meaning of the `bond_member` check. The Host bonds section gives the tx and rx packets of each member for the quiet window and each step, so a reader sees which cable carried each direction.
- `watch_vrrp` names an `interval_s`, a RouterOS VRRP `interface` and `devices`, the routers. The watch reads the interface's master and backup flags. **What happened** gives the start and end of the reads that first saw each role, a change of role or an unreadable reply. The watch keeps sampling through a reboot and records when commands stop answering and when role readings resume. Use [`property` state checks](intent.md#checks) to require VRRP roles before and after the steps.

A window's packet count runs from the last sample at or before its start, or else its first sample, to its last sample before its end. It adds the increase between each two samples, and a counter that went back, as after a reboot, counts from zero.

```yaml
watch_mlag_state:
  interval_s: 1
  bridge: bridge
  devices: [switch1, switch2]
watch_host_bonds:
  interval_s: 1
  bond: bond0
  devices: [host1, host2, host3]
```

#### Track VRRP roles and virtual MAC placement

To observe VRRP during a backup reboot, add both watches below to the test. The expected port is the MLAG bond to the primary router on each switch.

```yaml
watch_vrrp:
  interval_s: 0.5
  interface: vrrp-lan
  devices: [vrrp-primary, vrrp-backup]
watch_host_entries:
  interval_s: 0.5
  bridge: bridge
  devices: [switch1, switch2]
  macs: ["00:00:5e:00:01:14"]
  ports:
    "00:00:5e:00:01:14": bond-vrrp-primary
  ingress:
    switch1:eth2: bond-vrrp-primary
    switch2:eth2: bond-vrrp-primary
    switch1:eth3: bond-vrrp-backup
    switch2:eth3: bond-vrrp-backup
    switch1:eth1: ether2
    switch2:eth1: ether2
  sync_points: [switch1:eth1, switch2:eth1]
```

### Identify frames around a host-entry move

Add `ingress` to a host-entry watch with `ports`. Map each switch-side cable end to the RouterOS bridge port that receives its frames. Use the same port name on both MLAG peers for the same bond. The example above observes both routers and the peer link. Add any other cable that could carry the watched source address. Networka captures only incoming frames with a source MAC listed in `ports`. This distinguishes a frame arriving from a router from a copy sent back out by the switch.

Add `sync_points` to include untagged EtherType `0x88b5` frames at the listed ingress points on the peer link. Networka reports recognized RouterOS host-entry records for each watched address, including the VLAN and MLAG ID. A record describes what one peer sent to the other. It cannot establish when the receiving peer applied the update. Unrecognized record layouts can go undetected.

Read **Ingress frames at watched bridge ports** in `report.md`. A candidate has the watched source MAC and entered a point mapped to the new port on either switch. The interval spans the start of the last read on the old port through the end of the first read on the new port. The report marks frames that overlap a read. Multiple candidates can fit the same change. A brief move between samples can leave frames and sync records without a sampled change.

`host_ingress` in `result.json` includes counts by protocol, up to 20 examples per point, address and protocol, all ARP frames, all candidates and all matching sync records. Use the point, capture frame number and time together. Identical frames sent at different times share a SHA-256 digest. The capture check reports ERROR if a required capture ended early, dropped frames or could not be decoded. Check this verdict even when the test already failed a traffic or placement check.

### Watch bridge state during a fault

To catch a temporary MLAG role change, add this group at the top level of a test. Read each peer once per second and compare its role with the role it had before the first action.

```yaml
watch_state:
  - name: Both peers keep their original roles
    interval_s: 1
    max_interval_s: 1.5
    checks:
      - device: switch1
        check: mlag
        params: {bridge: bridge}
        expected: {connected: true}
        compare: {with: test_start, unchanged: [role]}
      - device: switch2
        check: mlag
        params: {bridge: bridge}
        expected: {connected: true}
        compare: {with: test_start, unchanged: [role]}
```

In Small on RouterOS 7.26beta7 the peers changed roles at the reading 8.981 s after the step started and recovered by 14.981 s. The watched roles failed the test. Both final role comparisons passed. All three traffic streams stayed within their 4 s outage limits.

For a cable cut in Medium RSTP, place this group inside the step that disconnects the primary access uplink.

```yaml
watch_state:
  - name: The access switch keeps its root throughout the cut
    interval_s: 0.5
    max_interval_s: 1
    checks:
      - device: access-switch
        check: stp_bridge
        params: {bridge: bridge}
        expected: {root_port: uplink}
        compare: {with: test_start, unchanged: [root_bridge_id]}
```

Use one named group on the test or on one step, with one check per device. All checks in the group must use the same bridge or the same table and prefix. A test watch runs from the first action through the last hold. A step watch includes that action, any recovery wait and its hold. Its verdict counts toward the step. The [intent timing and field rules](intent.md#watch-a-bridge-and-compare-with-a-saved-run) apply. The test sets the duration.

`test_start` uses the starting state reading before any action. Networka collects the bridge replies even when the lab state omits that check. If the earlier value cannot be read, the actions do not start. For an expected interruption such as a reboot, put `compare` on a step’s `check_state` item to check the original role only after recovery. Keep the lab file’s `state` checks exact.

When `watch_mlag_state` reads any of the same peers, it must cover all the watched devices on the same bridge and interval. Networka then reuses those readings. The diagnostic watch alone has no effect on the verdict.

### Watch the active gateway

Place this group under the step where traffic should already use the selected gateway. A failover step can legitimately change the gateway.

```yaml
watch_state:
  - name: The preferred gateway stays active
    interval_s: 0.2
    max_interval_s: 1
    checks:
      - device: switch1
        check: active_gateway
        params: {table: watch-lab, prefix: "2001:db8:51::/64"}
        expected: "2001:db8:100::2"
```

The [active gateway check](intent.md#check-the-active-gateway) fails on a confirmed withdrawal, even if a later `check_state` passes. It reports ERROR if the evidence cannot identify a single gateway or establish its absence. Traffic keeps its own verdict.

### Path check

A path check shows points that a stream's pings cross before a fault, so a test can show that one stream crosses the switch it reboots and another enters and leaves the switch pair on the other switch's cables. Add a `path` mapping to an `observe: true` step. Each key names a stream of the lab file and gives `requests`, `replies` or both: lists of points, such as host bond members or switch cable ends, that every delivered ping's echo request or echo reply must cross.

```yaml
- name: Baseline
  action: {observe: true}
  hold_s: 4
  max_outage_s: {host1-to-host2: 0, host1-to-host3: 0}
  expected: Every ping arrives, host1-to-host3 through switch1.
  path:
    host1-to-host3:
      requests: [host1:eth1, host3:eth1]
      replies: [host3:eth1, host1:eth1]
```

Networka captures at every listed point. A ping counts when its reply returned to the source capture within 500 ms and its request was sent in the step. The check gives `fail` when a counted ping's request or reply is absent from a listed point, and `error` when a point's capture is incomplete or dropped packets, or when the stream delivered no ping in the step. The report gives, per stream and point, how many of the delivered pings crossed it. A bond sends each frame on one member, so a request seen at one member of a two-member bond proves that it did not use the other. The check proves presence at the listed points only: it does not show that a ping crossed no other point, such as a peer link between two listed switches. A stream's `locate` list names points that are only captured, such as that peer link: they are not judged, so a stream need not cross them, but they count in `seen_at` like the checked points.

The captures at the points of every path check of a test run for the whole test, so they also locate lost pings. Each outage in `result.json` gets `seen_at`: for every such point except the stream's own two ends, how many of the outage's lost requests (`requests`) and replies (`replies`) the point saw, or `null` for a point whose capture cannot be used. What happened ends the outage's row with the same counts, such as `lost requests seen at access-switch:eth2 2 of 2, host2:eth1 0 of 2, host2:eth2 0 of 2`; it adds the replies when a lost ping's request reached the destination. A point counts a request or reply it saw in either direction, and the replies share the lost-ping count as their denominator, so `1 of 4` replies means one of the four lost pings' replies. A request seen at the cable into a switch and missing at every cable out of it was lost in that node or sent out a cable without a capture point. In a lab the node is more than the network OS: its container interfaces, its emulator and the host's scheduling can lose a frame too, and a point does not tell them apart. A point shows only whether the ping crossed it, not the reason. A test without a path check has no `seen_at`, and a saved run replays with the new field and text, so replay names `result.json` and `report.md` as different for a saved run with a path check and a lost ping.

### Transport path check

A transport path check shows where a named TCP or UDP transport stream carried data. Add `transport_path` to an `observe: true` step such as the Baseline before a fault. Name the capture points for both `forward`, from the stream's `from` to its `to`, and `reverse`, from `to` to `from`.

```yaml
    transport_path:
      host1-host2-udp-via-switch1:
        forward: [host1:eth1, host2:eth1]
        reverse: [host2:eth1, host1:eth1]
```

Networka captures at both stream ends and at every listed point. It matches the protocol, IPv4 addresses and ports of the original sockets in each direction. It compares distinct UDP datagrams by the stream identity and sequence number, and TCP payload by byte sequence ranges so segmentation and retransmissions do not change the count. The check compares only payload seen at both stream ends during the step. The transport stream's own outage limit still measures application delivery.

The run judges the placement after the steps finish. The check gives `fail` when a usable capture at a listed point lacks some or all of that payload. It gives `error` when a required capture is unusable or the captures at the stream ends have no matching payload for a required direction. The report gives the socket addresses, ports and matched count at every point. The check proves presence at those points and accepts a copy seen at another point. Use points where the original IPv4 addresses and transport ports are visible. `nw test replay` judges the saved captures again. See [Cover every member of an LACP bond](bond-member-coverage.md) for a complete Baseline with TCP, UDP and pings.

### MTU check

An MTU check proves how a path treats packets larger than its MTU, such as a tunnel that leaves less room than the hosts' own MTU of 1500 bytes. Add an `mtu` list of paths to an `observe: true` step. The MTU check needs a Networka newer than 0.9.0. Leave the hosts at their real MTU: a host set to the tunnel's MTU never sends a packet the check is about. [`path-mtu.yaml`](examples/lab/path-mtu.yaml) is a template for a VXLAN-over-WireGuard path with a customer MTU of 1370 bytes.

```yaml
mtu:
  - {from: site1-meter:eth1, to: cc-scada:eth1, mtu: 1370, router: 192.168.50.1, mss: 1330, udp: true}
```

| Key | Meaning |
| --- | --- |
| `from`, `to` | Points on Linux hosts. The packets go to the IPv4 address of `to`. |
| `mtu` | The largest IP packet in bytes that the path must carry whole, 68 to 65534. |
| `router` | Optional: the IPv4 address the ICMP fragmentation needed must come from, such as the edge router's address in the customer VRF. |
| `mss` | Optional: the highest MSS a SYN may carry when it arrives, checked in both directions. |
| `udp` | Optional, `false` by default: also send each set of packets as UDP datagrams. |
| `port` | Optional, 9 by default: the destination port of the UDP datagrams and the TCP connections. A refused connection is fine, because only the SYN counts. |

For each path Networka sends three sets of three packets, 200 ms apart, as ICMP echo requests and, with `udp: true`, as UDP datagrams:

| Packets | Pass when |
| --- | --- |
| `mtu` bytes with DF | Each arrived at `to` in one piece, each echo request was answered, and no ICMP fragmentation needed quoting them reached the sender. |
| `mtu` + 1 bytes with DF | None arrived and none was answered, and at least one ICMP type 3 code 4 quoting them reached the sender. Every such ICMP carries `mtu` and, with `router`, comes from that address. |
| `mtu` + 1 bytes without DF | Each arrived at `to` as two or more IP fragments, each echo request was answered, and no ICMP fragmentation needed quoting them reached the sender. |
| TCP, with `mss` | One connection from `from` to `to` and one back. Each SYN arrived with an MSS of `mss` or less. |

Before each set and each connection, Networka flushes the sender's route cache. That clears a kernel cache, not configuration: a path MTU learnt earlier, also from the check's own DF packets, would otherwise make the sender fragment a packet itself or offer a lower MSS. It sends from a socket bound to the `from` interface. DF packets use the Linux mode `IP_PMTUDISC_PROBE`, which sets DF and sends at full size even after the sender learnt a lower path MTU, and packets without DF use `IP_PMTUDISC_DONT`. Echo requests use their own ICMP identifiers from 61441 up, three per path, apart from the streams; a UDP datagram uses the same number as its source port. A connection times out after 1 s.

The check judges the captures at `from` and `to` in the step, so replay judges it again. It gives `error` when a capture is incomplete or dropped packets, when the run recorded no event for a set or connection, or when the sender did not send what the check asks: all three packets of a set must leave, each in one piece with its size and DF flag, and each SYN must offer an MSS above `mss`, because a sender that already offers `mss` or less cannot show clamping. A failed set or connection fails the check, and the check counts in the test verdict like a path check. The report lists each path and, per set, what was sent, answered and arrived and the ICMP seen, and per connection the MSS offered and arrived. A SYN crosses both edges of a tunnel before it reaches a host, so host captures prove that the path clamps the MSS in each direction, not which edge does it.

### Frame-rate check

Two switches can flood the cable between them while every ping still arrives. A frame-rate check finds that: it counts the frames of one EtherType on a cable and fails the test when any window holds more than you allow. Add a `frame_rate` list to the lab file, not to a step, so that every test of the lab gets the check. The frame-rate check needs a Networka newer than 0.10.0.

This entry watches the MLAG sync frames that two RouterOS switches exchange over their peer link:

```yaml
frame_rate:
  - name: peer-link-sync
    ethertype: 0x88B5
    points: [switch1:eth1, switch2:eth1]
    max_frames: 300  # Healthy labs held at most 128 in 10 s, a sync storm at least 2,224.
    window_s: 10
```

| Key | Meaning |
| --- | --- |
| `name` | A unique name, shown in the report. |
| `ethertype` | The outer EtherType to count, from `0x0600` to `0xFFFF`. A frame with a VLAN tag counts under its tag's EtherType, such as `0x8100`. |
| `points` | Points that see the same cable, such as both ends of a peer link. Give each cable its own entry. |
| `max_frames` | The most frames that any window may hold, at least 1. |
| `window_s` | The length of the window in seconds. |

Measure a healthy lab before you choose `max_frames`: run a test with the entry, then read the highest count in the report. The report of a healthy run and of a run with a sync storm, on the MLAG suite's Small lab with MikroTik CHR 7.26rc4, 26 December 2026:

```text
**pass** · EtherType 0x88b5, at most 300 frames in any 10 s
- switch1:eth1 · 154 frames (77 from 52:54:00:d0:04:01, 77 from 52:54:00:d0:05:01), most in 10 s: 48, from 9.03625 s (Steady traffic), most in 1 s: 10 · pass.
```

```text
**fail** · EtherType 0x88b5, at most 300 frames in any 10 s
- switch1:eth1 · 2225 frames (1160 from 52:54:00:cf:03:01, 1065 from 52:54:00:cf:04:01), most in 10 s: 2225, from -0.107496 s (before the quiet window), most in 1 s: 712 · fail: 2225 frames in 10 s, above the limit of 300.
```

In the second run two hosts on different MLAG bonds sent from the same MAC address.

Networka captures at every listed point for the whole test, from before the quiet window to after the closing window, and judges every window of `window_s` seconds in it. A test shorter than the window is judged on the frames it captured. To absorb short bursts, Networka requests a 64 MiB capture buffer per frame-rate point. Allow 128 MiB for two points on a peer link. The packet size and the checks for dropped packets stay the same.

- The check gives `fail` when a window at any point holds more than `max_frames`. That stands even when the capture dropped packets, because such a capture can only count too few. It also stands when the run stopped early, for example because the flood lost pings in the quiet window.
- It gives `pass` when at least one point has a complete capture with frames of the EtherType and no point fails.
- It gives `error` when no point has a usable capture, or when no point saw a frame of the EtherType. Then check the points and the EtherType.
- It gives no verdict when the test stops the switch of every listed point with a power loss. The report lists the check as not captured, and the test verdict ignores it.

### Count frames during one step

To check whether traffic continues after a sender stops, add `frame_counts` to an `observe: true` step. A count covers both directions at one point from the start of the step up to the next step or the end of the steps. For each point, select one source MAC or one outer EtherType. Use separate entries to count both.

```yaml
    frame_counts:
      - {point: switch2:eth2, source_mac: "02:00:00:00:00:01", max_frames: 0}
      - {point: switch1:eth1, ethertype: 0x88B5}
```

Here the first point must see no frames from the given address. The second reports how many frames of EtherType `0x88B5` crossed the cable. To show that the sender was active before this step, put the same source MAC on the earlier step with `min_frames: 1`. The bounds are inclusive. Omit both bounds to record just the count. Use a [frame-rate check](#frame-rate-check) for a limit over every moving window of the whole test.

The report gives the first and last matches in each step and the last match before the end of that step, even if it occurred earlier. Times are seconds from the start of the quiet window. A missing, incomplete or unreadable capture, a reported capture drop or an unreliable clock gives the count an error. Check the count verdict before using a zero as evidence of silence.

### Distribution check

A distribution check measures how parallel members, such as the two members of an LACP bond, carry UDP flows. Add a `distribution` mapping with all five keys to an `observe: true` step:

| Key | Meaning |
| --- | --- |
| `from` | A list of source points on one Linux host, each with its own IPv4 address. |
| `to` | The destination point on another Linux host. |
| `member_groups` | A list of groups of two capture points each, for example the two members of a bond. All groups together must see every packet exactly once. |
| `ports` | Flows per source, at least 1. All sources together send at most 256 flows. |
| `min_percent` | The smallest share, from 1 to 50 percent, that each member must carry of its group's packets. `null` makes the step a control, in which only one member may carry packets. |

Optionally add `companion: host1:shared-mac` to `distribution` to send pings from another Linux host to the UDP destination every 100 ms. That host must differ from the sender and receiver. The pings start just before the UDP burst and stop when it finishes. Set `continue_companion: true` to keep sending through the remaining steps. The pings stimulate traffic and have no outage limit of their own. Use [frame counts](#count-frames-during-one-step) to verify their presence or absence on the wire and independent streams to measure availability.

```yaml
- name: spread across members
  action: {observe: true}
  hold_s: 1
  max_outage_s: {c1-c2: 0}
  expected: The layer3+4 hash puts at least 10% of the packets on each member.
  distribution:
    from: ["c1:bond0"]
    to: "c2:eth1"
    member_groups: [["c1:eth1", "c1:eth2"]]
    ports: 16
    min_percent: 10
```

Networka captures at every source, the destination and every member. Before the hold starts, it sends eight rounds of numbered UDP datagrams to port 47000 at the destination, 10 ms apart. Each flow has its own source address and source port, from 47001 up, which stay the same in every round. 256 flows take about 21 s. The run and replay count each flow's packets in the saved captures, and judge the check only when all steps finished.

- The check gives `error` when a capture is invalid or the source captures do not show every packet sent once.
- It gives `fail` when the destination did not receive every packet exactly once, or when the member captures together did not see every packet exactly once.
- It also gives `fail` when a flow appears on more than one member, or when a member carries less than `min_percent` of its group's packets.
- A control gives `fail` when more than one member carries packets.

The report lists, for each member, its flows, packets, UDP payload bytes and share. In a lab run with 16 flows from one source, a Linux bond with `xmit_hash_policy layer3+4` put 8 flows on each member. A hash that ignores ports keeps one address pair on one member, which is what a control checks.

A `log` contains `must` or `must_not` lists. Each rule names a `switch` or `every` and matches its `text` as a case-insensitive substring of a device message. A whole-test rule covers each switch's start-to-end marker interval. A step rule requires marker coverage of the entire step. Marker records themselves are excluded. A required message must appear on every targeted switch and a forbidden message must be absent from each.

## What the run measures

1. With a `start_deadline_s`, Networka first retries every lab state check until all pass. When the start deadline passes, it records a `start_deadline_missed` event and judges the last finished try: `fail`, naming each check that did not pass with its device, expected and observed value, when every such check shows the device's state; `error` when no try finished, a device could not be reached or answered with an error, or a check has no observed value. `result.json` keeps that try under `state.start`.
2. For a lab with switch logging, Networka records the collector offset and sends each switch a start marker. Switches are identified by marker-capable devices in the lab, the inventory's `switches` group, and individual rule targets. Unrecognised senders or a missing marker invalidate log coverage. The collector may create its file on the first message. A run that stops before the start markers, such as at a missed start deadline, reports that the switch log window never started, and `result.json` has `switch_log.saved: false` with `switch_log.started: false`; a lost switch log has `saved: false` without `started`.
3. The starting state check must pass before Networka starts the traffic or takes an action. When it does not pass, Networka runs none of the steps and the test is `error`. It captures both ends of every stream, each action cable and the extra points that the configured actions and checks need. Pings run every 100 ms to resolve outages shorter than a second. Each stream must show a first reply within 5 s.
4. The quiet window starts at the last stream's first reply, or when the transport streams start if that is later. Networka checks 3 s of clean traffic before the first action, allowing three fast LACP messages for bonds to settle, or one arrival deadline plus three intervals of a transport stream if that is longer. A clean window has no outage or duplicate and at least `floor(window duration / 110 ms) − 1` delivered pings per stream. The count allows 10% scheduling variation and one boundary ping. An unclean quiet window yields `error` before any action, unless a [frame-rate check](#frame-rate-check) failed: then the test is `fail`.
5. Networka changes the cable in its network namespace and, for an end on a QEMU guest, through the guest's QEMU monitor. It waits up to 1 s for carrier confirmation on an end it did not set directly, because a virtual cable normally changes carrier within milliseconds.
6. For a reboot, Networka verifies that the target is one `mikrotik_chr` node with a `mikrotik_routeros` inventory entry at its live topology management address. It reads native RouterOS uptime and sends `:execute {/system reboot}` once over pooled SSH. After dispatch it checks for the SSH banner before trying an authenticated uptime read, with 5 s between tries to give RouterOS time to accept new sessions.

    With `cables: down`, the cables follow the guest, because a CHR keeps carrier through its reboot and a switch on hardware does not. On hardware the switch runs its shutdown with its ports up, the ports go down when it restarts, and they come back when the booted system starts them. Networka reads those two moments from the switch's QEMU monitor. Before it sends the reboot command it opens one connection to the monitor and holds it. A QEMU monitor serves one client at a time, so until Networka closes the connection its own cable changes of that switch go through it. QEMU's `RESET` event is the guest restarting after RouterOS ran its shutdown. At that event Networka takes every data cable of the switch down at once, each as a cable step does, so the switch's guest NICs and those of RouterOS neighbours lose carrier through their QEMU monitors and Linux neighbours lose it on their interfaces.

    A guest sets the receive filter of a NIC when it starts that port, and QEMU reports the change as `NIC_RX_FILTER_CHANGED`, once per NIC until the monitor is asked for that NIC's filter. RouterOS's shutdown uses that one report up, so right after the reset, before the cables go down, Networka sends `query-rx-filter` for each data NIC of the switch. At each NIC's next report it brings that one cable up, so every cable comes back when RouterOS starts its port, and the cables of one switch can come back a fraction of a second apart. After the last one it closes the monitor connection and reads the new uptime as for every reboot.

    The saved events keep QEMU's `RESET` event, each `query-rx-filter` reply without its VLAN table and each `NIC_RX_FILTER_CHANGED` event. The report gives when QEMU reported the reset, when the cables were down, and for each cable when the switch started its port and when the cable was up. When QEMU reports no reset, or no port start for one of the cables, before `recovery_deadline_s`, the step ends with `error` and names what is missing. No SSH greeting and no fixed delay stands in for either signal.

    The step follows the order of a reboot on hardware, not its durations: a CHR resets and boots faster than a hardware switch, and each report gives the times of its run. In thirteen 7.26rc1 runs on GitHub-hosted x86 runners, three Small and ten Medium lab runs archived in the mikrotik-mlag-testsuite at commit `ab5d0a3`, QEMU reported the reset +0.278188 to +0.316899 s after dispatch and the port starts at +4.92048 to +7.80353 s, and in one run at +16.938 to +16.9462 s; the two hardware switches of MikroTik forum topic 274744, post #76, kept their ports up for about 15 s after the reboot command. That a receive filter change means RouterOS started the port rests on how Linux network drivers work and on measurements of the guest's first frames on its ports, not on RouterOS source.

    A port that the startup config disables never starts, and the launcher of a `mikrotik_chr` node cannot re-plug a NIC that RouterOS rejected at boot while Networka holds the monitor; both end the step with `error` at the recovery deadline. Until 2026-12-09 the cables followed the switch's SSH greeting instead; [ADR 0011](adr/0011-a-reboot-is-the-switch-s-own-reboot-and-a-power-loss-is-a-containerlab-stop.md) says why that was replaced.

    The run saves the lab's `topology-data.json`, as for a power loss, so replay knows the switch's cables. Replay checks that the reset follows the reboot command, that each cable went down at both ends once between the reset and its own port start and came up at both ends once between that port start and the uptime read that proves the new boot, and that each port start names the guest NIC of its cable.

    The step must prove a lower uptime that fits within the monotonic time since dispatch and pass every lab state check within `recovery_deadline_s`. A missed recovery deadline ends the remaining steps with `error`. When the deadline is missed after a traffic fault or a power loss ends and all steps have started, the report still measures them through the sender cutoff, and the final state check and closing window give `error`. The stream limits cover dispatch, recovery, and the hold after recovery.
7. The closing window starts when the last hold ends and runs through the final device state check to the sender cutoff. The state check begins after 0.6 s, one ping interval plus the reply allowance, or after two intervals of the slowest transport stream if that is longer. Closing uses the same clean-traffic rule as the quiet window. Loss or duplicates here give `fail`. Too few delivered pings to check continuity give `error`. After stopping the senders, Networka keeps the captures open for the final 500 ms reply allowance.
8. On completion, error, or interruption, Networka tries to undo outstanding cable, queue, filter, bond and guest changes, then stops the senders and captures. With transport streams, the ping senders stop first, at the end of the closing window, and the transport workers read what is still on its way before a cable is set up again. In a run that stopped early, a queue, filter, bond, power or guest change is undone before the workers stop, so the measurement of the transport streams ends before that cleanup. When a cleanup repair has a corresponding `up` step with required log rules, Networka waits up to that step's `hold_s` for those messages before it writes the end markers. It allows 1 s for the collector to receive the end markers on the local management network. The lab stays deployed for inspection or teardown using the lab's startup instructions.

## Verdict

The request and reply must appear in captures at both ends of the stream. A stream to a fixed address is measured at its source only: a ping counts as delivered when its reply returns to the source capture in time. Networka matches pings by ICMP identifier, sequence, and echoed payload. Linux ping can reuse a sequence after a send error with a fresh timestamp in the payload. iputils ping keeps the sequence when the kernel refuses the send with `ENOBUFS`, as a Linux bond with no member to send on does, and tries again one interval later; a capture on the bond itself still sees every try. Each try is its own ping: `lost` and `lost_seqs` count every lost try, so `lost_seqs` can repeat a sequence and an outage's `lost` can exceed `last_seq` minus `first_seq` plus one. A reply must return within 500 ms because a lab path in its expected state answers within milliseconds.

An outage spans consecutive undelivered pings. Its lower bound is the time from the first to the last lost request. Its upper bound is the time between the delivered requests immediately before and after it, when both exist. An outage counts in every step it overlaps. The report shows the total lost pings separately from the longest outage used for the limit.

| Step verdict | Condition |
| --- | --- |
| `pass` | Every stream’s upper bound is within its limit and the applicable state, action and log checks pass. A stream in a [deliberate interruption](#measure-ping-recovery-after-a-cable-comes-back) has no verdict and does not count. |
| `fail` | A lower bound exceeds its limit, or reaches it with a lost ping, because traffic stopped for longer than that lower bound. A zero limit allows no lost or late ping. More duplicated pings than the step's duplicate limit, none by default, or a broken log rule also fail the step. The report's verdict cell names the count and any duplicate limit, such as `fail. 3 duplicated pings` or `pass. 2 duplicated pings, 3 allowed`. |
| `error` | The bounds cannot decide the limit or the required evidence is unusable. |

A send pause longer than 450 ms leaves too much of the 500 ms reply deadline unobserved, allowing half a ping interval as margin. A longer pause inside a step with a nonzero limit affects only that step. When the pause is no longer than the limit, the step reports the pause as the upper bound of its outage, because an outage hidden by the pause cannot exceed it. A longer pause gives the step `error`, unless the outage already exceeds the limit before the pause: when the pings of one outage, sent at a steady pace from its first to its last lost ping, span more than the limit, the step fails with that lower bound, such as `at least 22.409 s` against 4 s. A step with a 0 s limit, the quiet window and the closing window keep the 450 ms rule for the whole run.

A wall-clock change of 50 ms against the monotonic clock makes packet and event times unreliable. A missing stream capture or kernel-reported capture drops, a sender or stream capture that exits early, captures at the two ends of a stream that disagree and a cable that Networka could not bring back also invalidate the measurement. A frame missing from a capture looks like a lost ping, so a stream whose own capture is missing or reported drops, or whose two captures disagree, gives `error` instead of `fail` for lost pings, in a step and after the steps, and the reason names the capture; a duplicated ping still fails. Additional captures of action cables are diagnostic. Captures at the points of a [frame-rate check](#frame-rate-check) follow the rules of that check.

| Exit | Meaning |
| --- | --- |
| `0` | `pass`. The evidence verifies the applicable state, traffic, action and log checks. |
| `1` | `fail`. A check found an actual violation, such as an excessive outage, a broken log rule or a wrong device state when the start deadline passed. |
| `2` | `error`. A run ended early without an outage above a limit, the starting state check did not pass, evidence could not decide a check, the input or lab was unusable, or replay did not reproduce the saved result or report. |

A failed check takes precedence over a check that gives `error` in a completed run and when combining verdicts across files. A recorded run error makes that run `error`, unless a step's pings already show an outage above its limit and every validity check passed, a transport stream already failed a step, a frame-rate check failed, or the run missed its start deadline while the devices showed a wrong state; that run is `fail`. The last step of a run stopped by a recovery deadline is judged the same way: an outage whose steadily sent pings exceed the limit before the stop fails the step, and anything else in it stays `error` ([ADR 0027](adr/0027-a-stopped-run-fails-when-its-valid-pings-already-show-an-outage-above-the-limit.md)). A [transport stream](#continuous-tcp-and-udp) follows the same rule in the last step of any stopped run.

Networka saves `error` and re-raises an interrupt received during evidence collection. On Linux the interrupted command can exit `130` for SIGINT, while replay exits `2`. SIGTERM and SIGHUP stop a run the same way. The first one stops the run at once; while a cleanup is already undoing changes, it waits for that cleanup to finish. Later ones are ignored until the report is written; Ctrl-C still interrupts the cleanup. `nw test run` then exits `143` or `129`. A signal that was ignored when the run started, as under `nohup`, stays ignored. The commands that change the lab run in their own session, so a signal to the whole process group, as on a terminal hangup or a systemd stop, does not kill them; such a signal still ends the SSH sessions of state checks and log markers.

An error found before the run starts, such as a stopped collector node, can exit before creating a test directory. A running collector that receives no markers leaves a saved run whose log rules give `error`.

## Results summary

`nw test summary <file>` writes a lab repository's results table and chart from runs saved by `nw test run --save`. It rewrites the lines between a `<!-- results:start -->` line and a `<!-- results:end -->` line in a Markdown file and writes an SVG chart of the worst outage per lab and mode. The same runs give byte-identical output. A missing run directory, test folder or `result.json` exits 2 and names the path.

The table and chart first highlight an outage whose measured bounds prove that it exceeds its configured limit. Among those outages, the longest upper bound is shown. If none exceeds its limit, the longest valid outage is shown. ERROR and diagnostic measurements are excluded. So are the outages of transport streams, although their verdicts count: a cell can be FAIL beside a ping outage within its limit. Limits come from the lab's test files; the summary does not establish whether those limits meet an external standard.

Reports put streams to or from a deliberately silenced host, or a host named in a power action, in an **Intentional interruptions** table. Both the opening and return steps retain their configured numerical limits and measured bounds. These combined limits include deliberate downtime; they do not describe failover on a path expected to remain available. Other streams, including traffic through surviving switches and fixed-address streams from surviving hosts, stay in the ordinary traffic table. Classification follows the typed actions and, for a power group, its saved resolved nodes; it does not depend on test names or limit values.

When a power action interrupts hosts and other streams can survive, the report opens with **Forwarding and failover during power loss**. This table shows each surviving stream's measured outage, configured limit, lost pings and verdict for the power-off step. For the Large lab's site-power test, these are dc2's local forwarding and its pings to the VRRP address. **Restart and rejoin after power returns** is a separate section with boot observations and the existing recovery deadline. The full traffic and state-check details remain in the report, and this presentation does not change judgement.

Intentional host interruptions within their combined limits are excluded from the summary's worst-outage comparison. A confirmed breach of one of those limits remains eligible and is labelled as including host silence or host power loss. Test counts and verdicts remain unchanged. MAC relearning is reported against its existing `relearn_s` from the first returning host frame; power recovery reports the time from power-on dispatch for all lab state checks to pass against `recovery_deadline_s`. The report does not subtract intentional downtime from an outage bound to invent a recovery measurement.

```yaml
markdown: README.md
chart: docs/diagrams/results-worst-outage.svg
chart_alt: Worst traffic outage per lab with RSTP off and on, against its limit
pass_icon: docs/diagrams/result-pass.svg
fail_icon: docs/diagrams/result-fail.svg
caption: RSTP on has the MLAG pair as root. `nw test` live runs of 27 November 2026
modes: [RSTP off, RSTP on]
rows:
  - lab: Small
    topology: One MLAG pair
    link: tests/small/README.md
    cells:
      RSTP on:
        runs: [test-results/small-rstp.20261127T061300Z]
        link: tests/small-rstp/README.md
  - lab: Medium two-pair-strict
    topology: Two MLAG pairs + `lacp-strict`
    label: Two MLAG pairs, lacp-strict
    link: tests/medium-two-pair-strict/README.md
```

Paths are relative to the summary file. Links written into the Markdown are relative to the Markdown file. `modes` orders the table columns and the chart sub-rows. A row gives the `lab` name, Markdown `topology` text and `link` to the lab README. The chart shows `label`, or by default the topology without backticks. A mode missing from `cells` shows as not run. A cell lists its `runs` and may `link` its passed count. Each run path is a `--save` directory, whose test folders all count, or a single test folder. A test name listed twice in one cell exits 2. The closing sentence names the summary file and links it. The caption is followed by the ping interval from the results, or by nothing when no test sent traffic.

The cell shows the number of `pass` tests out of all tests and the number of `error` tests. Its verdict is FAIL when a test failed, PASS when none failed and at least one passed, and ERROR otherwise. A test whose starting state check did not pass sent no traffic; it counts with its verdict and has no outage. The worst outage is selected by the breach-first comparison above among tests that are not `error`, skipping measurements the report marks `error` or diagnostic. It shows the bounds, the stream limit, the step name and the stream's source and destination nodes from the run's own `lab.yaml` copy. The chart marks a PASS cell with a green circle and a FAIL cell with a red square. A dashed line marks the most common limit, and a mark with another limit names it.

## Saved evidence

| Entry | Content |
| --- | --- |
| `test.yaml`, `lab.yaml` | Inputs used for this run. |
| `state-before/`, `state-after/`, `step-state/<step-number>/` | Saved device replies for the state checks that ran. |
| `recovery/<step-number>/<try-number>/` | Device replies from each try of the full state check during recovery. Step number 0 holds the tries within the start deadline. |
| `topology-data.json` | Copy of the topology data that replay of a power loss, a guest pause or a reboot with `cables: down` uses to verify data cables. |
| `gateway-state/<switch>.jsonl` | Timed replies for an active gateway watch. |
| `bridge-state/<switch>.jsonl` | Timed bridge replies for `watch_state`. A shared MLAG-state watch saves them under `mlag-state/` instead. |
| `vrrp-state/<router>.jsonl` | Timed replies for a configured VRRP watch. |
| `host-entries/<switch>.jsonl` | Timed raw replies for a configured host-entry watch. |
| `mlag-state/<switch>.jsonl` | Timed raw replies for a configured MLAG-state watch. |
| `host-bonds/<host>.jsonl` | Timed raw replies for a configured host-bond watch. |
| `captures/`, `streams/` | Per-point pcaps, tcpdump diagnostics and per-stream ping output. |
| `transport/<name>-from.jsonl`, `transport/<name>-to.jsonl` | Timed send and receive records of both ends of a transport stream. |
| `events.jsonl`, `syslog.log` | Timed actions and the collector lines for this run. |
| `result.json` | Machine-readable verdict, checks, measured outages, limits and matching log lines. |
| `report.md` | Verdict, traffic limits and measured outages, action evidence, matching switch log lines, and the chronology of state checks, actions and replies. |

Replay uses the saved YAML and replies and compares the freshly judged `result.json` and `report.md` byte for byte with the saved files. It writes nothing to the folder. A match keeps the saved verdict and its exit code. A difference in either file exits 2 and names the file, even if the verdict word is the same.

The `test_started` event in `events.jsonl` records the evidence format. Format 5 adds bridge and gateway watches and comparisons with the starting state. Replay also reads format 4, which uses [intent format 2](intent.md#run-save-and-replay) for saved state checks. Format 3 judges reboots whose cables follow the guest's reset and port starts. Format 2 records a power loss as a containerlab stop and start. A run saved without the field has format 1. Replay of an unsupported format exits 2 and names the supported formats. For a format or file mismatch, [replay with the build that made the run](intent.md#replay-with-the-build-that-made-the-run).
