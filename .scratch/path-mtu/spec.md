# MTU check: packets larger than the path MTU

Status: ready-for-agent

## Goal

A lab test proves how a network handles IP packets larger than a tunnel's MTU,
with hosts at MTU 1500: the OT Connect lab must show that TCP MSS is clamped to
1330 at both customer edges, that a DF packet over 1370 bytes gets ICMP
fragmentation needed with MTU 1370 back to the sender, and that a packet over
1370 bytes without DF is fragmented and delivered.

## Shape

An MTU check is a new optional `mtu` key on an `observe: true` step, beside
`path` and `distribution`. It is not a stream: streams send a ping every 100 ms
for the whole test and every step limits their outage, while a packet that
must be refused is lost by design. Lab files do not change.

```yaml
- name: Path MTU
  action: {observe: true}
  hold_s: 1
  max_outage_s: {site-to-cc: 0}
  expected: The tunnel MTU of 1370 is enforced and MSS is clamped to 1330.
  mtu:
    pings:
      - {from: site1:eth1, to: cc1:eth1, size: 1400, df: true,
         outcome: fragmentation_needed, next_hop_mtu: 1370, router: 10.10.1.1}
      - {from: site1:eth1, to: cc1:eth1, size: 1400, df: false, outcome: fragmented}
      - {from: site1:eth1, to: cc1:eth1, size: 1370, df: true, outcome: delivered}
    mss:
      - {from: site1:eth1, to: cc1:eth1, max: 1330}
      - {from: cc1:eth1, to: site1:eth1, max: 1330}
```

| Key | Meaning |
| --- | --- |
| `pings[].from`, `to` | Points on Linux hosts; the ping goes to the IPv4 address of `to`. |
| `size` | IP packet length in bytes, 64 to 65535. |
| `df` | `true` sets "don't fragment", `false` clears it. |
| `outcome` | `delivered`, `fragmented` or `fragmentation_needed`. `fragmented` needs `df: false`, `fragmentation_needed` needs `df: true`. |
| `next_hop_mtu` | Required for `fragmentation_needed`, refused otherwise: the MTU the ICMP must carry. |
| `router` | Optional for `fragmentation_needed`: the IPv4 address the ICMP must come from. |
| `mss[].from`, `to` | Points on Linux hosts; Networka opens one TCP connection from `from` to `to`. |
| `mss[].max` | The highest MSS a SYN may carry when it arrives at `to`. |
| `mss[].port` | Optional TCP port, default 9. A refused connection is fine: only the SYN counts. |

## Run

Before the hold of the step, for each entry in file order, Networka:

1. flushes the source's route cache (`ip -4 route flush cache` in its
   namespace), so a path MTU learnt earlier, also from this test's own DF
   ping, neither fragments a packet at the sender nor lowers the MSS it offers;
2. for a ping, sends three echo requests 200 ms apart from a raw socket bound
   to the source interface, with identifier `ident`. A DF ping uses the Linux
   mode `IP_PMTUDISC_PROBE`, which sets DF and ignores the learnt path MTU, so
   every ping leaves at full size; a ping without DF uses `IP_PMTUDISC_DONT`.
   Identifiers start at 61441 and count up across the steps of the test. A raw
   socket replaced iputils `ping -M`, whose mode name is a word the glossary
   hook refuses in `src/`;
3. for an MSS entry, connects once from the source interface with a 1 s timeout;
4. records an event with the addresses, size, DF, identifier and port.

Networka captures at every `from` and `to` point for the whole test.

## Verdict

All evidence is read from the captures at `from` and `to` in the step window,
so replay judges it again.

Every entry first needs usable captures and proof that the sender sent what the
test asked; otherwise it gives `error`:

- a ping: at least one request at the source capture, each unfragmented, with
  IP length `size` and the asked DF flag;
- an MSS entry: at least one SYN at the source capture, offering an MSS above
  `max`; a sender that already offers `max` or less cannot show clamping.

Then each entry gives `pass` or `fail`:

| Outcome | Pass when |
| --- | --- |
| `delivered` | Every request reached `to` in one piece and its reply returned to the source. |
| `fragmented` | Every request reached `to` as two or more IP fragments and its reply returned to the source. |
| `fragmentation_needed` | No request reached `to`, no reply returned, and at least one ICMP type 3 code 4 quoting the ping reached the source; every such ICMP carries `next_hop_mtu` and, with `router`, comes from that address. |
| MSS | Every SYN of the connection that reached `to` carries an MSS of `max` or less, and at least one reached it. |

The step's MTU check takes the worst verdict of its entries and counts in the
test verdict like a path check. `result.json` gets `mtu.<step>` and the report
gets an `MTU check` section per step.

## Not in scope

- **Black-hole check** (a large TCP transfer between MTU-1500 hosts while ICMP
  is blocked). Left out: it needs a listener, a byte count and a completion
  deadline, which is a TCP stream measurement and belongs with the native TCP
  stream work (`transport_streams`, not on `main`). The fragmentation-needed
  ping already shows whether the ICMP reaches the sender, which is what decides
  a black hole.
- **SYN-ACK MSS.** The reverse `mss` entry checks the other direction instead.
- **Which edge clamps.** Host captures see a SYN after both edges, so a lab
  that must prove each edge clamps on its own needs a capture point between
  them. Inside WireGuard there is none, so the OT Connect lab proves that the
  path clamps in each direction.

## Decisions for the operator

- The term "MTU check" goes into the glossary as proposed, not yet agreed.
- The black-hole check stays out of this change.

## Verification

- Real packets: a Linux network namespace path h1 – r1 =(MTU 1370)= r2 – h2,
  hosts at MTU 1500, nftables clamping MSS to 1330 on r1 and r2, Debian VM
  kernel 7.2.12, iputils 20240905, TShark 4.4.19. Saved as the test captures in
  `tests/fixtures/mtu/`. A DF ping of 1400 bytes got ICMP 3/4 MTU 1370 from
  10.0.1.1; a non-DF one arrived as 2 fragments and was answered; a SYN left
  with MSS 1460 and arrived with 1330. Without the route cache flush, the
  non-DF ping after the DF ping was fragmented by the sender itself.
- The run path on a containerlab copy of that topology (Alpine nodes, the same
  addresses, nftables clamping): `lab_mtu.run` and `lab_mtu.proof` gave `pass`
  for all five entries of the example shape.
- RouterOS: `nw test run` of the example shape on the running
  `vpn-two-customer-four-hub` lab (mikrotik-mlag-testsuite, dual customer,
  VXLAN over WireGuard, CHR 7.25.3), with `s1-acme-meter:eth1` and
  `acme-client:eth1` raised to MTU 1500 for the run and set back to 1370
  after. Verdict `fail`, and replay gave the same result:
  - 1400 bytes without DF arrived in fragments and was answered (pass);
  - 1370 bytes with DF was delivered whole (pass);
  - 1400 bytes with DF was dropped and no ICMP reached the sender (fail):
    a path MTU black hole;
  - SYNs arrived with MSS 1460 in both directions (fail): no MSS clamping.
- Not verified: the OT Connect lab itself; it runs this after the change lands.
