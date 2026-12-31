# Intent verification

A network can answer pings while a bond member, a spanning-tree port or an MLAG
peer is in the wrong state. Write the state you expect in an intent file.
`nw intent run` reads the devices and gives each item a verdict, and
`nw intent replay` judges the saved replies again without the devices.

This page starts with two checks on one port, then describes the
[intent file](#intent-file), [running and replaying it](#run-save-and-replay)
and the commands behind each check. To update files written before Networka
0.9.0, use [Schema-driven intent](schema-driven-intent.md).

## Check carrier and LACP on the same port

Use the installed `nw` to find which checks can answer two questions about
MikroTik RouterOS `switch1`. Does `ether2` have carrier? Has LACP enabled that
port to receive and send traffic for `peer-bond`?

You need [Networka 0.9.0 or newer](getting-started.md) and a checkout of the
[MikroTik MLAG lab repository](https://github.com/narrowin/mikrotik-mlag-testsuite).
Run the following steps from `tests/small-bonded-peer-link/lab` in that
checkout. Step 4 also needs the lab running, and an `nw` on the lab machine.

1. List the installed intent platforms, list the checks on `switch1`, then
   get the inputs and copyable example for `lacp_member`.

    ```sh
    nw intent checks
    nw intent checks --device switch1 --config devices.yml
    nw intent checks lacp_member --platform mikrotik_routeros
    ```

    The device lookup shows `switch1 → mikrotik_routeros (inventory)` and
    includes `interface_up` and `lacp_member`. The detail lists `bond` and
    `member` as required parameters and the Boolean flags under `expected`.
    Platform lookups work without inventory. Both lookups use the installed
    check definitions without opening a device session.

2. Save the following list as `intent.yaml` beside `devices.yml`. Copy the
   first item alone to check carrier. Add the second when the same port
   should carry traffic for the bond.

    ```yaml
    - device: switch1
      check: interface_up
      params: {interface: ether2}
      expected: true

    - device: switch1
      check: lacp_member
      params: {bond: peer-bond, member: ether2}
      expected:
        synchronization: true
        collecting: true
        distributing: true
    ```

3. Validate the items against the inventory. This works before deployment.

    ```console
    $ nw intent check intent.yaml --config devices.yml
    intent.yaml: valid, 2 items
    ```

4. After [starting the lab](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/c0c909ccd5c7df70abeec62daa216736e91c90cd/tests/small-bonded-peer-link/README.md#run-the-test),
   copy `devices.yml` to a private directory.

    ```sh
    intent_config=$(mktemp -d)/devices.yml
    cp devices.yml "$intent_config"
    ```

    `nw` also loads the inventory that containerlab writes to the `clab-*`
    directory here. `switch1` is then in two inventories, and `nw` stops with
    `Device 'switch1' exists in multiple inventory sources`. Add this
    top-level setting to `$intent_config` to load the copy alone.

    ```yaml
    inventory:
      discover_local: false
    ```

    In the same file, set `devices.switch1.host` to the management address
    of the deployed switch, `nodes.switch1.mgmt-ipv4-address` in
    `clab-small-bonded-peer-link/topology-data.json`. In `devices.yml`,
    `switch2` repeats every setting of `switch1`, the address included, so
    use this copy for `switch1` only.

    Validate against the copy, then use it to read the switch, save its
    replies and replay the run.

    ```sh
    nw intent check intent.yaml --config "$intent_config"
    nw intent run intent.yaml --config "$intent_config" --save saved-intent
    nw intent replay saved-intent
    ```

    Both items pass when `ether2` has carrier and the local and partner
    flags show the member is synchronized, collecting and distributing.
    If carrier is up and the partner reports `distributing: false`, the
    carrier item passes and the LACP item fails.

Use [Intent checks by platform](intent-checks.md) to browse another check.
Add `--json` to [`nw intent checks`](reference/cli.md#nw-intent-checks) for
structured output. See how this example applies to a [failover test](intent-and-lab-tests.md#why-check-intent-before-a-failover-test).

## Problem

A network test needs to know whether each switch is in the state it should
be in: MLAG peers connected with the right roles, LACP members in use, bridge
ports forwarding, spanning tree rooted where planned. Each project used to
read and parse device output for each platform and kept no evidence that a
later run could check again. Networka now describes the intended state in one
file, reads the devices once, saves what they returned, and checks the saved
evidence the same way live and on replay.

## Design decisions

| Decision | Alternative considered | Why |
| --- | --- | --- |
| Reading and judging are separate. Readers only read and save replies; checks only compare saved evidence. | Check while reading, as a script does. | Saved evidence replays to the same verdict without devices, and a check can be tested without a lab. JSNAPy (save, then check) and SuzieQ (poll, then assert) split the work the same way. |
| Device output is read as JSON where the platform has it. A platform without structured output, Cisco IOS XE, is read through TextFSM templates picked by file name, from ntc-templates where its template is good and from Networka otherwise ([ADR 0031](adr/0031-a-platform-without-structured-output-is-read-through-textfsm-templates-picked-by-file-name.md)). | Parse CLI text with regular expressions or TextFSM templates everywhere. | Parsing text breaks on column layout, line wrapping and blank cells. JSON keeps field names and types. ANTA reads EOS JSON. Linux bonds are read as iproute2 JSON. One Linux source of a check has no JSON form and is read as text: the Linux `ping` summary line. The diagnostic host-bond watch of a lab test also reads `/proc/net/bonding/<bond>` as text for each member's partner system. IOL gives text only, and a template that refuses unknown lines, or a reply rule on each value read through an ntc template, turns unexpected text into `error`. |
| Each platform declares its checks beside its readers and normalizers under `platforms/<platform>/intent.py`. | A single catalog of fields for all platforms. | A check can keep its name and share comparisons across platforms while each declaration exposes the fields its platform can supply. |
| Platform-specific checks where no neutral field exists. | Force every property into the neutral model. | RouterOS configuration properties and the Linux active aggregator have no counterpart elsewhere. Keeping them platform-specific avoids fields that mean different things on different platforms. |
| Every result is `pass`, `fail` or `error`, and `error` is never a pass. | Treat missing evidence as a pass or skip it. | A check that could not see the state has not verified it. nornir-salt has the same three outcomes (PASS, FAIL, ERROR); ANTA (success, failure, error, unset, skipped) and pyATS (passed, failed, errored and four more) also keep an error apart from a failure. |
| Absence needs positive evidence, and every reply must identify its object. | Read an empty reply as "not there", and trust a reply to be about what was asked. | Before reading a value, a normalizer checks that the reply names the requested object by its key: the bridge print row `name` and the bridge monitor `.id` that matches it, the Ethernet monitor `name`, the bond row `port`, the host row `mac-address` and `bridge`, the port monitor `interface`. It reports `null` or an empty list only from such a reply that shows the object exists, for example a bridge print that contains the bridge. A missing or mismatched key, `{}`, or a failed or missing reply is `error`. |
| Within one try, state checks on one device share the reply to each identical command. | Share only when the reader and its arguments match. | Two RouterOS `property` checks with different selectors now see the same menu, including any read error. Each retry and watch sample reads afresh. Saved readings keep their original keys for replay and comparison. |
| The overall verdict is fail-first: any `fail` makes the run `fail` (exit 1), even when other items are `error`. | Error-first, where one unverifiable item hides a confirmed failure. | A confirmed wrong state is the more urgent result; the `error` items stay listed with their reasons. ANTA and pyATS rank an error above a failure instead. |
| The intent file states exact expected values. No operators, tags, skip rules or OpenConfig paths. | Expressions such as `is-gt`, tag filtering, or an OpenConfig model. | The checks compare normalized fields for equality, which covers device-state intent and keeps the file readable. Selection and arithmetic belong to the caller. NUTS uses the same plain expected-value form. |

Evidence trust: replay trusts that `evidence.json` was written by Networka
for the devices it names. Replies are identified by device and exact
command; RouterOS `monitor-slaves` does not echo the bond name, so the
command is the bond's identity. Hand-edited evidence, or replies swapped
between devices, is out of scope, as it is for the saved files of JSNAPy and Genie.
Duplicate keys and NaN or Infinity in the evidence or a reply, and duplicate
keys in an intent file, are rejected.

## Intent file

An intent file is a YAML list. Each item has these keys:

| Key | Required | Meaning |
| --- | --- | --- |
| `device` | Yes | Device name in the Networka inventory. Its `device_type` selects the platform. |
| `check` | Yes | A check name from [Intent checks by platform](intent-checks.md). |
| `expected` | Unless `compare` supplies all fields | The exact value or fields. |
| `compare` | No | [Keep selected fields unchanged](#watch-a-bridge-and-compare-with-a-saved-run) from a saved run. |
| `watch` | No | Check every complete reading during a period. |
| `control` | No | [Require another item to pass](#check-the-measurement-path) before judging this item. |
| `params` | Depends on the check | The check's parameters, for example `{bridge: bridge}`. |
| `name`, `source` | No | Labels for reports. |

[`nw intent check`](reference/cli.md#nw-intent-check) resolves each device in
the inventory and validates the item against that platform's definition.
The definition determines which parameters and expected fields are accepted.
Quote MAC addresses so YAML reads them as strings. Items built in Python use
the same validation. Errors identify the item and its file or `where` label.

### Check the measurement path

A failed ping to a service tells you little about that service if the router cannot reach its next hop. Give the next-hop check a unique `name` on the device. Use that name as the service check’s `control`. Save this RouterOS example as `path.yaml` and substitute your device and addresses.

```yaml
- name: service
  device: switch1
  check: ping
  control: link
  params: {dest: 198.51.100.1, count: 3, interval_ms: 200}
  expected: {reachable: true}
- name: link
  device: switch1
  check: ping
  params: {dest: 192.0.2.1, count: 3, interval_ms: 200}
  expected: {reachable: true}
```

Networka reads both items in the same try and keeps both replies. A passing `link` lets Networka judge `service` normally. If `link` fails, `service` gives ERROR even if its ping succeeded. The link itself remains a required check, so its FAIL makes the run fail. An unreadable link gives ERROR for both items. The service result keeps its observed value and names the control.

The order of the two items does not matter. Several items can share a control. A control cannot itself depend on another control. Neither item can use `watch`. Use `control` only in a standalone intent file.

### Wait for consecutive passes

After a routing change, wait until every item passes together three times. Allow 90 seconds and start a new try every two seconds.

```bash
uv run --locked nw intent check path.yaml
uv run --locked nw intent run path.yaml --until-pass 90 --interval 2 --consecutive 3 --save converged
uv run --locked nw intent replay converged
```

Without `--until-pass`, Networka reads the file once. With it, `--interval` defaults to one second and `--consecutive` to one pass. The first try starts immediately. Tries never overlap. Networka skips starts that fell during a slow read and keeps the original comparison references for every try. A wait cannot include `watch` because waiting for a later pass could hide a violation during a watch.

A FAIL or ERROR resets the count. Only tries completed by the deadline can count towards a pass. With three passes required, FAIL, PASS, PASS at expiry gives FAIL. Too few complete readings, or a missing reading that could have completed the required sequence, give ERROR. A rejected login or cancellation stops the wait with ERROR. Invalid options exit 2 before device access.

The table shows the last try completed in time. The wait summary gives the reason, the consecutive pass count and the last failed items. Replay uses the saved timing and replies, including the control checks, without contacting devices.

### Watch a bridge and compare with a saved run

An MLAG pair can exchange roles and recover between two reads. On RouterOS, save a reading of the connected peer before the change. The bridge replies include its role even when the item checks only connectivity.

Save this as `before.yaml` for `switch1` in your inventory.

```yaml
- device: switch1
  check: mlag
  params: {bridge: bridge}
  expected: {connected: true}
```

Save this as `during.yaml` beside it. Run the first command before the change and the second when you want the 30-second watch to start.

```yaml
- device: switch1
  check: mlag
  params: {bridge: bridge}
  expected: {connected: true}
  compare: {with: {run: ./before}, unchanged: [role]}
  watch: {duration_s: 30, interval_s: 1, max_interval_s: 1.5}
```

```bash
uv run --locked nw intent run before.yaml --save before
uv run --locked nw intent check during.yaml
uv run --locked nw intent run during.yaml --save during
uv run --locked nw intent replay during
```

A role change gives FAIL even if the last reading matches. In the Small lab on RouterOS 7.26beta7, `switch1` changed from secondary to primary at the reading 8.004 s into the watch. The first reading back at secondary was at 14.000 s. The result retained the failure.

| RouterOS check | Fields allowed in `compare.unchanged` |
| --- | --- |
| `mlag` | `role` |
| `stp_bridge` | `root_bridge_id`, `root_port` |

For RSTP, save a reading of the access switch with `expected: {root_port: uplink}` and add the comparison to the next item. In Medium RSTP the port stayed `uplink` when the last byte of the root bridge ID changed from `01` to `02`. The ID comparison failed.

```yaml
- device: access-switch
  check: stp_bridge
  params: {bridge: bridge}
  expected: {root_port: uplink}
  compare: {with: {run: ./before}, unchanged: [root_bridge_id]}
```

Omit `watch` to compare with the earlier value once. Use `watch` with `expected` alone to check a fixed value repeatedly. Supply each field only once. The saved directory is relative to the intent file. It must contain one matching single reading for the device, platform, check and parameters. A missing or ambiguous reference stops the run before device access. Replay uses the reference replies in the new evidence.

All times are positive seconds. Choose an `interval_s` no greater than either `duration_s` or `max_interval_s`. Use one schedule and one set of reader parameters per watched device. The maximum applies to read duration and the intervals from the start to the first read, between read starts and from the last read start to the end. Only reads started and finished inside the watch count. Allow for scheduling variation when choosing the maximum.

PASS covers the readings. A change between them can go unseen. A failed read or insufficient coverage gives ERROR unless another reading proves a violation. In that case the result shows both the failure and the evidence problem. To measure a lab action or a hold, use [watch_state in a lab test](lab-tests.md#watch-bridge-state-during-a-fault).

### Check the active gateway

Use `active_gateway` to require one specific IPv4 or IPv6 gateway on RouterOS. Select the routing table and the exact destination prefix. Copy the gateway value as RouterOS reports it, including any `@table` suffix.

```yaml
- device: switch1
  check: active_gateway
  params: {table: watch-lab, prefix: "2001:db8:51::/64"}
  expected: "2001:db8:100::2"
  watch: {duration_s: 30, interval_s: 0.2, max_interval_s: 1}
```

Omit `watch` to read once. The check takes a fixed `expected` gateway. A [lab step](lab-tests.md#watch-the-active-gateway) can limit the watch to steady forwarding.

| RouterOS reply | Verdict |
| --- | --- |
| The single active route has the expected gateway | PASS |
| The gateway differs, or the lookup succeeds in the named table and returns no active route for the prefix | FAIL |
| The table is unknown, the read fails, the reply is incomplete or inconsistent, or there are multiple active next hops | ERROR |

In Small on RouterOS 7.26beta7, withdrawing the route in `watch-lab` gave FAIL even though the same prefix stayed active in `main`. The last reading showed the original gateway again. A watch can miss a withdrawal between readings. Use traffic measurements to establish service impact.

### Choose a RouterOS ping source and packet size

Use a source address on the router to check a particular path. This example requires three replies to 1,370-byte IPv4 packets with the Don't Fragment flag set.

```yaml
- device: router1
  check: ping
  params: {dest: 192.0.2.1, count: 3, src_address: 192.0.2.2, size: 1370, do_not_fragment: true}
  expected: {received: 3}
```

Use the same IP version for `src_address` and `dest`. The [RouterOS packet size](https://manual.mikrotik.com/changelog/changelog-2026-09-30/) includes the IP and ICMP headers. The range is 28–65,535 bytes for IPv4 and 48–65,535 bytes for IPv6. Omit `do_not_fragment` for IPv6. Without the three options the router chooses the source and packet size and Networka sends the same command as before.

A fragmentation refusal counts as a lost ping. An unexpected host gives ERROR unless the reply identifies an intermediate IPv4 router reporting `fragmentation needed` or `fragmentation needed and DF set` for a numbered request with DF set. To verify fragmentation and delivery from captures on both hosts, use a [lab MTU check](lab-tests.md#mtu-check).

### Count RouterOS rows and check every match

One BFD peer can fail while others stay up. Use `property_count` for an exact number of matching entries and `property_all` to require the same property value on every matching entry. These two checks share one complete reading per device and menu.

```yaml
- device: router1
  check: property_count
  params: {menu: /routing/bfd/session, where: {state: down}}
  expected: 0
- device: router1
  check: property_all
  params: {menu: /routing/bfd/session, where: {vrf: swa}, name: state}
  expected: up
```

The first check can pass when the router reports sessions and none is down. The second also requires a session in `swa`. A different count or a confirmed mismatch gives FAIL. An empty menu, a missing selector field or an unknown `vrf` or `routing-table` gives ERROR. For `property_all`, no matching rows or a missing property gives ERROR unless a row proves a mismatch.

Use `property` for a single entry. Zero or multiple matches still give ERROR. In all RouterOS property checks, `where` and `name` use literal RouterOS JSON keys, including `.id` and `remote.address`. For example, select a BGP session with `where: {remote.address: 192.0.2.1}` and check `name: established`.

### Check a number or a duration on RouterOS

To require an MTU of at least 1,500 bytes and a handshake less than three minutes old on every enabled WireGuard peer, use two checks. Each returns a Boolean. The same YAML works in an intent file or a lab state check.

```yaml
- device: router1
  check: property_number
  params: {menu: /interface, where: {name: ether1}, name: actual-mtu, at_least: 1500}
  expected: true
- device: router1
  check: property_duration
  params: {menu: /interface/wireguard/peers, where: {disabled: false}, name: last-handshake, below: 3m}
  expected: true
```

Set exactly one limit in `params`. The value must be lower with `below`, higher with `above`, lower or equal with `at_most`, or higher or equal with `at_least`. A handshake exactly three minutes old fails `below: 3m` and passes `at_most: 3m`.

- `property_number` reads a finite JSON number. A Boolean or a quoted number gives ERROR.
- `property_duration` reads the elapsed time RouterOS reports, such as `00:01:57`, `1d02:03:04` or `00:00:00.125`. Write the limit as a nonnegative integer followed by `ns`, `us`, `ms`, `s`, `m`, `h`, `d` or `w`. The check can only use the precision in the reply.

Each selected row must give the expected Boolean. With `expected: false`, every selected row must fall outside the limit. A confirmed mismatch gives FAIL even when another row lacks the field. Otherwise an empty selection, missing field or unreadable value gives ERROR. A missing handshake age cannot establish that the peer is healthy.

The checks share the complete menu reading with `property_count` and `property_all`. Keep saved runs private because replies may include fields from other peers.

### Complete YAML in an editor

Export Draft 2020-12 JSON schemas from the installation that validates your
files. From your workspace root, create a local schema for each file format
you edit.

```sh
mkdir -p schemas
nw intent schema --platform mikrotik_routeros > schemas/intent.schema.json
nw test schema lab > schemas/lab.schema.json
nw test schema test > schemas/test.schema.json
```

For an intent file that spans platforms, omit `--platform`. Each item in the
mixed schema can match any one complete platform definition for its check.
The lab and test schemas use the same mixed intent definition for their
state checks. Refresh the exports after changing the Networka installation.
[Intent schema](reference/cli.md#nw-intent-schema) · [Lab and test schemas](reference/cli.md#nw-test-schema)

In VS Code with YAML Language Support by Red Hat, add associations in
`.vscode/settings.json`. Adjust the paths on the right to match your files.
Use separate patterns for intent, lab and test files.
[Local schema associations](https://github.com/redhat-developer/vscode-yaml/blob/main/README.md#local-schemas)

```json
{
  "yaml.schemas": {
    "./schemas/intent.schema.json": "intent.yaml",
    "./schemas/lab.schema.json": "lab/lab.yaml",
    "./schemas/test.schema.json": "tests/*.yaml"
  }
}
```

Run [`nw intent check`](reference/cli.md#nw-intent-check) or
[`nw test check`](reference/cli.md#nw-test-check) before a run. Networka
resolves each device against the inventory, detects duplicate YAML keys an
editor may have dropped, and requires an integer such as `1` where JSON
Schema also accepts `1.0`. Enable `format` checks in your schema validator
to validate IPv4 and IPv6 addresses. The test schema allows loss in increments
of 0.01 percent. If a validator flags `0.29`, use decimal arithmetic for the
schema and file values or confirm the value with `nw test check`.
`nw test check` also checks host-entry watches for duplicate MAC addresses
regardless of letter case.

The lab and test schemas describe YAML after
[environment variables](lab-tests.md#variables) are expanded. `nw test check`
expands those variables and checks relationships between the files. A live
run supplies the device readings and resolves targets in the deployed lab.

## Run, save and replay

Save this list as `intent.yaml`, with the devices, bridges, bonds and ports of
your own [inventory](other-repositories.md#where-the-inventory-is) in place of
the ones shown. The example is for a RouterOS switch.

```yaml
- name: mlag1 is MLAG primary
  device: dc1-core-mlag1
  check: mlag
  params: {bridge: bridge}
  expected: {connected: true, role: primary}
- name: client2 bond member in use
  device: dc1-core-mlag1
  check: lacp_member
  params: {bond: client2, member: ether4}
  expected: {synchronization: true, collecting: true, distributing: true}
- name: gateway answers every echo
  device: dc1-core-mlag1
  check: ping
  params: {dest: 192.0.2.1, count: 3}
  expected: {reachable: true}
- name: host port has BPDU guard
  device: dc1-core-mlag1
  check: property
  params: {menu: /interface/bridge/port, where: {interface: ether4}, name: bpdu-guard}
  expected: true
```

Check the file, read the devices, then judge the saved replies again.

```bash
nw intent check intent.yaml
nw intent run intent.yaml --save saved
nw intent replay saved
```

`nw intent check` reads no device. It checks the file and each item as
`nw intent run` does before it reads a device: the item keys, check, params
and `expected`, the device in the inventory, its declared `device_type`, and
that its platform supports the check. Set `device_type` on the device or in
the defaults for its devices file. The command prints one `error: <problem>`
line per problem on stderr and exits 1, or exits 0 when the file is valid.

`nw intent run` reads each item from the device selected by its full
inventory name, including any comma in the name.

`--save` writes three files:

- `intent.yaml`, the validated items, written before any device is read.
  Replay uses exactly these items.
- `evidence.json` with its `format`, the layout replay reads, the
  Networka version and, per device, its
  `device_type`, the `started` and `finished` times of its reads, and the
  readings. Each reading names its `reader` and `args` and holds the replies as `command`, `output` and `error`.
- `results.json` with the overall verdict and, per item, its name, source,
  device, check, expected and observed value, verdict and reason.

This historical evidence is from the first item of a passing run recorded
with Networka 0.4.1.

```json
{
  "networka_version": "0.4.1",
  "devices": {
    "dc1-core-mlag1": {
      "device_type": "mikrotik_routeros",
      "readings": [
        {
          "reader": "read_bridge",
          "args": [
            "bridge"
          ],
          "replies": {
            ":put [:serialize to=json options=json.no-string-conversion [/interface/bridge/print as-value where name=\"bridge\"]]": {
              "command": ":put [:serialize to=json options=json.no-string-conversion [/interface/bridge/print as-value where name=\"bridge\"]]",
              "output": "[{\".id\":\"*A\",\"name\":\"bridge\",\"protocol-mode\":\"none\"}]",
              "error": null
            },
            ":put [:serialize to=json options=json.no-string-conversion [/interface/bridge/monitor \"bridge\" once as-value]]": {
              "command": ":put [:serialize to=json options=json.no-string-conversion [/interface/bridge/monitor \"bridge\" once as-value]]",
              "output": "{\".id\":\"*A\",\"mlag-state\":\"connected\",\"mlag-active-role\":\"primary\"}",
              "error": null
            },
            "stats": {
              "command": ":put [:serialize to=json options=json.no-string-conversion [/interface/bridge/port/print stats as-value]]",
              "output": "[{\".id\":\"*1\",\"bridge\":\"bridge\",\"interface\":\"ether4\"}]",
              "error": null
            }
          }
        }
      ],
      "started": "2026-11-26T07:28:15.246775+00:00",
      "finished": "2026-11-26T07:28:15.247179+00:00"
    }
  }
}
```

Run and replay print the same table, shortened here. In this example the
partner of `ether4` does not report the member as synchronized, collecting
and distributing:

```text
Item                        Check        Expected                        Observed                         Verdict
mlag1 is MLAG primary       mlag         {"connected": true, ...}        {"connected": true, ...}         pass
client2 bond member in use  lacp_member  {"actor": {...}, "partner":     {"actor": {...}, "partner":      fail
                                         {"collecting": true, ...}}      {"collecting": false, ...}}
gateway answers every echo  ping         {"reachable": true}             {"reachable": true}              pass
host port has BPDU guard    property     true                            true                             pass
Intent verdict: fail
```

The intent verdict is `fail` when any item fails, `error` when no item fails
but at least one gives `error`, and `pass` otherwise. The exit
status is 0 for pass, 1 for fail and 2 for error, including an unusable
intent file or evidence; the command then prints one `error:` line and no
traceback. Values compare in value and type, also inside mappings and
lists. A reply succeeded only when its `error` is exactly `null`, and a
reading only when it has no `error` key; any other value, including `""`
or `false`, is an error. Malformed evidence, such as a device without a
list of readings, a reading or a used reply with an error, and any failure
inside a check give that item `error`, in a run and in a replay alike.
When a read finds that a device does not accept a connection or refuses
the login, its remaining readings in that try are not tried and carry the
same error.

`nw intent run` reads the devices in parallel, up to 32 at a time; the
readings of one device run in order on its own session. A run therefore
takes about as long as its slowest device: 132 items on five Cisco IOL-L2
17.18.2 switches and two Linux hosts read in 12 s, where one device after
another took 45 s.

`nw intent replay` writes nothing. Besides judging the saved items and
evidence again, it compares the new results with the saved `results.json`
byte for byte, as `nw test replay` does with `result.json` and `report.md`.
A difference prints `error: the replay differs from <file>` and exits 2, as a missing `results.json` does. Networka writes ordinary intent evidence in format 2. Items with `watch` or `compare` use format 3, which retains timed replies or the matching earlier replies. A wait uses format 4 and records the policy, relative times, replies of each try and finish reason. Replay reads all three formats.

Format 1 includes evidence saved without a `format` field, such as the example above. Replay exits 2 for an unsupported format. For a format mismatch or a difference in the saved result, [replay with the build that made the run](#replay-with-the-build-that-made-the-run).

In Python, `run_intent` reads the devices and then judges the evidence through
`replay_intent`, which raises `IntentError` for unsupported evidence formats.
`replay_directory` judges a saved directory again and also
returns the saved files it does not reproduce, an empty list when
`results.json` matches. Pass `parallel=False` to `run_intent` to read one
device after another:

```python
from network_toolkit import NetworkaClient, intent

items = intent.load_intent("intent.yaml")
with NetworkaClient() as client:
    report = intent.run_intent(client, items, save_dir="saved")
replayed, differs = intent.replay_directory("saved")
assert differs == [] and replayed.results == report.results
```

Extra keyword arguments of `run_intent` go to `NetworkaClient.run`, for
example `interactive_creds`. A single check can also be called directly on
the evidence of one reader, for example
`intent.check_mlag(evidence, "mikrotik_routeros", "bridge", {"connected": True})`.
The normalizers are public for callers that record a value over time, such
as `uptime_ns` for a before-and-after reboot comparison.

Command contract: readers need only an object with
`run(device, command, **options)` that returns Networka's result shape, an
object whose `command_results` hold `device`, `output` and `error` per
device; `run_intent` also reads `client.config` to resolve devices. In
production that is `NetworkaClient` over SSH. A lab can pass its own object
with the same shape, for example one that runs the command in a lab node's
namespace, and the same check works with both transports. Networka itself
knows nothing about namespaces.

### Replay with the build that made the run

Find `networka_version` in `evidence.json`. For a lab run, look in
`state-before/evidence.json` or in the log that recorded `nw --version`.
For a PyPI release, run that exact version in an isolated environment. For
example, for a run made with 0.8.2, check the version and run the applicable
replay command, replacing `saved` with the saved directory.

```sh
uvx --from 'networka==0.8.2' nw --version
uvx --from 'networka==0.8.2' nw intent replay saved
uvx --from 'networka==0.8.2' nw test replay saved
```

For a lab that used a Git build, recover the lab repository revision that
made the run and use its `uv.lock`. Run `uv sync --locked` and
`uv run --locked nw --version` from that checkout, then run the applicable
replay command through `uv run --locked` with the saved directory.
[Networka pins in lab repositories](other-repositories.md#pin-in-a-lab-repository)

Check that the replay gives the saved verdict. Releases with byte
comparison also report any differences from the saved files.
Replay a copy of the directory with lab builds from before 6 December 2026,
when replay rewrote `report.md`.

## Compare planned changes in two saved runs

When you remove a BFD peer, the [state comparison](reference/cli.md#nw-intent-compare) can check that the peer disappeared and that every other peer stayed up. It reads the saved RouterOS menu replies without contacting the devices. The original intent checks keep their own verdicts.

Give a RouterOS `property`, `property_count`, `property_all`, `property_number` or `property_duration` item a unique name on its device, such as `bfd-sessions`. Save one ordinary run before the change and a second one after it. The comparison uses the entire menu reply that the item read, including the rows outside its `where` selection. It can use the table even when the original check no longer finds the removed peer.

Save this example as `change.yaml`. Substitute the device and row values from your own runs. The three fields in `key` together must identify each row. A local address alone can match several peers.

```yaml
tables:
  - device: ingress
    item: bfd-sessions
    key: [vrf, local-address, remote-address]
    remove:
      - {vrf: red, local-address: 192.0.2.1, remote-address: 192.0.2.2}
    unchanged: [state]
    nondecreasing: [uptime]
```

```bash
uv run --locked nw intent compare before after --plan change.yaml --save compared
uv run --locked nw intent replay compared
```

Use `add` and `remove` to list the exact changes you require. An omitted list means no changes of that kind. Both a missing planned change and an unexpected change give FAIL. For retained peers, `unchanged` compares only the named fields. A decrease in `uptime` gives FAIL. An increase cannot rule out a restart between readings. The comparison reads RouterOS durations such as `00:01:49` and `1d02:03:04`.

For an unnamed item, replace `item` with the exact `reading` from both runs, for example `reading: {reader: read_print, args: [/routing/bfd/session, {remote-address: 192.0.2.2}, state]}`. Use the same menu in both runs. Missing, duplicated or ambiguous keys, missing comparison fields and unusable readings give ERROR. If both tables are empty, a missing required change still gives FAIL. Otherwise the empty tables give ERROR because no row was compared. Select a single reading from each run. A watch or a wait cannot supply a table for comparison.

Use `--json` for the source verdicts, row counts, additions, removals and reasons. Choose a new directory outside both runs for `--save`. Networka saves the plan and selected raw replies in `comparison.json` beside `results.json`. Keep this directory private because the full table can contain sensitive fields. Replay reads only those files and checks the result byte for byte.

If an older saved comparison passed with zero rows in both tables, Networka 0.11.0 gives exit 2 on replay because the verdict differs. Use the version that saved the comparison for historical replay. To get the current verdict, compare the original runs again and save to a new directory.

## Checks

Look up the parameters and expected fields for the platform in your
inventory. [Intent checks by platform](intent-checks.md)

Use `gateway_group` for the state of an IOS XE HSRP group. To check for the
absence of an OSPF neighbour, use `routing_neighbour` with `expected: null`.
The reading must show a running OSPF process and a readable table that lists
another neighbour. An empty table gives `error`. [IOS XE readings](#cisco-ios-xe-commands)

`ping` checks a fixed number of echo requests from the device. Use `reachable: true` to require every reply or `received` for an exact count. An unreachable destination, a timeout or a [RouterOS fragmentation refusal](#choose-a-routeros-ping-source-and-packet-size) counts as a lost ping. An unreadable or unrelated reply gives ERROR. For pings every 100 ms with captures at both ends, use a stream in a [lab test](lab-tests.md).

On Linux the `count` echo requests must finish within the device's `command_timeout`. RouterOS sends one echo request per second, so a `ping` with `count: 3` takes about 2 s. On RouterOS, `interval_ms` sets the time between echo requests from 10 to 5000 ms. With `interval_ms: 200`, RouterOS CHR 7.25.3 answered 3 echo requests to its loopback in 0.6 s instead of 2.2 s. Linux, Cumulus Linux and Cisco IOS XE reject `interval_ms`.

`lacp_member` passes when both the actor and the partner side equal
`expected`. A member without an LACP partner, such as a member that is
down, gives `fail` with the partner side observed as `null`. Use `lacp_actor`
to check the local flags while a partner is absent. Write `expected.mac` for
`lacp_partner_system` in lower-case colon form, such as `be:37:7e:e0:ad:fe`.
Both MLAG peers present one LACP system ID, so
`lacp_partner_system` gives the same value for each member of an MLAG bond
when read on the partner.

On Linux and Cumulus Linux, `lacp_partner_system` accepts only `mac` in
`expected`. Validation rejects `priority` before a device is read. The
iproute2 JSON gives the partner MAC of the bond's active aggregator. A
member outside that aggregator gives `error` with reason
"<bond> member <member> partner has no mac".

## RouterOS commands

Each command runs inside
`:put [:serialize to=json options=json.no-string-conversion [<command>]]`.
Names are quoted in the command, and only validated names, MAC addresses and menu paths reach it.

`read_replies` joins commands with `;` and splits the output at one JSON line per command. It sends only commands still needed. For example, if `read_bridge` already read the bridge print and monitor, `read_host_entry` needs only the host print. `read_bridge_port` can reuse the port statistics but still needs the selected port's monitor.

`read_bridge` reads port statistics separately so a failure there leaves MLAG and STP checks usable. Reading all state and configuration commands together exceeded a 5 s command timeout when measured (the default `command_timeout` is 60 s). Different commands can therefore show different moments.

| Reader | Command | Checked live |
| --- | --- | --- |
| `read_bridge`, `read_bridge_port` | `/interface/bridge/port/print stats as-value` | Yes, 7.20.6, 7.24.5, 7.26beta7 |
| `read_bridge_port` | `/interface/bridge/port/monitor <id> once as-value` | Yes, 7.20.6, 7.24.5, 7.26beta7 |
| `read_bridge` | `/interface/bridge/print as-value where name="<bridge>"` and `/interface/bridge/monitor "<bridge>" once as-value`, in one read | Yes, 7.26beta7 |
| `read_bond` | `/interface/bonding/monitor-slaves bond=<bond> once=yes as-value` | Yes, 7.26beta7 |
| `read_interface` | `/interface/ethernet/monitor <interface> once as-value` | Yes, 7.26beta7 |
| `read_host_entry` | `/interface/bridge/host/print as-value where mac-address=<mac>` and the bridge print, in one read | Yes, 7.26beta7 |
| `read_stp_mode` | `/interface/bridge/print as-value where name=<bridge>` | Yes, 7.26beta7 |
| `read_version` | `/system/resource/print as-value` | Yes, 7.26beta7 |
| `read_uptime` | `:tonsec [/system/resource/get uptime]` | Yes, 7.26beta7 |
| `read_ping` | `/ping address=<dest> count=<count> [interface="<interface>"] [vrf="<vrf>"] [interval=<interval_ms>ms] [src-address=<src_address>] [size=<size>] [do-not-fragment] as-value` | 7.26beta7 without `vrf`, `interval` on 7.25.3. Small lab captures on CHR 7.26rc4 confirmed IPv4 and IPv6 source addresses and packet sizes, and the IPv4 DF flag. |
| `read_vlan_membership` | `/interface/bridge/vlan/print detail as-value` | Yes, 7.26beta7 |
| `read_print` (`menu` for row checks, also `where` and `name` for `property`) | `<menu>/print detail as-value` | Yes, 7.26beta7 |

`bridge_port` reads `bpdu_guard` from the port's `bpdu-guard` in the port
statistics. On RouterOS, validation rejects `root_guard` and `loop_guard`
before reading the device.

RouterOS returns one row per echo request and no totals row: an answered request
has `host`, `seq`, `size`, `time` and `ttl`, and for IPv6 also `status`
`echo reply`; a lost one has another `status`
(`timeout` with `host`, `no route to host` without it). The normalizer needs
exactly `count` rows with `seq` 0 to `count - 1`, any `host` equal to
`dest`, and counts rows with `ttl` and `time` and either no `status` or
`status` `echo reply` as received. RouterOS CHR 7.25.3 returned the IPv6 rows.

The quoted names, such as `monitor "bridge" once`, and the joined host print
and bridge print were read on RouterOS CHR 7.26beta7.

What the JSON returns, as seen on 7.26beta7:

- `yes` and `no` states are Booleans, counters are numbers.
- `property` compares values exactly as returned: `edge` is a string such
  as `"yes"` or `"auto"`, `bpdu-guard` a Boolean, `pvid` a number,
  `vlan-ids` an array of strings. A bridge `mtu` of `auto` and a port
  `horizon` of `none` are `0`.
- `print` without `detail` leaves out properties at their default value,
  for example the bridge port's `learn` and `priority`, the bridge VLAN's
  `tagged` and `untagged`, and the Ethernet `loop-protect`. That is why
  `read_print` uses `detail`.
- Durations lose sub-second parts (`mii-interval` 100ms becomes
  `"00:00:00"`), and the bridge monitor's `max-age`, `hello-time` and
  `forward-delay` are whole seconds. No check reads them.
- An inactive bridge port's monitor returns only `.id`, `interface` and
  `status: inactive`. It is normalized as not forwarding.
- A bond member with an LACP partner has `partner: true`. Without one, as
  seen once while a member came back, the row has no `partner`,
  `partner-flags`, `partner-key`, `partner-sys-id` or `partner-sys-priority`,
  for example `{"active": true, "flags": "ATG---FE", "key": 15,
  "port": "ether3"}`. `lacp_member` then gives `fail` and `lacp_partner_system` gives `error`.
- The bonding monitor returns one object for one member and an array for
  several.

The `vlan_membership` normalizer reads `current-tagged` and
`current-untagged` of every enabled bridge VLAN row, so dynamic entries
count. A port that appears in no such row gives `error`. A port listed
both tagged and untagged for the VLAN gives `tagged, untagged`, which no
expected value matches.

## Linux commands

Devices registered as `cumulus_linux` use the same readers and normalizers
for the supported Linux checks. For `interface_up`, `LOWER_UP` in the
iproute2 link flags means the interface has carrier.

| Reader | Command | Checked live |
| --- | --- | --- |
| `read_bond` | `ip -j -d link show dev <bond>` and `ip -j -d link show master <bond>`, as two reads | Yes, iproute2 6.15, without a Networka `linux` device |
| `read_interface` | `ip -j link show dev <interface>` | Yes, using `cumulus_linux` inventory on a Linux lab node |
| `read_ping` | `ping -n -c <count> -W 1 [-I <interface or vrf>] <dest>` | Yes |
| `read_vlan_membership` | `bridge -j vlan show` | Yes, iproute2 6.15, without a Networka `linux` device |

The VLAN read must have exactly one row whose `ifname` is the port, with at
least one VLAN entry. A VLAN whose `flags` include `Egress Untagged` is
untagged, any other listed VLAN is tagged, and an unlisted one is absent.

The bond read gives `linkinfo.info_data` with `mode` and, while the bond
has an active aggregator, `ad_info` with `aggregator` and `partner_mac`.
The member read gives one row per member with `ifname`, `master` and
`linkinfo.info_slave_data`: `mii_status`, `ad_aggregator_id` and the
numeric `ad_actor_oper_port_state` and `ad_partner_oper_port_state`. The
normalizers read the numeric port states, not the
`ad_actor_oper_port_state_str` lists, which older iproute2 may not print.
Both reads give the same fields to a login without root. The bond row must
name the bond and have `info_kind` `bond`, and each member row must name
the bond as its `master`. A bond whose `mode` is not `802.3ad` gives `error`
on the LACP checks. A member whose partner is gone keeps a partner port
state of 0, so `lacp_member` fails.

## Cisco IOS XE commands

IOS XE on IOL returns CLI text only, so each reply is read through the
TextFSM template of its command, picked by the reader by file name
([ADR 0031](adr/0031-a-platform-without-structured-output-is-read-through-textfsm-templates-picked-by-file-name.md)).
Six templates come from ntc-templates, which Networka installs pinned to
9.4.1: `cisco_ios_show_version`, `cisco_ios_show_interfaces`,
`cisco_ios_show_interfaces_switchport`, `cisco_ios_show_vlan`,
`cisco_ios_show_standby` and `cisco_ios_show_ip_ospf_neighbor`. The
others are Networka's own, packaged in
`src/network_toolkit/platforms/cisco_iosxe/templates/`, where ntc has no
template or one that reads wrong values on IOL replies. Networka's
templates only name the lines of a reply and capture their values, and
every state ends in an error. The normalizers decide the rest: they join
wrapped lines to their row, check that each row and the reply are whole,
compare the counts IOS prints, and apply a reply rule to each value they
read through an ntc template, so an empty reply, `%` error text, another
command's reply or a line the template does not know gives `error`. They
read every number through one reader with a range, and every address
through another, so a number IOS would not write there, such as an HSRP
priority of 300, VLAN 5000 or `010`, gives `error` with the value and its
range. A reply cut short gives `error`, unless the cut leaves text a whole
reply could also have: a MAC table cut right after its header reads as no
entry, and a table cut inside its last value can read as fewer members or
other flags.

IOS runs spanning tree and the MAC table per VLAN, so `bridge` names one
VLAN as `vlan<N>`, such as `vlan10`; any other `bridge` is refused before a
device is read, as is a `bond` that is not a port-channel. Params may use
the short IOS names, such as `Et0/1` and `Po1`; replies are compared and
reported in the full names, such as `Ethernet0/1` and `Port-channel1`, so
write full names in `expected`. `mlag` and `bridge_ports` are not supported
on IOS XE.

`stp_bridge` and `bridge_port` read the per-VLAN spanning-tree output of
`rapid-pvst` and `pvst` mode. In `mst` mode IOS answers with the MST0
instance instead of the VLAN, so both checks give `error` with "the switch
runs MST; stp_bridge and bridge_port read per-VLAN spanning tree".
`stp_mode` reports `mstp` for any existing VLAN in MST mode. In PVST or
Rapid PVST mode, a VLAN that runs no spanning tree gives `error` with
"VLAN N runs no spanning tree" for the two per-VLAN checks and `none`
for `stp_mode`.

| Reader | Command | Checked live |
| --- | --- | --- |
| `read_version` | `show version` | Yes, IOL-L2 17.18.2 |
| `read_interface` | `show interfaces <interface>` | Yes, IOL-L2 17.18.2 |
| `read_ping` | `ping [vrf <vrf>] <dest> repeat <count> [source <interface>]` | Yes, IOL-L2 17.18.2 |
| `read_bond` | `show etherchannel summary`, `show lacp internal` and `show lacp neighbor`, as three reads | Yes, IOL-L2 17.18.2 |
| `read_vlan_membership` | `show interfaces <port> switchport` and `show interfaces trunk` | Yes, IOL-L2 17.18.2 |
| `read_bridge`, `read_bridge_port` | `show spanning-tree vlan <N> detail` | Yes, IOL-L2 17.18.2 |
| `read_stp_mode` | `show spanning-tree summary` and `show vlan id <N>` | Yes, IOL-L2 17.18.2 |
| `read_host_entry` | `show mac address-table address <mac>` and `show vlan id <N>` | Yes, IOL-L2 17.18.2 |
| `read_gateway_group` | `show standby <interface> <group>` | Yes, IOL-L2 17.18.2 |
| `read_routing_neighbour` | `show ip ospf \| include Routing Process` and `show ip ospf neighbor` | Yes, IOL-L2 17.18.2 |

What the normalizers read, as seen on IOL-L2 17.18.2:

- `interface_up`: `administratively down` and `down` have no carrier. IOL
  shows a lost carrier as `is up, line protocol is down (notconnect)`, and
  a member suspended by LACP as `line protocol is down (suspended)` with
  its carrier. Another reason for a down line protocol, or a status other
  than `up`, `down` and `administratively down`, such as `reset`, gives
  `error`. A port without a cable shows `up` on IOL. An SVI, such as
  `Vlan10`, has no carrier: its line protocol, shown with `, Autostate
  Enabled`, is the value. IOL-L2 17.18.2 keeps an SVI's line protocol up
  even when its VLAN has no forwarding port left.
- `version`: the `show version` reply must give the version, the hostname
  of its uptime line and the configuration register.
- `ping`: the `Sending` line must name `dest` and `count`, and the success
  line, such as `Success rate is 66 percent (2/3)`, must count `count`
  pings, so a ping cut short gives `error`. The containerlab management port is in VRF `clab-mgmt`, so a ping
  to the management network needs `vrf: clab-mgmt`.
- `bond_members`: every port of the channel group in `show etherchannel
  summary`, whatever its flag. The table must list as many groups as its
  `Number of channel-groups in use` line counts, and its last line must
  end with a member, so a reply cut inside the last group line gives
  `error`. A reply cut right after a whole member of the last group line
  reads as fewer members.
- `lacp_member`, `lacp_actor`: the eight flags are the bits of the
  `Port State` byte, as on Linux. The actor side is reported as the device
  shows it, also for a suspended member. A member whose `show lacp
  neighbor` row is `0000.0000.0000` has no partner. `show lacp neighbor`
  must list the channel group and have a row for every member `show lacp
  internal` lists in it; a member that lost its partner keeps the zero row,
  so a member without a row gives `error`, as a cut reply does. A member whose `show lacp internal` state is `down`, such as a shut port,
  has no partner either, as IOS keeps the last partner row of a port it
  shut. Without a partner, `lacp_member` fails and `lacp_partner_system`
  gives `error`. The partner
  MAC is given in lower-case colon form.
- `vlan_membership`: an access port carries its access VLAN untagged. A
  trunk carries a VLAN in its "allowed and active in management domain"
  list, untagged when it is the native VLAN and native VLAN tagging is
  disabled, else tagged. The switchport reply must have one
  `Administrative Native VLAN tagging` line, and an `Operational Native VLAN
  tagging` line must agree with it. The trunk table must give the port one
  row in its last section, the forwarding list, so a reply cut in an
  earlier list gives `error`. A bundle member gives `error`: check the
  port-channel. A port with a voice VLAN, and an operational mode other
  than `static access` or `trunk`, give `error`.
- `stp_bridge`: a per-VLAN bridge ID carries the VLAN in its priority, as
  IOS sends it: priority 32768 in VLAN 10 is `0x800a`. A bridge that is
  not the root must name the root and its root port.
- `bridge_port`: `edge` is true for a port in portfast mode. IOS prints
  `Bpdu guard is enabled`, `Root guard is enabled on the port` or `Loop
  guard is enabled on the port`, also with `by default`, only for a guard
  that is on, so a port without the line has that guard off. The guard
  lines come before the port's `BPDU: sent` line, which ends its row, so a
  reply cut inside the port's block gives `error`; a reply that lost only a
  guard line, which a cut cannot do, reads as that guard off. A port that
  root guard has blocked, `is broken (Root Inconsistent)`, gives `error`.
- `stp_mode`: `rapid-pvst` is `rstp`, `mst` is `mstp` and `pvst` is `stp`.
  In PVST or Rapid PVST mode, an existing VLAN with no row in the summary is
  `none`. IOS also omits the row for a VLAN without an active port. A VLAN
  that does not exist gives `error`, as does a summary whose total line
  counts another number of VLANs than it lists.
- `host_entry`: `null` needs `show vlan id <N>` to show the VLAN exists. A
  reply with entries must end with its total. Entries for the MAC only in
  other VLANs give `error`, as an entry on another bridge does on RouterOS.
- `gateway_group`: `Active` is `active`, `Standby` is `standby`, and
  `Init`, `Learn`, `Listen` and `Speak` are `other`, such as `Init
  (interface down)` right after boot. The reply must be the one group
  asked for and reach its `Group name` line, which IOS prints after the
  priority, so a reply cut short gives `error`. IOS answers a group the
  interface does not have with an empty reply and an interface the switch
  does not have with `% Invalid input`; both give `error`. Only HSRP is
  read.
- `routing_neighbour`: reads OSPF only. The row whose `Neighbor ID` is the
  router ID gives the state before the `/` in lower case, such as
  `full`; `up` is true for `FULL`, and for `2WAY/DROTHER`, the state two routers that are
  neither designated nor backup router keep. `null` needs a `Routing
  Process "ospf N"` line, as IOS prints neither that line nor a neighbour
  table without OSPF. The table must start with its column header and have
  at least one neighbour row. Each line after the header must be a
  neighbour row. An empty table gives `error`, as does a router ID listed
  twice, as over two links. `expected: null` passes when a readable table
  lists another neighbour and omits the requested router ID.

Lab tests write the start and end markers with `send log <text>`, which IOS
logs as `%SYS-7-USERLOG_DEBUG`; the switches need `logging trap debugging`
for the line to reach the collector.

## Add a platform

Read `src/network_toolkit/platforms/linux/intent.py` for examples of readers,
normalizers, check input types and declarations.

<a id="reuse-the-linux-module"></a>

### Dispatch and registry

`intent.platform()` maps the inventory's `device_type` to an intent module.
For `cumulus_linux` it selects the `linux` module.
The general platform registry describes connection and operation capabilities
for `nw platforms`. [Adding platform support](adding-platforms.md)

### Platform inputs

Declare `params` and `expected` on a `CheckInputs` model. Reuse types from
`intent_inputs.py` when the rules match. Keep limits and allowed values with
the type that enforces them. Use `ExpectedFields` for a mapping in which the
item must select at least one field. Express cross-field constraints in the
model and its JSON Schema when possible. Linux `ping`, for example, allows
`interface` or `vrf` and rejects supplying both. The declaration's `conditions`
explain any constraints that need a device reading or more than the schema
can express.

On Linux, Networka runs a command in the login shell and does not see its
exit status: stderr and a non-zero exit arrive in the reply `output` with
`error` null, as `ping: connect: Network is unreachable` with exit status 2
did in a live read (see `send_command` in
`transport/scrapli_sync.py`). `error` is set only when Networka itself
fails, for example on a connection or timeout failure, or when the
platform's Scrapli definition marks the output as failed. Normalizers must therefore
recognise failure text in the output.

### Readers

```python
from network_toolkit import intent
from network_toolkit.intent import Reply


def read_bridge(client, device, bridge, **run_options) -> dict[str, Reply]:
    command = f"bridge -j link show master {intent.name(bridge, 'bridge')}"
    return {command: intent.read(client, device, command, run_options)}
```

The contract is `(client, device, *read_args, **run_options) -> dict[str, Reply]`. A reader receives its arguments in declared order. Omitted trailing options use the reader's defaults. Validate each argument before it reaches a command. Read through `intent.read(client, device, command, run_options)`, passing `run_options` on so that options such as `interactive_creds` reach `NetworkaClient.run`. A read failure goes in the reply. Return the replies keyed by command. Read JSON where the platform has it with `intent.load_json`.

| Reader and args | Normalizers it feeds |
| --- | --- |
| `read_bridge(bridge)` | `stp_bridge`, `mlag`, `bridge_ports` |
| `read_bridge_port(bridge, port)` | `bridge_port` |
| `read_stp_mode(bridge)` | `stp_mode` |
| `read_bond(bond, member)` | `lacp_member`, `bond_members` (without `member`) |
| `read_host_entry(bridge, mac)` | `host_entry` |
| `read_interface(interface)` | `interface_up` |
| `read_ping(dest, count, interface, vrf)` with additional RouterOS options `interval_ms`, `src_address`, `size`, `do_not_fragment` | `ping` |
| `read_vlan_membership(port, vlan)` | `vlan_membership` |

### Normalizers

A normalizer takes the reader's evidence and the params and returns the
neutral fields. Validation rejects fields absent from the platform's check
declaration. An item gives `error` when its reading lacks evidence for a
supported field or the normalizer raises `ValueError`. Read replies with
`intent.reply_output(evidence, command)`, which raises unless the reply's
`error` is exactly null.

Identity rule: before reading a value, check that the reply names the
requested object by its key field. For a global object with no name, such
as Cumulus MLAG, require a field only that object has, for example
`local-role` in `nv show mlag`. A normalizer that can return `None` or an
empty list must first show from a successful reply that the object exists.

| Normalizer | Returns |
| --- | --- |
| `bridge_port(evidence, bridge, port)` | `{"forwarding": bool, "role": str, "edge": bool}`, role as `root`, `designated`, `alternate`, `backup` or `disabled` |
| `bridge_ports(evidence, bridge)` | `["swp1", "swp2"]` |
| `stp_bridge(evidence, bridge)` | `{"bridge_id": "0x8000.mac", "root_bridge_id": ..., "root_bridge": bool, "root_port": str or None, "topology_changes": int}` |
| `stp_mode(evidence, bridge)` | `"rstp"`, `"mstp"`, `"stp"` or `"none"` |
| `mlag(evidence, bridge)` | `{"connected": bool, "role": "primary" or "secondary", "state": str}` |
| `bond_members(evidence, bond)` | `["swp1", "swp2"]`; a successful bond read proves the bond exists |
| `lacp_member(evidence, bond, member)` | `{"actor": {flag: bool}, "partner": {flag: bool}, "partner_system": {"priority": int, "mac": lower-case str}}`, with `partner` and `partner_system` left out when there is no partner. Linux leaves out `priority`, and also `mac` for a member outside the active aggregator. |
| `host_entry(evidence, bridge, mac)` | The port name, or `None` when the bridge has no entry |
| `interface_up(evidence, interface)` | `bool` |
| `ping(evidence, dest, count, interface, vrf)` with the same additional RouterOS options as `read_ping` | `{"sent": int, "received": int, "reachable": bool}` for exactly `count` echo requests |
| `vlan_membership(evidence, port, vlan)` | `"tagged"`, `"untagged"` or `"absent"`; raises when the port has no VLAN entries |

### Proposed Cumulus command sources

These command sources describe possible checks beyond the
[shared Linux checks](#linux-commands). The proposed readers and normalizers
still need implementation and verification on a switch.

| Neutral fields | Cumulus source | Maps |
| --- | --- | --- |
| `bridge_port` `forwarding` | `bridge -j link show dev <port>`, `state` is `forwarding` | Yes |
| `bridge_port` `role`, `edge` | `mstpctl showportdetail <bridge> <port>`, role and oper edge port; a JSON form is still to be confirmed | Yes |
| `bridge_ports` | `bridge -j link show`, ports whose `master` is the bridge | Yes, with an existence read of the bridge |
| `stp_bridge` | `mstpctl showbridge <bridge>`: bridge ID, designated root, root port, topology change count | Partly: bridge IDs print as `8.000.mac` and need converting to `0xPPPP.mac` |
| `stp_mode` | `nv show bridge domain <bridge> stp --output json`, mode | Partly: `pvrst` has no RouterOS counterpart |
| `mlag` `connected`, `role` | `nv show mlag --output json`, peer alive and role | Partly: MLAG is not bridge-scoped on Cumulus, so `bridge` selects nothing; identify the reply by `local-role` |
| `mlag` `state` | none | No: the state word is each platform's own |
| `lacp_member`, `lacp_partner_system`, `bond_members` | `ip -j -d link show dev <bond>` and `ip -j -d link show master <bond>`, the Linux reader and normalizers | Yes, `lacp_partner_system` with `mac` only |
| `host_entry` | `bridge -j fdb show br <bridge>`, `ifname` of the MAC | Yes, with an existence read of the bridge |
| `interface_up` | `ip -j link show dev <interface>`, the Linux reader | Yes |
| `ping` | `ping -n -c <count> -W 1 [-I <interface or vrf>] <dest>`, the Linux reader | Yes |

The member and FDB queries return no rows both for an empty bridge and for
a bridge that does not exist, so those readers also read the bridge
itself, for example `ip -j link show dev <bridge>`, and the normalizers find
it there before returning `[]` or `None`. Each normalizer also checks the
reply's key fields, `ifname` and `master` for ports and `mac` for FDB rows.

<a id="platform-specific-checks"></a>

### Declare a check

Add a `Check` to the platform module's `CHECKS` mapping. Give it the input model, reader name and `evaluate(evidence, device_type, params, expected)` function. Supply the normalizer name when using the shared comparison. Give the check a description, a complete example item and any conditions on the reading. End the module with `intent.claim("<device_type>", CHECKS)` to verify the reader and normalizer names.

By default the reader receives all parameters in declaration order. Set `reader_params` to an ordered tuple of names when some parameters only select rows from the reply. The reader and its arguments identify a saved reading. Append optional arguments at the end to keep older runs replayable.

The `bond_member` declaration in `platforms/linux/intent.py` is a complete
example. A shared check name can have different fields on different
platforms. For example, the IOS XE `bridge_port` declaration adds
`loop_guard` to the shared bridge port fields. That declaration supplies the
field to validation, discovery, the schema and the reference table.

### Checklist

1. Confirm the inventory's `device_type` can open a session with the
   selected Scrapli definition. For a new platform, add its
   `src/network_toolkit/platforms/<device_type>/intent.py` module to
   `intent.PLATFORMS`.
2. Declare the check's inputs and example in `CHECKS`, then implement its
   reader and normalizer. Inspect the declaration with
   [`nw intent checks CHECK --platform PLATFORM`](reference/cli.md#nw-intent-checks).
3. Record replies from the device and OS version you want to support.
   Verify the expected state, a valid reply showing the wrong state, and
   replies with missing or unusable evidence.
4. Validate the intent file with `nw intent check FILE`. Run it against the
   lab with `nw intent run FILE --save DIR`, then replay it and confirm it
   reproduces `results.json`.
5. [Regenerate the platform reference](development.md#documentation) and
   document the device commands, verified platform and OS version, and
   limits on coverage.

The development setup needs a uv release in the range set in `pyproject.toml`. The
[intent examples](examples/intent/README.md) replay archived MLAG lab
evidence.
