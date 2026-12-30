# PASS — access-uplink-loss

Disconnect both access uplink cables and measure traffic recovery with RSTP after each cable returns.

## Traffic

| Step | Stream | Limit | Total lost pings | Longest measured outage | Verdict |
| --- | --- | --- | --- | --- | --- |
| Baseline | host1:eth1 → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Baseline | host2:bond0 → host1:eth1 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Baseline | host1:via-switch1 → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Baseline | host1:via-switch2 → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Disconnect the primary access uplink cable | host1:eth1 → host2:bond0 | 1 s | 2 at one ping every 100 ms | 0.101247 to 0.307137 s | pass |
| Disconnect the primary access uplink cable | host2:bond0 → host1:eth1 | 1 s | 1 at one ping every 100 ms | 0 to 0.210968 s | pass |
| Disconnect the primary access uplink cable | host1:via-switch1 → host2:bond0 | 1 s | 1 at one ping every 100 ms | 0 to 0.20625 s | pass |
| Disconnect the primary access uplink cable | host1:via-switch2 → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Disconnect the secondary access uplink cable | host1:eth1 → host2:bond0 | 0 s | 58 of 58 sent with carrier down | deliberate interruption | none, recovery judged in step Reconnect the secondary access uplink cable |
| Disconnect the secondary access uplink cable | host2:bond0 → host1:eth1 | 0 s | 57 of 57 sent with carrier down | deliberate interruption | none, recovery judged in step Reconnect the secondary access uplink cable |
| Disconnect the secondary access uplink cable | host1:via-switch1 → host2:bond0 | 0 s | 57 of 57 sent with carrier down | deliberate interruption | none, recovery judged in step Reconnect the secondary access uplink cable |
| Disconnect the secondary access uplink cable | host1:via-switch2 → host2:bond0 | 0 s | 58 of 58 sent with carrier down | deliberate interruption | none, recovery judged in step Reconnect the secondary access uplink cable |
| Reconnect the secondary access uplink cable | host1:eth1 → host2:bond0 | 4 s | 18 at one ping every 100 ms | 1.49946 to 1.60177 s | pass |
| Reconnect the secondary access uplink cable | host2:bond0 → host1:eth1 | 4 s | 18 at one ping every 100 ms | 1.46985 to 1.58009 s | pass |
| Reconnect the secondary access uplink cable | host1:via-switch1 → host2:bond0 | 4 s | 18 at one ping every 100 ms | 1.49957 to 1.60177 s | pass |
| Reconnect the secondary access uplink cable | host1:via-switch2 → host2:bond0 | 4 s | 18 at one ping every 100 ms | 1.555 to 1.65867 s | pass |
| Verify the single restored cable | host1:eth1 → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Verify the single restored cable | host2:bond0 → host1:eth1 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Verify the single restored cable | host1:via-switch1 → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Verify the single restored cable | host1:via-switch2 → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Reconnect the primary access uplink cable | host1:eth1 → host2:bond0 | 4 s | 37 at one ping every 100 ms | 3.74893 to 3.95202 s | pass |
| Reconnect the primary access uplink cable | host2:bond0 → host1:eth1 | 4 s | 37 at one ping every 100 ms | 3.75842 to 3.96199 s | pass |
| Reconnect the primary access uplink cable | host1:via-switch1 → host2:bond0 | 4 s | 37 at one ping every 100 ms | 3.7563 to 3.96254 s | pass |
| Reconnect the primary access uplink cable | host1:via-switch2 → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Verify recovery with both cables | host1:eth1 → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Verify recovery with both cables | host2:bond0 → host1:eth1 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Verify recovery with both cables | host1:via-switch1 → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Verify recovery with both cables | host1:via-switch2 → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |

## Cable restoration · Reconnect the secondary access uplink cable

Carrier was confirmed down at 16.000 s and the up action started at 22.007 s, an interval of 6.007 s. The restoration limit starts at confirmed carrier up at 22.009 s.

| Stream | Pings sent with carrier down | Pings delivered | Initial recovery during the up step |
| --- | --- | --- | --- |
| host1:eth1 → host2:bond0 | 58 | 0 | 1.49946 to 1.60177 s |
| host2:bond0 → host1:eth1 | 57 | 0 | 1.46985 to 1.58009 s |
| host1:via-switch1 → host2:bond0 | 57 | 0 | 1.49957 to 1.60177 s |
| host1:via-switch2 → host2:bond0 | 58 | 0 | 1.555 to 1.65867 s |

**Disconnect the primary access uplink cable state** · pass
- The access switch can use the bond member to switch2. · pass

**Reconnect the secondary access uplink cable state** · pass
- The access uplink forwards over its eligible bond member to switch2. · pass

**quiet window** · pass

- host1:eth1 → host2:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates
- host2:bond0 → host1:eth1 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates
- host1:via-switch1 → host2:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates
- host1:via-switch2 → host2:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates

**after the steps** · pass

- host1:eth1 → host2:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates
- host2:bond0 → host1:eth1 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates
- host1:via-switch1 → host2:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates
- host1:via-switch2 → host2:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates

## Path check · Baseline

**pass**
- host1-to-host2 requests at access-switch:eth2 · 39 of 39 delivered pings.
- host1-to-host2 requests at host2:eth2 · 39 of 39 delivered pings.
- host1-to-host2 replies at host2:eth1 · 39 of 39 delivered pings.
- host1-to-host2 replies at access-switch:eth1 · 39 of 39 delivered pings.
- host2-to-host1 requests at host2:eth1 · 39 of 39 delivered pings.
- host2-to-host1 requests at access-switch:eth1 · 39 of 39 delivered pings.
- host2-to-host1 replies at access-switch:eth2 · 39 of 39 delivered pings.
- host2-to-host1 replies at host2:eth2 · 39 of 39 delivered pings.
- host1-via-switch1-to-host2 requests at access-switch:eth1 · 40 of 40 delivered pings.
- host1-via-switch1-to-host2 requests at host2:eth1 · 40 of 40 delivered pings.
- host1-via-switch1-to-host2 replies at access-switch:eth1 · 40 of 40 delivered pings.
- host1-via-switch1-to-host2 replies at host2:eth1 · 40 of 40 delivered pings.
- host1-via-switch2-to-host2 requests at access-switch:eth2 · 39 of 39 delivered pings.
- host1-via-switch2-to-host2 requests at host2:eth2 · 39 of 39 delivered pings.
- host1-via-switch2-to-host2 replies at access-switch:eth2 · 39 of 39 delivered pings.
- host1-via-switch2-to-host2 replies at host2:eth2 · 39 of 39 delivered pings.

## Path check · Verify the single restored cable

**pass**
- host1-to-host2 requests at access-switch:eth2 · 39 of 39 delivered pings.
- host1-to-host2 replies at access-switch:eth2 · 39 of 39 delivered pings.
- host2-to-host1 requests at access-switch:eth2 · 40 of 40 delivered pings.
- host2-to-host1 replies at access-switch:eth2 · 40 of 40 delivered pings.
- host1-via-switch1-to-host2 requests at access-switch:eth2 · 39 of 39 delivered pings.
- host1-via-switch1-to-host2 replies at access-switch:eth2 · 39 of 39 delivered pings.
- host1-via-switch2-to-host2 requests at access-switch:eth2 · 40 of 40 delivered pings.
- host1-via-switch2-to-host2 replies at access-switch:eth2 · 40 of 40 delivered pings.

## Frame-rate check · peer-link-sync

**pass** · EtherType 0x88b5, at most 300 frames in any 10 s
- switch1:eth1 · 250 frames (125 from 52:54:00:71:05:01, 125 from 52:54:00:71:06:01), most in 10 s: 78, from 14.3155 s (Disconnect the primary access uplink cable), most in 1 s: 36 · pass.
- switch2:eth1 · 250 frames (125 from 52:54:00:71:05:01, 125 from 52:54:00:71:06:01), most in 10 s: 78, from 14.3155 s (Disconnect the primary access uplink cable), most in 1 s: 36 · pass.

## Switch log rules

This test declares no switch log rules.

## What happened

Times are relative to the start of the quiet window or, if it never started, the first recorded event.

| Time (s) | Event | Detail |
| --- | --- | --- |
| -1.776 | test | access-uplink-loss started in lab medium-mlag-rstp |
| -0.756 | state | lab state before the test, try 1: pass |
| -0.707 | access-switch log | script,info networka access-uplink-loss start |
| -0.659 | switch1 log | script,info networka access-uplink-loss start |
| -0.607 | switch2 log | script,info networka access-uplink-loss start |
| -0.599 | switch log | marker 'networka access-uplink-loss start' written on access-switch, switch1, switch2 |
| -0.120 | state | check before the steps: pass |
| -0.120 | state | Switch1 is the connected MLAG primary and switch2 the connected MLAG secondary. pass |
| -0.120 | state | All three switches run RSTP. pass |
| -0.120 | state | The MLAG pair is the RSTP root bridge with switch1's bridge ID, and the access switch reaches it through its uplink. pass |
| -0.120 | state | Every bridge port forwards, the access uplink has its RSTP roles, and the host ports are edge ports. pass |
| -0.120 | state | Both bond members of the access switch uplink are synchronized, collecting and distributing. pass |
| -0.120 | state | Both bond members of host2 have carrier and are eligible in its LACP bond. pass |
| -0.112 | capture | started at access-switch:eth1 |
| -0.112 | capture | started at access-switch:eth2 |
| -0.112 | capture | started at host1:eth1 |
| -0.112 | capture | started at host1:via-switch1 |
| -0.112 | capture | started at host1:via-switch2 |
| -0.111 | capture | started at host2:bond0 |
| -0.111 | capture | started at host2:eth1 |
| -0.111 | capture | started at host2:eth2 |
| -0.111 | capture | started at switch1:eth1 |
| -0.060 | capture | started at switch1:eth2 |
| -0.060 | capture | started at switch2:eth1 |
| -0.060 | capture | started at switch2:eth2 |
| -0.006 | host1-to-host2 | started from host1:eth1 to host2:bond0 at 10.110.0.12 |
| -0.004 | host2-to-host1 | started from host2:bond0 to host1:eth1 at 10.110.0.11 |
| -0.003 | host1-via-switch1-to-host2 | started from host1:via-switch1 to host2:bond0 at 10.110.0.12 |
| -0.001 | host1-via-switch2-to-host2 | started from host1:via-switch2 to host2:bond0 at 10.110.0.12 |
| 0.000 | quiet window | starts at the first reply of every stream |
| 0.162 | switch1 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 0.164 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 0.164 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 2.168 | switch1 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 2.169 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 2.169 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 3.881 | quiet window | clean |
| 3.881 | step | Baseline |
| 4.178 | switch1 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 4.179 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 4.179 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 6.171 | switch1 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 6.173 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 6.173 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 7.882 | step | Disconnect the primary access uplink cable |
| 7.894 | cable | access-switch:eth1 set down |
| 7.895 | cable | access-switch:eth1 down at both ends |
| 7.910 | host1-to-host2 | 2 pings lost at one ping every 100 ms, traffic stopped for 0.101 to 0.307 s, reply absent at source; lost requests seen at access-switch:eth1 0 of 2, access-switch:eth2 2 of 2, host2:eth1 0 of 2, host2:eth2 2 of 2, switch1:eth1 0 of 2, switch2:eth1 0 of 2; lost replies seen at access-switch:eth1 0 of 2, access-switch:eth2 0 of 2, host2:eth1 2 of 2, host2:eth2 0 of 2, switch1:eth1 1 of 2, switch2:eth1 1 of 2 |
| 7.938 | host2-to-host1 | 1 ping lost at one ping every 100 ms, traffic stopped for 0 to 0.211 s, request absent at destination; lost requests seen at access-switch:eth1 0 of 1, access-switch:eth2 0 of 1, host2:eth1 1 of 1, host2:eth2 0 of 1, switch1:eth1 0 of 1, switch2:eth1 0 of 1 |
| 7.977 | host1-via-switch1-to-host2 | 1 ping lost at one ping every 100 ms, traffic stopped for 0 to 0.206 s, reply absent at source; lost requests seen at access-switch:eth1 0 of 1, access-switch:eth2 1 of 1, host2:eth1 0 of 1, host2:eth2 1 of 1, switch1:eth1 0 of 1, switch2:eth1 0 of 1; lost replies seen at access-switch:eth1 0 of 1, access-switch:eth2 0 of 1, host2:eth1 1 of 1, host2:eth2 0 of 1, switch1:eth1 0 of 1, switch2:eth1 0 of 1 |
| 8.003 | switch1 log | interface,info access-switch link down |
| 8.156 | switch1 log | interface,info ether3 link down |
| 8.549 | switch2 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 8.551 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 8.551 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 8.809 | access-switch log | interface,info ether2 link down |
| 9.546 | switch2 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 9.547 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 9.547 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 11.563 | switch2 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 11.566 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 11.566 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 13.571 | switch2 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 13.573 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 13.573 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 15.569 | switch2 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 15.572 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 15.572 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 15.987 | state | Disconnect the primary access uplink cable pass |
| 15.987 | step | Disconnect the secondary access uplink cable |
| 15.999 | host1-via-switch1-to-host2 | 73 pings lost at one ping every 100 ms, traffic stopped for 7.51 to 7.712 s, request absent at destination; lost requests seen at access-switch:eth1 0 of 73, access-switch:eth2 0 of 73, host2:eth1 0 of 73, host2:eth2 0 of 73, switch1:eth1 0 of 73, switch2:eth1 0 of 73 |
| 16.000 | cable | access-switch:eth2 set down |
| 16.000 | cable | access-switch:eth2 down at both ends |
| 16.008 | host1-to-host2 | 73 pings lost at one ping every 100 ms, traffic stopped for 7.501 to 7.704 s, request absent at destination; lost requests seen at access-switch:eth1 0 of 73, access-switch:eth2 0 of 73, host2:eth1 0 of 73, host2:eth2 0 of 73, switch1:eth1 0 of 73, switch2:eth1 0 of 73 |
| 16.022 | switch2 log | interface,info access-switch link down |
| 16.055 | host1-via-switch2-to-host2 | 73 pings lost at one ping every 100 ms, traffic stopped for 7.509 to 7.714 s, request absent at destination; lost requests seen at access-switch:eth1 0 of 73, access-switch:eth2 0 of 73, host2:eth1 0 of 73, host2:eth2 0 of 73, switch1:eth1 0 of 73, switch2:eth1 0 of 73 |
| 16.060 | access-switch log | interface,info uplink link down |
| 16.063 | host2-to-host1 | 72 pings lost at one ping every 100 ms, traffic stopped for 7.417 to 7.629 s, request absent at destination; lost requests seen at access-switch:eth1 0 of 72, access-switch:eth2 0 of 72, host2:eth1 72 of 72, host2:eth2 0 of 72, switch1:eth1 72 of 72, switch2:eth1 72 of 72 |
| 16.066 | access-switch log | bridge,stp,debug ether4:0  role transition DESIGNATED\_SYNCED |
| 16.343 | switch2 log | interface,info ether3 link down |
| 16.827 | access-switch log | interface,info ether3 link down |
| 22.000 | step | Reconnect the secondary access uplink cable |
| 22.009 | cable | access-switch:eth2 set up |
| 22.009 | cable | access-switch:eth2 up at both ends |
| 22.072 | switch2 log | interface,info access-switch link up |
| 22.095 | switch2 log | bridge,stp access-switch:0  becomes Designated |
| 22.096 | switch2 log | bridge,stp,debug access-switch:0  role transition DESIGNATED\_PROPOSE |
| 22.097 | switch2 log | bridge,stp,debug access-switch:0  role transition DESIGNATED\_SYNCED |
| 22.098 | switch2 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0xe { PROP DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 22.107 | access-switch log | interface,info uplink link up |
| 22.117 | access-switch log | bridge,stp uplink:0  becomes Designated |
| 22.126 | access-switch log | bridge,stp,debug uplink:0  role transition DESIGNATED\_PROPOSE |
| 22.128 | access-switch log | bridge,stp,debug uplink:0  role transition DESIGNATED\_SYNCED |
| 22.128 | access-switch log | bridge,stp,debug uplink tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0xe { PROP DSGN } cistRootId: 0x8000:020000210103 cistEpc: 0 cistRegionalRootId: 0x8000:020000210103 portId: 0x8001 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 22.350 | switch2 log | interface,info ether3 link up (speed 10G, full duplex) |
| 22.833 | access-switch log | interface,info ether3 link up (speed 10G, full duplex) |
| 23.579 | switch2 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0xe { PROP DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 23.583 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0xe { PROP DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 23.583 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 23.583 | access-switch log | bridge,stp uplink:0  becomes Root |
| 23.583 | access-switch log | bridge,stp,debug ether4:0  role transition DESIGNATED\_SYNCED |
| 23.583 | access-switch log | bridge,stp,debug uplink:0  role transition ROOT\_PROPOSED |
| 23.583 | access-switch log | bridge,stp,debug ether4:0  role transition DESIGNATED\_SYNCED |
| 23.583 | access-switch log | bridge,stp,debug uplink:0  role transition ROOT\_AGREED |
| 23.583 | access-switch log | bridge,stp,debug uplink:0  role transition REROOT |
| 23.583 | access-switch log | bridge,stp,debug uplink:0  role transition ROOT\_LEARN |
| 23.583 | access-switch log | bridge,stp uplink:0  learning |
| 23.583 | access-switch log | bridge,stp,debug ether4:0  role transition DESIGNATED\_RETIRED |
| 23.583 | access-switch log | bridge,stp,debug uplink:0  role transition ROOT\_FORWARD |
| 23.584 | access-switch log | bridge,stp uplink:0  forwarding |
| 23.584 | switch2 log | bridge,stp,debug access-switch rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x79 { TC LEARN FWD AGREE ROOT } cistRootId: 0x1000:020000210101 cistEpc: 20000 cistRegionalRootId: 0x8000:020000210103 portId: 0x8001 messageAge: 256(1) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 23.584 | access-switch log | bridge,stp,debug uplink:0  role transition REROOTED |
| 23.585 | access-switch log | bridge,stp,debug uplink:0  TCHANGE start |
| 23.585 | access-switch log | bridge,stp,debug uplink tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x79 { TC LEARN FWD AGREE ROOT } cistRootId: 0x1000:020000210101 cistEpc: 20000 cistRegionalRootId: 0x8000:020000210103 portId: 0x8001 messageAge: 256(1) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 23.585 | switch2 log | bridge,stp,debug access-switch:0  rcv info InferiorRootAlternate |
| 23.586 | switch2 log | bridge,stp,debug access-switch:0  role transition DESIGNATED\_LEARN |
| 23.587 | switch2 log | bridge,stp access-switch:0  learning |
| 23.587 | switch2 log | bridge,stp,debug access-switch:0  role transition DESIGNATED\_FORWARD |
| 23.588 | switch2 log | bridge,stp access-switch:0  forwarding |
| 23.588 | switch2 log | bridge,stp,debug access-switch:0  TCHANGE start |
| 23.589 | switch2 log | bridge,stp,debug ether2:0  TCHANGE start |
| 23.590 | switch2 log | bridge,stp,debug ether2:0  fdb flush |
| 23.590 | switch2 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3d { TC LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 23.591 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3d { TC LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 23.592 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 23.606 | switch1 log | bridge,stp,debug ether2 rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x79 { TC LEARN FWD AGREE ROOT } cistRootId: 0x1000:020000210101 cistEpc: 22000 cistRegionalRootId: 0x8000:020000210103 portId: 0x8001 messageAge: 256(1) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 23.607 | switch1 log | bridge,stp,debug ether2:0  rcv info InferiorRootAlternate |
| 23.788 | access-switch log | bridge,stp,debug uplink tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x79 { TC LEARN FWD AGREE ROOT } cistRootId: 0x1000:020000210101 cistEpc: 20000 cistRegionalRootId: 0x8000:020000210103 portId: 0x8001 messageAge: 256(1) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 23.791 | switch2 log | bridge,stp,debug access-switch rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x79 { TC LEARN FWD AGREE ROOT } cistRootId: 0x1000:020000210101 cistEpc: 20000 cistRegionalRootId: 0x8000:020000210103 portId: 0x8001 messageAge: 256(1) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 23.792 | switch2 log | bridge,stp,debug access-switch:0  rcv info InferiorRootAlternate |
| 23.792 | switch2 log | bridge,stp,debug ether2:0  fdb flush |
| 23.795 | switch1 log | bridge,stp,debug ether2 rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x79 { TC LEARN FWD AGREE ROOT } cistRootId: 0x1000:020000210101 cistEpc: 22000 cistRegionalRootId: 0x8000:020000210103 portId: 0x8001 messageAge: 256(1) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 23.796 | switch1 log | bridge,stp,debug ether2:0  rcv info InferiorRootAlternate |
| 24.401 | host2-to-host1 | 3 pings lost at one ping every 100 ms, traffic stopped for 0.212 to 0.416 s, request absent at destination; lost requests seen at access-switch:eth1 0 of 3, access-switch:eth2 0 of 3, host2:eth1 3 of 3, host2:eth2 0 of 3, switch1:eth1 3 of 3, switch2:eth1 3 of 3 |
| 24.424 | host1-via-switch1-to-host2 | 3 pings lost at one ping every 100 ms, traffic stopped for 0.213 to 0.419 s, request absent at destination; lost requests seen at access-switch:eth1 0 of 3, access-switch:eth2 2 of 3, host2:eth1 0 of 3, host2:eth2 0 of 3, switch1:eth1 0 of 3, switch2:eth1 0 of 3 |
| 24.425 | host1-to-host2 | 3 pings lost at one ping every 100 ms, traffic stopped for 0.212 to 0.419 s, request absent at destination; lost requests seen at access-switch:eth1 0 of 3, access-switch:eth2 2 of 3, host2:eth1 0 of 3, host2:eth2 0 of 3, switch1:eth1 0 of 3, switch2:eth1 0 of 3 |
| 24.476 | host1-via-switch2-to-host2 | 3 pings lost at one ping every 100 ms, traffic stopped for 0.208 to 0.412 s, request absent at destination; lost requests seen at access-switch:eth1 0 of 3, access-switch:eth2 2 of 3, host2:eth1 0 of 3, host2:eth2 0 of 3, switch1:eth1 0 of 3, switch2:eth1 0 of 3 |
| 25.582 | switch2 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3d { TC LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 25.584 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3d { TC LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 25.584 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 25.786 | access-switch log | bridge,stp,debug uplink:0  TCHANGE over |
| 25.786 | access-switch log | bridge,stp,debug uplink tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x78 { LEARN FWD AGREE ROOT } cistRootId: 0x1000:020000210101 cistEpc: 20000 cistRegionalRootId: 0x8000:020000210103 portId: 0x8001 messageAge: 256(1) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 25.787 | switch2 log | bridge,stp,debug access-switch rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x78 { LEARN FWD AGREE ROOT } cistRootId: 0x1000:020000210101 cistEpc: 20000 cistRegionalRootId: 0x8000:020000210103 portId: 0x8001 messageAge: 256(1) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 25.787 | switch2 log | bridge,stp,debug access-switch:0  rcv info InferiorRootAlternate |
| 25.790 | switch1 log | bridge,stp,debug ether2 rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x78 { LEARN FWD AGREE ROOT } cistRootId: 0x1000:020000210101 cistEpc: 22000 cistRegionalRootId: 0x8000:020000210103 portId: 0x8001 messageAge: 256(1) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 25.790 | switch1 log | bridge,stp,debug ether2:0  rcv info InferiorRootAlternate |
| 26.577 | switch2 log | bridge,stp,debug ether2:0  TCHANGE over |
| 26.577 | switch2 log | bridge,stp,debug access-switch:0  TCHANGE over |
| 27.574 | switch2 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 27.576 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 27.576 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 29.582 | switch2 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 29.583 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 29.584 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 30.175 | state | Reconnect the secondary access uplink cable pass |
| 30.175 | step | Verify the single restored cable |
| 31.590 | switch2 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 31.593 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 31.593 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 33.601 | switch2 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 33.602 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 33.602 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 34.175 | step | Reconnect the primary access uplink cable |
| 34.185 | switch1 log | interface,info ether3 link up (speed 10G, full duplex) |
| 34.186 | cable | access-switch:eth1 set up |
| 34.186 | cable | access-switch:eth1 up at both ends |
| 34.290 | switch1 log | interface,info access-switch link up |
| 34.309 | switch1 log | bridge,stp access-switch:0  becomes Designated |
| 34.311 | switch1 log | bridge,stp,debug access-switch:0  role transition DESIGNATED\_PROPOSE |
| 34.311 | switch1 log | bridge,stp,debug access-switch:0  role transition DESIGNATED\_SYNCED |
| 34.312 | switch1 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0xe { PROP DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 34.328 | switch2 log | bridge,stp,debug access-switch rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x79 { TC LEARN FWD AGREE ROOT } cistRootId: 0x1000:020000210101 cistEpc: 20000 cistRegionalRootId: 0x8000:020000210103 portId: 0x8001 messageAge: 256(1) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 34.330 | switch2 log | bridge,stp,debug access-switch:0  rcv info InferiorRootAlternate |
| 34.330 | switch2 log | bridge,stp,debug ether2:0  TCHANGE start |
| 34.330 | switch2 log | bridge,stp,debug ether2:0  fdb flush |
| 34.368 | host2-to-host1 | 37 pings lost at one ping every 100 ms, traffic stopped for 3.758 to 3.962 s, request absent at destination; lost requests seen at access-switch:eth1 0 of 37, access-switch:eth2 0 of 37, host2:eth1 37 of 37, host2:eth2 0 of 37, switch1:eth1 0 of 37, switch2:eth1 0 of 37 |
| 34.385 | host1-to-host2 | 37 pings lost at one ping every 100 ms, traffic stopped for 3.749 to 3.952 s, reply absent at source; lost requests seen at access-switch:eth1 0 of 37, access-switch:eth2 37 of 37, host2:eth1 0 of 37, host2:eth2 37 of 37, switch1:eth1 0 of 37, switch2:eth1 0 of 37; lost replies seen at access-switch:eth1 0 of 37, access-switch:eth2 0 of 37, host2:eth1 37 of 37, host2:eth2 0 of 37, switch1:eth1 0 of 37, switch2:eth1 0 of 37 |
| 34.408 | host1-via-switch1-to-host2 | 37 pings lost at one ping every 100 ms, traffic stopped for 3.756 to 3.963 s, reply absent at source, request absent at destination; lost requests seen at access-switch:eth1 14 of 37, access-switch:eth2 23 of 37, host2:eth1 0 of 37, host2:eth2 23 of 37, switch1:eth1 0 of 37, switch2:eth1 0 of 37; lost replies seen at access-switch:eth1 0 of 37, access-switch:eth2 0 of 37, host2:eth1 23 of 37, host2:eth2 0 of 37, switch1:eth1 0 of 37, switch2:eth1 0 of 37 |
| 34.893 | access-switch log | interface,info ether2 link up (speed 10G, full duplex) |
| 36.196 | switch1 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0xe { PROP DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 36.599 | switch2 log | bridge,stp,debug ether2:0  TCHANGE over |
| 38.191 | switch1 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0xe { PROP DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 38.193 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0xe { PROP DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 38.193 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 38.193 | access-switch log | bridge,stp,debug uplink:0  role transition ROOT\_AGREED |
| 38.193 | access-switch log | bridge,stp,debug uplink tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x78 { LEARN FWD AGREE ROOT } cistRootId: 0x1000:020000210101 cistEpc: 20000 cistRegionalRootId: 0x8000:020000210103 portId: 0x8001 messageAge: 256(1) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 38.194 | switch2 log | bridge,stp,debug access-switch rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x78 { LEARN FWD AGREE ROOT } cistRootId: 0x1000:020000210101 cistEpc: 20000 cistRegionalRootId: 0x8000:020000210103 portId: 0x8001 messageAge: 256(1) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 38.194 | switch2 log | bridge,stp,debug access-switch:0  rcv info InferiorRootAlternate |
| 38.196 | switch1 log | bridge,stp,debug access-switch rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x78 { LEARN FWD AGREE ROOT } cistRootId: 0x1000:020000210101 cistEpc: 20000 cistRegionalRootId: 0x8000:020000210103 portId: 0x8001 messageAge: 256(1) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 38.196 | switch1 log | bridge,stp,debug access-switch:0  rcv info InferiorRootAlternate |
| 38.196 | switch1 log | bridge,stp,debug access-switch:0  role transition DESIGNATED\_LEARN |
| 38.196 | switch1 log | bridge,stp access-switch:0  learning |
| 38.197 | switch1 log | bridge,stp,debug access-switch:0  role transition DESIGNATED\_FORWARD |
| 38.199 | switch1 log | bridge,stp access-switch:0  forwarding |
| 38.199 | switch1 log | bridge,stp,debug access-switch:0  TCHANGE start |
| 38.199 | switch1 log | bridge,stp,debug ether2:0  TCHANGE start |
| 38.199 | switch1 log | bridge,stp,debug ether2:0  fdb flush |
| 38.199 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3d { TC LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 38.199 | switch1 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3d { TC LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 38.199 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 38.213 | switch2 log | bridge,stp,debug access-switch:0  TCHANGE start |
| 38.214 | switch2 log | bridge,stp,debug access-switch:0  fdb flush |
| 40.188 | step | Verify recovery with both cables |
| 40.194 | switch1 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3d { TC LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 40.195 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3d { TC LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 40.195 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 40.609 | switch2 log | bridge,stp,debug access-switch:0  TCHANGE over |
| 41.194 | switch1 log | bridge,stp,debug ether2:0  TCHANGE over |
| 41.195 | switch1 log | bridge,stp,debug access-switch:0  TCHANGE over |
| 42.195 | switch1 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 42.197 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 42.197 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 43.189 | steps | last step ended |
| 44.196 | switch1 log | bridge,stp,debug access-switch tx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 44.197 | access-switch log | bridge,stp,debug uplink rx bpdu protoId: 0x0 protoVer: 0x2 type: 0x2 flags: 0x3c { LEARN FWD DSGN } cistRootId: 0x1000:020000210101 cistEpc: 0 cistRegionalRootId: 0x1000:020000210101 portId: 0x8401 messageAge: 0(0) maxAge: 5120(20) helloTime: 512(2) forwardDelay: 3840(15) version1Length: 0 |
| 44.197 | access-switch log | bridge,stp,debug uplink:0  rcv info SuperiorDesignated |
| 44.239 | state | check after the steps: pass |
| 44.239 | state | Switch1 is the connected MLAG primary and switch2 the connected MLAG secondary. pass |
| 44.239 | state | All three switches run RSTP. pass |
| 44.239 | state | The MLAG pair is the RSTP root bridge with switch1's bridge ID, and the access switch reaches it through its uplink. pass |
| 44.239 | state | Every bridge port forwards, the access uplink has its RSTP roles, and the host ports are edge ports. pass |
| 44.239 | state | Both bond members of the access switch uplink are synchronized, collecting and distributing. pass |
| 44.239 | state | Both bond members of host2 have carrier and are eligible in its LACP bond. pass |
| 44.239 | streams | measurement ended; captures wait for final replies |
| 44.742 | stopped | captures and streams stopped |
| 44.786 | access-switch log | script,info networka access-uplink-loss end |
| 44.817 | switch1 log | script,info networka access-uplink-loss end |
| 44.854 | switch2 log | script,info networka access-uplink-loss end |
| 44.866 | switch log | marker 'networka access-uplink-loss end' written on access-switch, switch1, switch2 |
