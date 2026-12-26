# Write and migrate schema-driven intent

When you write an intent item, the fields you can ask for depend on the
device's platform. You can now look them up in the installed CLI and export
the same definitions for YAML completion. Existing files keep the same item
keys. Unsupported fields that used to pass file validation are now flagged
before a device session or lab action, with the item location and the allowed
fields. [Intent checks by platform](intent-checks.md)

[MikroTik MLAG lab results and replay evidence](#what-the-adoption-checks-established)

Try discovery with Networka `0.9.0` from PyPI in an isolated environment.

```sh
uv run --no-project --with 'networka==0.9.0' nw intent checks
```

Reuse the `uv run` prefix for the rest of the examples, or use an installed
release that provides `nw intent checks`. [Pin Networka in a lab repository](other-repositories.md#pin-in-a-lab-repository)

## Find and validate a check before connecting

1. List the installed intent platforms. This also works from an empty directory.

    ```sh
    nw intent checks
    nw intent checks lacp_member --platform mikrotik_routeros
    ```

    In `0.9.0`, the list contains `cisco_iosxe`, `cumulus_linux`, `linux`
    and `mikrotik_routeros`. The RouterOS `lacp_member` detail requires
    `bond` and `member`. Each selected Boolean flag is checked on both sides
    of LACP. [Discovery reference](reference/cli.md#nw-intent-checks)

2. From `tests/small-bonded-peer-link/lab` in the
   [MikroTik MLAG lab repository](https://github.com/narrowin/mikrotik-mlag-testsuite),
   resolve `switch1` using its inventory. The heading reads
   `switch1 → mikrotik_routeros (inventory)`.

    ```sh
    nw intent checks --device switch1 --config devices.yml
    ```

    [Inventory used by the Small lab with a bonded peer link](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/90a4c8304c2ea3611fd81a46c252e0d79cf17b60/tests/small-mac-move/lab/devices.yml) · [How Networka loads inventory](other-repositories.md#where-the-inventory-is)

3. Save this list as `intent.yaml` alongside `devices.yml`. The first item
   checks carrier on `ether2`. The second checks that LACP has put the same
   port into service on `peer-bond`.

    ```yaml
    - device: switch1
      check: interface_up
      params: {interface: ether2}
      expected: true
    - device: switch1
      check: lacp_member
      params: {bond: peer-bond, member: ether2}
      expected: {synchronization: true, collecting: true, distributing: true}
    ```

    ```console
    $ nw intent check intent.yaml --config devices.yml
    intent.yaml: valid, 2 items
    ```

    Both items validate before deployment. Once the lab runs, `nw` also finds
    the inventory in the `clab-*` directory here and stops, because `switch1`
    is in both; the linked steps below solve that. A live LACP check needs the
    switch's reading. If the partner reports `distributing: false`, the LACP
    item can give FAIL even while the carrier item passes. [Run the two items and save the evidence](intent.md#check-carrier-and-lacp-on-the-same-port)

For a program or an LLM drafting one item, request that check's JSON detail.
It gives the exact input `schema`, an `example` and `conditions` under
`check`. Read `format_version` (`"1.0"` in this build) as the version of the
discovery document. `networka_version` identifies the package, and `commit`
is included when the installation has Git provenance. Use the same
installation to validate the proposed item. [JSON discovery](reference/cli.md#nw-intent-checks)

```sh
nw intent checks lacp_member --device switch1 --config devices.yml --json
```

## Add completion for intent, lab and test files

Export JSON Schema Draft 2020-12 from the same `nw` you use to validate.
Run these commands from your workspace root. Use the scoped intent schema
for RouterOS-only files and the mixed schema for files with several platforms.

```sh
mkdir -p schemas
nw intent schema --platform mikrotik_routeros > schemas/intent-routeros.schema.json
nw intent schema > schemas/intent.schema.json
nw test schema lab > schemas/lab.schema.json
nw test schema test > schemas/test.schema.json
```

Associate the generated files with your YAML paths in the editor. The schemas
resolve locally, so completion works without internet access. Lab and test
schemas cover their own structure and use the mixed intent definitions inside
state checks. A mixed schema accepts an item if it fits one complete platform
definition for that check. The inventory-aware CLI still selects the definition
for the named device. [Editor associations](intent.md#complete-yaml-in-an-editor) · [Intent schema](reference/cli.md#nw-intent-schema) · [Lab and test schemas](reference/cli.md#nw-test-schema)

From `tests/small-bonded-peer-link/lab`, validate the real test and the lab file
it names. This example supplies the RouterOS release used for the campaign.

```sh
CHR_VERSION=7.26beta7 nw test check \
  ../tests/peer-bond-member-loss-and-primary-reboot.yaml --config devices.yml
```

The command prints `1 test files valid` and exits 0. The lab file uses both
RouterOS `lacp_member` and Linux `bond_member` items. `nw test check` resolves
each item against inventory, expands variables, and validates the lab file and
every step's state checks. It also checks that steps name streams defined in
the lab file. Use `nw` on the original YAML to catch duplicate keys and
enforce integer spelling such as `1` in place of `1.0`. A schema validator
works on parsed, expanded YAML and needs format checking enabled for IP
addresses. A live run also resolves deployment targets such as cables and
reads the devices. [Test file validation](reference/cli.md#nw-test-check) · [Run and replay a lab test](lab-tests.md#run-and-replay)

## Migrate existing items

Each item needs `device`, `check` and an expectation. Supply `expected` or, for supported RouterOS bridge checks, [compare with a saved run](intent.md#watch-a-bridge-and-compare-with-a-saved-run). The check determines the required `params`. The labels `name` and `source` are optional.

Each platform defines what it accepts under `params` and `expected`. At `375f411` this RouterOS item passed file validation even though its normalizer could never supply `loop_guard`.

```yaml
- device: switch1
  check: bridge_port
  params: {bridge: bridge, port: ether2}
  expected: {forwarding: true, loop_guard: false}
```

In `0.9.0`, the same file exits 1 with this diagnostic, shortened here.

```text
Unknown field expected.loop_guard. Allowed fields: forwarding, edge, bpdu_guard, role.
```

If your requirement is forwarding on RouterOS, change the last line to
`expected: {forwarding: true}`. For a device running IOS XE, a VLAN-specific
`bridge_port` item can check `loop_guard` directly.

```yaml
- device: ios-switch
  check: bridge_port
  params: {bridge: vlan10, port: Ethernet0/1}
  expected: {forwarding: true, loop_guard: false}
```

That item validates when `ios-switch` has `device_type: cisco_iosxe`. IOS XE
takes `vlan1` through `vlan4094` for `bridge` and a documented spanning-tree
role when you set `expected.role`. The reading for this check needs per-VLAN
spanning tree. [RouterOS checks](intent-checks.md#mikrotik-routeros) · [IOS XE checks](intent-checks.md#cisco-ios-xe)

When upgrading the Networka pin, check these inputs first.

| If an existing file uses… | Change it to… |
| --- | --- |
| A device whose platform came only from a built-in fallback | Set `device_type` on the device or in its inventory defaults. A CSV `device_type` left blank now inherits the declared `devices/_defaults.yml` platform. Set `linux` on a row that should stay Linux when that default is another platform. |
| `lacp_partner_system` with `expected.priority` on Linux or Cumulus Linux | Keep `expected.mac` if the requirement is to verify the partner MAC. Write it in lower-case colon form, for example `expected: {mac: "02:00:00:00:00:01"}`. That spelling applies on all four platforms. `host_entry` still accepts either case in `params.mac`. |
| A scoped IPv6 ping destination such as `fe80::1%eth0` | Use `params: {dest: "fe80::1", count: 3, interface: eth0}` on Linux. `count` is a YAML integer from 1 through 100. Expect `received` to compare a count, or `reachable: true` to require replies to every ping. Linux and Cumulus Linux allow at most one of `interface` and `vrf` and require bond, ping interface and VRF names without `/`. |

Refresh the editor exports and run `nw intent check` or `nw test check` again
with the inventory the run will use. A run reads the exact inventory entry
selected during validation, including names with commas. The same input rules
apply to Python intent calls. RouterOS and Cumulus ONIE upgrades that use an
intent file also check that the intent selects the same inventory entries as
the upgrade group before opening sessions. Use unique device names or select
the group's inventory source with `--inventory-prefer` when names overlap.
[Intent in Python](intent.md#run-save-and-replay) · [RouterOS upgrades](routeros-upgrade.md) · [Cumulus upgrades](cumulus-upgrade.md)

## Keep the build that wrote your evidence

Networka 0.9.0 writes intent evidence format **2** and lab evidence format
**4**, which embeds intent format 2 for saved state checks. Those numbers
describe saved evidence and are distinct from discovery's `format_version`.
If replay reports an older format or a byte difference, use the build that
recorded the run. Runs without an intent format field count as format 1.
Keep the original files and the Networka commit or lab lock file together.
[Recover the recording build](intent.md#replay-with-the-build-that-made-the-run)

Replay judges the saved replies using the saved platform. It opens no device
session and needs neither the current inventory nor the original environment
variables. Intent replay compares `results.json` byte for byte. Lab replay
compares `result.json` and `report.md`. A difference or unsupported format
exits 2. In Python, `replay_directory` returns the report and the list of
files that differ. [Replay contract](adr/0006-replay-judges-saved-evidence-again-and-must-give-a-byte-identical-result.md)

## What the adoption checks established

Networka ran the MikroTik MLAG lab tests on GitHub-hosted runners. The
walkthrough's discovery and validation examples were checked against the
published `0.9.0` build. [MikroTik MLAG lab repository](https://github.com/narrowin/mikrotik-mlag-testsuite) · [Networka 0.9.0 release](https://github.com/narrowin/networka/releases/tag/v0.9.0)

**Networka 0.9.0 live runs.** The follow-up campaign pinned the Git commit
tagged `v0.9.0` (`79fd76a`). It ran 107 tests across 16 MLAG labs on RouterOS
CHR `7.26beta7` with `mlag-lacp-fallback=yes`. The standalone VRRP lab ran four
tests on RouterOS `7.24.7`. The 111 verdicts were **76 PASS, 35 FAIL and 0 ERROR**.
Of the FAIL verdicts, 28 recorded traffic limit breaches, six recorded wrong
device state at the start deadline and one recorded a failed host-entry watch.
Replay on the hosted lab machines reproduced every report and result byte for byte.
[Release campaign lock](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/e49af4eaf932753bb01329be8a5602a14ef3aef9/uv.lock) · [All 0.9.0 campaign workflows](https://github.com/narrowin/mikrotik-mlag-testsuite/actions/workflows/lab-calibration.yml?query=branch%3Acodex%2Fnetworka-0.9.0) · [Campaign summary](https://github.com/narrowin/mikrotik-mlag-testsuite/pull/7)

- **PASS** in the Large lab, `dci-member-loss`. Traffic within each site lost
  no pings at either cable change. The longest outage between the sites was
  0.209–0.414 s when the cable came back, within the 4 s limit.
  [Large lab run](https://github.com/narrowin/mikrotik-mlag-testsuite/actions/runs/49498050148)
- **FAIL** in the Small lab with a bonded peer link,
  `peer-bond-member-loss-and-primary-reboot`. The recovery state checks passed
  after the primary rebooted with one peer bond member down. All three streams
  exceeded the 5 s limit during the reboot. The longest outage was 5.824–6.033 s.
  [Small lab run](https://github.com/narrowin/mikrotik-mlag-testsuite/actions/runs/49497560192)

The release and candidate runs used matching saved lab and test files for all
111 comparisons. The overall totals matched and four individual verdicts
changed in the new deployments. For
example, `inter-pair-member-flap` went from PASS to FAIL in `two-pair-rstp`
and from FAIL to PASS in `two-pair-rstp-strict-min-links-1`.
[Two-pair RSTP candidate](https://github.com/narrowin/mikrotik-mlag-testsuite/actions/runs/49307072363) · [Two-pair RSTP 0.9.0](https://github.com/narrowin/mikrotik-mlag-testsuite/actions/runs/49498138674) · [Two-pair RSTP strict `min-links=1` candidate](https://github.com/narrowin/mikrotik-mlag-testsuite/actions/runs/49311028795) · [Two-pair RSTP strict `min-links=1` 0.9.0](https://github.com/narrowin/mikrotik-mlag-testsuite/actions/runs/49498066270)

**Files and inventory.** `nw test check` accepted all 111 tracked test paths
in the MikroTik lab repository with both the original Networka pin `74c1bb90`
and candidate `0753e76`. The expanded lab and test YAML also validated against
the candidate's exported schemas. This covered 107 lab and test combinations
across 16 MLAG labs and four tests in the standalone VRRP lab. Linked test
files were checked in the context of each lab that uses them. The lab files
already used the supported item syntax and declared their device platforms.
[Original lock](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/c0c909ccd5c7df70abeec62daa216736e91c90cd/uv.lock) · [Candidate lock](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/fc49673a3b46be4c05d6d8ea76494f3f463a2382/uv.lock)

**Candidate live runs and replay.** The results for `0753e76` include a
targeted retry of `power-loss-a-primary` in `two-pair-strict-min-links-1`.
The original run gave ERROR when a capture failed to start. The retry
measured the fault and passed. [Campaign workflows](https://github.com/narrowin/mikrotik-mlag-testsuite/actions?query=branch%3Acodex%2Fcalibrate-networka-0753e76) · [Original ERROR](https://github.com/narrowin/mikrotik-mlag-testsuite/actions/runs/49311376726) · [Targeted retry](https://github.com/narrowin/mikrotik-mlag-testsuite/actions/runs/49313772962) · [VRRP run](https://github.com/narrowin/mikrotik-mlag-testsuite/actions/runs/49308809803)

Replay on the hosted lab machines matched the reports and results for the
111 selected runs. The workflow uploads those files and the saved YAML.
An independent replay would also need the packet captures and raw device
replies that stayed on the lab machines. [Workflow at the candidate pin](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/fc49673a3b46be4c05d6d8ea76494f3f463a2382/.github/workflows/lab-run.yml)

**What a valid file can still reveal.** The `baseline` test in
`medium-rstp-access-root` passed file validation. The deployed access switch
reported `forwarding: false` on its `uplink` at the start deadline. The test
ended before traffic measurement. In `two-pair-rstp`, `reboot-a-primary` passed
its recovery state checks and still measured an 11.856–12.064 s outage
against a 5 s limit. The older pin also reported a breach in that test with
the same saved lab and test YAML and RouterOS image. Of the candidate's 35
FAIL verdicts, six were wrong state at the start deadline and 29 were measured
traffic limit breaches. [Medium RSTP access-root run](https://github.com/narrowin/mikrotik-mlag-testsuite/actions/runs/49311494447) · [Two-pair RSTP run](https://github.com/narrowin/mikrotik-mlag-testsuite/actions/runs/49307072363) · [Older-pin run](https://github.com/narrowin/mikrotik-mlag-testsuite/actions/runs/49157615157)

In the Small lab with a bonded peer link, `peer-bond-member-loss-and-primary-reboot`
passed on Networka `79619cb` and breached its 5 s traffic limit on the candidate.
In two targeted runs of `inter-pair-member-flap` in `two-pair-rstp-strict-min-links-1`
with matching saved lab and test files, both `74c1bb90` and the candidate
passed the 3 s limit. Replay matched both reports. These runs used RouterOS
CHR `7.26beta7`.
[Small lab PASS report](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/fc49673a3b46be4c05d6d8ea76494f3f463a2382/tests/small-bonded-peer-link/runs/calibration-20261209-7.26beta7/peer-bond-member-loss-and-primary-reboot/report.md) · [Small lab candidate run](https://github.com/narrowin/mikrotik-mlag-testsuite/actions/runs/49314067074) · [Two-pair run on the older pin](https://github.com/narrowin/mikrotik-mlag-testsuite/actions/runs/49490153268) · [Two-pair run on the candidate](https://github.com/narrowin/mikrotik-mlag-testsuite/actions/runs/49490174565)

**Platform coverage.** The hosted lab runs exercised RouterOS CHR and the
Linux hosts in those labs. IOS XE input validation was checked separately
with recorded replies from Cisco IOL-L2 `17.18.2` used to exercise the checks.
Cumulus Linux exposes the same check definitions as Linux. The validation
checks exercised `cumulus_linux` inventory selection and Linux input rules.
The live carrier reading documented for that platform used a Linux lab node
with the Cumulus Linux inventory declaration. [IOS XE recorded reply checks](https://github.com/narrowin/networka/blob/0753e76f44adf90ed68851125ea4169671c60922/tests/test_platforms_cisco_iosxe.py) · [Linux and Cumulus readings](intent.md#linux-commands)

For contributors, declare a check's allowed inputs beside its platform reader
and normalizer. Discovery, validation and the generated reference pick up that
declaration. Verify the device reading separately on a named platform and
release. [Declare a check](intent.md#declare-a-check)
