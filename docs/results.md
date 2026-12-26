# Results

Use `--store-results` to write command or sequence output to files.

```bash
nw run router1 system_info --store-results
nw run router1 "/system/identity/print" --store-results --results-dir ./captures
```

The default terminal summary reports the directory where Networka wrote the
files. JSON output omits the directory from its summary. Raw output omits
the summary entirely. Networka creates a new timestamped
directory for each run that only your account can access on Linux and macOS.
If `general.results_dir` is omitted, Networka uses `results` under its per-user
`networka-output` data directory. Use `general.results_dir` or `--results-dir`
to choose a different location that other users cannot modify.

If you see `Unsafe output directory`, check the directory named in the
error and retry with `--results-dir` under a private directory you own.
The [output directory rules](backups.md#output-directories) also apply to
saved results. Earlier results remain in the directory used for that run
(`/tmp/results` with the previous default).

If a sequence fails after one or more commands succeed, the saved result
keeps the earlier replies and records the device error. This also applies
to sequences run against a group. JSON stdout includes the partial replies.

Set the file format in `config.yml`. The accepted formats are `txt`, `json`,
and `yaml`.

```yaml
general:
  results_dir: ./results
  results_format: txt
```

See [output modes](output-modes.md) to control what the CLI prints.

## Compare saved structured results

For exact collection and comparison commands, use the
[customer upgrade runbook](upgrade-runbook.md).

Use saved replies to see which device values changed after a software upgrade
or configuration change. Collect the same native JSON command on the same
devices twice, then compare the saved results without accessing the devices.

Save the results of a native JSON command or sequence with the existing
`nw run --store-results` option. Set `general.results_format: json` in your
configuration. The saved Networka result contains the device and command,
plus the device's reply in `output`; structured comparison decodes that reply.
The device command must itself produce valid JSON.

For example, collect a RouterOS interface table twice:

```bash
nw run switch1 \
  ':put [:serialize to=json options=json.no-string-conversion [/interface/print detail as-value]]' \
  --store-results
```

With the default terminal output, each invocation prints its saved results
directory. Use those paths when comparing the runs:

```bash
nw diff ./results/run-001 ./results/run-002 --structured --key name
```

The two directory names above are examples, with no special before/after
meaning. You can also pass two saved JSON result files or two native JSON
files. No devices are accessed during structured comparison.

DeepDiff compares the complete decoded replies. Collection timestamps and
other Networka metadata are excluded from the device payload. Saved collections
must cover the same device names and exact commands; missing replies, failed
group results, incomplete summaries, malformed JSON and duplicate saved
device/command pairs produce an error. Choose a single saved run directory,
not a parent containing several runs.

`--key name` matches rows in a top-level table by their `name` field. Each row
must have a unique string or integer key. Duplicate or missing keys are errors.
Without `--key`, array order remains significant, as needed for firewall rules.
A key applies to every reply being compared, so compare table queries
separately from replies with another shape.

Exclude specific payload paths explicitly with repeatable `--exclude-path`:

```bash
nw diff ./results/run-001 ./results/run-002 --structured --key name \
  --exclude-path "root['demo-bridge']['link-downs']"
```

Paths refer to the payload after indexing by `--key`, when provided. All native
fields and types are compared by default, including counters and properties
beginning with `__`. Exclusions are printed, and saved evidence is not changed.
DeepDiff is pinned to 9.2.1; incomplete comparisons are errors.

Color terminals use DeepDiff's compact colored view: changed values appear
inside the JSON structure, additions are green, removals are red, and unchanged
nested objects are collapsed. Without color, DeepDiff's text descriptions
identify additions and removals explicitly. `--output-mode json` emits the
structured changes and a comparison summary as JSONL.

Output says **Changes found** or **No differences found**. Exit status is
1 for differences, 0 for no differences and 2 for invalid inputs or unusable
evidence. Differences do not by themselves judge whether an upgrade succeeded.
Use [intent checks](intent.md) for requirements such as a link being up.

For a verified whole-group example, see the
[three-switch collection result](upgrade-runbook.md#inspect-the-verified-lab-result).
It includes the colored comparison output and downloadable saved bundles.

## Collect optics replies

Before you can list modules or rank links, save what the devices report.
Use the packaged `optics_counters` and `optics_state` sequences on a MikroTik
or Cumulus device or group. Run these commands from the machine where you
want to keep the evidence. Set `general.results_format: json` in `config.yml`
so that stored command replies can be replayed. Use a new directory for each run.

```bash
nw run switches optics_state --store-results --results-dir ./optics-state
nw run switches optics_counters --store-results --results-dir ./optics-before
sleep 60
nw run switches optics_counters --store-results --results-dir ./optics-after
```

The module state pass comes first, because a counter increase is ranked only
when an earlier, dated module state reply shows which module was in the port.
The two counter passes give the report a delta.

| Platform | What the sequences read |
| --- | --- |
| RouterOS 7.20.8 and later | Native JSON Ethernet monitor and hardware statistics for SFP and QSFP interfaces. |
| Earlier RouterOS | Ethernet inventory and monitor tables, plus one named hardware-counter record per interface. |
| Cumulus Linux 5.11 and later | Native NVUE transceiver inventory, then the value-and-threshold view in JSON for each reported front-panel cage. Each reply keeps its port name. |
| Cumulus Linux 5.0–5.10 | NVUE pluggable inventory where supported. Per-lane power is unavailable through this sequence. |
| Cumulus Linux 4.4 | NCLU pluggable inventory in JSON. Per-lane power is unavailable through this sequence. |

Cumulus counters come from iproute2 JSON on all these releases. Include
saved `ethtool -S swpN` replies if available for separate ASIC and driver
statistics. RouterOS retains the FEC counters its hardware exposes.
Optical power is in dBm and a margin to a limit is in dB. Temperature,
voltage and bias depend on module support.

On NVUE devices with PHY diagnostics, run `optics_phy` twice and include
both saved result directories in the replay. The JSON keeps the reported BER
and lane counters under `phy` and their deltas under `phy_intervals`.
Spectrum 1 lacks this NVUE view.

## Build an optics inventory from saved replies

Use `nw report optics-inventory` to find installed modules and see which
diagnostics and counters the devices supplied. A saved state pass is enough
to list modules. Use the `./optics-state` directory from
[Collect optics replies](#collect-optics-replies). The command
reads local files and opens no sessions.

```bash
nw report optics-inventory ./optics-state --save ./optics-inventory
jq -r '.cages[] | select(.presence == "present") |
  [.device, .cage, .identity.vendor_name, .identity.part_number,
   .identity.serial_number, .classification.standard] | @tsv' ./optics-inventory/inventory.json
```

Use a fresh or empty destination under a directory that other users cannot
modify. Add saved counter, interface state and PHY
replies as further inputs. JSONL from `nw run --output-mode json`, JSON command
results and directories of saved JSON results are supported. Use
`--output-mode json` to write the inventory object to stdout.
The query prints six tab-separated columns for each installed module, starting
with the device and cage and ending with the identified media standard.

```text
switch-a	sfp-sfpplus3	EDGE	10G-SFP-300I-MS	EXAMPLE0001	10GBASE-SR
```

This row comes from the saved replies of a MikroTik switch on RouterOS 7.24.7,
read by Networka 0.10.0. The device name and serial number are replaced.

The [version 1 JSON Schema](optics-inventory.schema.json) describes the
inventory. Start at `cages` for the reported presence, identity and attached
interfaces. Each occupancy keeps its own identity, classification and sample
references. Look up a sample's `source` in `sources` to find the command,
file or JSONL line and time basis. Keep the original replies so you can
rebuild the inventory as readers improve.

Use `--metadata` when a saved name needs an alias or a documented part adds
information the module does not report. Entries under `parts` use `maker`,
`part`, `source`, and one or more of `assembly_type`, `medium`, or
`standard`. The source is stored as a citation. An installed module can lack
power readings. An optical power claim from an identified copper module is
retained with `applicability: inapplicable`.

## Rank optical links from saved replies

Use `nw report optics` to see which links need attention first. Build one
inventory from the three directories of [Collect optics replies](#collect-optics-replies),
then rank it. Both commands read local files and open no sessions.

```bash
nw report optics-inventory ./optics-before ./optics-state ./optics-after --save ./optics-inventory
nw report optics ./optics-inventory/inventory.json --save ./optics-report
```

Open `optics-report/result.json` for the field values, units, module serials,
per-lane readings, both counter totals, deltas and references to individual replies.
`report.md` ranks the links. A single reading gives a counter total. Two
timestamped readings of the same counter command give a delta.

Each finding in `report.md` gives its priority, the reason and the next check:

```markdown
### 1. Weak receive signal and damaged frames

**High · Inspect first** — switch-b/sfp-sfpplus24 RX

24 incoming frames failed the frame integrity check in 59 seconds. Receive power measured -16.326 dBm, 5.226 dB below the published receiver sensitivity of -11.1 dBm (operator-entered metadata).

**Why high priority?** The rising error count and weak light at the same receiver make the incoming optical path the first place to investigate.

**Next check.** Inspect the fiber connections at this receiver. Check transmit power at the far end if it is known, then take another pair of error-counter readings.

**Module.** EDGE 10G-SFP-300I-MS · S/N EXAMPLE0002 · SFP/SFP+/SFP28/SFP56

[Readings and sources](details.md#finding-1)
```

Networka 0.10.0 built this finding from the saved replies of a MikroTik switch
on RouterOS 7.12. The device name and serial number are replaced.

### Report from saved replies or with metadata

Use `nw report optics` with one version 1 inventory or with saved Networka
replies. The report reads local files. An inventory carries the values and
references needed to generate a report after the original files move. When
given saved replies directly, the command builds the same inventory in memory.

```bash
nw report optics ./before ./after ./optics.jsonl \
  --metadata ./optics-metadata.yml --save ./optics-audit
```

### Read the report

Open `optics-audit/report.md` to see which links need attention and what is
installed. Follow **Readings and sources** from a finding to its counter
samples, limits and reply locations in `details.md`.

**Optics and cabling** counts pluggable transceivers by media standard and
cable assemblies by type. **Reported link speeds** shows the reported
operating rates. A breakout cage counts once, with its reported member
speeds, such as 2 × 50 Gb/s. The totals in `result.json` are under
`inventory.summary`.

Use `details.md` for the port inventory, module forms by speed, vendor counts,
parts to verify, and available connectors, wavelengths, assembly lengths and
rated reach. The inventory lists vendor, part and serial number by device
and port, including down links. Unresolved locations appear as reported
interfaces and stay outside physical-port totals. Use cabling records for
installed patch-fiber grade, route and length.
In `result.json`, `inventory.cages` keeps each module's readings and history.
Look up their evidence in `inventory.sources`.
Use the standalone `inventory.json` to audit empty cages or unresolved presence.
Use a new or empty directory with `--save`. Its parent must be a directory that
other users cannot modify, otherwise the command stops with
`Unsafe output directory`.
Use `--output-mode json` to also emit the structured results on stdout.

### Replies and counter intervals the report accepts

The qualified replies are RouterOS Ethernet `print terse`, `print stats`
and `monitor … once`, and Cumulus `ip -br link show`, `ip -s -s -j link show`,
NCLU or NVUE pluggable inventory, NVUE transceiver detail and NVUE interface
transceiver thresholds. For RouterOS Ethernet statistics and monitor replies,
the report accepts the legacy tables and native JSON. RouterOS statistics
also accept a single interface's `as-value` reply. RouterOS monitor integers
are milli-dBm, and a scalar power reading has no lane assignment.

Record the UTC collection time before each counter poll if capturing JSONL
directly. A line such as `2026-12-07T15:05:18Z` or
`COUNTERS_A 01 2026-12-07T15:05:18Z` timestamps subsequent replies.
The JSON results written by `--store-results` carry their file-write times.
The report compares consecutive samples from the same command, device,
interface, layer, direction, scope and time basis. Start with a dated module
state reading so subsequent counter readings can be associated with the installed
module. Counter readings with unknown or inferred occupancy remain
available in JSON and are excluded from ranked intervals. Interface
identity or module changes, counter decreases, a changed counter layout and
conflicting samples leave the interval unusable. RouterOS counter arrays are compared
element by element when their shapes match. Array positions have no optical
lane assignment.

### Add links and receiver limits with metadata

The optional metadata file supplies name aliases, verified peer endpoints,
and published receiver sensitivity for exact maker and part matches. Set
`expected_up: true` for a link that should carry traffic and `false` for
one that should be down. Leave it out when service intent is unknown.
Use `lanes` for verified pairs of optical channel identifiers in endpoint
order. Directional differences use compatible average-power readings and
include both sample times. When several breakout interfaces share a cage,
the report shows cage power once.

```yaml
links:
  - endpoints: [[switch-a, swp1], [switch-b, swp1]]
    expected_up: true
aliases:
  saved-switch-a: switch-a
```

An entry under `receiver_limits` takes `maker`, `part`, `sensitivity_dbm` and
`source`. Add `basis`, `rate_bps`, `lane_scope`, `application` or
`test_conditions` to describe the applicable measurement. A **module-reported**
threshold comes from the module diagnostics in the switch reply. When the
reply has no RX thresholds, the report can use a matching published receiver
sensitivity and labels it **operator-entered metadata**. Editing
`receiver_limits` changes how the report evaluates saved RX readings. An
omitted `basis` applies to a saved reading whose basis is also unspecified.
Limits with free-text `test_conditions` stay in the inventory for operator
assessment. The report records the sources and structured conditions of
each applied limit.

### Priorities and exit status

High findings include confirmed frame corruption, uncorrectable errors and
carrier loss on expected-up links. Medium findings include repeated ingress
discards and threshold crossings on operating ports. An installed module with
loss of signal and unknown service intent calls for a Low service-status
check. A single cumulative total remains in the inventory. The report lists
missing counter intervals, inapplicable optical claims and unknown target
coverage in the coverage section.

Exit 0 means the report was generated, including when it contains collection
issues. Invalid input or an unsuccessful save produces exit 2.

## Compare optics readings across two collection passes

To see what changed since an earlier pass, save each pass as its own
`inventory.json`. Use the same device group and run `optics_state` before
`optics_counters` in each pass. Collect the second pass whenever you need
it, for example the following day.

```bash
nw report optics --compare ./first/inventory.json ./second/inventory.json \
  --save ./optics-comparison
```

Open `optics-comparison/report.md` for the fleet summary and finding changes.
**Optics and cabling** compares identified connections and coverage in both
inventories. Module changes show the identity and media on each affected
physical port. `details.md` holds selected power and counter changes with
elapsed time, the evidence index, and inventory specifications. For every
comparison, open `result.json` and look under `comparison`. A breakout cage
counts once in the module summary. A missing port reading, an unknown module
or a counter reset appears as a comparison gap. Counter deltas account for
the saved readings between the two selected values. Recovery requires a
later compatible reading that shows the earlier signal cleared.

Each changed finding shows its earlier and later assessment:

```markdown
### New · switch-b/sfp-sfpplus24 RX

- Earlier — —
- Later — High · Weak receive signal and damaged frames · rx-fcs-error 23,894,346 → 23,894,370 (+24 frames in 59 s, asic) · -16.326 dBm · receiver sensitivity -11.1 dBm (operator-entered metadata) · -5.226 dB margin · EDGE 10G-SFP-300I-MS
- First ranked in the later inventory.
- Finding sources — — → E1, E2, E3, +1 more
- Assessment sources — E2
```

This block comes from a comparison of two collection passes on a MikroTik
switch, about a week apart. The device name is replaced.

Pass the earlier inventory first. `--metadata` applies the same aliases and
reporting limits to both inventories. `--output-mode json` writes the same
result as `result.json` to stdout.

## Rank log incidents from saved replies

Use `nw report logs` with saved Log Analytics replies to turn a window of
switch logs into ranked incidents. The report reads files locally and
contacts nothing. It accepts a controller log page, an `nwosctl` export
envelope, a bare list of rows, JSONL with one of those per line, and
directories of those files. The same row read from two replies is counted
once.

Collect the rows read-only with `nwosctl`, which takes an absolute window
and exits 3 when a query returns nothing, so an empty reply cannot be
mistaken for a quiet window:

```bash
nwosctl --network 1 logs search "link down" \
  --start 2026-12-08T19:00:00Z --end 2026-12-09T05:22:00Z \
  --limit 1000 --fail-empty --json --no-input --out /tmp/evidence/links.json
```

Then rank the saved replies against a metadata file of log rules:

```bash
nw report logs ./evidence --metadata ./log-report.yml
```

```text
┏━━━━━━━━━━┳━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━┳━━━━━━━━━┳━━━━━━━━━━━┓
┃ Priority ┃ Rank ┃ Log rule                     ┃ Rows ┃ Outages ┃ Status    ┃
┡━━━━━━━━━━╇━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━╇━━━━━━━━━╇━━━━━━━━━━━┩
│ High     │ 1    │ dist-peerlink-flapping       │ 14   │ 7       │ complete  │
│ High     │ 2    │ host-link-pairs              │ 828  │ 414     │ truncated │
│ Medium   │ 3    │ access-100g-carrier-drops    │ 12   │ 6       │ complete  │
│ Medium   │ 3    │ access-copper-drops          │ 56   │ 28      │ complete  │
│ Medium   │ 4    │ syslog-forwarding-failed     │ 5    │ 0       │ truncated │
│ Medium   │ 5    │ ntp-drift-write-failed       │ 71   │ 0       │ complete  │
│ Low      │ 6    │ frr-agentx-reconnected       │ 45   │ 0       │ complete  │
│ Low      │ 7    │ logrotate-helper-interrupted │ 2    │ 0       │ complete  │
│ Low      │ 8    │ poe-polls-denied             │ 124  │ 0       │ truncated │
└──────────┴──────┴──────────────────────────────┴──────┴─────────┴───────────┘
```

A saved file that holds no log rows is named in a warning after the table.
Add `--save` to write the full report instead of the table:

```bash
nw report logs ./evidence --metadata ./log-report.yml --save ./log-review
```

```text
Log report: log-review/report.md
```

The metadata file is required. It declares the window, optional source
aliases, the sources expected to log, and the log rules.

```yaml
window:
  start: 2026-12-08T19:00:00Z
  end: 2026-12-09T05:22:00Z
aliases:
  192.0.2.25: switch-a
expected_sources: [192.0.2.25, 192.0.2.71]
log_rules:
  - name: peerlink-flapping
    title: Peer-link flapping
    rank: 1
    match:
      ip: [192.0.2.71, 192.0.2.72]
      app: [sfp-sfpplus24]
    outages:
      down:
        contains_all: ["link down"]
      up:
        contains_all: ["link up"]
      limit_seconds: 1.0
      limit_reason: The bond has one member with carrier
      limit_source: ./peer-link-investigation.md
    cause: The optical path is impaired.
    next_step: Verify the other member can carry traffic alone.
```

A `match` selects rows by exact `ip`, `host`, `app` or `severity` value, by
`max_severity_code`, and by the literal text in `contains_all`,
`contains_any` and `not_contains`, with optional `ignore_case`. There are no
regular expressions. Add `match_any` with a list of alternative matches to
pin each port to its own device. Text is matched against the message with
the syslog header removed.

Declare `outages` to pair down and up rows per device and port. Each outage
carries a lower and an upper bound and the evidence reference of both rows.
Match one message family only: where a device logs the same transition
twice, matching both counts one event as two. Where the port is inside the
message rather than in the application name, read it with literal brackets:

```yaml
      port_between:
        after: "port: "
        before: ":"
```

Rank is declared per rule, 1 to 9, and lower is worse. Ranks 1 and 2 render
as High, 3 to 5 as Medium, 6 to 8 as Low. Declare it from impact, not from
the syslog severity, which inverts: a link drop logs at info and a denied
helper call logs at alert. The report then applies the rules it can
compute itself. An outage longer than `limit_seconds` and an outage with no
recorded recovery both force rank 1, and `limit_seconds` requires its reason
and source. A rule that matched nothing is reported at rank 9 as a wording
fault, never as a clean result. A rule whose rows come from a reply holding
fewer rows than the server reported is marked `truncated`, and its counts
are reported as a lower bound. `cause` and `next_step` are copied verbatim;
the report writes no cause of its own.

Open `log-review/report.md` for the priority overview, the per-incident port
and message tables and the coverage section. The companion `result.json`
holds every row count, outage interval, signature and source reference. Use
a new or empty directory with `--save`. Use `--output-mode json` to also
emit the structured results on stdout. Run the same command
with `--replay ./log-review` in place of `--save` to rebuild the report from
the evidence and compare it byte for byte with the saved one.

Exit 0 means the report was generated, including when it contains ranked
incidents. Bad inputs, no rows inside the window, and a replay mismatch
produce exit 2.

## Compare with saved output

Before the change, save the device's command output in a text file. If
you use a stored Networka result, copy the reply without the generated
headers. After the change, pass that saved output to `nw diff` to fetch and
compare the same command on the same device.

```bash
nw diff router1 "/system/identity/print" --saved-output ./saved/router1-identity.txt
```

For a sequence, supply a directory with one saved output file per command.
Name each file `cmd_<normalized-command>.txt`. Replace spaces and path
separators with underscores and trim the leading and trailing underscores.
For example, `/system/identity/print` uses `cmd_system_identity_print.txt`.
Use `--save-current` to keep the newly fetched output.

If you already have both text outputs, compare them without a device.

```bash
nw diff before.txt after.txt
```

A comparison reports output changes. Decide which changes are expected for
the work you are doing. [Diff options](reference/cli.md#nw-diff)
