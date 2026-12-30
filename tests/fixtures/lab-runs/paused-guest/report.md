# FAIL — freeze-a-primary

Stop switch-a1 from processing frames for 20 seconds without a reboot announcement or a carrier change. Measure the streams through that peer and the independent path through the MLAG secondaries before, during and after the pause.

- Step Pause the MLAG primary of pair A is fail.
- Step Resume the same guest is fail.

## Guest pauses

**Pause the MLAG primary of pair A** · switch-a1 · pass

- QEMU held the guest paused for 20.011 s with carrier on all 3 data cables.
- The data cables brought 371 packets toward the paused guest. Its TAP interfaces counted zero from it, and 795 after it resumed.
- QEMU reported no reset. RouterOS uptime read 58 s before the pause and 68 s after resume.
- All lab state checks passed 9.652 s after the resume action started.

## Traffic

| Step | Stream | Limit | Total lost pings | Longest measured outage | Verdict |
| --- | --- | --- | --- | --- | --- |
| Baseline | host1:bond0 → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Pause the MLAG primary of pair A | host1:bond0 → host2:bond0 | 5 s | 194 at one ping every 100 ms | 20.1212 to 20.3237 s | fail |
| Resume the same guest | host1:bond0 → host2:bond0 | 5 s | 194 at one ping every 100 ms | 20.1212 to 20.3237 s | fail |
| Verify the original paths | host1:bond0 → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |

**Baseline state** · pass
- All four bridges have the selected MLAG LACP fallback setting. · pass

**quiet window** · pass

- host1:bond0 → host2:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates

**after the steps** · pass

- host1:bond0 → host2:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates

## Switch log rules

| Scope | Switch | Rule | Verdict | Evidence |
| --- | --- | --- | --- | --- |
| Whole test | switch-a2 -0.590454 to 59.5396 s | must\_not peer rebooted | pass | not logged |

## What happened

Times are relative to the start of the quiet window or, if it never started, the first recorded event.

| Time (s) | Event | Detail |
| --- | --- | --- |
| -1.678 | test | freeze-a-primary started in lab two-pair |
| -0.665 | state | lab state before the test, try 1: pass |
| -0.636 | switch-a1 log | script,info networka freeze-a-primary start |
| -0.590 | switch-a2 log | script,info networka freeze-a-primary start |
| -0.545 | switch-b1 log | script,info networka freeze-a-primary start |
| -0.504 | switch-b2 log | script,info networka freeze-a-primary start |
| -0.501 | switch log | marker 'networka freeze-a-primary start' written on switch-a1, switch-a2, switch-b1, switch-b2 |
| -0.128 | state | check before the steps: pass |
| -0.128 | state | Both MLAG pairs are connected, with switch-a1 and switch-b1 as MLAG primaries. pass |
| -0.128 | state | All four switches run with spanning tree off. pass |
| -0.128 | state | The inter-pair bond runs with lacp-strict=no on all four switches. pass |
| -0.128 | state | The inter-pair bond has min-links=0 on all four switches. pass |
| -0.128 | state | The MLAG bonds to the hosts run with lacp-strict=no and min-links=0. pass |
| -0.128 | state | Both inter-pair bond members are synchronized, collecting and distributing at all four ends. pass |
| -0.128 | state | Both cables of every host are eligible in its LACP bond. pass |
| -0.113 | capture | started at host1:bond0 |
| -0.112 | capture | started at host2:bond0 |
| -0.005 | host1-to-host2 | started from host1:bond0 to host2:bond0 at 10.110.0.12 |
| 0.000 | quiet window | starts at the first reply of every stream |
| 3.805 | quiet window | clean |
| 3.805 | step | Baseline |
| 7.868 | state | Baseline pass |
| 7.868 | step | Pause the MLAG primary of pair A |
| 8.095 | guest pause | switch-a1: requesting a guest pause |
| 8.115 | host1-to-host2 | 194 pings lost at one ping every 100 ms, traffic stopped for 20.121 to 20.324 s, request absent at destination |
| 8.142 | guest pause | switch-a1: QEMU reported the guest paused |
| 16.164 | switch-a2 log | bridge,warning MLAG: remote heartbeat timeout |
| 16.164 | switch-a2 log | bridge,warning "bridge" peer link down |
| 22.181 | switch-a2 log | bridge,warning "bridge" peer link down |
| 28.143 | step | Resume the same guest |
| 28.147 | guest pause | switch-a1: requesting guest resumption |
| 28.165 | switch-a1 log | bridge,warning "bridge" peer disconnected |
| 28.166 | switch-a1 log | bridge,warning "bridge" peer link down |
| 28.195 | guest pause | switch-a1: QEMU reported the guest running |
| 28.196 | switch-a2 log | bridge,warning "bridge" peer link down |
| 30.558 | recovery | lab state after switch-a1 resumed: error |
| 37.799 | recovery | lab state after switch-a1 resumed: pass |
| 37.846 | guest pause | switch-a1: read the recovered guest's uptime and interface counters |
| 53.848 | step | Verify the original paths |
| 57.851 | steps | last step ended |
| 58.912 | state | check after the steps: pass |
| 58.912 | state | Both MLAG pairs are connected, with switch-a1 and switch-b1 as MLAG primaries. pass |
| 58.912 | state | All four switches run with spanning tree off. pass |
| 58.912 | state | The inter-pair bond runs with lacp-strict=no on all four switches. pass |
| 58.912 | state | The inter-pair bond has min-links=0 on all four switches. pass |
| 58.912 | state | The MLAG bonds to the hosts run with lacp-strict=no and min-links=0. pass |
| 58.912 | state | Both inter-pair bond members are synchronized, collecting and distributing at all four ends. pass |
| 58.912 | state | Both cables of every host are eligible in its LACP bond. pass |
| 58.912 | streams | measurement ended; captures wait for final replies |
| 59.421 | stopped | captures and streams stopped |
| 59.467 | switch-a1 log | script,info networka freeze-a-primary end |
| 59.540 | switch-a2 log | script,info networka freeze-a-primary end |
| 59.597 | switch-b1 log | script,info networka freeze-a-primary end |
| 59.632 | switch-b2 log | script,info networka freeze-a-primary end |
| 59.638 | switch log | marker 'networka freeze-a-primary end' written on switch-a1, switch-a2, switch-b1, switch-b2 |
