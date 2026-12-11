# Intent verification

## Problem

A network test needs to know whether each switch is in the state it should
be in: MLAG peers connected with the right roles, LACP members in use, bridge
ports forwarding, spanning tree rooted where planned. Each project used to
read and parse device output itself, per vendor, and kept no evidence that a
later run could check again. Networka now describes the intended state in one
file, reads the devices once, saves what they returned, and checks the saved
evidence the same way live and on replay.

## Design decisions

| Decision | Alternative considered | Why |
| --- | --- | --- |
| Reading and judging are separate. Readers only read and save replies; checks only compare saved evidence. | Check while reading, as a script does. | Saved evidence replays to the same verdict without devices, and a check can be tested without a lab. JSNAPy (save, then check) and SuzieQ (poll, then assert) split the work the same way. |
| Device output is read as JSON where the platform has it. A platform without structured output, Cisco IOS XE, is read through TextFSM templates picked by file name, from ntc-templates where its template is good and from Networka otherwise ([ADR 0031](adr/0031-a-platform-without-structured-output-is-read-through-textfsm-templates-picked-by-file-name.md)). | Parse CLI text with regular expressions or TextFSM templates everywhere. | Parsing text breaks on column layout, line wrapping and blank cells. JSON keeps field names and types. ANTA reads EOS JSON. Linux bonds are read as iproute2 JSON. One Linux source of a check has no JSON form and is read as text: the Linux `ping` summary line. The diagnostic host-bond watch of a lab test also reads `/proc/net/bonding/<bond>` as text for each member's partner system. IOL gives text only, and a template that refuses unknown lines, or a reply rule on each value read through an ntc template, turns unexpected text into `error`. |
| A neutral model with one folder per platform. `network_toolkit/intent.py` holds the checks; `platforms/<platform>/intent.py` holds readers and normalizers. | One check per vendor and command. | A check written once applies to every platform that can normalize the fields. NAPALM getters and Genie models put vendor output behind common fields in the same way. |
| Platform-specific checks where no neutral field exists. | Force every property into the neutral model. | RouterOS configuration properties and the Linux active aggregator have no counterpart elsewhere. Keeping them platform-specific avoids fields that mean different things on different platforms. |
| Every result is `pass`, `fail` or `error`, and `error` is never a pass. | Treat missing evidence as a pass or skip it. | A check that could not see the state has not verified it. nornir-salt has the same three outcomes (PASS, FAIL, ERROR); ANTA (success, failure, error, unset, skipped) and pyATS (passed, failed, errored and four more) also keep an error apart from a failure. |
| Absence needs positive evidence, and every reply must identify its object. | Read an empty reply as "not there", and trust a reply to be about what was asked. | Before reading a value, a normalizer checks that the reply names the requested object by its key: the bridge print row `name` and the bridge monitor `.id` that matches it, the Ethernet monitor `name`, the bond row `port`, the host row `mac-address` and `bridge`, the port monitor `interface`. It reports `null` or an empty list only from such a reply that shows the object exists, for example a bridge print that contains the bridge. A missing or mismatched key, `{}`, or a failed or missing reply is `error`. |
| Items on one device share a reading when they use the same reader with identical params. | Read once per item. | Those items then see the same moment, as JSNAPy's saved files and the ANTA per-device cache do. Items whose params differ read separately, even on the same command: two `property` items on the same menu read it twice. |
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
| `check` | Yes | A check name from the tables below. |
| `expected` | Yes | The expected value or fields. |
| `params` | No | The check's parameters, for example `{bridge: bridge}`. |
| `name`, `source` | No | Labels for reports. |

Every item goes through one validation, whether it comes from a file or is
built in Python, and an error names the file or `where` label and the item:
an unknown key or check, missing or extra params, a param value that is not
a plain name (`bridge`, `bond`, `member`, `port`, `interface`: letters,
digits, `_`, `.`, `/` and `-`, so `ether1/1` works), a MAC address, a menu
path such as `/interface/bridge/port`, a `where` mapping of property
names to scalars, a gateway `group` from 0 to 4095, a routing `protocol`
other than `ospf`, or a `neighbour` that is not an IPv4 router ID, and an `expected` that is not JSON-native (strings,
integers, Booleans, null, lists and mappings; YAML dates and floats are
rejected) or does not fit the check's shape and types (`true` is not `1`).
A MAC address must be quoted, or YAML may read it as a number. Before any device is read, each device is resolved in the inventory
the same way `nw run` resolves it, and its `device_type` must support the
check.

## Run, save and replay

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

```bash
nw intent check intent.yaml
nw intent run intent.yaml --save saved
nw intent replay saved
```

`nw intent check` reads no device. It checks the file and each item as
`nw intent run` does before it reads a device: the item keys, check, params
and `expected`, the device in the inventory, its `device_type`, and that its
platform supports the check. It prints one `error: <problem>` line per problem
on stderr and exits 1, or exits 0 when the file is valid.

`--save` writes three files:

- `intent.yaml`, the validated items, written before any device is read.
  Replay uses exactly these items.
- `evidence.json` with its `format`, the layout replay reads, the
  Networka version and, per device, its
  `device_type`, the `started` and `finished` times of its reads, and the
  readings. Each reading names its `reader` and `args` and holds the replies as `command`, `output` and `error`.
- `results.json` with the overall verdict and, per item, its name, source,
  device, check, expected and observed value, verdict and reason.

The evidence of the first item, as saved; with that item it replays to
`pass`:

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
the login, its remaining readings in that run are not tried and carry the
same error.

`nw intent run` reads the devices in parallel, up to 32 at a time; the
readings of one device run in order on its own session. A run therefore
takes about as long as its slowest device: 132 items on five Cisco IOL-L2
17.18.2 switches and two Linux hosts read in 12 s, where one device after
another took 45 s.

`nw intent replay` writes nothing. Besides judging the saved items and
evidence again, it compares the new results with the saved `results.json`
byte for byte, as `nw test replay` does with `result.json` and `report.md`.
A difference prints `error: the replay differs from <file>` and exits 2, as
a missing `results.json` does, so a change to a check cannot change a past
verdict without notice. Evidence of another `format` than the replaying nw
reads also exits 2; replay it with the nw that recorded it. Evidence saved
without `format`, such as the example above, is format 1.

In Python, `run_intent` reads the devices and then judges the evidence through
`replay_intent`. `replay_directory` judges a saved directory again and also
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

## Checks

Neutral checks compare only the fields named in `expected`.

| `check` | `params` | Fields | RouterOS | Linux | IOS XE |
| --- | --- | --- | --- | --- | --- |
| `bridge_port` | `bridge`, `port` | `forwarding`, `role` (`root`, `designated`, `alternate`, `backup`, `disabled`), `edge`, `bpdu_guard`, `root_guard`, `loop_guard` (each true when the guard is on) | Yes; `root_guard` and `loop_guard` give `error`, as RouterOS has no such guard | No | Yes, per-VLAN spanning tree only: `error` in MST mode |
| `bridge_ports` | `bridge` | Ports of the bridge, as a sorted list | Yes | No | No |
| `vlan_membership` | `port`, `vlan` (1 to 4094) | Effective egress membership: `tagged`, `untagged`, or `absent`. A port without usable VLAN entries produces `error`. | Yes | Yes | Yes |
| `stp_bridge` | `bridge` | `bridge_id`, `root_bridge_id` (`0xPPPP.mac` in lower case), `root_bridge`, `root_port` (`null` on the root), `topology_changes` | Yes | No | Yes, per-VLAN spanning tree only: `error` in MST mode |
| `stp_mode` | `bridge` | Spanning-tree protocol, `none` when off | Yes | No | Yes |
| `mlag` | `bridge` | `connected`, `role` (`primary`, `secondary`), `state` (the platform's own word) | Yes | No | No |
| `lacp_member` | `bond`, `member` | LACP flags of actor and partner: `activity`, `timeout`, `aggregation`, `synchronization`, `collecting`, `distributing`, `defaulted`, `expired` | Yes | Yes | Yes |
| `lacp_actor` | `bond`, `member` | The named flags of the member’s local LACP actor | Yes | Yes | Yes |
| `lacp_partner_system` | `bond`, `member` | LACP system `priority` and `mac` the partner sends | Yes | Yes | Yes |
| `bond_members` | `bond` | Member ports of the bond, as a sorted list; every member row must name its port | Yes | Yes | Yes |
| `host_entry` | `bridge`, `mac` | Port of the bridge host entry, `null` without one; an entry for the MAC on another bridge is `error` | Yes | No | Yes |
| `interface_up` | `interface` | Carrier | Yes | Yes | Yes |
| `ping` | `dest`, `count` (1 to 100), optional `interface` and `vrf` (on Linux one of the two) | `sent`, `received`, `reachable` (every echo request answered) | Yes | Yes | Yes |
| `gateway_group` | `interface`, `group` (0 to 4095) | First-hop gateway group: `state` (`active`, `standby`, `other`), `address` (the virtual address), `priority` | No | No | Yes, HSRP |
| `routing_neighbour` | `protocol` (`ospf`), `neighbour` (router ID) | `up` (true for `FULL`, and for `2WAY` between two routers that are neither DR nor BDR), `state` (`down`, `attempt`, `init`, `2way`, `exstart`, `exchange`, `loading`, `full`), `interface`; `null` when the device does not list the neighbour, and `expected: null` states that it is gone | No | No | Yes |

`gateway_group` and `routing_neighbour` are provisional names: GLOSSARY.md
marks them as proposed until the operator settles them. `routing_neighbour`
observes `null` for a neighbour the device does not list, only where the
evidence shows that the protocol runs, and gives `error` otherwise. Such
an item fails when `expected` is a mapping of fields and passes when it
is `null`, which states that the neighbour is gone, such as after its
cable is taken down.

`ping` is the production counterpart of the pings of a lab stream. Streams
of pings every 100 ms with captures at both ends belong to
[lab tests](lab-tests.md). A reply that says the destination is unreachable, such as Linux
`ping: connect: Network is unreachable` or "Destination Host Unreachable",
or a RouterOS reply row with a `status` such as `timeout` or
`no route to host`, counts as a lost echo request and fails; only an unparseable reply or one for another
address is `error`. ANTA's VerifyReachability gives `failure` for output
it cannot parse; here such a reply has not shown a loss. A tolerance for
partial loss is out of scope, as there are no
operators: expect `reachable: true`, or the exact `received` count. On
Linux the `count` echo requests must finish within the device's `command_timeout`.

`lacp_member` passes when both the actor and the partner side equal
`expected`. A member without an LACP partner, such as a member that is
down, gives `fail` with the partner side observed as `null`. Use `lacp_actor` to check the local flags while a partner is absent. The partner MAC is compared in lower case. Both MLAG peers present one LACP system ID, so
`lacp_partner_system` gives the same value for each member of an MLAG bond
when read on the partner.

On Linux, `lacp_partner_system` compares only `mac`. The iproute2 JSON
carries the partner MAC of the bond's active aggregator and no partner
system priority. An expected `priority` therefore gives `error` with reason
"<bond> member <member> partner has no priority". A member outside the
active aggregator gives `error` with reason "<bond> member <member>
partner has no mac", because the JSON does not say which system that
member's partner is.

| Platform | `check` | `params` | Why it is platform-specific |
| --- | --- | --- | --- |
| RouterOS | `property` | `menu` in slash form, `where`, `name` | Compares one property of a menu entry; an absent property is `error`, not `null`. For example `pvid`, `edge`, `bpdu-guard`, `loop-protect`, `lacp-strict` or `mlag-priority`. These are RouterOS configuration names. |
| RouterOS | `version` | none | Compares the version without the channel. The expected value comes from a RouterOS image name. |
| Linux | `bond_member` | `bond`, `member` | Compares the bonding driver's `carrier` (`mii_status`) and `eligible`: in the active aggregator, and both port states synchronized, collecting and distributing. Aggregator selection is a Linux bonding concept. |
| IOS XE | `version` | none | Compares the version on the `Cisco IOS Software` line of `show version`, such as `17.18.2`. |

## RouterOS commands

Each command runs inside
`:put [:serialize to=json options=json.no-string-conversion [<command>]]`.
Names are quoted in the command, and only validated names, MAC addresses and
menu paths reach it. `read_bridge` reads the bridge print and the bridge
monitor in one read and the port statistics in another, so a failed
statistics read leaves MLAG and STP checks usable; `read_host_entry`
reads the host print and the bridge print in one read; and
`read_bridge_port` reads the statistics and then the monitor of the
selected port. `read_replies` can join several commands with `;` into one read
and splits the output into one reply per command, because each prints one
JSON line. One read of all state and configuration commands together
exceeded a 5 s command timeout when it was measured (the default
`command_timeout` is 60 s), so the items of a device are close in time but
not one instant.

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
| `read_ping` | `/ping address=<dest> count=<count> [interface="<interface>"] [vrf="<vrf>"] as-value` | Yes, 7.26beta7, without `vrf` |
| `read_vlan_membership` | `/interface/bridge/vlan/print detail as-value` | Yes, 7.26beta7 |
| `read_print` (params `menu`, `where`, `name`) | `<menu>/print detail as-value` | Yes, 7.26beta7 |

`bridge_port` reads `bpdu_guard` from the port's `bpdu-guard` in the port
statistics. RouterOS has no root guard or loop guard, so `root_guard` and
`loop_guard` give `error`; `restricted-role` and `loop-protect` are other
mechanisms and are not mapped to them.

RouterOS returns one row per echo request and no totals row: an answered request
has `host`, `seq`, `size`, `time` and `ttl`; a lost one has a `status`
(`timeout` with `host`, `no route to host` without it). The normalizer needs
exactly `count` rows with `seq` 0 to `count - 1`, any `host` equal to
`dest`, and counts rows with `ttl` and `time` and no `status` as received.

All of these, including the quoted names such as `monitor "bridge" once`
and the joined host print and bridge print, were read on RouterOS CHR
7.26beta7.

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
`stp_mode` reports `mstp` there. A VLAN that runs no spanning tree gives
`error` with "VLAN N runs no spanning tree"; `stp_mode` reports `none` for
it.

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
  A VLAN that exists but has no row in the summary is `none`; IOS also shows
  no row for a VLAN without an active port. A VLAN that does not exist gives
  `error`, as does a summary whose total line counts another number of
  VLANs than it lists.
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
  table without OSPF, and that case gives `error`. The table must start
  with its column header and have a row for every other line. An empty
  table gives `error`, as it cannot be told from a lost reply, and so does
  a router ID listed twice, as over two links. A table cut right after a
  whole row reads as fewer neighbours, which gives `fail` with `null`.
  `expected: null` therefore passes only while the switch lists another
  neighbour.

Lab tests write the start and end markers with `send log <text>`, which IOS
logs as `%SYS-7-USERLOG_DEBUG`; the switches need `logging trap debugging`
for the line to reach the collector.

## Add a platform

This section outlines a future Cumulus-specific module for checks beyond the
shared Linux readers. Read `src/network_toolkit/platforms/linux/intent.py` as the smallest
complete platform module: readers, normalizers, one platform-specific
check, `PARAM_RULES` and the `claim` call. The Cumulus sources below come
from the NVIDIA guides and the provisional Cumulus checks in
`docs/examples/intent/compare.py`, and have not been checked on a switch.

### Dispatch and registry

Intent checks find a platform only through `intent.PLATFORMS`, which maps a
`device_type` to its module, for example
`"cumulus_linux": "network_toolkit.platforms.cumulus_linux.intent"`.

The entry in `src/network_toolkit/platforms/registry.py` is separate. It
feeds `nw platforms`, the generated platform docs, the vendor-operations
factory and the device types accepted for IP targets, not intent dispatch.
Add `cumulus_linux` there with `status=PlatformStatus.EXPERIMENTAL`,
`has_operations_class=False` and `has_builtin_sequences=False`, like the
`linux` entry. Two existing tests then change:
`tests/test_platforms_cli.py` uses `cumulus_linux` as an example of an
unregistered definition, and `tests/test_intent.py`
(`test_platform_lookup_names_supported_platforms`) lists the supported
intent platforms.

### Reuse the Linux module

Cumulus bonds use the Linux bonding driver and Cumulus runs iputils, so the
Cumulus module imports and re-exports the Linux pieces. The same iproute2
JSON commands read the bonds there:

```python
from network_toolkit.platforms.linux.intent import (
    PARAM_RULES,
    bond_members,
    read_bond,
    read_ping,
    lacp_member,
    ping,
)
```

`PARAM_RULES` maps a check name to a function that receives the item's
params and raises `ValueError` for a combination the platform cannot run;
`intent._resolve` calls it before any device is read. The Linux rule
rejects `interface` together with `vrf` for `ping`.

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

The contract is `(client, device, *read_args, **run_options) ->
dict[str, Reply]`. A reader receives every param of its check, in the
order the check lists them (optional ones may be left off), and ignores
those it does not need. Validate each param with `intent.name`,
`intent.mac` or `intent.address` before it reaches a command. Read through
`intent.read(client, device, command, run_options)`, passing
`run_options` on so that options such as `interactive_creds` reach
`NetworkaClient.run`; `intent.read` records a read failure in the reply
instead of raising. Return the replies keyed by their command. Read JSON
where the platform has it, with `intent.load_json`.

| Reader and args | Normalizers it feeds |
| --- | --- |
| `read_bridge(bridge)` | `stp_bridge`, `mlag`, `bridge_ports` |
| `read_bridge_port(bridge, port)` | `bridge_port` |
| `read_stp_mode(bridge)` | `stp_mode` |
| `read_bond(bond, member)` | `lacp_member`, `bond_members` (without `member`) |
| `read_host_entry(bridge, mac)` | `host_entry` |
| `read_interface(interface)` | `interface_up` |
| `read_ping(dest, count, interface, vrf)` | `ping` |
| `read_vlan_membership(port, vlan)` | `vlan_membership` |

### Normalizers

A normalizer takes the reader's evidence and the params and returns the
neutral fields. It raises `ValueError` with a short reason when the
evidence cannot decide, which becomes the item's `error`, and leaves out a
field the platform does not report, so a check on that field gives
`error`, never a pass. Read replies with `intent.reply_output(evidence,
command)`, which raises unless the reply's `error` is exactly null.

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
| `stp_mode(evidence, bridge)` | `"rstp"`, `"mstp"`, `"none"` |
| `mlag(evidence, bridge)` | `{"connected": bool, "role": "primary" or "secondary", "state": str}` |
| `bond_members(evidence, bond)` | `["swp1", "swp2"]`; a successful bond read proves the bond exists |
| `lacp_member(evidence, bond, member)` | `{"actor": {flag: bool}, "partner": {flag: bool}, "partner_system": {"priority": int, "mac": lower-case str}}`, with `partner` and `partner_system` left out when there is no partner. Linux leaves out `priority`, and also `mac` for a member outside the active aggregator. |
| `host_entry(evidence, bridge, mac)` | The port name, or `None` when the bridge has no entry |
| `interface_up(evidence, interface)` | `bool` |
| `ping(evidence, dest, count, interface, vrf)` | `{"sent": int, "received": int, "reachable": bool}`; the reply must name `dest` and account for `count` echo requests |
| `vlan_membership(evidence, port, vlan)` | `"tagged"`, `"untagged"` or `"absent"`; raises when the port has no VLAN entries |

For Cumulus:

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

### Platform-specific checks

A check with no neutral field, such as a CLAG setting, goes in the
module's `CHECKS` dictionary. Each entry is

```python
intent.Check(params, reader, evaluate, normalizer=None, expected=..., optional=())
```

- `params`: the required param names, each registered in `intent.PARAMS`
  with its validator (add new ones such as `peer` there).
- `reader`: the name of the module's reader function.
- `evaluate(evidence, device_type, params, expected) -> IntentResult`,
  usually built with `intent.compare(expected, observe)`.
- `normalizer`: `None` for a platform check.
- `expected`: the shape `expected` must have: a tuple of types, a mapping
  of field to types, or `[types]` for a list.
- `optional`: param names that may be left out.

The `bond_member` entry at the end of `platforms/linux/intent.py` is a
complete example. End the module with `intent.claim("<device_type>",
CHECKS)`. Check names share one namespace across platforms: a name may
appear on several platforms only with the same params, optional params and
expected shape, never as a neutral check name, and `claim` fails at import
otherwise. A Cumulus module that re-exports the Linux `bond_member` check
keeps the same contract.

### Checklist

1. Add `cumulus_linux` to `intent.PLATFORMS`, and register it in
   `platforms/registry.py` as experimental; update the two tests named
   above.
2. Create `src/network_toolkit/platforms/cumulus_linux/intent.py` with the
   readers and normalizers, importing the Linux bonding and ping ones.
3. Add `CHECKS` (empty when there are none), `PARAM_RULES` if needed, and
   `intent.claim("cumulus_linux", CHECKS)`.
4. Read each reader's commands once on a lab switch, save the replies, and add a test that feeds them to the
   checks, as `tests/test_platforms_mikrotik.py` does with RouterOS replies.
   Include a down port and a bond member without a partner.
5. Run an intent file against the lab with `nw intent run FILE --save DIR`
   and check that `nw intent replay DIR` exits with the run's verdict and
   no difference.

The development setup needs a uv release in the range set in `pyproject.toml`. The
[intent examples](examples/intent/README.md) replay archived MLAG lab
evidence.
