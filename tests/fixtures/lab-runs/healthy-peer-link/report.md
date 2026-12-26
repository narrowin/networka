# PASS — baseline

Check forwarding between the three hosts with both switches connected and no fault, and count the MLAG sync frames the two switches exchange over the peer link.

## Traffic

| Step | Stream | Limit | Total lost pings | Longest measured outage | Verdict |
| --- | --- | --- | --- | --- | --- |
| Steady traffic | host1:bond0 → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Steady traffic | host2:bond0 → host3:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Steady traffic | host1:bond0 → host3:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |

**quiet window** · pass

- host1:bond0 → host2:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates
- host2:bond0 → host3:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates
- host1:bond0 → host3:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates

**after the steps** · pass

- host1:bond0 → host2:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates
- host2:bond0 → host3:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates
- host1:bond0 → host3:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates

## Frame-rate check · peer-link-sync

**pass** · EtherType 0x88b5, at most 300 frames in any 10 s
- switch1:eth1 · 154 frames (77 from 52:54:00:d0:04:01, 77 from 52:54:00:d0:05:01), most in 10 s: 48, from 9.03625 s (Steady traffic), most in 1 s: 10 · pass.
- switch2:eth1 · 154 frames (77 from 52:54:00:d0:04:01, 77 from 52:54:00:d0:05:01), most in 10 s: 48, from 9.03624 s (Steady traffic), most in 1 s: 10 · pass.

## Switch log rules

This test declares no switch log rules.

## What happened

Times are relative to the start of the quiet window or, if it never started, the first recorded event.

| Time (s) | Event | Detail |
| --- | --- | --- |
| -1.454 | test | baseline started in lab plsup-healthy |
| -0.500 | state | lab state before the test, try 1: pass |
| -0.448 | switch1 log | script,info networka baseline start |
| -0.392 | switch2 log | script,info networka baseline start |
| -0.388 | switch log | marker 'networka baseline start' written on switch1, switch2 |
| -0.120 | state | check before the steps: pass |
| -0.120 | state | Both switches show MLAG connected. pass |
| -0.120 | state | Both switches run with spanning tree off. pass |
| -0.120 | state | Both cables of every host are eligible in its LACP bond. pass |
| -0.114 | capture | started at host1:bond0 |
| -0.114 | capture | started at host2:bond0 |
| -0.063 | capture | started at host3:bond0 |
| -0.063 | capture | started at switch1:eth1 |
| -0.063 | capture | started at switch2:eth1 |
| -0.009 | host1-to-host2 | started from host1:bond0 to host2:bond0 at 10.0.10.2 |
| -0.006 | host2-to-host3 | started from host2:bond0 to host3:bond0 at 10.0.10.3 |
| -0.001 | host1-to-host3 | started from host1:bond0 to host3:bond0 at 10.0.10.3 |
| 0.000 | quiet window | starts at the first reply of every stream |
| 3.843 | quiet window | clean |
| 3.844 | step | Steady traffic |
| 33.846 | steps | last step ended |
| 34.729 | state | check after the steps: pass |
| 34.729 | state | Both switches show MLAG connected. pass |
| 34.729 | state | Both switches run with spanning tree off. pass |
| 34.729 | state | Both cables of every host are eligible in its LACP bond. pass |
| 34.729 | streams | measurement ended; captures wait for final replies |
| 35.234 | stopped | captures and streams stopped |
| 35.273 | switch1 log | script,info networka baseline end |
| 35.312 | switch2 log | script,info networka baseline end |
| 35.317 | switch log | marker 'networka baseline end' written on switch1, switch2 |
