# Write and migrate schema-driven intent

When you write an intent item, the fields you can ask for depend on the
device's platform. You can now look them up in the installed CLI and export
the same definitions for YAML completion. Existing files keep the same item
keys. Unsupported fields that used to pass file validation are now flagged
before a device session or lab action, with the item location and the allowed
fields. [Intent checks by platform](intent-checks.md)

To try the released build in an isolated environment, run `uv run --no-project --with networka==0.9.0 nw intent checks`.

The examples were checked at Networka commit `0753e76`. At the time of
verification, this commit was on a feature branch and ahead of upstream
`main` at `375f411`. Both source revisions report `0.8.2`, so use the Git
commit or your lab's `uv.lock` to identify the build. The following command
runs the exact candidate in an isolated environment.
[Feature changes](https://github.com/narrowin/networka/compare/375f4114c5875215eb8e17dc0243f4d27b289a99...0753e76f44adf90ed68851125ea4169671c60922) · [Pin Networka in a lab repository](other-repositories.md#pin-in-a-lab-repository)

```sh
uv run --no-project \
  --with 'networka @ git+https://github.com/narrowin/networka@0753e76f44adf90ed68851125ea4169671c60922' \
  nw intent checks
```

For the remaining examples, reuse this `uv run` prefix or run them with
`uv run --locked nw` from the MikroTik lab checkout that locks `0753e76`.
[Pinned lab checkout](https://github.com/narrowin/mikrotik-mlag-testsuite/tree/fc49673a3b46be4c05d6d8ea76494f3f463a2382)

## Find and validate a check before connecting

1. List the installed intent platforms. This also works from an empty directory.

    ```sh
    nw intent checks
    nw intent checks lacp_member --platform mikrotik_routeros
    ```

    At `0753e76`, the list contains `cisco_iosxe`, `cumulus_linux`, `linux`
    and `mikrotik_routeros`. The RouterOS `lacp_member` detail requires
    `bond` and `member`. Each selected Boolean flag is checked on both sides
    of LACP. [Discovery reference](reference/cli.md#nw-intent-checks)

2. From `tests/small-bonded-peer-link/lab` in the MikroTik lab repository,
   resolve `switch1` using its inventory. The heading reads
   `switch1 → mikrotik_routeros (inventory)`.

    ```sh
    nw intent checks --device switch1 --config devices.yml
    ```

    [Small lab inventory](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/fc49673a3b46be4c05d6d8ea76494f3f463a2382/tests/small-bonded-peer-link/lab/devices.yml) · [How Networka loads inventory](other-repositories.md#where-the-inventory-is)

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

    Both items validate before deployment. A live LACP check still needs the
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

The item keys stay the same. `device`, `check` and `expected` are required.
`params` depends on the check, and `name` and `source` are optional labels.
The change is what a platform accepts under `params` and `expected`. For
example, at `375f411` this RouterOS item passed file validation even though its
normalizer could never supply `loop_guard`.

```yaml
- device: switch1
  check: bridge_port
  params: {bridge: bridge, port: ether2}
  expected: {forwarding: true, loop_guard: false}
```

At `0753e76`, the same file exits 1 with this diagnostic, shortened here.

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

This revision writes intent evidence format **2** and lab evidence format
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

**Files and inventory.** `nw test check` accepted all 111 tracked test paths
in the MikroTik lab repository with both the original Networka pin `74c1bb90`
and candidate `0753e76`. The expanded lab and test YAML also validated against
the candidate's exported schemas. This covered 107 lab and test combinations
across 16 MLAG labs and four tests in the standalone VRRP lab. Linked test
files were checked in the context of each lab that uses them. The lab files
already used the supported item syntax and declared their device platforms.
[Original lock](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/c0c909ccd5c7df70abeec62daa216736e91c90cd/uv.lock) · [Candidate lock](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/fc49673a3b46be4c05d6d8ea76494f3f463a2382/uv.lock)

**Live runs and replay.** At the candidate pin, the 111 selected verdicts
were **76 PASS, 35 FAIL and 0 ERROR**. The MLAG labs ran on RouterOS CHR
`7.26beta7`. Four of the passes came from VRRP on `7.24.7`. The count includes
a targeted retry of `power-loss-a-primary` in `two-pair-strict-min-links-1`.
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

**Platform coverage.** The hosted campaign exercised RouterOS CHR and the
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
