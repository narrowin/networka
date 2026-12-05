# Command sessions and file transfer follow one OpenSSH configuration

`nw cli`, `nw run` and file transfer all start the system `ssh` program with options built in one place, `transport/openssh.py`.
The user's SSH config decides identity, route and host keys for all three, and each caller opens its own session.
File transfer keeps Paramiko's SFTP client but runs it over an OpenSSH process, so it no longer logs in by itself with a password.
The user and the port come from the inventory when set there, and from the SSH config otherwise.
The **auth mode** `key` never falls back to a password; `key-first` falls back to a configured password.

## Why

On 2026-12-02 an install on an operator host with SSH keys failed: Networka asked for a default password before it looked at the auth mode, and file transfer ignored the SSH config and its jump host.
The operator wanted one abstraction for every way Networka reaches a device, with password workflows still working.

## Considered options

- **Key support for command sessions first, file transfer later.** Rejected by the operator one turn after it was proposed: backups and upgrades need file transfer on the same hosts.
- **One shared session for commands and file transfer.** Rejected: tmux panes, Scrapli and SFTP have different jobs and lifetimes.
- **A generated wrapper config passed with `-F`.** Rejected: it hides the system config, and a user set late misses `Match user` rules.

## Consequences

Networka needs the OpenSSH client on the machine that runs it.
A device reachable with plain `ssh <name>` is reachable by every `nw` command with the same identity and route.
`--no-strict-host-key-checking` ignores saved host keys, as it did before.
