# Explorer inventory

`nw sync explorer` copies the SSH login devices of a running Narrowin Explorer
into the Networka inventory. After a run, every `nw` command can reach those
devices by name. Networka contacts Explorer only during this command.

## Prerequisites

- Networka [installed](getting-started.md) and initialized (`nw config init`)
- A running Explorer reachable over HTTPS
- An Explorer account that can read login devices and networks

## Settings

Add an `inventory.explorer` block to `config.yml`:

```yaml
inventory:
  explorer:
    url: https://explorer.example.net     # required, must start with https://
    networks: [default, 2]                # optional; names or ids; empty = all
    platform_map:                         # optional; Explorer name -> device_type
      cisco_ios: cisco_iosxe
    ca_file: explorer-ca.pem              # optional; relative to the config directory
    verify_tls: true                      # optional; default true
```

Set the Explorer account in the environment or in `.env` next to `config.yml`:

```bash
NW_EXPLORER_USER=...
NW_EXPLORER_PASSWORD=...
```

The command logs in on every run and stores no token.

## Run

```bash
nw sync explorer
```

| Option | Short | Description |
|--------|-------|-------------|
| `--config PATH` | `-c` | Configuration directory or `config.yml` path (default: `NW_CONFIG_DIR`, then `config/`, then the OS default) |
| `--dry-run` | | Print the summary and write nothing |

Example output:

```text
Network default: 143 devices
Network Lab New Design: 32 devices
Renamed 59 devices; the Explorer name is in each description
No Networka platform for device_type: fortinet_fortigate (5), hirschmann_hios (138)
Wrote 175 devices to /home/user/.config/networka/devices/explorer.yml
Wrote 2 groups to /home/user/.config/networka/groups/explorer.yml
```

A line appears only when its count is above zero. When rows are skipped, a
line such as `Skipped 3 login devices: platform autodetect (1), protocol snmp (2)`
follows the `Renamed` line. With `--dry-run` the two
`Wrote` lines become `[DRY RUN] No changes written`. The command exits with
`0` on success and `1` on every error, and prints errors as `Error: <message>`.

Check the result with `nw list devices`. Then set the
[device credentials](#groups-and-credentials), which the sync does not copy.

## What is copied

- Every login device with protocol `ssh` in the selected networks, including
  devices in maintenance mode.
- Rows with platform `autodetect` and rows with another protocol are skipped
  and counted in the summary.
- Explorer's platform name becomes the `device_type`, after `platform_map`.
  The summary lists every `device_type` that has no Networka platform; see
  `nw platforms list`.

Each run fully replaces two files in the config directory:

- `devices/explorer.yml`
- `groups/explorer.yml`

Both start with a header line that marks them as generated. Do not edit them.
If one of these files exists without that header, the command stops and
writes nothing.

## Device names

Names are made ASCII so they work on the command line:

1. Leading and trailing spaces are removed.
2. `ä`, `ö`, `ü`, `Ä`, `Ö`, `Ü` and `ß` become `ae`, `oe`, `ue`, `Ae`, `Oe`,
   `Ue` and `ss`.
3. Other accents are dropped.
4. Every character other than `A-Za-z0-9_-` becomes `_`.

| Explorer name | Device name |
|---|---|
| `SW_Bärenplatz` | `SW_Baerenplatz` |
| `GR_Café_Süd` | `GR_Cafe_Sued` |
| `Depot Nord 1` | `Depot_Nord_1` |
| `core.lab` | `core_lab` |
| `Lab New Design` | `Lab_New_Design` |

A name that occurs more than once gets `_<login device id>` appended, for
example `Depot_4` and `Depot_9`. The Explorer name stays in each device's
`description`.

## Groups and credentials

Each Explorer network becomes one group named `explorer_<network>`, with the
network name made ASCII by the same rule, for example `explorer_default` and
`explorer_Lab_New_Design`.

Explorer's device passwords are never copied. Set Networka credentials as for
any other device. For all devices of one network, use the group variables:

```bash
NW_USER_EXPLORER_DEFAULT=...
NW_PASSWORD_EXPLORER_DEFAULT=...
NW_USER_EXPLORER_LAB_NEW_DESIGN=...
NW_PASSWORD_EXPLORER_LAB_NEW_DESIGN=...
```

The pattern is `NW_USER_EXPLORER_<LABEL>` and `NW_PASSWORD_EXPLORER_<LABEL>`,
with the label in upper case and every `-` written as `_`. A network named
`core-lab` gives the group `explorer_core-lab` and the variables
`NW_USER_EXPLORER_CORE_LAB` and `NW_PASSWORD_EXPLORER_CORE_LAB`.

## TLS

Explorer is reached over HTTPS only, and the certificate is verified by
default. For a private certificate, set `ca_file` to the certificate file. A
relative path is read from the config directory.

`verify_tls: false` turns verification off. The command then prints
`Warning: TLS verification is off for <url>.` on every run.

## Limits

- A device in another file under `devices/` with the same name as a synced
  device stops config loading, and the error names the device and both
  files. Rename or remove one of them.
- A per-device exception to `platform_map` is not possible.
- The inventory is as old as the last run. Run the command again after
  changes in Explorer.
