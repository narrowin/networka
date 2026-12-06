# LAB-8 signal cleanup on the Small MLAG lab (2026-12-06)

`kill-run.sh` signals `nw test run tests/small/tests/cable-delay.yaml` 2 s into the
50 ms netem hold and records the qdisc on host1:eth2, leftover tcpdump/ping
processes, the events from the fault on and whether result.json and report.md exist.

| Log | Code | Signal | Outcome |
| --- | --- | --- | --- |
| base-term.log | main 25f9a18 | SIGTERM | exit 143, netem, 3 tcpdump and 2 ping left, no report |
| term.log, term-recheck.log | first version | SIGTERM | exit 143, lab clean, report |
| hup.log | first version | SIGHUP twice, 0.3 s apart | exit 129, lab clean, report |
| v2-term.log | second version | SIGTERM | exit 143, lab clean, report |
| v2-nohup.log | second version | SIGHUP under nohup | ignored, run passed, exit 0 |
| v3-int-term.log | second version | SIGINT, SIGTERM 0.1 s later during fault removal | fault_cleanup recorded, exit 130 |
| v3-term-twice-b.log | second version | SIGTERM twice, 0.45 s apart | exit 143, lab clean, report |
| v4-term.log | final | SIGTERM | exit 143, lab clean, report |
| v4-group-term.log | final | SIGTERM to the process group | exit 143, lab clean, report, log markers written |

The runs leave the forwarded SSH agent out (`env -u SSH_AUTH_SOCK`): OrbStack
forwards five agent keys, and OpenSSH offers them before the password until the
Linux hosts refuse with "too many authentication failures".
