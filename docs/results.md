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
uv run nw run switch1 \
  ':put [:serialize to=json options=json.no-string-conversion [/interface/print detail as-value]]' \
  --store-results
```

With the default terminal output, each invocation prints its saved results
directory. Use those paths when comparing the runs:

```bash
uv run nw diff ./results/run-001 ./results/run-002 --structured --key name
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
uv run nw diff ./results/run-001 ./results/run-002 --structured --key name \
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
Use intent checks separately for requirements such as a link being up.
The existing text and heuristic comparison modes keep their behavior.

## Build an optics inventory from saved replies

Use `nw report optics-inventory` to find installed modules and see which
diagnostics and counters the devices supplied. A saved state pass is enough
to list modules. Use the `./optics-state` directory created in the
[collection example](#rank-optical-links-from-saved-replies). The command
reads local files and opens no sessions.

```bash
uv run nw report optics-inventory ./optics-state --save ./optics-inventory
jq -r '.cages[] | select(.presence == "present") |
  [.device, .cage, .identity.vendor_name, .identity.part_number,
   .identity.serial_number, .classification.standard] | @tsv' ./optics-inventory/inventory.json
```

Use a fresh or empty destination. Add saved counter, interface state and PHY
replies as further inputs. JSONL from `nw run --output-mode json`, JSON command
results and directories of saved JSON results are supported. Use
`--output-mode json` to write the inventory object to stdout.
The query prints six tab-separated columns for each installed module, starting
with the device and cage and ending with the identified media standard.

The [version 1 JSON Schema](optics-inventory.schema.json) describes the
inventory. Start at `cages` for the reported presence, identity and attached
interfaces. Each occupancy keeps its own identity, classification and sample
references. Look up a sample's `source` in `sources` to find the command,
file or JSONL line and time basis. Keep the original replies so you can
rebuild the inventory as readers improve.

Use `--metadata` when a saved name needs an alias or a documented part adds
information the module does not report. Exact part entries use `maker`,
`part`, `source`, and one or more of `assembly_type`, `medium`, or
`standard`. The source is stored as a citation. An installed module can lack
power readings. An optical power claim from an identified copper module is
retained with `applicability: inapplicable`.

## Rank optical links from saved replies

Use the packaged `optics_counters` and `optics_state` sequences on a MikroTik
or Cumulus device or group. Run these commands from the machine where you
want to keep the evidence. Set `general.results_format: json` in the inventory
so that stored command replies can be replayed. Use a new directory for each run.

```bash
uv run nw run switches optics_state --store-results --results-dir ./optics-state
uv run nw run switches optics_counters --store-results --results-dir ./optics-before
sleep 60
uv run nw run switches optics_counters --store-results --results-dir ./optics-after
uv run nw report optics-inventory ./optics-before ./optics-state ./optics-after --save ./optics-inventory
uv run nw report optics ./optics-inventory/inventory.json --save ./optics-report
```

Open `optics-report/result.json` for the field values, units, module serials,
per-lane readings, both counter totals, deltas and references to individual replies.
`report.md` ranks the links. A single reading gives a counter total. Two
timestamped readings of the same counter command give a delta.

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

Use `nw report optics` with one version 1 inventory or with saved Networka
replies. The report reads local files. An inventory carries the values and
references needed to generate a report after the original files move. When
given saved replies directly, the command builds the same inventory in memory.

```bash
uv run nw report optics ./before ./after ./optics.jsonl \
  --metadata ./optics-metadata.yml --save ./optics-audit
```

Open `optics-audit/report.md` for a fleet overview. **At a glance** counts
physical ports with installed modules. **Physical ports by speed and module type**
shows the reported link speeds and the module forms at each speed. A breakout
port counts once, with its reported member speeds, such as 2 × 50 Gb/s.
**Optics and cabling** counts each identified connection once, grouped by
connection type and media standard. The coverage notes show which ports need
part specifications, fuller module replies or a check of conflicting evidence.
Expand **Parts to verify first** for the exact parts covering the most ports.
Expand **Cable assemblies and lengths** for parts and any reported lengths.
Expand **Reported connectors, wavelengths and module reach** for the available
module specifications. Use cabling records to identify installed patch fiber.
Combined form labels preserve the family the switch reported.
Missing link rates appear as **Unreported**. Expand the vendor breakdown to
see how many occupied ports use each module vendor.
Modules with no vendor name appear as **Unreported**. The overview counts
only records with an identified physical port and gives the number of records
with an unresolved port mapping. The same counts are in `result.json` under
`inventory.summary`.

Under **Findings**, each entry explains what happened at the port, why it has
that priority and what to check next. Expand **Readings and sources** for the
original counter values, limits and reply locations. Under **Installed
modules**, expand a device to see the port, vendor, part and serial
number of each module on an identified physical port, including down links.
The media column includes the reported wavelength, connector and reach where
available.
When the physical port cannot be established, the list labels the location
as a reported interface. These records stay outside physical-port totals.
In `result.json`, `inventory.cages` keeps each module's readings and history.
Look up their evidence in `inventory.sources`.
Use the standalone `inventory.json` to audit empty cages or unresolved presence.
Use a new or empty directory with `--save`.
Use `--output-mode json` to also emit the structured results on stdout.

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

High findings include confirmed frame corruption, uncorrectable errors and
carrier loss on expected-up links. Medium findings include repeated ingress
discards and threshold crossings on operating ports. An installed module with
loss of signal and unknown service intent calls for a Low service-status
check. A single cumulative total remains in the inventory. The report lists
missing counter intervals, inapplicable optical claims and unknown target
coverage in the coverage section.

Exit 0 means the report was generated, including when it contains collection
issues. Invalid input or an unsuccessful save produces exit 2.

For a verified whole-group example, see the
[three-switch collection result](upgrade-runbook.md#inspect-the-verified-lab-result).
It includes the actual colored comparison output and downloadable saved bundles.

## Compare optics readings across two collection passes

To see what changed since an earlier pass, save each pass as its own
`inventory.json`. Use the same device group and run `optics_state` before
`optics_counters` in each pass. Collect the second pass whenever you need
it, for example the following day.

```bash
uv run nw report optics --compare ./first/inventory.json ./second/inventory.json \
  --save ./optics-comparison
```

Open `optics-comparison/report.md` for the fleet summary and finding changes.
**Optics and cabling** compares identified connections and coverage in both
inventories. Expand the cable assembly and module details when needed.
Module change rows show the media details alongside module identity.
The report shows module changes by physical port and selected optical power
and counter changes, with elapsed time and source references. For every
comparison, open `result.json` and look under `comparison`. A breakout cage
counts once in the module summary. A missing port reading, an unknown module
or a counter reset appears as a comparison gap. Counter deltas account for
the saved readings between the two selected values. Recovery requires a
later compatible reading that shows the earlier signal cleared.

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
uv run nw report logs ./evidence --metadata ./log-report.yml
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
uv run nw report logs ./evidence --metadata ./log-report.yml --save ./log-review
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
