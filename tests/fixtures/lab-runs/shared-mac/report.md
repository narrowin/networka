# FAIL — shared-mac

Send from one MAC through two MLAG bonds at once, host1 on its bond and host2 on its own, and count the MLAG sync frames the two switches exchange over the peer link.

- The quiet window was not clean, so no cable was changed: host1-to-host3 delivered 20 of at least 26 pings, 8 pings lost at one ping every 100 ms, traffic stopped for at least 0.309 s, 0 duplicated; host2-shared-mac-to-host3 delivered 24 of at least 26 pings, 5 pings lost at one ping every 100 ms, traffic stopped for 0 to 0.21 s, 0 duplicated
- Frame-rate check peer-link-sync: switch1:eth1: 2225 frames in 10 s, above the limit of 300, switch2:eth1: 2224 frames in 10 s, above the limit of 300.

## Traffic

| Step | Stream | Limit | Total lost pings | Longest measured outage | Verdict |
| --- | --- | --- | --- | --- | --- |
| One MAC on two MLAG bonds | host1:bond0 → host3:bond0 | 5 s | unmeasured | unmeasured | error |
| One MAC on two MLAG bonds | host2:shared-mac → host3:bond0 | 5 s | unmeasured | unmeasured | error |

## Frame-rate check · peer-link-sync

**fail** · EtherType 0x88b5, at most 300 frames in any 10 s
- switch1:eth1 · 2225 frames (1160 from 52:54:00:cf:03:01, 1065 from 52:54:00:cf:04:01), most in 10 s: 2225, from -0.107496 s (before the quiet window), most in 1 s: 712 · fail: 2225 frames in 10 s, above the limit of 300.
- switch2:eth1 · 2224 frames (1160 from 52:54:00:cf:03:01, 1064 from 52:54:00:cf:04:01), most in 10 s: 2224, from -0.104446 s (before the quiet window), most in 1 s: 712 · fail: 2224 frames in 10 s, above the limit of 300.

## Switch log rules

This test declares no switch log rules.

## What happened

Times are relative to the start of the quiet window or, if it never started, the first recorded event.

| Time (s) | Event | Detail |
| --- | --- | --- |
| -1.010 | test | shared-mac started in lab plsup-shared-mac |
| -0.469 | state | lab state before the test, try 1: pass |
| -0.441 | switch1 log | script,info networka shared-mac start |
| -0.388 | switch2 log | script,info networka shared-mac start |
| -0.383 | switch log | marker 'networka shared-mac start' written on switch1, switch2 |
| -0.116 | state | check before the steps: pass |
| -0.116 | state | Both switches show MLAG connected. pass |
| -0.116 | state | Both switches run with spanning tree off. pass |
| -0.116 | state | Both cables of every host are eligible in its LACP bond. pass |
| -0.109 | capture | started at host1:bond0 |
| -0.108 | capture | started at host2:shared-mac |
| -0.058 | capture | started at host3:bond0 |
| -0.058 | capture | started at switch1:eth1 |
| -0.057 | capture | started at switch2:eth1 |
| -0.004 | host1-to-host3 | started from host1:bond0 to host3:bond0 at 10.0.10.3 |
| -0.001 | host2-shared-mac-to-host3 | started from host2:shared-mac to host3:bond0 at 10.0.10.3 |
| 0.000 | quiet window | starts at the first reply of every stream |
| 3.851 | quiet window | not clean: host1-to-host3 delivered 20 of at least 26 pings, 8 pings lost at one ping every 100 ms, traffic stopped for at least 0.309 s, 0 duplicated; host2-shared-mac-to-host3 delivered 24 of at least 26 pings, 5 pings lost at one ping every 100 ms, traffic stopped for 0 to 0.21 s, 0 duplicated |
| 3.851 | streams | measurement ended; captures wait for final replies |
| 4.356 | stopped | captures and streams stopped |
| 4.385 | switch1 log | script,info networka shared-mac end |
| 4.419 | switch2 log | script,info networka shared-mac end |
| 4.425 | switch log | marker 'networka shared-mac end' written on switch1, switch2 |
