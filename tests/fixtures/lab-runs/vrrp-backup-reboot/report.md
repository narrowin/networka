# PASS — backup-reboot

Reboot the VRRP backup and measure virtual MAC placement and traffic while the original VRRP primary is in service.

## Traffic

| Step | Stream | Limit | Total lost pings | Longest measured outage | Verdict |
| --- | --- | --- | --- | --- | --- |
| Steady traffic | host4:bond0 → host5:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Reboot the VRRP backup | host4:bond0 → host5:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| After the backup rejoins | host4:bond0 → host5:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |
| Final observation | host4:bond0 → host5:bond0 | 0 s | 0 at one ping every 100 ms | 0 s | pass |

**quiet window** · pass

- host4:bond0 → host5:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates

**after the steps** · pass

- host4:bond0 → host5:bond0 · 0 pings lost at one ping every 100 ms, traffic stopped for 0 s · 0 duplicates

## Reboot of vrrp-backup

Reboot the VRRP backup · pass

- Uptime before dispatch was 64 s. The switch reported 12 s at +18.9213 s.
- Full lab state was pass at +35.1352 s, against a 120 s limit.

## Bridge host entries

**pass**
- switch1 · 51 samples across 4 steps, longest interval 4.01327 s.
- switch2 · 52 samples across 4 steps, longest interval 4.0152 s.

| Switch | MAC | Step | Expected port | Last port | Moves | Missing | Unexpected |
| --- | --- | --- | --- | --- | --- | --- | --- |
| switch1 | 00:00:5e:00:01:14 | Steady traffic | bond-vrrp-primary | bond-vrrp-primary | 0 | 0 | 0 |
| switch1 | 00:00:5e:00:01:14 | Reboot the VRRP backup | bond-vrrp-primary | bond-vrrp-primary | 0 | 0 | 0 |
| switch1 | 00:00:5e:00:01:14 | After the backup rejoins | bond-vrrp-primary | bond-vrrp-primary | 0 | 0 | 0 |
| switch1 | 00:00:5e:00:01:14 | Final observation | bond-vrrp-primary | bond-vrrp-primary | 0 | 0 | 0 |
| switch2 | 00:00:5e:00:01:14 | Steady traffic | bond-vrrp-primary | bond-vrrp-primary | 0 | 0 | 0 |
| switch2 | 00:00:5e:00:01:14 | Reboot the VRRP backup | bond-vrrp-primary | bond-vrrp-primary | 0 | 0 | 0 |
| switch2 | 00:00:5e:00:01:14 | After the backup rejoins | bond-vrrp-primary | bond-vrrp-primary | 0 | 0 | 0 |
| switch2 | 00:00:5e:00:01:14 | Final observation | bond-vrrp-primary | bond-vrrp-primary | 0 | 0 | 0 |

## Switch log rules

This test declares no switch log rules.

## What happened

Times are relative to the start of the quiet window or, if it never started, the first recorded event.

| Time (s) | Event | Detail |
| --- | --- | --- |
| -1.481 | test | backup-reboot started in lab small-rstp-vrrp |
| -0.609 | state | lab state before the test, try 1: pass |
| -0.565 | switch1 log | script,info networka backup-reboot start |
| -0.508 | switch2 log | script,info networka backup-reboot start |
| -0.456 | vrrp-backup log | script,info networka backup-reboot start |
| -0.422 | vrrp-primary log | script,info networka backup-reboot start |
| -0.405 | switch log | marker 'networka backup-reboot start' written on switch1, switch2, vrrp-backup, vrrp-primary |
| -0.122 | state | check before the steps: pass |
| -0.122 | state | All four CHRs run the selected RouterOS build. pass |
| -0.122 | state | Switch1 is the connected MLAG primary and switch2 the connected MLAG secondary. pass |
| -0.122 | state | Both MLAG peers run RSTP and report the MLAG pair as root. pass |
| -0.122 | state | Both peers use the selected fallback setting. pass |
| -0.122 | state | The two router bonds can collect and distribute on both members. pass |
| -0.122 | state | Both bond members of all three hosts can collect and distribute. pass |
| -0.122 | state | The primary owns the VRRP address and the backup is ready. pass |
| -0.122 | state | Both MLAG peers know the virtual MAC on the VRRP primary's bond. pass |
| -0.113 | capture | started at host4:bond0 |
| -0.112 | capture | started at host5:bond0 |
| -0.006 | host4-to-host5-via-switch1 | started from host4:bond0 to host5:bond0 at 10.0.10.5 |
| 0.000 | quiet window | starts at the first reply of every stream |
| 3.802 | quiet window | clean |
| 3.803 | state | watching bridge host entries on switch1, switch2 |
| 3.803 | step | Steady traffic |
| 3.804 | switch2 00:00:5e:00:01:14 | bond-vrrp-primary (read ended at 3.835 s) |
| 7.812 | switch1 00:00:5e:00:01:14 | bond-vrrp-primary (read ended at 7.844 s) |
| 13.805 | step | Reboot the VRRP backup |
| 13.879 | reboot | dispatching the reboot to vrrp-backup |
| 13.916 | reboot | vrrp-backup command returned: accepted |
| 34.792 | recovery | full lab state after reboot of vrrp-backup: fail |
| 40.499 | vrrp-backup log | vrrp,info vrrp-lan now MASTER, master down timer |
| 40.759 | vrrp-backup log | vrrp,info vrrp-lan now BACKUP, got higher priority 200 from 10.0.20.101 |
| 41.775 | vrrp-primary log | interface,warning uplink: bridge RX looped packet - MAC 00:00:5e:00:01:14 -&gt; ff:ff:ff:ff:ff:ff ETHERTYPE 0x0800 IP UDP 10.0.20.254:5678 -&gt; 255.255.255.255:5678 |
| 41.985 | recovery | full lab state after reboot of vrrp-backup: fail |
| 49.014 | recovery | full lab state after reboot of vrrp-backup: pass |
| 59.015 | step | After the backup rejoins |
| 179.016 | step | Final observation |
| 209.017 | state | bridge host-entry sampling stopped |
| 209.019 | steps | last step ended |
| 209.913 | state | check after the steps: pass |
| 209.913 | state | All four CHRs run the selected RouterOS build. pass |
| 209.913 | state | Switch1 is the connected MLAG primary and switch2 the connected MLAG secondary. pass |
| 209.913 | state | Both MLAG peers run RSTP and report the MLAG pair as root. pass |
| 209.913 | state | Both peers use the selected fallback setting. pass |
| 209.913 | state | The two router bonds can collect and distribute on both members. pass |
| 209.913 | state | Both bond members of all three hosts can collect and distribute. pass |
| 209.913 | state | The primary owns the VRRP address and the backup is ready. pass |
| 209.913 | state | Both MLAG peers know the virtual MAC on the VRRP primary's bond. pass |
| 209.913 | streams | measurement ended; captures wait for final replies |
| 210.418 | stopped | captures and streams stopped |
| 210.469 | switch1 log | script,info networka backup-reboot end |
| 210.517 | switch2 log | script,info networka backup-reboot end |
| 210.568 | vrrp-backup log | script,info networka backup-reboot end |
| 210.611 | vrrp-primary log | script,info networka backup-reboot end |
| 210.614 | switch log | marker 'networka backup-reboot end' written on switch1, switch2, vrrp-backup, vrrp-primary |
