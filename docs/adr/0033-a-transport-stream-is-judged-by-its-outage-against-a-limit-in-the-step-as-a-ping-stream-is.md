# A transport stream is judged by its outage against a limit in the step, as a ping stream is

A record or datagram of a transport stream is delivered in time when the receiving application reads it within the arrival deadline, 500 ms by default, of the moment its sender stamped it.
An outage is a run of consecutive records or datagrams that were not, with a lower and an upper bound as a ping outage has.
For UDP the run is of lost datagrams. For TCP it is of late records, and the outage ends when the last of them is read.
Each step gives the transport stream one limit under `max_outage_s`, for both directions, and the quiet and closing windows allow no outage.
The bounds come from the worker's own stamps alone, not from the kernel's socket counters or the capture time stamps.

## Why

The first version judged TCP by the longest receive interval and UDP by a count of lost datagrams, each against a limit in the lab file.
The four runs of the four-hub lab saved on 17 December 2026, on MikroTik CHR 7.25.3, show what that cost.
Every TCP transport stream of the two active-hub runs ended in ERROR because its sender was not sending on time, and each of those senders was waiting on a full socket, which is the outage itself.
The receive interval understated 8 of 224 TCP direction windows, the worst as 16.8 s for an outage of 25.7 s, and 2 of them fell on the other side of their limit.
A count of lost datagrams says nothing about time: 20 lost in a row are a 1 s outage, and 20 spread over a step are none.
Judged as outages, the same worker records give no ERROR for any transport stream, bounds at most 0.14 s apart, PASS for the hub B run and FAIL for the other three.
The worker's stamps are good enough to carry the verdict: over 73,809 UDP datagrams they stay within 24 ms of the capture time stamp on the read and 14 ms on the send.
The operator chose this on 2026-12-24.

## Considered options

- **The longest receive interval for TCP.** Rejected: it includes the regular sending interval and understates an outage whose sender was waiting for room.
- **A count of lost datagrams for UDP.** Rejected: it does not tell one long outage from scattered loss.
- **The limits in the lab file, one per transport stream for the whole test.** Rejected: a step without a fault allows nothing and a fault step allows its expected outage, which only a limit in the step can say.
- **The ping limit for the TCP transport stream of the same path.** Rejected: TCP delivers again only at a retransmission, and the time before each one doubles. In the hub A run `s1-acme-udp` was out for 12.2 s and `s1-acme-tcp` for 42.8 s.
- **Kernel receive time stamps and `TCP_INFO` counters.** Not used: the worker's stamps are within 24 ms of the captures, and a retransmission count explains an outage without deciding a verdict.

## Consequences

A test file names every transport stream in each step's `max_outage_s`, and a lab file that still carries `max_gap_s` or `max_loss` is refused.
A TCP limit needs room for the next retransmission, so it is larger than the ping limit of the same fault.
A run saved by the first version no longer replays to its saved result.
In a stopped run the measurement ends with the last action, before Networka undoes the changes, because an outage that the cleanup makes says nothing about the step.
The step it stopped in is FAIL when the records up to there show it, and otherwise ERROR.
Such a FAIL stands without the validity checks of the ping streams, which prove captures and the wall clock: a transport stream uses neither, and its own evidence checks give ERROR.
How the bounds work and what gives ERROR is in the [lab test guide](../lab-tests.md#continuous-tcp-and-udp).
