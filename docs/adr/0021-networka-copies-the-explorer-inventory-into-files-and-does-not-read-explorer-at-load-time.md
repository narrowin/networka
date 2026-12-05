# Networka copies the Explorer inventory into files and does not read Explorer at load time

`nw sync explorer` copies the SSH login devices of a Narrowin Explorer into generated inventory files.
No other command contacts Explorer.
It copies only **login devices**, reads its Explorer login from the environment, contacts Explorer over HTTPS only, and replaces both generated files on every run.

## Why

On 2026-12-05 the operator chose a sync over a source that is read at every config load.
A sync keeps every `nw` command working without Explorer and without a valid login, and it needed no change to the config loader.

## Considered options

- **A live inventory source queried at config load.** Rejected: every command, including shell completion, would depend on Explorer.
- **Calling `nwosctl`.** Rejected: an external program that is not part of a release yet.

## Consequences

The inventory is as old as the last run.
The generated files must not be edited.
