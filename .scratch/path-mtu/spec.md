# MTU check: packets larger than the path MTU

Status: ready-for-agent

## Goal

A lab test proves how a network handles IP packets larger than a tunnel's MTU,
with hosts at MTU 1500: the OT Connect lab must show that TCP MSS is clamped to
1330 at both customer edges, that a DF packet over 1370 bytes gets ICMP
fragmentation needed with MTU 1370 back to the sender, and that a packet over
1370 bytes without DF is fragmented and delivered.

## Shape

An MTU check is an optional `mtu` list of paths on an `observe: true` step,
beside `path` and `distribution`. It is not a stream: streams send a ping every
100 ms for the whole test and every step limits their outage, while a packet
that must be refused is lost by design. Lab files do not change.

```yaml
mtu:
  - {from: site1-meter:eth1, to: cc-scada:eth1, mtu: 1370,
     router: 192.168.50.1, mss: 1330, udp: true}
```

A path states one fact, its MTU, and Networka derives the packets. An earlier
version listed each packet set with `size`, `df` and `outcome`; the review of
2026-12-18 found that it restated the same facts five times and let `df` and
`outcome` contradict each other; the operator asked to simplify it.

| Key | Meaning |
| --- | --- |
| `from`, `to` | Points on Linux hosts. |
| `mtu` | The largest IP packet the path must carry whole, 68 to 65534. |
| `router` | Optional: the address the ICMP fragmentation needed must come from. |
| `mss` | Optional: the highest MSS a SYN may carry on arrival, both directions. |
| `udp` | Optional, default `false`: send every set as UDP datagrams too. |
| `port` | Optional, default 9: UDP and TCP destination port. |

## Run

Before the hold, for each path and each set in order, Networka flushes the
sender's route cache (`ip -4 route flush cache`): a learnt path MTU, also from
the check's own DF packets, would make the sender fragment or offer a lower
MSS. The flush clears a kernel cache, not configuration (ADR 0003). It then
sends three packets 200 ms apart from a socket bound to the `from` interface:

| Set | Size | DF | Must |
| --- | --- | --- | --- |
| 1 | `mtu` | yes | arrive whole, echo answered, no ICMP 3/4 |
| 2 | `mtu` + 1 | yes | get ICMP 3/4 carrying `mtu` (from `router`), not arrive |
| 3 | `mtu` + 1 | no | arrive in two or more fragments, echo answered, no ICMP 3/4 |

DF uses the Linux mode `IP_PMTUDISC_PROBE`, which ignores a learnt path MTU;
no DF uses `IP_PMTUDISC_DONT`. Echo requests go through a raw socket, so ICMP
and UDP share one sender. Each path takes three identifiers from 61441 up; a
UDP datagram uses its set's identifier as source port. With `mss`, Networka
connects once each way with a 1 s timeout. Each set and connection is an event.

## Verdict

Judged from the captures at `from` and `to` in the step window, so replay
judges it again. `error`: an unusable capture, a missing event, fewer than
three packets of a set leaving, a packet that left fragmented or with another size or DF flag, or a SYN offering `mss` or
less, which cannot show clamping. Otherwise each set and connection gives
`pass` or `fail` by the table above; a SYN must arrive with MSS `mss` or less.
The step's check takes the worst verdict and counts in the test verdict like a
path check. `result.json` gets `mtu.<step>.paths`; the report gets an
`MTU check` section per step.

## Not in scope

- **Black-hole check** (a large TCP transfer between MTU-1500 hosts while ICMP
  is blocked). It needs a listener, a byte count and a completion deadline,
  which belongs with the native TCP stream work (`transport_streams`, not on
  `main`). Set 2 already shows whether the ICMP reaches the sender, which is
  what decides a black hole.
- **Which edge clamps.** Host captures see a SYN after both edges, so the check
  proves clamping per direction, not per edge.

## Decisions for the operator

- The term "MTU check" goes into the glossary as proposed, not yet agreed.
- The black-hole check stays out of this change.

## Verification

- Linux routers: a containerlab lab of four Alpine nodes h1 – r1 =(MTU 1370)=
  r2 – h2, hosts at MTU 1500, nftables clamping MSS to 1330 (Debian VM kernel
  7.2.12, TShark 4.4.19). `lab_mtu.run` with `mtu: 1370`, `router`, `mss: 1330`
  and `udp: true`: all six sets and both connections `pass`. That run is the
  fixture in `tests/fixtures/mtu/`.
- Without the route cache flush, a set without DF after a DF set left the
  sender already fragmented; the check gives `error` for it.
- RouterOS: `nw test run` on the running `vpn-two-customer-four-hub` lab
  (mikrotik-mlag-testsuite, dual customer, VXLAN over WireGuard, CHR 7.25.3),
  path `s1-acme-meter:eth1` → `acme-client:eth1`, `mtu: 1370`, `mss: 1330`,
  `udp: true`. Both hosts were raised to MTU 1500 for the run and set back to
  1370 after. Verdict `fail`, and replay gave the same result:
  - 1370 bytes with DF arrived whole, ICMP and UDP (pass);
  - 1371 bytes without DF arrived in fragments, ICMP and UDP (pass);
  - 1371 bytes with DF was dropped and no ICMP reached the sender, ICMP and UDP
    (fail): a path MTU black hole;
  - SYNs arrived with MSS 1460 in both directions (fail): no clamping.
- Second review of 2026-12-18 (Standards and Spec, Correctness, and ToFaRev
  with GLM 5.3) found no P0–P2 defects. Fixed after it: a set with fewer than
  three packets sent gives `error`; events match by protocol; a failing UDP
  bind gives `error` instead of stopping the run; packet sets are called sets,
  not cases, in code and `result.json`; the report lists error rows; the
  guide states that a delivered or fragmented set fails on ICMP fragmentation
  needed. Left as is: MTU points decode a second time with TShark; two paths in
  one step between the same addresses and port pool their SYNs.
- Not verified: the OT Connect lab itself; it runs this after the change lands.
