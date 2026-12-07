# Results

Use `--store-results` to write command or sequence output to files.

```bash
nw run router1 system_info --store-results
nw run router1 "/system/identity/print" --store-results --results-dir ./captures
```

The command reports the results directory. Networka writes a timestamped
subdirectory under `general.results_dir`, or under the directory supplied
with `--results-dir`.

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

Each invocation prints its saved results directory. Compare those directories
using their actual paths:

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

## Rank optical links from saved replies

Use `nw report optics` with saved Networka results to review link state,
counter deltas and transceiver diagnostics together. The report reads files
locally. It accepts JSONL from `nw run --output-mode json` and JSON results
from `nw run --store-results`, including directories of those JSON results.

```bash
uv run nw report optics ./before ./after ./optics.jsonl \
  --metadata ./optics-metadata.yml --save ./optics-audit
```

Open `optics-audit/report.md` for the ranked findings, measurements, and
coverage summary. The companion `result.json` holds the full results and
source references. Use a new or empty directory with `--save`. Use
`--output-mode json` to also emit the structured results on stdout.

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
The JSON results written by `--store-results` carry their own timestamps.
The report compares consecutive, timestamped replies to the same exact
command on each device and interface. It preserves the raw counter names
and source references. Interface identity changes, observed module changes,
counter decreases, and conflicting samples leave the interval unusable.
Rates are calculated only for comparable counters. A missing counter stays
absent in the report. RouterOS counter arrays keep their shape and are
compared element by element when the shape matches. Array positions have no
optical lane assignment.

The optional metadata file supplies name aliases, verified peer endpoints,
and published receiver sensitivity for exact maker and part matches.
Set `expected_up` where the mapped link should carry traffic. If a peer is
unknown, the report shows the known endpoint by itself. Cumulus cage power
is reported once when several breakout interfaces share that cage.

```yaml
links:
  - endpoints: [[switch-a, swp1], [switch-b, swp1]]
    expected_up: true
aliases:
  saved-switch-a: switch-a
```

An entry under `receiver_limits` takes `maker`, `part`, `sensitivity_dbm` and
`source`. The report uses a published limit for RX when the reply has no
module thresholds. Missing power or limits stay empty. The JSON report
retains per-reading sources, threshold crossings, low-side margins,
interval status and collection issues. Reports rank expected carrier loss
first, followed by FCS or CRC growth, other interface errors, optical faults
or limit crossings, optical warnings, and missing counter coverage. For
ranking, each interface uses its latest interval. Rank 9 means there is no
ranked finding in the available evidence. Exit 0 means the report was
generated, including when it contains findings or collection issues. Bad
inputs or a complete absence of supported replies produce exit 2.

For a verified whole-group example, see the
[three-switch collection result](upgrade-runbook.md#inspect-the-verified-lab-result).
It includes the actual colored comparison output and downloadable saved bundles.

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
