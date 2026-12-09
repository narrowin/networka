# Inventory keeps the address and the SSH config host beside it

A device may carry `ssh_config_host`, its entry in the user's SSH config, beside the `host` address.
Every command that reaches a device through OpenSSH hands `ssh_config_host` to `ssh`, so OpenSSH resolves the address, user, port, key and route, a jump host included.
It does so only while `general.ssh_config_file` is true and this machine has an SSH config to read; otherwise the address is the destination, and the inventory still connects on a machine that carries no SSH config.
`host` stays the address every other connection dials: the `ssh2` and `telnet` transports, the Cumulus firmware commands, the lab test checks, and the group guards of `nw firmware stage` and `nw firmware apply`.
`nw sync ssh-config` writes both, and asks the OpenSSH client for the values instead of parsing the file itself.

## Why

Networka was asked for a jump host setting ([issue 44](https://github.com/narrowin/networka/issues/44)).
OpenSSH already routes through a jump host from the SSH config, and [ADR 0022](0022-command-sessions-and-file-transfer-follow-one-openssh-configuration.md) made every command follow that configuration, so a device whose `host` is its SSH config entry already reached its bastion.
`nw sync ssh-config` was the one importer that broke this: it wrote the resolved `HostName` into `host`, so OpenSSH matched no entry for that address and dropped the route and the identity file with it.
The Nornir importer already writes a name, a containerlab longname, into `host`, and the jump host tip in the Nornir documentation works only because of that.
Writing the entry name into `host` alone would have reached the devices but broken the callers that need an address, two of them safety guards: the duplicate-address check of a firmware group, and the address a staged upgrade pins until it is applied.

## Considered options

- **A `jump_host` key in the inventory, with Networka building `-J`.** Rejected: a second, weaker copy of OpenSSH routing that buys one directive and serves none of the transports that bypass the SSH config.
- **`host` holds the SSH config entry name.** Rejected: an entry name is not an address, so telnet, `ssh2`, the Cumulus firmware path and the lab test checks lose their target, and `(host, port)` stops identifying a device for the firmware guards.
- **Parse the SSH config in Python, as the sync did with Paramiko.** Rejected: Paramiko ignores `Include` and resolves such a host to its own name, so the sync recorded wrong values for exactly the configurations that carry bastions.

## Consequences

A synced device needs the SSH config only for its route; without one it still connects to its address.
The same inventory therefore works in a container or on a colleague's checkout, with the jump host unused.
Options Networka puts on the command line do not reach a jump host, as `ssh(1)` states, so a bastion needs its key in `known_hosts` and key authentication; Networka cannot answer its password prompt.
The sync runs one `ssh -G` per host, and needs the OpenSSH client that ADR 0022 already requires.
The sync now follows an `Include` that stands before the first `Host` or `Match` block, and records the port OpenSSH resolves, which is `22` when the SSH config states none.
