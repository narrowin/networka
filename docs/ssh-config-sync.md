# SSH Config Sync

You already reach your devices by the names in `~/.ssh/config`.
`nw sync ssh-config` copies those hosts into the inventory, so `nw`
reaches them by the same names. A few connections
[read no SSH config](#jump-hosts).

## Prerequisites

- An existing SSH config file with Host entries (typically `~/.ssh/config`)
- The OpenSSH client `ssh` on your PATH
- Networka [installed](getting-started.md) and initialized (`nw config init`)

## Minimal working example

```bash
nw sync ssh-config
```

Defaults:

- Input: `~/.ssh/config`
- Output: `<config-dir>/devices/ssh-hosts.yml`, where `<config-dir>` is the
  directory every other command reads: `--config`, then `NW_CONFIG_DIR`, then
  the nearest `config/` directory, then the OS default

Override when needed:

```bash
nw sync ssh-config --config ~/lab
nw sync ssh-config ~/.ssh/config.d/routers --output ~/lab/devices/routers.yml
```

Networka loads only devices files in the `devices/` folder of its
configuration directory, so keep `--output` there. The `config.yml` of that
directory decides `general.ssh_config_file`.

A later connection passes no file to `ssh`, so it resolves a name through
`~/.ssh/config` and the files that one includes. The sync writes
`ssh_config_host` only for entries that config reads, and warns about the
rest: a standalone file is synced for its addresses alone. Point `Include` at
the file to have its routes used.

**Expected output (first run):**

```
Added 5 hosts: router1, switch1, firewall1, jump-host, dev-server
Wrote 5 devices to /home/user/.config/networka/devices/ssh-hosts.yml
```

**Expected output (subsequent run with changes):**

```
Added 1 hosts: new-server
Updated 2 hosts: router1, switch1
Wrote 6 devices to /home/user/.config/networka/devices/ssh-hosts.yml
```

A run that changes nothing prints `No changes (5 hosts unchanged)` instead of
the Added and Updated lines.

Check the result with `nw list devices`. New devices get the `device_type`
`generic`. Set the real one before you run sequences, as the
[suggested workflow](#suggested-workflow) shows.

## Options reference

| Option | Short | Description |
|--------|-------|-------------|
| `SSH_CONFIG_PATH` | | Path to SSH config file (default: `~/.ssh/config`) |
| `--output PATH` | | Output YAML inventory file (default: `<config>/devices/ssh-hosts.yml`) |
| `--config PATH` | `-c` | Configuration directory (default: `NW_CONFIG_DIR`, then `config/`, then the OS default) |
| `--default-device-type TEXT` | | Default device_type for new hosts (default: `generic`) |
| `--include PATTERN` | | Include hosts matching pattern (can repeat) |
| `--exclude PATTERN` | | Exclude hosts matching pattern (can repeat) |
| `--prune` | | Remove hosts no longer in SSH config |
| `--dry-run` | | Show changes without writing |
| `--verbose` | `-v` | Enable verbose output |

The default `generic` selects a definition for plain shell prompts. Set
`--default-device-type` for new hosts of a known network OS, or update the
device type in inventory. List the names with `nw platforms list`.

## How syncing works

The sync command performs these operations:

1. **Add new hosts**: Hosts in SSH config but not in inventory are added
2. **Update changed hosts**: Hosts already in inventory are updated if `host`, `ssh_config_host`, `user` or `port` changed in SSH config
3. **Preserve manual edits**: Fields like `device_type`, `tags`, `description` are never overwritten
4. **Remove stale hosts**: With `--prune`, hosts no longer in SSH config are removed (only those originally synced)

### Field handling

The sync asks the OpenSSH client what it resolves for each host, so `Include`,
`Match` and every other directive hold, and tracks these fields:

| SSH Config | YAML Inventory | Behavior |
|------------|----------------|----------|
| `Host` | `ssh_config_host` | The name OpenSSH reaches the device by, where it reads that name |
| `HostName` | `host` | Created on add, updated on change |
| `User` | `user` | Created when the SSH config states one, removed when it stops |
| `Port` | `port` | Created when the SSH config states one, removed when it stops |

All other fields in the YAML inventory are preserved across syncs.

OpenSSH resolves a user and a port for every host, whether a file states them
or not, so a resolved value equal to the client's own default (the account
running the sync, port 22) is written only where a `Host` block states it.
That keeps the local user name of one machine out of a shared inventory and
leaves `general.port` in charge where the SSH config says nothing. A value a
`Match` block sets differs from that default and is written for that reason.

At connect time Networka's own values win: it hands `ssh` the user it resolved
as `user@name` and a configured port as `-p`, and both override the entry. The
entry's `User` therefore holds only where Networka resolves no user at all:
no device or group user and no `NW_USER_DEFAULT`. Its `Port` holds only where
neither the device nor `general.port` states one.

### Jump hosts and other routes {#jump-hosts}

`ssh_config_host` is what makes a jump host work. `nw run`, `nw cli`, backup,
upload and download hand that name to `ssh`, and OpenSSH then applies the whole entry: `ProxyJump`, `ProxyCommand`,
`IdentityFile`, `Port`, `User`, ciphers and any `Match` block.

```
Host router-behind-bastion
    HostName 10.20.0.1
    User admin
    ProxyJump bastion.example.net
```

```bash
nw sync ssh-config
nw run router-behind-bastion "/system/identity/print"
```

Three limits to know:

- The bastion must be set up for an unattended login: its key in
  `known_hosts` and key authentication. OpenSSH applies command-line options
  to the final device only: `ssh(1)` states that "configuration directives
  supplied on the command-line generally apply to the destination host and not
  any specified jump hosts". So `--no-strict-host-key-checking` does not
  relax the bastion, and Networka cannot answer a password prompt from it. Log
  in once with `ssh bastion.example.net` before the first run.
- Some paths open their own connection to `host` and read no SSH config, so
  they reach a device behind a bastion only from a machine that can dial its
  address: command sessions and file transfers under `transport: telnet` or
  `transport: ssh2`, the Cumulus ONIE and VX sessions of `nw firmware stage`
  and `nw firmware apply`, and a lab reboot, which refuses a device that
  carries an `ssh_config_host` outright.
  Command sessions, file transfers under the default `transport: system`, and
  the Cumulus preload and intent steps all go through the SSH config.
- A machine whose `~/.ssh/config` does not state the entry dials `host`
  instead, so the same inventory still works in a container or on a
  colleague's checkout, with the route of the entry unused. With
  `general.ssh_config_file: false` OpenSSH reads no configuration at all; the
  sync then warns and writes addresses without `ssh_config_host`.

### Included files

An `Include` before the first `Host` or `Match` block is followed, with the
same rules OpenSSH applies: a path without a leading slash is read from
`~/.ssh`, `~` expands, and a pattern that matches no file is skipped. An
`Include` inside a `Host` or `Match` block holds for that condition alone, so
its hosts are not synced.

The sync has `ssh` resolve one host at a time, so a `Match exec` block of the
configuration runs once per synced host.

### The ssh_config_devices list

The output file is a normal devices file. Beside `devices:` it lists under
`ssh_config_devices:` the devices the sync manages:

```yaml
# Written by 'nw sync ssh-config'. Each run sets host, ssh_config_host, user
# and port of the devices in ssh_config_devices from the SSH config and
# keeps every other field. OpenSSH reaches a device through its
# ssh_config_host, so its route and key come from the SSH config; host is the
# address every other caller dials.
devices:
  router1:
    host: 192.168.1.1
    device_type: generic
    ssh_config_host: router1
    user: admin
ssh_config_devices:
- router1
```

- Only devices in `ssh_config_devices` are updated or pruned on later runs.
- A device you add to the file by hand, or remove from the list, is never
  changed by the sync, also when the SSH config has a host of that name.
- The sync stops without writing when the file has top-level keys other than
  `devices` and `ssh_config_devices`.

## Filtering hosts

Use `--include` and `--exclude` to filter which hosts are synced. Both accept fnmatch-style patterns.

**Include only hosts matching a pattern:**

```bash
nw sync ssh-config ~/.ssh/config --include "router*" --include "switch*"
```

**Exclude specific hosts:**

```bash
nw sync ssh-config ~/.ssh/config --exclude "*.local" --exclude "jump-*"
```

**Combine include and exclude:**

```bash
nw sync ssh-config ~/.ssh/config --include "prod-*" --exclude "*-test"
```

Include is applied first, then exclude filters the result.

## Dry-run mode

Preview changes without writing to the inventory file:

```bash
nw sync ssh-config ~/.ssh/config --dry-run
```

Output:

```
[DRY RUN] Added 3 hosts: new-server1, new-server2, new-server3
[DRY RUN] Updated 1 hosts: router1
[DRY RUN] No changes written
```

## Error handling

### Invalid YAML in inventory file

If the output file contains invalid YAML:

```
Error: Invalid YAML in inventory file: /path/to/devices.yml
```

**Solution**: Fix the YAML syntax in the inventory file or delete it to start fresh.

### Permission errors

If the SSH config or inventory file cannot be read/written:

```
Error: Permission denied reading SSH config: /home/user/.ssh/config
```

**Solution**: Check file permissions. SSH config should be readable (typically mode 600 or 644).

## Integration with Networka workflow

### Preserving manual edits

Add device-specific configuration after syncing:

```yaml
# devices/ssh-hosts.yml
devices:
  router1:
    host: 192.168.1.1
    device_type: mikrotik_routeros    # Changed from generic
    ssh_config_host: router1
    user: admin
    tags: [edge, critical]            # Added manually
    description: Main edge router     # Added manually
ssh_config_devices:
- router1
```

These manual additions are preserved on subsequent syncs. Only
`host`, `ssh_config_host`, `user` and `port` are updated from SSH config.

### Combining with other inventory sources

SSH-synced inventory can coexist with:

- Manually created device files
- A [Nornir or Containerlab inventory](nornir-inventory.md) (via `inventory.source: nornir_simple`)
- [CSV devices files](configuration.md#csv)

Networka merges all sources. A device name defined in two devices files stops
loading and names both files; a name found in two inventory sources needs
`--inventory-prefer`.

### Suggested workflow

1. Initial sync from SSH config
2. Edit `device_type` for each device (change from `generic` to `mikrotik_routeros`, `cisco_iosxe`, etc.)
3. Add tags and descriptions as needed
4. Re-run sync periodically to pick up new hosts or connection changes
5. Use `--prune` when you want to remove hosts deleted from SSH config

## Troubleshooting

### Hosts not appearing in inventory

1. Wildcard and negated patterns (`Host *`, `Host *.example.com`, `Host !lab`) are skipped
2. A host behind an `Include` inside a `Host` or `Match` block is not synced; see [Included files](#included-files)
3. The host must match `--include`, when you pass it, and no `--exclude` pattern
4. Host names must contain only letters, numbers, dots, hyphens, and underscores

An entry without `HostName` is synced too, with its name as the address.

### Updates not detected

The sync only updates devices listed under `ssh_config_devices` in the output file. Devices written by hand are never modified. If a device of the same name was written by hand, the sync skips it.

### Removed hosts still in the inventory

A run without `--prune` keeps hosts that you removed from the SSH config. Run `nw sync ssh-config --prune` to remove them.
