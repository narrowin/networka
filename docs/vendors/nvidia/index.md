# Cumulus Linux

Supported identifiers: `cumulus_linux`

Use this page to see what Networka does on an NVIDIA Cumulus Linux switch and
which guide covers each task. Networka runs commands and the packaged optics
sequences, checks intended state with intent checks, and stages ONIE upgrades.
Cumulus Linux has no platform operations in Networka, so `nw backup config`,
`nw firmware downgrade` and `nw firmware bios` refuse it. Its registry status
is experimental.

## Quickstart

```bash
nw run --platform cumulus_linux 198.51.100.40 "cat /etc/os-release" --interactive-auth
```

The command needs no inventory and prompts for the login. If this machine has
never connected to the switch, log in once with `ssh` and accept its host key
first.

For recurring work, add the switch to your [inventory](../../configuration.md)
with its platform, and set its [credentials](../../environment-variables.md).

```yaml
devices:
  leaf1:
    host: 198.51.100.40
    device_type: cumulus_linux
```

```bash
nw run leaf1 "cat /etc/os-release"
```

A switch registered as `linux` also takes intent checks, staged firmware and
lab power actions. Register it as `cumulus_linux` to get the packaged
sequences below.

## See what your installed version supports

`nw platforms info` opens no session. It shows the connection definition, the
operations and the sequences of the installed Networka.

```bash
nw platforms info cumulus_linux
```

Output of Networka 0.10.0, trimmed:

```text
cumulus_linux
Scrapli definition: cumulus_linux
Display Name: Cumulus Linux
Vendor: NVIDIA
Registry Status: Experimental
Operations Class: Not configured

Platform capabilities
  Config Backup: —
  Comprehensive Backup: —
  Staged Firmware (stage, apply): ✓
  Firmware Downgrade: —
  BIOS Upgrade: —

Platform sequences and sources
  optics_counters (packaged: .../builtin_sequences/cumulus_linux/common.yml)
  optics_phy (packaged: .../builtin_sequences/cumulus_linux/common.yml)
  optics_state (packaged: .../builtin_sequences/cumulus_linux/common.yml)
```

## Packaged sequences

- `optics_state`: pluggable identity, available optical diagnostics and
  operating speed
- `optics_counters`: front-panel interface carrier and Linux interface counters
- `optics_phy`: per-port PHY error and BER counters on supported NVUE switches

`nw run` reads `/etc/os-release` in the same session and selects the commands
of `optics_state` by the Cumulus Linux release. `nw info` shows every variant:

```bash
nw info optics_state --platform cumulus_linux
```

| Cumulus Linux release | Commands of `optics_state` |
| --- | --- |
| 4.4 | `net show interface pluggables json`, `net show interface json` |
| 5.0 to 5.10 | `nv show interface pluggables` |
| 5.11 and later | `nv show platform transceiver --output json`, the transceiver thresholds of each reported cage, `nv sh int -o json` |

[Collect optics replies](../../results.md#collect-optics-replies) shows how to
save the replies and build an inventory and a report from them.
[Select commands by version](../../configuration.md#select-commands-by-routeros-version)
shows how to write such a sequence yourself.

## Intent checks

List the checks without a device or an inventory:

```bash
nw intent checks --platform cumulus_linux
```

```text
bond_member          Carrier and traffic eligibility of a member as seen by the bonding driver
bond_members         All member interfaces of a bond, in any order
interface_up         Carrier on an interface, using its LOWER_UP flag
lacp_actor           Local LACP flags of a bond member
lacp_member          LACP flags on the local and partner sides of a bond member
lacp_partner_system  MAC address of the LACP partner of a bond member
ping                 Replies to a fixed number of pings from the device
vlan_membership      Effective tagged, untagged or absent membership of a port in one VLAN
```

Add a check name, such as `nw intent checks ping --platform cumulus_linux`, to
see its inputs and a YAML example. Cumulus Linux uses the Linux readers; the
[Linux commands](../../intent.md#linux-commands) section lists the command
behind each check. A `ping` check rejects `interval_ms` on this platform.
[Intent verification](../../intent.md) shows how to write and run an intent
file.

## Upgrades

`nw firmware stage` and `nw firmware apply` reinstall Cumulus Linux through
ONIE on a named inventory group and check each switch before and after the
change. [Stage and verify a Cumulus Linux ONIE upgrade](../../cumulus-upgrade.md)
covers the SSH reinstall, the serial-console workflow and staging on a
Cumulus VX lab.

## Lab tests

A lab test can switch a Cumulus VX node off and on as a power loss. See
[typed actions](../../lab-tests.md#typed-actions).

## Next steps

- [Running commands](../../running-commands.md)
- [Results](../../results.md) and [output modes](../../output-modes.md)
- [Troubleshooting](../../troubleshooting.md)
