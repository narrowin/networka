# Nornir Inventory (SimpleInventory) and Containerlab

Networka can use an existing Nornir **SimpleInventory** as its device/group inventory input. This includes Containerlab’s generated `nornir-simple-inventory.yml` out of the box (no conversion step).

## Containerlab workflow (recommended)

1) Deploy your lab (Containerlab auto-generates a Nornir inventory in the lab directory):

- Lab directory contains `nornir-simple-inventory.yml`
- `/etc/hosts` contains `clab-<lab>-<node>` hostnames

2) Create a small Networka config directory **outside** the lab directory (Containerlab recreates the lab dir on redeploy):

```yaml
# config.yml
inventory:
  source: nornir_simple
  nornir_inventory_dir: /path/to/clab-<lab-dir>

  # The three options below are the defaults for a Containerlab lab
  # directory; set them only to choose something else.
  # Use the username and password from the Containerlab inventory
  credentials_mode: inventory

  # Map Containerlab platform names to Networka platforms
  platform_mapping: netmiko_to_networka

  # Connect via clab hostnames (useful for SSH ProxyJump by name)
  connect_host: containerlab_longname
```

3) Run commands using the generated inventory:

```bash
nw list devices --config /path/to/networka-config-dir
nw list groups --config /path/to/networka-config-dir
nw run mikrotik "/system/identity/print" --config /path/to/networka-config-dir
```

The imported device type selects its definition and sequences. Use
`nw platforms list` to look up the active definition names and
`nw info mikrotik --config /path/to/networka-config-dir` to inspect the
imported device.

## Adding groups via Containerlab labels

Containerlab can write Nornir groups into `nornir-simple-inventory.yml` using node labels that start with `nornir-group`:

```yaml
topology:
  nodes:
    sw-acc1:
      labels:
        nornir-group: lab_s3n
        nornir-group-2: access
```

After redeploy (or `containerlab deploy -c`), Containerlab will emit:

- `groups: [lab_s3n, access]` on the host entry, and Networka will compile that into Networka groups so you can target `lab_s3n` or `access` on the CLI.

## SSH ProxyJump tip (local runs via jump host)

If the lab mgmt network is only reachable through a jump host, combine `connect_host: containerlab_longname` with an SSH config entry:

```sshconfig
Host debian-clab
  HostName debian-clab.orb.local
  User md

Host clab-s3n-*
  ProxyJump debian-clab
```

With Scrapli’s default `system` transport, Networka will use your local OpenSSH configuration.

## Inventory options (summary)

- `inventory.source`: `nornir_simple`
- `inventory.nornir_inventory_dir`: directory containing `hosts.(yml|yaml)` (and optional `groups/defaults`), **or** a Containerlab lab directory, **or** a direct path to a `*.yml`/`*.yaml` hosts inventory file.
- `inventory.nornir_inventory_dirs`: a list of such paths, loaded together with `nornir_inventory_dir`.
- `inventory.discover_local`: `true` (default) also loads `nornir-simple-inventory.yml` from the current directory and from each `clab-*` directory in it; `false` turns this off.
- `inventory.credentials_mode`: `env` or `inventory`. Default: `inventory` for a Containerlab inventory, `env` otherwise.
- `inventory.group_membership`: `extended` (default) or `direct` (nested group inheritance only applies when `groups.(yml|yaml)` exists)
- `inventory.platform_mapping`: `none` or `netmiko_to_networka`. Default: `netmiko_to_networka` for a Containerlab inventory, `none` otherwise. `netmiko_to_networka` maps Containerlab's `mikrotik_ros` and `mikrotik_chr` to `mikrotik_routeros`, `nokia_srl` to `nokia_srlinux`, `cisco_xe` and `cisco_iol` to `cisco_iosxe`, and `cisco_xr` to `cisco_iosxr`.
- `inventory.connect_host`: `inventory_hostname`, `host_key`, or `containerlab_longname`. Default: `containerlab_longname` for a Containerlab lab directory named `clab-*`, `inventory_hostname` otherwise.

A Containerlab inventory is a file named `nornir-simple-inventory.yml` or a
directory that contains one.

The global options `--inventory <path>` (repeatable) and
`--inventory-prefer <source>` work on every command. `--inventory` loads
another inventory for one run. A device or group name found in two inventory
sources stops loading unless `--inventory-prefer` names the source to use:
`config`, a path, or a discovered id such as `clab-s3n`.
