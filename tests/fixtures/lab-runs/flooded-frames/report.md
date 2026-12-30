# FAIL — reboot-a-secondary

Reboot switch-a2 in its checked MLAG secondary role of pair A and measure two streams through the MLAG primaries and one through the MLAG secondaries, with their paths proven first.

- Flood check: 10.110.0.255 A frame was seen more than once across the sender's bond members.; 10.110.0.99 A frame was seen more than once across the sender's bond members.
- Step Reboot switch-a2 is fail.

## Traffic

| Step | Stream | Limit | Total lost pings | Longest measured outage | Verdict |
| --- | --- | --- | --- | --- | --- |
| Baseline | host1:bond0 → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Baseline | host2:bond0 → host1:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Baseline | host1:via-secondaries → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Reboot switch-a2 | host1:bond0 → host2:bond0 | 5 s | 0 at one ping every 100 ms | 0 s | pass |
| Reboot switch-a2 | host2:bond0 → host1:bond0 | 5 s | 0 at one ping every 100 ms | 0 s | pass |
| Reboot switch-a2 | host1:via-secondaries → host2:bond0 | 5 s | 545 at one ping every 100 ms | 56.9242 to 57.129 s | fail |
| Reboot recovery | host1:bond0 → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Reboot recovery | host2:bond0 → host1:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Reboot recovery | host1:via-secondaries → host2:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |

**quiet window** · pass

- host1:bond0 → host2:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates
- host2:bond0 → host1:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates
- host1:via-secondaries → host2:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates

**after the steps** · pass

- host1:bond0 → host2:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates
- host2:bond0 → host1:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates
- host1:via-secondaries → host2:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates

## Reboot of switch-a2

Reboot switch-a2 · pass

- Uptime before dispatch was 97 s. The switch reported 62 s at +72.7377 s.
- Full lab state was pass at +80.7561 s, against a 120 s limit.

## Flood check

**fail**
- host2:bond0 → 10.110.0.255 · 1044 frames at one every 100 ms, 6 returned to the sender, 48 reached the witness host1:bond0 once.
- host2:bond0 → 10.110.0.99 · 1046 frames at one every 100 ms, 7 returned to the sender, 49 reached the witness host1:bond0 once.

## Timed flood delivery

**Capture completeness · PASS**. Times are seconds from the start of the quiet window.
QEMU port starts report guest receive filter changes. Announcement times are collector receipts. MLAG readings bound when a peer rejoined.

### Reboot switch-a2

- switch-a2 dispatch +9.284 s · carrier kept up.
- QEMU reset +11.386 s.
- switch-a2:eth1 guest port start +61.229 s.
- switch-a2:eth2 guest port start +61.325 s.
- switch-a2:eth3 guest port start +61.722 s.
- switch-a1 peer reboot announcement received +9.431 s.
- MLAG rejoin has no watch readings.

| Destination | Sent | Returned frames (copies) | Duplicated frames at receiver (extra copies) | Frames with no delivery observed |
| --- | --- | --- | --- | --- |
| 10.110.0.255 | 903 | 6 (6 copies), +10.281 s to +70.038 s | 7 (7 copies), +10.281 s to +69.360 s | 0 |
| 10.110.0.99 | 905 | 7 (7 copies), +9.582 s to +70.011 s | 7 (7 copies), +9.586 s to +69.359 s | 0 |

## Switch log rules

| Scope | Switch | Rule | Verdict | Evidence |
| --- | --- | --- | --- | --- |
| Whole test | switch-a1 -1.48732 to 112.537 s, switch-a2 -1.40885 to 112.613 s, switch-b1 -1.31146 to 112.671 s, switch-b2 -1.21621 to 112.727 s | must\_not heartbeat timeout | pass | not logged |

## What happened

Times are relative to the start of the quiet window or, if it never started, the first recorded event.

| Time (s) | Event | Detail |
| --- | --- | --- |
| -4.116 | test | reboot-a-secondary started in lab two-pair |
| -1.542 | state | lab state before the test, try 1: pass |
| -1.487 | switch-a1 log | script,info networka reboot-a-secondary start |
| -1.409 | switch-a2 log | script,info networka reboot-a-secondary start |
| -1.311 | switch-b1 log | script,info networka reboot-a-secondary start |
| -1.216 | switch-b2 log | script,info networka reboot-a-secondary start |
| -1.213 | switch log | marker 'networka reboot-a-secondary start' written on switch-a1, switch-a2, switch-b1, switch-b2 |
| -0.324 | state | check before the steps: pass |
| -0.324 | state | Both MLAG pairs are connected, with switch-a1 and switch-b1 as MLAG primaries. pass |
| -0.324 | state | Both cables of every host are eligible in its LACP bond. pass |
| -0.149 | capture | started at host1:bond0 |
| -0.148 | capture | started at host1:via-secondaries |
| -0.147 | capture | started at host2:bond0 |
| -0.147 | capture | started at host2:eth1 |
| -0.146 | capture | started at host2:eth2 |
| -0.023 | host1-to-host2 | started from host1:bond0 to host2:bond0 at 10.110.0.12 |
| -0.014 | host2-to-host1 | started from host2:bond0 to host1:bond0 at 10.110.0.11 |
| -0.008 | host1-via-secondaries-to-host2 | started from host1:via-secondaries to host2:bond0 at 10.110.0.12 |
| -0.002 | flood check | started from host2:bond0 to 10.110.0.255 |
| 0.000 | quiet window | starts at the first reply of every stream |
| 0.000 | flood check | started from host2:bond0 to 10.110.0.99 |
| 5.076 | quiet window | clean |
| 5.077 | step | Baseline |
| 9.079 | step | Reboot switch-a2 |
| 9.284 | reboot | dispatching the reboot to switch-a2 |
| 9.422 | reboot | switch-a2 command returned: accepted |
| 9.431 | switch-a1 log | bridge,warning "bridge" peer rebooted |
| 9.437 | switch-a1 log | bridge,warning "bridge" peer link down |
| 9.573 | switch-a2 log | bridge,warning "bridge" peer disconnected |
| 9.576 | switch-a2 log | bridge,warning "bridge" peer link down |
| 10.614 | host1-via-secondaries-to-host2 | 541 pings lost at one ping every 100 ms, traffic stopped for 56.924 to 57.129 s, request absent at destination |
| 29.592 | switch-a1 log | bridge,warning "bridge" peer link down |
| 35.673 | switch-a1 log | bridge,warning "bridge" peer link down |
| 41.741 | switch-a1 log | bridge,warning "bridge" peer link down |
| 47.877 | switch-a1 log | bridge,warning "bridge" peer link down |
| 54.000 | switch-a1 log | bridge,warning "bridge" peer link down |
| 60.135 | switch-a1 log | bridge,warning "bridge" peer link down |
| 69.171 | host1-via-secondaries-to-host2 | 1 ping lost at one ping every 100 ms, traffic stopped for 0 to 0.216 s, request absent at destination |
| 69.590 | host1-via-secondaries-to-host2 | 3 pings lost at one ping every 100 ms, traffic stopped for 0.245 to 0.449 s, reply absent at source, request absent at destination |
| 90.040 | recovery | full lab state after reboot of switch-a2: pass |
| 106.046 | step | Reboot recovery |
| 109.578 | steps | last step ended |
| 111.938 | state | check after the steps: pass |
| 111.938 | state | Both MLAG pairs are connected, with switch-a1 and switch-b1 as MLAG primaries. pass |
| 111.938 | state | Both cables of every host are eligible in its LACP bond. pass |
| 111.939 | streams | measurement ended; captures wait for final replies |
| 112.502 | stopped | captures and streams stopped |
| 112.537 | switch-a1 log | script,info networka reboot-a-secondary end |
| 112.613 | switch-a2 log | script,info networka reboot-a-secondary end |
| 112.671 | switch-b1 log | script,info networka reboot-a-secondary end |
| 112.727 | switch-b2 log | script,info networka reboot-a-secondary end |
| 112.745 | switch log | marker 'networka reboot-a-secondary end' written on switch-a1, switch-a2, switch-b1, switch-b2 |
