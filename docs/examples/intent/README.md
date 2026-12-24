# Experimental operational intent comparison

This example checks archived MikroTik replies and one published Junos reply
against expected values, once in each platform's own words and once in shared
words. To check your own devices, use the
[intent verification guide](../../intent.md).

The example needs no devices. It needs a Networka checkout and the MLAG lab
repository at commit `59299681efd9089e6bba5a008cb1e220bb94d19e`,
because later commits no longer contain the archive's parsing code. Run it from the
Networka repository root.

```bash
MLAG=$(mktemp -d)/mlag
git clone https://github.com/narrowin/mikrotik-mlag-testsuite "$MLAG"
git -C "$MLAG" checkout 59299681efd9089e6bba5a008cb1e220bb94d19e
PYTHONPATH="$MLAG/src" uv run --locked python docs/examples/intent/compare.py "$MLAG"
```

It reads selected records from the MLAG lab checkout and uses the lab's
existing RouterOS text-parsing code.
It also reads a projection of one published Junos interface row embedded in
the script. The example prints the source, command, expected and actual values,
and verdict for each check. The verdicts are in the report, and the process
exit status indicates whether the example ran. [Example script](compare.py).

The command uses the lab's parsing code from source and Networka's RouterOS
bridge-port check from the project environment.
The power-loss test is
`2026-11-24-power-loss / small-stp-off / 01-primary-power-loss`.
The archive's JSONL is the lab's envelope around raw RouterOS command text or
an SSH error. The lab's function `summarize_router` extracts bridge and Ethernet
monitor status from that text.
[Test archive][archive], [Command reading code][reading-code], [RouterOS parsing code][parsing-code].

The Junos example uses the native JSON shape of
`show interfaces terse | display json` from the published vMX-1 transcript.
The embedded projection preserves the wrapping arrays and `data` fields for
the physical interface `ge-0/0/0`. The printed sample is truncated and
contains one interface row for this example. [Published Junos sample, pp. 58–59][juniper].

## Native JSON for spanning-tree intent

To check whether a RouterOS bridge port is forwarding, write one `bridge_port`
item for it and [run it with `--save`](../../intent.md#run-save-and-replay).
Its reader, `read_bridge_port`, sends these two read-only commands. The `.id`
in the monitor command comes from the statistics row whose `bridge` and
`interface` match, and only joins the two replies.

```routeros
:put [:serialize to=json options=json.no-string-conversion [/interface/bridge/port/print stats as-value]]
:put [:serialize to=json options=json.no-string-conversion [/interface/bridge/port/monitor *4 once as-value]]
```

Take the replies of that reading out of the saved `evidence.json`, with your
device name in place of `switch1`.

```bash
jq '.devices["switch1"].readings[0].replies' saved/evidence.json > ether2-evidence.json
```

Judge the saved replies with the example. It calls
`intent.check_bridge_port` with the expected `{"forwarding": true}`.
[Example implementation](compare.py) · [RouterOS scripting reference][routeros-scripting].

```bash
PYTHONPATH="$MLAG/src" uv run --locked python docs/examples/intent/compare.py "$MLAG" \
  --routeros-stp-port bridge ether2 ether2-evidence.json
```

In CHR 7.20.6 and 7.24.5 evidence, `ether2` supplied `false` (fail) and a
forwarding bond supplied `true` (pass). A disabled `ether3` omitted the field
and gave error at the time. An inactive port now reads as not forwarding. A
command error, invalid JSON, ambiguous port, or wrong monitor ID gives error.

### Medium MikroTik lab replay

On 2026-11-25 the two Medium cores and the access switch ran RouterOS CHR
7.26beta7. This read-only SSH capture used the commands above. Each core's
`access-uplink` resolved to `*1` and the access switch's `uplink` to `*0`.
The check ran on the saved device replies.

On `dc1-core-mlag1`, the port statistics contained this row with unrelated
fields omitted. The `monitor *1 once as-value` reply carried the same `.id`
and the native Boolean shown below.

```json
{".id":"*1","bridge":"bridge","interface":"access-uplink"}
```

```json
{".id":"*1","interface":"access-uplink","forwarding":true,"status":"in-bridge"}
```

| Device | Selected bridge port | Expected forwarding | Observed forwarding | Verdict |
| --- | --- | --- | --- | --- |
| `dc1-core-mlag1` | `access-uplink` (`*1`) | `true` | `true` | Match |
| `dc1-core-mlag2` | `access-uplink` (`*1`) | `true` | `true` | Match |
| `dc1-access-switch1` | `uplink` (`*0`) | `true` | `true` | Match |

As a negative control on the saved reply, the comparator expected `false` against
the unchanged core-1 reply and reported a mismatch. A separate native JSON
read with `:put [:serialize to=json options=json.no-string-conversion
[/interface/bridge/print as-value]]` returned `protocol-mode: "none"` on all
three bridges. That differs from the checked-in `rstp` startup profile.
The forwarding verdict describes the bridge-port flag. The live reading had
no active STP election. [Medium startup reference][medium-startup].

### Cumulus Linux (provisional)

The Cumulus checks in `compare.py` read saved `nv show interface --output json`
and `bridge -j link show` replies. They have not been checked on a switch. See
[Add a platform](../../intent.md#add-a-platform) for the Cumulus field sources.

## Intent verdicts

The shared intent expects physical link status `up`. RouterOS supplies
`ether2` status from `/interface ethernet monitor ether2 once`. Junos supplies
`oper-status` from the selected physical interface row. Its separate
`admin-status` field describes administrative state and plays no part in
the comparison.

| Evidence | Native expected → actual | Translated expected → actual | Verdict |
| --- | --- | --- | --- |
| [RouterOS p2/ether2, before][p2-before] | `link-ok` → `link-ok` | `up` → `up` | Match |
| [RouterOS p2/ether2, during][p2-after] | `link-ok` → `no-link` | `up` → `down` | Mismatch |
| [RouterOS p2/ether2, recovered][p2-recovered] | `link-ok` → `link-ok` | `up` → `up` | Match |
| [RouterOS p1/ether2, during][p1-timeout] | `link-ok` → `error` | `up` → `error` | `error`. SSH timed out. |
| [Junos vMX-1/ge-0/0/0][juniper] | `up` → `up` | `up` → `up` | Match against the published row |

The bridge checks stay platform-specific in both paths. Both peers report
`mlag-state=connected` before power loss, with `primary` on p1 and
`secondary` on p2. During power loss, p2 reports `peer port not running`
and omits the active role. Both values are missing on p1 after the SSH
timeout. The recovered p2 sample reports `connected` and `secondary`
again. These values come from `/interface bridge monitor bridge once`.

## Differences from the state before the fault

For each peer, the comparison uses one reading fully inside the quiet window
before the fault. During power loss, p2's physical link and MLAG state are
`changed` against that reading, while its active role comparison is
`error`. The SSH timeout leaves all three p1 comparisons
`error` until p1 replies again. Readings fully inside the
measured recovery window match all three facts from before the fault on both peers.
The Junos excerpt supplies a single fact. The selected checks leave extra
interfaces outside their scope. A missing field or row provides insufficient
evidence to assert that an interface is absent. [Power-loss events][power-events],
[p1 before][p1-before], [p1 recovery][p1-recovered],
[p2 before][p2-before], [p2 recovery][p2-recovered].

## Bond eligibility and spanning tree

In the Small lab MSTP bond-member-loss test, the captured configuration
binds `client1` to `ether3` and `client2` to `ether4` on each peer.
The RouterOS LACP monitor reports synchronized, collecting and distributing
(`SCD`) flags on both actor and partner for all four configured members in
the first samples. In p1's fault-window sample, `client1/ether3` has
`no-link` and loses LACP eligibility. `client2/ether4` still matches.
This verifies the selected members' LACP eligibility and detects a loss of
redundancy on one leg. Host-to-host reachability is checked separately.
[p1 configuration][bond-config-p1], [p2 configuration][bond-config-p2],
[p1 before][bond-p1-before], [p2 before][bond-p2-before],
[p1 during][bond-p1-during], [reading commands][legacy-reading].

In the same test, p1 reports CIST (Common and Internal Spanning Tree) root
ID `0x1000.52:54:00:d7:0b:01` before and during the member loss. Before
loss, `client1` is a `designated-port` with `forwarding=yes`. During
loss, the multi-port command prints blanks in the `client1` role and
forwarding columns. The lab's existing whitespace-splitting code can shift another
port's values into those blanks. The example checks column counts and marks
both client1 checks `error` for that sample. The CIST result covers
the selected bridge and port. [p1 during][bond-p1-during],
[port parsing code][port-parsing].

## Reachability between the selected hosts

The Small lab MSTP direct-baseline report judges ICMP requests and replies
at the two bonded VLAN 110 hosts. Direction `101` is host A to B
and direction `201` is host B to A in this test. Both match the expectation
that all pings of the baseline were delivered. Stream IDs belong to their lab test
and topology. The legacy bond-member-loss test reuses `101` and `201` for
client1 and mobile, so neither ID identifies a direction across tests.
[Direct-baseline report][baseline-report], [direct stream mapping][direct-streams],
[root stream definitions][root-streams], [legacy stream definitions][legacy-streams].

The check requires a row for each selected direction and verifies that its
positive send count is accounted for by `baseline_good` and
`baseline_missed`, with an empty `capture_mismatches` list. Recorded
misses produce a mismatch with valid evidence. Missing directions,
unaccounted or absent sends, and captures at the two hosts that cannot be
shown to agree produce `error`. The inputs here are packet capture results, judged by the lab's own code, from
the named baseline, and the conclusion covers its two measured directions.
[Lab code that judges the pings][scoring-code].

An interrupted secondary-reboot report has no lost pings in the
recorded samples for either direction. The report records an interruption
and marks both the fault going down and coming back as errors. The full reboot
window verdict is `error` for both directions. [Recorded interruption][reboot-interrupted],
[incomplete steps][reboot-interrupted-steps].

## Where the two approaches differ

Both approaches need command-specific extraction. The native check also
requires the operator to know each command's field and expected value. The
translated check keeps that decision next to the extractor so one expectation
can be used by both platforms. This example maps two RouterOS values, passes
through known Junos values, and leaves the MLAG checks native.

Networka can supply the acquisition side from `RunResult`. Use
`command_results` for each device's command, output and error, or
`sequence_results` for its command-keyed outputs and device error. Route
the raw string to the decoder for its platform and exact command and carry
any failure into the verdict. Networka's stored JSON also carries the
command result as a string in `output`. The runnable `compare.py` example
uses the archive rows and the published Junos shape without devices.
[Networka run and storage guide][networka-run].

## Medium lab qualification on 2026-11-25

A one-off SDK capture with the published Networka v0.3.0 wheel and native
Scrapli on Python 3.15.2 supplied live RouterOS output for the same selected
operational checks. The two core peers and access switch all ran RouterOS CHR
7.26beta7. The check used read-only RouterOS commands and VLAN 110 pings between
hosts. The results describe one live reading. No faults were injected and no
configuration was changed.

- **Ethernet and MLAG.** Each of the three devices reported `link-ok` on
  `ether2`, `ether3` and `ether4`. The core peers both reported
  `mlag-state=connected`, with `primary` on the first peer and `secondary`
  on the second.
- **LACP.** All six selected members were eligible. The actor and partner
  both reported `SCD` on `access-uplink/ether3` and `client2/ether4` on each
  core peer, and on `uplink/ether2` and `uplink/ether3` on the access switch.
- **Reachability.** All three VLAN 110 pings succeeded in each direction
  between the two selected hosts.
- **Spanning tree.** The running bridges reported `protocol-mode=none`,
  which differs from the startup reference's RSTP mode. The selected ports
  reported `forwarding=yes`. Active spanning-tree root and port-role checks
  were inapplicable with STP disabled. The reported root ID
  `0x8000.00:00:00:00:00:00` is a placeholder. [Medium startup reference][medium-startup].

For core 1, the intent declares the two expected RouterOS bridge fields
directly. This fragment uses an initialized `NetworkaClient` as `client`
and the example's `summarize_router` and `show_intent` helpers.

```python
intent = {
    "device": "dc1-core-mlag1",
    "command": "/interface bridge monitor bridge once",
    "expected": {"mlag-state": "connected", "mlag-active-role": "primary"},
}

result = client.run(intent["device"], intent["command"])
reply = next(
    (
        row
        for row in result.command_results
        if (row.device, row.command) == (intent["device"], intent["command"])
    ),
    None,
)
facts = {}
if reply is not None and reply.error is None and reply.output is not None:
    facts = summarize_router(reply.output)["bridge"]

for field, expected in intent["expected"].items():
    show_intent(field, expected, facts.get(field))
```

Both fields matched in the live sample. A different reported value produces
`mismatch`. A failed or missing reply or an omitted field produces
`error` for the affected checks.

[archive]: https://github.com/narrowin/mikrotik-mlag-testsuite/tree/59299681efd9089e6bba5a008cb1e220bb94d19e/results/2026-11-24-power-loss/small-stp-off/01-primary-power-loss
[reading-code]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/src/mlag_lab/external_run.py#L215-L218
[parsing-code]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/src/mlag_lab/root_evidence.py#L84-L95
[power-events]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/results/2026-11-24-power-loss/small-stp-off/01-primary-power-loss/events.jsonl#L2-L15
[p2-before]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/results/2026-11-24-power-loss/small-stp-off/01-primary-power-loss/state-p2.jsonl#L3
[p2-after]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/results/2026-11-24-power-loss/small-stp-off/01-primary-power-loss/state-p2.jsonl#L17
[p2-recovered]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/results/2026-11-24-power-loss/small-stp-off/01-primary-power-loss/state-p2.jsonl#L171
[p1-before]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/results/2026-11-24-power-loss/small-stp-off/01-primary-power-loss/state-p1.jsonl#L3
[p1-recovered]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/results/2026-11-24-power-loss/small-stp-off/01-primary-power-loss/state-p1.jsonl#L68
[p1-timeout]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/results/2026-11-24-power-loss/small-stp-off/01-primary-power-loss/state-p1.jsonl#L16
[bond-config-p1]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/results/2026-11-24-small-search/mstp-default-l2/01-bond-member-loss/config-p1.txt#L54-L66
[bond-config-p2]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/results/2026-11-24-small-search/mstp-default-l2/01-bond-member-loss/config-p2.txt#L54-L66
[bond-p1-before]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/results/2026-11-24-small-search/mstp-default-l2/01-bond-member-loss/state-p1.jsonl#L1
[bond-p2-before]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/results/2026-11-24-small-search/mstp-default-l2/01-bond-member-loss/state-p2.jsonl#L1
[bond-p1-during]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/results/2026-11-24-small-search/mstp-default-l2/01-bond-member-loss/state-p1.jsonl#L20
[legacy-reading]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/src/mlag_lab/run.py#L43-L52
[port-parsing]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/src/mlag_lab/root_state.py#L16-L35
[baseline-report]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/results/2026-11-24-forwarding-checks/small-mstp-reboots/01-baseline/result.json#L575-L605
[reboot-interrupted]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/results/2026-11-24-forwarding-checks/small-mstp-reboots/01-secondary-reboot/result.json#L4-L9
[reboot-interrupted-steps]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/results/2026-11-24-forwarding-checks/small-mstp-reboots/01-secondary-reboot/result.json#L1076-L1105
[direct-streams]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/src/mlag_lab/direct_topology.py#L20-L23
[root-streams]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/src/mlag_lab/root_topology.py#L42-L47
[legacy-streams]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/src/mlag_lab/legacy.py#L18-L28
[scoring-code]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/src/mlag_lab/measure.py#L23-L49
[juniper]: https://www.juniper.net/documentation/en_US/day-one-books/DO_Automating_SALT.pdf#page=58
[networka-run]: ../../running-commands.md
[routeros-scripting]: https://manual.mikrotik.com/docs/developer-guides/scripting/
[medium-startup]: https://github.com/narrowin/mikrotik-mlag-testsuite/blob/59299681efd9089e6bba5a008cb1e220bb94d19e/labs/medium/medium.rsc#L2-L16
