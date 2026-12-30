# PASS — duplicate-burst-secondary-long-silent

Measure whether the sync exchange or an interruption between independent hosts persists after both senders using the same MAC stop.

## Traffic

| Step | Stream | Limit | Total lost pings | Longest measured outage | Verdict |
| --- | --- | --- | --- | --- | --- |
| Baseline before either shared MAC sender starts | host4:bond0 → host5:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Both hosts send the shared MAC through the MLAG secondary | host4:bond0 → host5:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Both shared MAC senders are silent, first 10 s | host4:bond0 → host5:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Both shared MAC senders are silent, next 120 s | host4:bond0 → host5:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Both shared MAC senders are silent, last 30 s | host4:bond0 → host5:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |

**quiet window** · pass

- host4:bond0 → host5:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates

**after the steps** · pass

- host4:bond0 → host5:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates

## Both hosts send the shared MAC through the MLAG secondary

**pass**
- Destination capture · 0 lost, 0 duplicates.
- switch1:eth3 · 0 flows, 0 packets, 0 UDP payload bytes, 0%.
- switch2:eth3 · 175 flows, 1400 packets, 15400 UDP payload bytes, 100%.

## Frame counts · Both hosts send the shared MAC through the MLAG secondary

Seconds from the start of the quiet window. The last match before the end can be in an earlier step.

| Point | Match | Frames | First (s) | Last (s) | Last before end (s) | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| switch2:eth2 | eth.src == 02:00:00:00:00:01 | 148 | 13.756163 | 29.046515 | 29.046515 | pass |
| switch1:eth2 | eth.src == 02:00:00:00:00:01 | 1 | 13.760636 | 13.760636 | 13.760636 | pass |
| switch2:eth3 | eth.src == 02:00:00:00:00:01 | 1400 | 13.771105 | 29.039053 | 29.039053 | pass |
| switch1:eth3 | eth.src == 02:00:00:00:00:01 | 1 | 13.76081 | 13.76081 | 13.76081 | pass |

## Frame counts · Both shared MAC senders are silent, first 10 s

Seconds from the start of the quiet window. The last match before the end can be in an earlier step.

| Point | Match | Frames | First (s) | Last (s) | Last before end (s) | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| switch1:eth2 | eth.src == 02:00:00:00:00:01 | 0 | — | — | 13.760636 | pass |
| switch1:eth3 | eth.src == 02:00:00:00:00:01 | 0 | — | — | 13.76081 | pass |
| switch2:eth2 | eth.src == 02:00:00:00:00:01 | 0 | — | — | 29.046515 | pass |
| switch2:eth3 | eth.src == 02:00:00:00:00:01 | 0 | — | — | 29.039053 | pass |

## Frame counts · Both shared MAC senders are silent, next 120 s

Seconds from the start of the quiet window. The last match before the end can be in an earlier step.

| Point | Match | Frames | First (s) | Last (s) | Last before end (s) | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| switch1:eth2 | eth.src == 02:00:00:00:00:01 | 0 | — | — | 13.760636 | pass |
| switch1:eth3 | eth.src == 02:00:00:00:00:01 | 0 | — | — | 13.76081 | pass |
| switch2:eth2 | eth.src == 02:00:00:00:00:01 | 0 | — | — | 29.046515 | pass |
| switch2:eth3 | eth.src == 02:00:00:00:00:01 | 0 | — | — | 29.039053 | pass |

## Frame counts · Both shared MAC senders are silent, last 30 s

Seconds from the start of the quiet window. The last match before the end can be in an earlier step.

| Point | Match | Frames | First (s) | Last (s) | Last before end (s) | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| switch1:eth2 | eth.src == 02:00:00:00:00:01 | 0 | — | — | 13.760636 | pass |
| switch1:eth3 | eth.src == 02:00:00:00:00:01 | 0 | — | — | 13.76081 | pass |
| switch2:eth2 | eth.src == 02:00:00:00:00:01 | 0 | — | — | 29.046515 | pass |
| switch2:eth3 | eth.src == 02:00:00:00:00:01 | 0 | — | — | 29.039053 | pass |

## Switch log rules

This test declares no switch log rules.

## What happened

Times are relative to the start of the quiet window or, if it never started, the first recorded event.

| Time (s) | Event | Detail |
| --- | --- | --- |
| -1.296 | test | duplicate-burst-secondary-long-silent started in lab small-shared-mac-bystanders |
| -0.486 | state | lab state before the test, try 1: pass |
| -0.450 | switch1 log | script,info networka duplicate-burst-secondary-long-silent start |
| -0.408 | switch2 log | script,info networka duplicate-burst-secondary-long-silent start |
| -0.405 | switch log | marker 'networka duplicate-burst-secondary-long-silent start' written on switch1, switch2 |
| -0.137 | state | check before the steps: pass |
| -0.137 | state | Switch1 is the connected MLAG primary and switch2 the connected MLAG secondary. pass |
| -0.137 | state | Both switches run with spanning tree off. pass |
| -0.137 | state | Both bridges have mlag-lacp-fallback set to yes. pass |
| -0.137 | state | Both bond members of host1, host2 and host3 are eligible. pass |
| -0.137 | state | Both bond members of host4 and host5 collect and distribute. pass |
| -0.112 | capture | started at host1:shared-mac |
| -0.111 | capture | started at host2:shared-mac |
| -0.111 | capture | started at host3:bond0 |
| -0.111 | capture | started at host4:bond0 |
| -0.111 | capture | started at host5:bond0 |
| -0.110 | capture | started at switch1:eth2 |
| -0.110 | capture | started at switch1:eth3 |
| -0.109 | capture | started at switch2:eth2 |
| -0.109 | capture | started at switch2:eth3 |
| -0.003 | host4-to-host5-via-switch1 | started from host4:bond0 to host5:bond0 at 10.0.10.5 |
| 0.000 | quiet window | starts at the first reply of every stream |
| 3.738 | quiet window | clean |
| 3.738 | step | Baseline before either shared MAC sender starts |
| 13.740 | step | Both hosts send the shared MAC through the MLAG secondary |
| 30.059 | step | Both shared MAC senders are silent, first 10 s |
| 40.063 | step | Both shared MAC senders are silent, next 120 s |
| 45.064 | step | Both shared MAC senders are silent, last 30 s |
| 50.133 | steps | last step ended |
| 51.023 | state | check after the steps: pass |
| 51.023 | state | Switch1 is the connected MLAG primary and switch2 the connected MLAG secondary. pass |
| 51.023 | state | Both switches run with spanning tree off. pass |
| 51.023 | state | Both bridges have mlag-lacp-fallback set to yes. pass |
| 51.023 | state | Both bond members of host1, host2 and host3 are eligible. pass |
| 51.023 | state | Both bond members of host4 and host5 collect and distribute. pass |
| 51.023 | streams | measurement ended; captures wait for final replies |
| 51.529 | stopped | captures and streams stopped |
| 51.571 | switch1 log | script,info networka duplicate-burst-secondary-long-silent end |
| 51.605 | switch2 log | script,info networka duplicate-burst-secondary-long-silent end |
| 51.616 | switch log | marker 'networka duplicate-burst-secondary-long-silent end' written on switch1, switch2 |
