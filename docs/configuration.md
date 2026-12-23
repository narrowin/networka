# Configuration

This guide explains how to define devices, groups, and sequences for Networka. YAML is the preferred and most expressive format. CSV is supported mainly for users who manage inventories in spreadsheets on Windows. You can mix formats; use YAML by default and add CSV where it makes workflow sense.

See [environment variables](environment-variables.md) for credential defaults and overrides.

## Directory layout

Use the platform-specific directory created by `nw config init`.
On Linux it is typically `~/.config/networka` and on macOS it is
`~/Library/Application Support/networka`. Place the modular files directly
in that directory, or pass your own directory with the command's
`--config` option.

```text
networka/
├── config.yml                 # Main configuration file
├── devices/                   # Device definitions (YAML or CSV)
│   ├── router1.yml
│   └── inventory.csv
├── groups/                    # Named groups and tag-based groups
│   ├── core.yml
│   └── teams.csv
└── sequences/                 # Sequences for every platform, then one folder per platform
    ├── common.yml
    └── mikrotik_routeros/
        └── system.yml
```

Networka loads all files in these folders. A YAML file directly under
`sequences/` holds sequences for every platform. A platform's own sequences go
in `sequences/<platform>/`, named after the `device_type`, as `nw config init`
writes them.

Networka stops loading and names the problem when:

- a device name is defined in two devices files; it names the device and both
  files;
- `config.yml` has a top-level key other than `general`, `devices`,
  `device_groups`, `groups`, `inventory`, `vendor_platforms` and
  `global_command_sequences`;
- a file has a top-level key other than these:
    - devices file: `devices` and `ssh_config_devices`;
    - groups file: `groups`;
    - sequences file: `sequences`, and directly under `sequences/` also
      `vendor_platforms`;
- a device, its `overrides`, a group, a sequence or the `general:` section in
  `config.yml` contains a key Networka does not know, such as a leftover
  `transport_type` or `username`.

An invalid file in `sequences/<platform>/` also stops `nw run` and the other
commands that read sequences. Delete the `sequences/mikrotik/` and
`sequences/cisco/` folders an older `nw config init` wrote: their files have
no `sequences:` key and now stop loading. The current `nw config init` writes
`sequences/mikrotik_routeros/` and `sequences/cisco_ios/`.

A group name defined in two files uses the definition loaded last.
For intent items and lab state checks, set `device_type` in the inventory
or its applicable defaults. Networka uses that platform to validate the
check and its fields. [Discover and migrate intent checks](schema-driven-intent.md#migrate-existing-items)

## Common concepts (applies to YAML and CSV)

- Device name: unique identifier used on the CLI (e.g., `nw run router1 ...`). Define each device in one devices file.
- Host: IP or DNS name to connect to.
- `ssh_config_host`: the device's entry in your SSH config. Where your own
  SSH config states that entry, every SSH command reaches the device through
  the name, so its route and key come from the SSH config and a jump host set
  there with `ProxyJump` is followed; elsewhere the address is dialled. A
  `user` or `port` of the inventory still wins over the entry. `host` stays
  the address, which telnet, the `ssh2` transport and the Cumulus ONIE and
  VX sessions of `nw firmware stage` and `nw firmware apply` dial.
  `nw sync ssh-config` writes both.
- `device_type` is the logical network OS used for definition and sequence selection, for example `mikrotik_routeros`.
- `platform` in inventory is an optional hardware architecture such as `arm` for firmware selection.
- Groups: explicit member lists and/or tag-based membership. A device must have every tag in `match_tags` to match a group; explicitly listed members remain included.
- Sequences: named sets of commands to run consistently.

For the active definition catalog, run `nw platforms list`.

## Using Nornir / Containerlab inventory (optional) {#nornir-inventory}

Networka can import inventory from a Nornir **SimpleInventory** file layout, including Containerlab’s generated `nornir-simple-inventory.yml`.

Configure this in `config.yml`:

```yaml
inventory:
  source: nornir_simple
  nornir_inventory_dir: /path/to/clab-<lab-dir>   # or a direct file path
```

See [Nornir & Containerlab inventory](nornir-inventory.md) for the full workflow and options.

## Syncing from SSH config {#ssh-config-sync}

Already have hosts in `~/.ssh/config`? Sync them to a YAML inventory:

```bash
nw sync ssh-config
```

See [SSH config sync](ssh-config-sync.md) for filtering, updates, and advanced usage.

## YAML (preferred) {#yaml}

YAML gives you clarity, comments, nesting, and future-proofing. Prefer it for everything beyond one-off imports.

### Minimal device

```yaml
# devices/router1.yml
devices:
  router1:
    host: 192.0.2.10
    device_type: mikrotik_routeros
    tags: [edge, router]
```

### Group examples

```yaml
# groups/groups.yml
groups:
  core:
    description: Core network devices
    members: [router1]
  edge:
    description: Edge devices
    match_tags: [edge]
```

### Sequence example

```yaml
# sequences/common.yml
sequences:
  router_summary:
    description: Basic RouterOS summary
    device_types: [mikrotik_routeros]
    commands:
      - /system/resource/print
      - /interface/print stats
```

Global definitions are a fallback after platform and device-local sequences.
See the [resolution order](multi-vendor-support.md#sequence-resolution-order).

### Select commands by RouterOS version

Use `commands_by_version` in a YAML sequence to select commands for the
device's running software. Quote each minimum version. `nw run` reads the
RouterOS version or Cumulus Linux `/etc/os-release` in the same session as the sequence and records the version
reply alongside the selected commands. It uses the highest minimum that the
device meets, including an exact match. Devices below every minimum use
`commands`. A prerelease sorts below its corresponding final release.

```yaml
sequences:
  optics_state:
    description: Optical interface state in the format supported by the device
    device_types: [mikrotik_routeros]
    commands:
      - '/interface/ethernet/monitor [find where name~"^(sfp|qsfp)"] once'
    commands_by_version:
      '7.20.8':
        - ':put [:serialize to=json options=json.no-string-conversion [/interface/ethernet/monitor [find where name~"^(sfp|qsfp)"] once as-value]]'
```

Choose the minimum that you have verified for the commands and hardware in
your inventory. `nw info` displays all configured commands without opening
a session. If Networka cannot read or parse a version, `nw run` reports a
device error before sending the selected commands. Live selection is
available for RouterOS and Cumulus Linux through `nw run` and the corresponding library
operation. Use separately saved outputs to compare results collected with
different commands.

## CSV {#csv}

Use CSV if your source of truth is a spreadsheet. It’s convenient for bulk imports. Keep it simple and map columns to the same concepts as YAML.

### Devices CSV

Required columns: `name`, `host`

Optional: `device_type`, `description`, `platform`, `model`, `location`, `tags` (semicolon-separated)

If `device_type` is blank or omitted, the row inherits
`defaults.device_type` from `devices/_defaults.yml` when set. Ordinary
commands use the `linux` fallback when there is no declared default.
Intent requires a declared platform in either the row or that defaults file.

```csv
name,host,device_type,description,platform,model,location,tags
sw-01,192.168.1.1,mikrotik_routeros,Main Switch,mipsbe,CRS326,Rack A1,switch;core;critical
rtr-01,192.168.1.254,mikrotik_routeros,Edge Router,arm,RB4011,Closet,router;edge
```

### Groups CSV

Required: `name`

Optional: `description`, `members` (semicolon-separated), `match_tags` (semicolon-separated)

```csv
name,description,members,match_tags
core_switches,Core network switches,sw-01;sw-02,switch;core
edge_devices,Edge routers and firewalls,,edge;firewall
```

## YAML vs CSV: differences at a glance

- Scope: Use YAML for sequences. Device and group inventories also support CSV.
- Expressiveness: YAML supports comments, nesting, and complex structures; CSV is flat.
- Multi-valued fields: In YAML, use lists; in CSV, use semicolon-separated values.
- Duplicate names: a device name in two files stops loading; a group name in two files takes the file loaded last.
- Editing: YAML with version control vs. CSV with spreadsheets—choose per team.

Recommendation: Use YAML for long-term, reviewable configuration. Use CSV for quick imports or where spreadsheets are mandated.

## Mixing formats

Device and group inventories can mix YAML and CSV. A device name must appear in only one file, whatever its format.

## Next steps

- Set credentials and defaults → Environment variables
- Run common tasks → Running commands
- Inspect outputs and control formatting → Results and Output modes

## Global settings (config.yml)

Use `config.yml` for settings that apply to all devices.

```yaml
general:
  ssh_strict_host_key_checking: true
  timeout: 30
  command_timeout: 60
```

OpenSSH-backed operations follow OpenSSH's host-key policy when the setting is
omitted. See [transport settings](transport.md) for how command sessions,
tmux panes, and SFTP apply the setting.

#### ssh_known_hosts_file

- **Type**: string (path, `~` is expanded)
- **Default**: unset, so the SSH client uses its own default file
- **Description**: User known-hosts file for OpenSSH-backed sessions and
  downloads. The `ssh2` transport uses it in strict mode.

```yaml
general:
  ssh_strict_host_key_checking: true
  ssh_known_hosts_file: ~/lab/known_hosts
```

## Bootstrap configuration (CLI)

Use the built-in `config` commands to inspect and manage configuration from the CLI. See the CLI reference for the full command set and options.

- List known devices/groups: `nw list devices` / `nw list groups`
- Write editor schemas: `nw config init --install-schemas` writes
  `schemas/` and `.vscode/settings.json` into the configuration directory,
  generated from the installed Networka version. `nw config update` rewrites
  them; neither needs network access. Open the configuration directory in
  VS Code with the YAML extension to validate `config.yml`, `devices/` and
  `groups/`.

More: CLI reference → Configuration-related commands
