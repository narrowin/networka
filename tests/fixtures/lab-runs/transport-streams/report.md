# PASS — baseline

Prove that ping, UDP and TCP cross both cables of every host bond in both directions.

## Traffic

| Step | Stream | Limit | Total lost pings | Longest measured outage | Verdict |
| --- | --- | --- | --- | --- | --- |
| Baseline | host1:bond0 → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |

**quiet window** · pass

- host1:bond0 → host2:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates

**after the steps** · pass

- host1:bond0 → host2:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates

## Transport streams

### host1-host2-udp-via-switch1 · UDP · PASS

**forward** · 204 received · 26112 payload bytes

| Step | Limit | Sent | Delivered | Measured | Verdict |
| --- | --- | --- | --- | --- | --- |
| quiet window | 0 s | 60 | 60 | no datagram lost · 0 late, 0 duplicated, 0 reordered | pass |
| Baseline | 0 s | 100 | 100 | no datagram lost · 0 late, 0 duplicated, 0 reordered | pass |
| after the steps | 0 s | 23 | 23 | no datagram lost · 0 late, 0 duplicated, 0 reordered | pass |

**reverse** · 204 received · 26112 payload bytes

| Step | Limit | Sent | Delivered | Measured | Verdict |
| --- | --- | --- | --- | --- | --- |
| quiet window | 0 s | 61 | 61 | no datagram lost · 0 late, 0 duplicated, 0 reordered | pass |
| Baseline | 0 s | 100 | 100 | no datagram lost · 0 late, 0 duplicated, 0 reordered | pass |
| after the steps | 0 s | 22 | 22 | no datagram lost · 0 late, 0 duplicated, 0 reordered | pass |

### host1-host2-tcp-via-switch1 · TCP · PASS

**forward** · 204 received · 52224 payload bytes · original socket retained

| Step | Limit | Sent | Delivered | Measured | Verdict |
| --- | --- | --- | --- | --- | --- |
| quiet window | 0 s | 61 | 61 | no record late | pass |
| Baseline | 0 s | 99 | 99 | no record late | pass |
| after the steps | 0 s | 23 | 23 | no record late | pass |

**reverse** · 204 received · 52224 payload bytes · original socket retained

| Step | Limit | Sent | Delivered | Measured | Verdict |
| --- | --- | --- | --- | --- | --- |
| quiet window | 0 s | 61 | 61 | no record late | pass |
| Baseline | 0 s | 100 | 100 | no record late | pass |
| after the steps | 0 s | 22 | 22 | no record late | pass |

## Path check · Baseline

**pass**
- host1-to-host2-via-switch2 requests at host1:eth2 · 48 of 48 delivered pings.
- host1-to-host2-via-switch2 requests at host2:eth2 · 48 of 48 delivered pings.
- host1-to-host2-via-switch2 replies at host2:eth2 · 48 of 48 delivered pings.
- host1-to-host2-via-switch2 replies at host1:eth2 · 48 of 48 delivered pings.

## Transport path check · Baseline

**pass**
- host1-host2-udp-via-switch1 forward (10.0.10.1:41004 → 10.0.10.2:42010) at host1:eth1 · 100 of 100 UDP datagrams.
- host1-host2-udp-via-switch1 forward (10.0.10.1:41004 → 10.0.10.2:42010) at host2:eth1 · 100 of 100 UDP datagrams.
- host1-host2-udp-via-switch1 reverse (10.0.10.2:42010 → 10.0.10.1:41004) at host2:eth1 · 99 of 99 UDP datagrams.
- host1-host2-udp-via-switch1 reverse (10.0.10.2:42010 → 10.0.10.1:41004) at host1:eth1 · 99 of 99 UDP datagrams.
- host1-host2-tcp-via-switch1 forward (10.0.10.1:41004 → 10.0.10.2:42010) at host1:eth1 · 25344 of 25344 TCP payload bytes.
- host1-host2-tcp-via-switch1 forward (10.0.10.1:41004 → 10.0.10.2:42010) at host2:eth1 · 25344 of 25344 TCP payload bytes.
- host1-host2-tcp-via-switch1 reverse (10.0.10.2:42010 → 10.0.10.1:41004) at host2:eth1 · 25344 of 25344 TCP payload bytes.
- host1-host2-tcp-via-switch1 reverse (10.0.10.2:42010 → 10.0.10.1:41004) at host1:eth1 · 25344 of 25344 TCP payload bytes.

## Switch log rules

This test declares no switch log rules.

## What happened

Times are relative to the start of the quiet window or, if it never started, the first recorded event.

| Time (s) | Event | Detail |
| --- | --- | --- |
| -36.819 | test | baseline started in lab small-l34 |
| -1.217 | state | lab state before the test, try 1: pass |
| -1.157 | switch1 log | script,info networka baseline start |
| -1.099 | switch2 log | script,info networka baseline start |
| -1.092 | switch log | marker 'networka baseline start' written on switch1, switch2 |
| -0.663 | state | check before the steps: pass |
| -0.663 | state | Both switches run the RouterOS version under test. pass |
| -0.663 | state | Switch1 is the connected MLAG primary and switch2 the connected MLAG secondary. pass |
| -0.065 | capture | started at host1:bond0 |
| -0.064 | capture | started at host1:eth1 |
| -0.064 | capture | started at host1:eth2 |
| -0.064 | capture | started at host2:bond0 |
| -0.064 | capture | started at host2:eth1 |
| -0.064 | capture | started at host2:eth2 |
| -0.010 | host1-to-host2-via-switch2 | started from host1:bond0 to host2:bond0 at 10.0.10.2 |
| 0.000 | quiet window | starts at the first reply of every stream |
| 3.932 | quiet window | clean |
| 3.932 | step | Baseline |
| 8.933 | steps | last step ended |
| 10.057 | state | check after the steps: pass |
| 10.057 | state | Both switches run the RouterOS version under test. pass |
| 10.057 | state | Switch1 is the connected MLAG primary and switch2 the connected MLAG secondary. pass |
| 10.057 | streams | measurement ended; captures wait for final replies |
| 12.206 | stopped | captures and streams stopped |
| 12.250 | switch1 log | script,info networka baseline end |
| 12.282 | switch2 log | script,info networka baseline end |
| 12.287 | switch log | marker 'networka baseline end' written on switch1, switch2 |
