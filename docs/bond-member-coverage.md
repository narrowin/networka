# Cover every member of an LACP bond

A bond sends all packets of one stream on one member. Two streams between the same hosts can share a cable. A fault on the other cable then moves no traffic, and the test proves nothing about it. This guide puts a ping stream, a UDP and a TCP transport stream on each member of a two-member bond, in both directions, and proves the placement before the first fault.

The example uses host1 (10.0.10.1) and host2 (10.0.10.2) of the [Small lab](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/main/tests/small/README.md). Each host has the bond `bond0`, with `eth1` to switch1 and `eth2` to switch2. That lab hashes on MAC addresses, so change its bonds as in step 1.

```mermaid
flowchart LR
    host1 -- "host1:eth1" --- switch1["switch1<br>via-switch1 streams"]
    switch1 -- "host2:eth1" --- host2
    host1 -- "host1:eth2" --- switch2["switch2<br>via-switch2 streams"]
    switch2 -- "host2:eth2" --- host2
```

## Before you start

- You can [run and replay a lab test](lab-tests.md#run-and-replay) with a Networka version that supports the [transport path check](lab-tests.md#transport-path-check).
- Both hosts are Linux nodes with a two-member 802.3ad bond, and you know their IPv4 addresses.
- The lab machine runs Linux 5.5 or newer. An older kernel places a ping by its two addresses only, as [a RouterOS bond does](#when-a-routeros-bond-sends-the-pings).

## 1. Set a hash that reads the ports

A bond that hashes on MAC addresses sends everything between two hosts on one member. Set the hash to addresses and ports on every bond.

On a Linux host, add `xmit_hash_policy layer3+4` to the command that creates the bond. In the Small lab this is the `ip link add bond0` line of `tests/small/lab/host-setup.sh`; keep its other options. Add `eth1` before `eth2`, because the bond numbers its members in the order they join. The commands for a new bond are:

```sh
ip link add bond0 type bond mode 802.3ad miimon 100 lacp_rate fast xmit_hash_policy layer3+4
# A cable joins a bond only while it is down.
for cable in eth1 eth2; do
    ip link set "$cable" down
    ip link set "$cable" master bond0
done
ip link set bond0 up
```

The default on a RouterOS switch is `layer-2`. Add `transmit-hash-policy=layer-3-and-4` to each `/interface bonding add` line of the switch configuration, in the Small lab `tests/small/lab/switch.rsc`. On a running switch, set it on each bond to a host instead:

```routeros
/interface bonding set [find name=host1] transmit-hash-policy=layer-3-and-4
/interface bonding set [find name=host2] transmit-hash-policy=layer-3-and-4
```

Deploy the lab again after you change its files.

Add two state checks to the lab file. Before a test starts, they prove the hash of the switch bonds to host1 and host2, and that both cables of each of these hosts send and receive.

```yaml
start_deadline_s: 120   # Bonds may still be forming after a deploy.
state:
  - name: The bonds to host1 and host2 hash on layer-3-and-4 on both switches.
    checks:
      - {device: switch1, check: property, params: {menu: /interface/bonding, where: {name: host1}, name: transmit-hash-policy}, expected: layer-3-and-4}
      - {device: switch1, check: property, params: {menu: /interface/bonding, where: {name: host2}, name: transmit-hash-policy}, expected: layer-3-and-4}
      - {device: switch2, check: property, params: {menu: /interface/bonding, where: {name: host1}, name: transmit-hash-policy}, expected: layer-3-and-4}
      - {device: switch2, check: property, params: {menu: /interface/bonding, where: {name: host2}, name: transmit-hash-policy}, expected: layer-3-and-4}
  - name: Both cables of host1 and host2 collect and distribute.
    checks:
      - {device: host1, check: lacp_member, params: {bond: bond0, member: eth1}, expected: &in-use {synchronization: true, collecting: true, distributing: true}}
      - {device: host1, check: lacp_member, params: {bond: bond0, member: eth2}, expected: *in-use}
      - {device: host2, check: lacp_member, params: {bond: bond0, member: eth1}, expected: *in-use}
      - {device: host2, check: lacp_member, params: {bond: bond0, member: eth2}, expected: *in-use}
```

Networka has no state check for the hash of a Linux bond. [Step 4](#4-prove-the-placement-in-the-baseline-step) proves its effect instead.

## 2. Choose two ping streams

Networka gives each ping stream an ICMP identifier: its position in `streams`, from 1. A Linux bond hashes that identifier, so two ping streams between the same hosts can use different members. Name each stream after the switch it uses.

```yaml
streams:
  - name: host1-to-host2-via-switch2   # identifier 1
    from: host1:bond0
    to: host2:bond0
  - name: host1-to-host2-via-switch1   # identifier 2
    from: host1:bond0
    to: host2:bond0
```

Consecutive identifiers do not alternate. Identifiers 1, 4, 5 and 8 share one member, and 2, 3, 6 and 7 the other, as [the rule of the bond](#how-a-bond-picks-the-member) gives.

## 3. Choose two port pairs

A UDP and a TCP transport stream with the same two ports use the same member. Give each member one port pair and use it for both protocols.

```yaml
transport_streams:
  - {name: udp-via-switch1, protocol: udp, from: host1:bond0, to: host2:bond0, from_port: 41004, to_port: 42010}
  - {name: tcp-via-switch1, protocol: tcp, from: host1:bond0, to: host2:bond0, from_port: 41004, to_port: 42010}
  - {name: udp-via-switch2, protocol: udp, from: host1:bond0, to: host2:bond0, from_port: 41005, to_port: 42020}
  - {name: tcp-via-switch2, protocol: tcp, from: host1:bond0, to: host2:bond0, from_port: 41005, to_port: 42020}
```

To move a stream to the other member, add 2 to its `from_port`: 41004 becomes 41006. This works for every port except those that leave 510 or 511 when divided by 512.

## 4. Prove the placement in the Baseline step

Give the Baseline step a [path check](lab-tests.md#path-check) for each ping stream and a [transport path check](lab-tests.md#transport-path-check) for each UDP and TCP transport stream. Save the lab file of steps 1 to 3 as `coverage/lab.yaml` in the lab repository, and save the test below as `coverage/bond-coverage.yaml`.

```yaml
name: bond-coverage
purpose: Prove that ping, UDP and TCP cross both cables of host1 and of host2 in both directions.
lab: lab.yaml
steps:
  - name: Baseline
    action: {observe: true}
    hold_s: 5
    max_outage_s:
      host1-to-host2-via-switch1: 0
      host1-to-host2-via-switch2: 0
      udp-via-switch1: 0
      tcp-via-switch1: 0
      udp-via-switch2: 0
      tcp-via-switch2: 0
    expected: Every ping, datagram and record arrives, and each stream crosses the cables of its named switch.
    path:
      host1-to-host2-via-switch1:
        requests: [host1:eth1, host2:eth1]
        replies: [host2:eth1, host1:eth1]
      host1-to-host2-via-switch2:
        requests: [host1:eth2, host2:eth2]
        replies: [host2:eth2, host1:eth2]
    transport_path:
      udp-via-switch1:
        forward: [host1:eth1, host2:eth1]
        reverse: [host2:eth1, host1:eth1]
      tcp-via-switch1:
        forward: [host1:eth1, host2:eth1]
        reverse: [host2:eth1, host1:eth1]
      udp-via-switch2:
        forward: [host1:eth2, host2:eth2]
        reverse: [host2:eth2, host1:eth2]
      tcp-via-switch2:
        forward: [host1:eth2, host2:eth2]
        reverse: [host2:eth2, host1:eth2]
```

Run the test from the lab repository root:

```sh
out=$(mktemp -d)
sudo nw test run coverage/bond-coverage.yaml \
  --lab tests/small/lab/clab-small-mlag --config tests/small/lab/devices.yml --save "$out"
```

Read the path check in `$out/bond-coverage/report.md`:

```text
## Path check · Baseline

**pass**
- host1-to-host2-via-switch1 requests at host1:eth1 · 48 of 48 delivered pings.
- host1-to-host2-via-switch1 requests at host2:eth1 · 48 of 48 delivered pings.
- host1-to-host2-via-switch1 replies at host2:eth1 · 48 of 48 delivered pings.
- host1-to-host2-via-switch1 replies at host1:eth1 · 48 of 48 delivered pings.
- host1-to-host2-via-switch2 requests at host1:eth2 · 48 of 48 delivered pings.
- host1-to-host2-via-switch2 requests at host2:eth2 · 48 of 48 delivered pings.
- host1-to-host2-via-switch2 replies at host2:eth2 · 48 of 48 delivered pings.
- host1-to-host2-via-switch2 replies at host1:eth2 · 48 of 48 delivered pings.
```

Read **Transport path check · Baseline** in the same report. It shows the two socket addresses and ports for each direction and the UDP datagrams or TCP payload bytes seen on each named member. A pass in both sections proves that every named member carried its assigned traffic during the Baseline step.

These rows are from replaying the guide's 24 December 2026 run on the Small lab with MikroTik CHR 7.26rc4.

```text
- udp-via-switch1 forward (10.0.10.1:41004 → 10.0.10.2:42010) at host1:eth1 · 100 of 100 UDP datagrams.
- tcp-via-switch2 reverse (10.0.10.2:42020 → 10.0.10.1:41005) at host1:eth2 · 102400 of 102400 TCP payload bytes.
```

**A stream is on the wrong member:** add 2 to its `from_port`, or move a ping stream to another position in `streams`.

## 5. Give each fault its limits

Give the streams on the faulted cable a limit. Give the others 0, because a stream that never used the faulted cable must not stop. A TCP transport stream needs a longer limit than the ping and UDP on the same cable: [Continuous TCP and UDP](lab-tests.md#continuous-tcp-and-udp) explains why. Add both steps after the Baseline step:

```yaml
  - name: Cable host1:eth1 down
    cable: host1:eth1
    state: down
    hold_s: 5
    max_outage_s:
      host1-to-host2-via-switch1: 1
      udp-via-switch1: 1
      # TCP delivers again at its first retransmission after the path returns.
      tcp-via-switch1: 1.9
      host1-to-host2-via-switch2: 0
      udp-via-switch2: 0
      tcp-via-switch2: 0
    expected: The streams on host1:eth1 move to host1:eth2, and the streams on host1:eth2 keep delivering.
  - name: Cable host1:eth1 up
    cable: host1:eth1
    state: up
    hold_s: 8
    max_outage_s:
      host1-to-host2-via-switch1: 4
      udp-via-switch1: 4
      tcp-via-switch1: 7.3   # The fifth retransmission, about 6.8 s after the first lost segment.
      host1-to-host2-via-switch2: 0
      udp-via-switch2: 0
      tcp-via-switch2: 0
    expected: The cable rejoins the bond, and the streams on host1:eth2 keep delivering.
```

The cable-up limits are longer. A RouterOS bond without `lacp-strict` sends on a returned cable before LACP has agreed, and the host drops those frames.

Run the test again with the commands of step 4, including `out=$(mktemp -d)`, because Networka refuses a folder that already holds a run. `report.md` starts with `# PASS — bond-coverage` and gives the longest outage of each stream in each step. It shows both ping streams as `host1:bond0 → host2:bond0`; the limit tells them apart. The streams on `host1:eth1` measured:

| Step | Ping | UDP | TCP |
| --- | --- | --- | --- |
| Cable host1:eth1 down | 0.43 to 0.63 s | 0.53 to 0.63 s towards host1, none towards host2 | 0.71 to 0.81 s towards host1, none towards host2 |
| Cable host1:eth1 up | 2.30 to 2.50 s | 2.40 to 2.50 s towards host1, at most 0.10 s towards host2 | 3.28 to 3.33 s towards host1, 2.90 to 2.95 s towards host2 |

The three streams on `host1:eth2` lost nothing in either step. UDP shows which direction stopped. TCP shows how long an application waits.

narrowin ran the tests of steps 4 and 5 on 24 December 2026 in a copy of the Small lab, with the hash of step 1 on every bond, a fixed MLAG primary and `mlag-lacp-fallback=no`. The switches ran MikroTik CHR 7.26rc4, and the lab machine Linux 7.2.12. Both tests passed, and replay agreed. That run of step 5 allowed `tcp-via-switch1` 6.7 s when the cable came back. The 7.3 s on this page leaves room for a fifth retransmission that no run has reached, so its time is extrapolated from the first four.

Next, repeat step 5 for `host1:eth2` and for both cables of host2, so every member has its own fault. [Typed actions](lab-tests.md#typed-actions) lists the other faults.

## What the coverage shows

The Small lab and `small-l34`, a copy of it with the layer 3+4 hash, ran the same faults on MikroTik CHR 7.26rc4 on 24 December 2026. The second lab places its streams as this guide does. Its runs are not those of step 5, so the times differ. In the Small lab, every ping between host1 and host2 uses the cables to switch2.

| Fault on a cable of host1 | Small lab, pings between host1 and host2 | Layer 3+4 lab, streams between host1 and host2 on the faulted cable |
| --- | --- | --- |
| Cable to switch1 down | No ping lost: none used the cable | Ping at most 0.21 s, UDP towards host1 0.05 to 0.15 s, UDP from host1 none lost, TCP no late record |
| Cable to switch1 back | No ping lost: none used the cable | Ping 2.40 to 2.60 s, UDP towards host1 2.45 to 2.55 s, UDP from host1 none lost, TCP 2.88 to 3.17 s |
| Every frame from host1 to switch2 lost, carrier kept | Ping at least 23.1 s | Ping 39.5 to 39.7 s, UDP from host1 8.6 to 8.7 s, UDP towards host1 30.9 to 31.0 s, TCP from host1 53.3 s, TCP towards host1 at least 67.8 s |

- **The fault meets traffic.** The Small lab reports 0 s for this host pair when the cable to switch1 fails. That is true and says nothing about the cable.
- **The direction is visible.** A ping needs both directions, so it cannot say which one stopped. UDP can.
- **The effect on an application is visible.** In the last row one TCP direction waited at least 28 s longer than the pings, because TCP sends again only at growing intervals.

Each number comes from one run. The Small lab ran on a GitHub-hosted runner and the layer 3+4 lab in a VM without KVM, so compare what each run can see and not the times.

## How a bond picks the member

A bond with two members reduces its hash to one bit. Take bit 1, the bit with value 2, of every byte the sender hashes, and XOR them. 0 selects the first member that joined the bond, and 1 the second.

| Sender | UDP and TCP | Ping |
| --- | --- | --- |
| Linux bond, `xmit_hash_policy layer3+4` | Both addresses and both ports | Both addresses and the ICMP type, code and identifier |
| RouterOS bond, `transmit-hash-policy=layer-3-and-4` | Both addresses and both ports | Both addresses |

In the example, 10.0.10.1 and 10.0.10.2 give 1. Ports 41004 and 42010 give 1, so that pair gives 0 and uses `eth1`. Ports 41005 and 42020 give 0, so that pair gives 1 and uses `eth2`.

Each end of a cable chooses only the member it sends on. Between two Linux bonds, both directions of a stream give the same bit. In an MLAG pair each switch has one member of the bond to a host, so the host's choice alone decides which switch a frame enters.

The Linux row is the kernel's rule since Linux 5.5. The RouterOS row holds for a bond that RouterOS forwards in software. It was measured on MikroTik CHR 7.26rc4 with a two-member bond. 88 UDP and 88 TCP streams each had a different combination of source address and port pair, and 56 pings each had a different pair of source address and identifier. All left the bond as the row says. The measurements varied bit 1 only in the last byte of the source address and of the source port, and used two destination ports. A hardware-offloaded bond uses the hash of its switch chip and ignores `transmit-hash-policy`, as [MikroTik: Bonding](https://manual.mikrotik.com/docs/high-availability-solutions/bonding/) states.

## When a RouterOS bond sends the pings

A RouterOS bond with two local members, such as the uplink of an access switch, sends every ping between the same two addresses on the same member, whatever its identifier is. UDP and TCP transport streams reach both members with two port pairs, as in step 3.

To put pings on both members, send them from two addresses that differ in bit 1 of one byte. In this example host1 is behind the access switch with 10.110.0.11 on `eth1`, host2 has 10.110.0.12 on `bond0`, and the second address of host1 is 10.110.0.13. Give host1 a second interface with that address:

```sh
# Each interface answers ARP only for its own address, and a reply may arrive on the interface that sent the ping.
echo 1 > /proc/sys/net/ipv4/conf/all/arp_ignore
echo 2 > /proc/sys/net/ipv4/conf/all/arp_announce
echo 0 > /proc/sys/net/ipv4/conf/all/rp_filter
echo 0 > /proc/sys/net/ipv4/conf/default/rp_filter
ip link add second link eth1 address 02:00:00:21:00:13 type macvlan mode bridge
# The higher route metric keeps eth1 the route for the host's own replies.
ip address add 10.110.0.13/24 dev second metric 100
ip link set second up
```

The switch chooses the member for the request by the two addresses. The Linux host at the far end chooses the member for the reply by the addresses and the identifier, so a ping can use a different member each way. Four ping streams give all four combinations:

```yaml
streams:
  - name: host1-to-host2-via-switch2              # from 10.110.0.11, identifier 1
    from: host1:eth1
    to: host2:bond0
  - name: host1-to-host2-out-switch2-back-switch1 # from 10.110.0.11, identifier 2
    from: host1:eth1
    to: host2:bond0
  - name: host1-to-host2-out-switch1-back-switch2 # from 10.110.0.13, identifier 3
    from: host1:second
    to: host2:bond0
  - name: host1-to-host2-via-switch1              # from 10.110.0.13, identifier 4
    from: host1:second
    to: host2:bond0
```

Name the switch's own cables in the path check to prove which member each stream leaves on:

```yaml
    path:
      host1-to-host2-via-switch1:
        requests: [access-switch:eth1, host2:eth1]
        replies: [host2:eth1, access-switch:eth1]
```

narrowin ran this on 24 December 2026 with one host behind a MikroTik CHR 7.26rc4 access switch with a two-member uplink. The path check passed for all four ping streams, and both uplink members and both cables of host2 carried ping, UDP and TCP in both directions.
