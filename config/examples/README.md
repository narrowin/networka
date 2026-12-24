# Example configuration files

Copy these files to start an inventory with several devices files and groups. The [configuration guide](../../docs/configuration.md) describes every format. The [multi-site example](multi-site-example.md) shows a complete configuration.

## Try the examples

Run these commands in a checkout of the repository. They build a configuration directory in `my-config` and open no session.

```bash
mkdir my-config
cp config/config.yml my-config/
cp -R config/examples/devices config/examples/groups config/examples/sequences my-config/
nw config validate --config my-config
nw list devices --config my-config
nw list groups --config my-config
```

The validation ends with:

```text
OK Configuration is valid!

Devices: 8
Device Groups: 11
```

Replace the example devices with your own, then run a command:

```bash
nw run sw-lab-01 system_info --config my-config --interactive-auth
```

## Files

| File | Content |
| --- | --- |
| `devices/devices.csv` | Devices from a spreadsheet |
| `devices/production.yml` | Devices in YAML |
| `groups/groups.csv` | Groups from a spreadsheet |
| `groups/production.yml` | Groups in YAML |
| `sequences/advanced.yml` | Sequences in YAML |
| `sequences/sequences.csv` | Not loaded: Networka reads sequences from YAML only |
| `nokia_srlinux_example.yml` | One Nokia SR Linux device with general settings |

## CSV columns

Separate several values in one field with semicolons, such as `switch;access;lab`.

| File | Columns | Required |
| --- | --- | --- |
| Devices | `name,host,device_type,description,platform,model,location,tags` | `name`, `host` |
| Groups | `name,description,members,match_tags` | `name` |

Set `device_type` for every device; see [Devices CSV](../../docs/configuration.md#devices-csv) for a blank one. A device must have every tag in `match_tags` to match a group.

## Several files

Networka loads every file directly under `devices/`, `groups/` and `sequences/`, so you can split them by site, customer or environment:

```text
my-config/devices/
├── customer-a.yml
├── customer-b.yml
└── shared-infrastructure.csv
```

- A device name in two files stops loading, and the error names both files.
- A group name in two files uses the definition loaded last. Use each name once.
- A sequence directly under `sequences/` is not used on a platform that ships one of the same name, such as `health_check`. Put it in `sequences/<platform>/` to replace the packaged one. See the [resolution order](../../docs/multi-vendor-support.md#sequence-resolution-order).
