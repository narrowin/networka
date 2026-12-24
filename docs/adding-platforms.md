# Adding platform support

## Overview

Follow this guide when Networka lacks a sequence, an operation or an intent
check for a platform you use. A device's `device_type` selects four layers. Find
the one that is missing.

| Layer | Source |
| --- | --- |
| Session definition | Packaged Scrapli YAML or the active `SCRAPLI_DEFINITIONS_PATH` directory |
| Sequences | Networka's packaged files and the operator's sequence configuration |
| Platform operations | Networka's platform registry and operation handlers |
| Intent checks | Supported checks and fields in [Intent checks by platform](intent-checks.md) |

Device qualification records the platform, OS version, and operations that
were exercised.

## Quick start

Inspect the platform before you add anything.

```bash
nw platforms list
nw platforms info mikrotik_routeros
```

An installed definition lets Networka select that name for a command
session. Choose the logical type in inventory or pass it with `--platform`
for a raw IP. A connection alias can select the same Scrapli definition as
another platform while retaining its own sequence and operation names.
See [transport settings](transport.md).

## Step-by-step implementation guide

### Add a sequence

Start with one read-only task in an operator configuration. For a project,
put the sequence under `sequences/<device_type>/common.yml` next to
`config.yml`.

```yaml
sequences:
  system_info:
    description: System information
    commands:
      - show version
```

Inspect the selected source and commands.

```bash
nw info system_info --platform cisco_iosxe --config ./config
```

Use `src/network_toolkit/builtin_sequences/<device_type>/common.yml` for a
maintained sequence shipped with Networka. Follow the
[sequence resolution order](multi-vendor-support.md#sequence-resolution-order)
for project or user overrides.

### Register vendor operations

Add a registry entry when reporting maintained sequences or implementing
vendor-specific operations. Work from the existing `PlatformInfo` entries
in `src/network_toolkit/platforms/registry.py`. For an operation, implement
the relevant `PlatformOperations` methods using one of the existing
platform implementations as the reference. Set the entry's
`operations_class` to the class's full dotted path and `has_operations_class`
to `True`. `get_platform_operations` in
`src/network_toolkit/platforms/factory.py` imports the class from that path,
so the factory needs no change.

Set the individual capability flags to match implemented behavior. Preserve
`platform` as the hardware architecture field when a firmware operation uses
it. Use `nw platforms info` to verify the registry flags and definition
selection independently.

Regenerate the registry reference after changing it.

```bash
uv run --locked python scripts/generate_platform_docs.py
```

### Add intent checks

Start with one check, such as whether an interface has carrier.

If the platform already declares the check, verify it on the target model
and OS version. For a new check, follow the [intent implementation checklist](intent.md#checklist)
to declare and verify it, then regenerate the reference.

## Platform status progression

Use the status in the registry to describe Networka's implementation scope.
`sequences_only` indicates maintained sequences with no vendor operation
handlers. `implemented` indicates registered operations. The capability flags
identify which operations. A definition can be available for a platform whose
registry status is planned.

## Troubleshooting

- If a definition is missing, inspect the active catalog. An override directory
  supplies all the named definitions for that invocation.
- If a sequence name selects different commands than expected, inspect the
  logical platform or the configured device with `nw info`.
- If a vendor operation is unavailable, check the corresponding capability in
  `nw platforms info`.

## Checklist

- Confirm that installed definition lookup and alias selection work offline.
- Inspect the packaged sequence and its winning source.
- Record the approved device target, software version, commands, and results
  when qualifying device behavior.
- Run the [development checks](development.md) and update the applicable
  [vendor guide](vendors/index.md).

## Resources

- [Platform compatibility](platform-compatibility.md)
- [Multi-vendor support](multi-vendor-support.md)
- [Scrapli platform definitions](https://carlmontanari.github.io/scrapli/details/#platform-definitions)
