# Continuous TCP and UDP during Networka failover tests

Networka needs to judge whether applications can continue through the same
faults that its numbered pings measure. Add two opt-in transport measurements
to `nw test` . TCP proves that an established socket survives while
application records continue in both directions. UDP measures independently
paced, numbered datagrams in each selected direction. A lab file describes the
traffic. Networka owns the workers, timing, evidence, verdict and replay.

## Capability audit

On 17 December 2026, `nw test check` gave the same results on the BFD lab's
Networka 0.7.0 pin (`74c1bb90d809`) and the local Networka 0.9.0 checkout
(`9a23775`). It accepted an existing ICMP stream and a UDP distribution check
on an observe step. It rejected `protocol: tcp` and `protocol: udp` on a lab
stream, listing only `name` , `from` and `to` . It rejected a UDP distribution
check on a power-loss step. The 0.9.0 generated lab schema lists the same
three fields. The traffic implementation is identical in the files inspected
on local HEAD and freshly fetched `origin/main` (`95317af`). The branches
diverge, so the audit compared both without updating local main.
[Lab test guide](../../docs/lab-tests.md#files-that-define-a-test) ·
[Distribution check](../../docs/lab-tests.md#distribution-check) ·
[Lab engine design](../../docs/development/lab-tests-design.md)

The existing UDP distribution check sends a finite batch during one observe
step and checks member placement, arrival and duplicates from saved captures.
The continuous test lifecycle currently starts IP pings before its quiet
window and keeps them running through its fault steps. No native TCP
socket-continuity verdict or continuous, independently paced UDP delivery
verdict was found.
[UDP implementation](../../src/network_toolkit/lab_distribution.py) ·
[Run and judge](../../src/network_toolkit/labtest.py)

In the existing Acme/Northstar lab, Networka measured ICMP and path during
three hub power cuts and three silent tunnel cuts. A separate application
worker kept both TCP connections open with identical address/port tuples
across customer VRFs. Every numbered 1 KiB record arrived on the original
socket. The maximum reported interval between received records was 875 ms.
That is evidence of the behavior the native test should reproduce, including
the distinction between a forwarding outage bound and an application receive
interval.
[BFD lab results](../../../mikrotik-mlag-testsuite/labs/vxlan/bfd-pair/README.md#two-customer-results)
·
[TCP measurement worker](../../../mikrotik-mlag-testsuite/labs/vxlan/bfd-pair/tests/tcp-stream.py)

## Implementation choice

This is a reversible design choice for a containerlab prototype. The goal is a
repeatable verdict for both transports through existing fault actions, with
enough evidence to replay the verdict without equipment. ICE scores express
engineering judgment for that goal.

- **Native Networka workers and judges.** 10 × 8 × 6 = **480**. Meets
  same-socket and independent-direction requirements. The lab proved the TCP
  worker pattern. Lifecycle and replay integration take implementation work.
  Recommended. Reuse the lab namespace, step, cleanup and replay boundaries.
- **Keep separate application helpers in each lab repository.** 4 × 9 × 8 =
  **288**. Already works for TCP and is quick to repeat. Verdicts, cleanup and
  replay remain split between repositories. Useful as a reference result and
  regression comparison.
  [Networka owns test logic](../../docs/adr/0001-networka-holds-all-test-logic-and-a-lab-is-only-a-description.md)
- **Adapt iperf3 or a timing tool as the measurement engine.** 6 × 7 × 5 =
  **210**. Tools cover throughput or timing. Their protocol and evidence
  differ from the required shared TCP socket and two independent UDP
  directions. Keep iperf3 for load comparisons. Its bidirectional mode uses
  separate data sockets, plus a TCP control connection. IRTT and TWAMP
  generate reverse traffic by reflecting arrivals. Two one-way OWAMP
  measurements can exercise independent UDP directions but still need fault
  alignment and replay integration.
  [ESnet iperf3 manual](https://software.es.net/iperf/invoking.html) ·
  [iperf3 bidirectional socket creation](https://github.com/esnet/iperf/blob/3.22/src/iperf_client_api.c#L101-L129)
  ·
  [IRTT server](https://github.com/heistp/irtt/blob/master/sconn.go#L110-L246)
  · [TWAMP reflector](https://www.rfc-editor.org/rfc/rfc5357.html#section-4.2)
  · [OWAMP](https://www.rfc-editor.org/rfc/rfc4656.html#section-2)

## Test contract

Resolve each IPv4 source and destination from named Linux lab points. Bind a
socket to the declared address and its network namespace. Require an explicit
TCP listen port or UDP destination port. Allow a stable source port so tests
can deliberately use identical tuples in different namespaces. A stable run
identity and direction identify the workload even when another customer uses
the same addresses and ports. Check for bind collisions in the actual
namespace and validate them before opening the quiet window. Keep the ICMP
schema, timing and replay behavior intact. Transport-only tests can omit ICMP.
[Linux network namespaces](https://man7.org/linux/man-pages/man7/network_namespaces.7.html)
·
[Networka lab boundary](../../docs/adr/0004-lab-actions-run-on-containerlab-only.md)

### TCP on one socket

For each configured connection, the active host connects once and the
listening host accepts once before the quiet window. Both hosts independently
send framed records on that one TCP connection, with a distinct sequence
counter per direction. A received record is verified at the point where the
application has read its complete frame and checked its identity, sequence and
length. Save connect and accept records, run-local socket identities,
full-record send and receive records, and terminal state on both hosts. Never
restart a worker or reconnect within a measured run. A repeat handshake, early
EOF or connection reset attributable to the exercised path fails socket
continuity. Reusing the same address and port tuple would still be a new
connection.
[TCP byte stream and connection establishment](https://www.rfc-editor.org/rfc/rfc9293.html#section-3)
· [Linux TCP behavior](https://man7.org/linux/man-pages/man7/tcp.7.html)

For each direction and step, report records sent and received, delivered
payload bytes, largest interval between completed receive records, and whether
all sent records arrived by the drain deadline. The application receive
interval includes normal pacing. Count an interval that spans a step boundary
in each affected step, including the start and end of an action. Use the
step's receive-interval limit independently of its socket-continuity verdict.
Packets retransmitted by TCP may affect timing, and their number can be
diagnostic when supported. Connection continuity and application delivery are
checked at the hosts. A capture of the same tuple provides supporting
transport or path evidence.
[Linux send semantics](https://man7.org/linux/man-pages/man2/send.2.html) ·
[Linux TCP diagnostics](https://github.com/torvalds/linux/blob/master/include/uapi/linux/tcp.h)

The worker records the intended schedule, delay in being scheduled, and socket
backpressure separately. Backpressure with a healthy worker is a transport
observation. A worker starved by the lab machine can make a timing verdict
undecidable. Use bounded buffering and a documented send and drain policy.
Leave long application and TCP timeout tuning to the test's explicit
requirements so measurement itself does not terminate the socket prematurely.

### UDP datagrams with independent directions

Each selected direction has its own sender schedule and sequence counter.
Receiving a datagram neither triggers nor gates sends in the opposite
direction. A receiver records the run identity, direction, sequence, size and
arrival time. Use the actual sent sequence list as the denominator. A
successful local send records what the application offered to the network.
Where a verdict requires evidence of forwarding from the source interface,
corroborate it at that point. UDP has no connection handshake or
transport-session continuity claim. The test proves continued use of the same
bound socket and flow identity at the hosts and measures delivery.
[UDP protocol](https://www.rfc-editor.org/rfc/rfc768.html) ·
[UDP delivery and duplication](https://www.rfc-editor.org/rfc/rfc8085.html#section-3.3)

Apply a configured arrival deadline per datagram. Report missing or late
sequences as losses for that deadline and retain late arrivals separately.
Count duplicate arrivals separately from loss. For reordering, count a
sequence's first arrival when it is lower than the highest first-arrival
sequence already seen in that direction. Use the first eligible arrival for
delivery timing. Bound an outage below by the first and last missed send times
in a consecutive run and above by the delivered sends on either side when
present. Count outages in overlapping steps and include send and receipt
counts. Keep receive and capture coverage through the last arrival deadline.
[One-way loss](https://www.rfc-editor.org/rfc/rfc7680.html#section-2) ·
[Reordering metrics](https://www.rfc-editor.org/rfc/rfc4737.html#section-3)

Report delay variation from the difference between receive spacing and send
spacing for adjacent valid sequence numbers. Exclude pairs across misses, late
arrivals or reversed arrival order, and show the usable pair count. Label the
exact statistic in the report. Provide one-way delay or a delay-variation
verdict only when the workers and action timing have a verified common
timebase for that measurement. Within-host TCP receive intervals use the
receiving host's monotonic timestamps. For cross-host or cross-namespace
timestamps, verify time namespace identity or map clocks to the lab machine's
monotonic timeline with measured uncertainty. Record the mapping in evidence.
[IPDV definition](https://www.rfc-editor.org/rfc/rfc5481.html#section-4.1) ·
[One-way delay clock requirements](https://www.rfc-editor.org/rfc/rfc7679.html)
·
[Linux time namespaces](https://man7.org/linux/man-pages/man7/time_namespaces.7.html)

## Run, evidence and replay

1. Extend lab and test validation and generate the editor schemas. Keep the
   existing ping-stream fields and limits unchanged. Give transport
   measurements stable names for per-direction limits. Require an explicit
   application receive interval limit where timing matters, and separate UDP
   outage, loss, duplicate and reorder limits. Confirm terminology before
   freezing YAML keys because the current glossary defines a stream
   specifically as pings.
2. Start bounded TCP and UDP workers using the existing namespace and lab
   ownership checks. Attach their lifecycle to Networka's test process and
   quiet window. Keep them alive through step actions, holds, the closing
   window and receive drain. Use low-rate IPv4 defaults for the first fixture,
   with one 1 KiB TCP record per direction every 50 ms and one 256-byte UDP
   datagram per direction every 50 ms. Cap worker count, send rate, record
   size and run duration. Require explicit lab points and run only in the lab
   named by the test. On completion, error or interruption, stop only the
   workers created by the run and let existing action cleanup restore the lab.
3. Save the expanded lab and test files, versioned worker records, namespace
   and point identity, actual socket addresses, action timing, coverage, and
   worker exit status. Use the same judge for the live run and replay. Replay
   must reproduce `result.json` and `report.md` byte for byte and write
   nothing. A verified protocol violation or limit breach is FAIL. Missing
   worker records, insufficient time coverage, receiver overflow when judging
   network loss, or timing uncertainty that straddles a limit gives ERROR for
   the affected measurement. Keep fail-first behavior only for failures backed
   by valid evidence.
   [Replay](../../docs/adr/0006-replay-judges-saved-evidence-again-and-must-give-a-byte-identical-result.md)
   ·
   [Validity checks](../../docs/adr/0012-validity-checks-prove-the-measurement.md)
4. In the first increment, judge TCP and UDP from both hosts' records and use
   the current ICMP path check alongside them in the Acme/Northstar lab. The
   report names the protocol the path check actually observed. Add
   transport-specific path checks when an observation point has validated
   identity and coverage. On an overlapping trunk that means matching the
   encapsulation context as well as the direction and tuple. UDP can include a
   run marker in each datagram. TCP needs connection correlation, including
   its initial sequence context or validated record decoding, before a shared
   capture can distinguish identical tuples. Treat missing required captures
   or capture drops as ERROR for that path check.
   [VXLAN VNI](https://www.rfc-editor.org/rfc/rfc7348.html#section-5) ·
   [Capture statistics](https://www.tcpdump.org/manpages/pcap_stats.3pcap.html)
   ·
   [Capture retention](../../docs/adr/0008-a-run-keeps-only-the-capture-slices-that-prove-its-verdict.md)

## Acceptance before a release

Use a disposable fixture for development. For end-to-end acceptance, use a
separately deployed copy of the one-pair lab under a distinct deployment name
and management network. That test keeps Acme and Northstar's identical tuples
without mutating the running lab. Run three repetitions and replay each saved
result. Keep UDP sender cadence, Networka ICMP outage bounds and the TCP
receive interval visible as separate values.

- **Baseline and namespace identity.** Both customers exchange the expected
  data in each direction with identical tuples across isolated namespaces.
  Each TCP connection opens and accepts once. UDP receives exactly the
  sequences issued for its own direction during the quiet window.
- **Preferred hub power cut, silent tunnel path cut with carrier up, and
  failback.** TCP retains both original sockets and delivers correct numbered
  records through the surviving path. Record the largest receive interval. UDP
  continues sending independently and regains delivery on the surviving path,
  with measured loss, duplicates, reordering, delay variation and the outage
  bounds. Check the declared limit for each protocol separately.
- **One-way fault.** Verify that the unaffected UDP direction continues at its
  intended cadence and both hosts keep transmitting. The expected impaired
  direction alone shows delivery loss.
- **Negative controls.** A known TCP reset or forced reconnect fails even if a
  replacement would reach the service. Known omitted, duplicated, late and
  reordered UDP datagrams each produce the corresponding count and verdict.
  Include the case where an outage crosses two steps.
- **Unusable evidence and cleanup.** Missing or truncated records, sender
  scheduling failure, receiver overflow, clock uncertainty, and an interrupted
  run exercise ERROR and existing cleanup. A lost network packet alone does
  not make the worker invalid. Replay each complete result twice and confirm
  no evidence changed.
- **Existing behavior.** Existing ICMP, UDP distribution and path results
  retain their verdicts and replay behavior. Verify the new CLI schema, result
  and report contracts with the repo's existing checks.

## Open decisions

- Approve the proposed glossary extension before naming public fields for
  transport traffic. Keep TCP socket continuity distinct from Networka's
  management sessions and from a UDP datagram measurement.
- Decide whether the first release needs **native transport path verdicts** at
  intermediate points. Host records plus the existing ICMP path check measure
  the immediate failover requirements. Native transport path checks add
  capture correlation for identical tuples and encrypted transit.
- Confirm the **application receive-interval and UDP loss limits** for the
  first live demonstration. The previous lab's 0.99 s limit applied to ICMP
  outage bounds. Use it as a starting reference only. Treat a TCP
  receive-interval limit and the UDP datagram arrival deadline as explicit
  choices.

The audit used live CLI validation and the saved lab evidence. This spec adds
no Networka implementation and makes no change to the running lab.
