# A renamed term keeps no alias

When the glossary settles a word, every flag, YAML key, result field and identifier that used another word for it is renamed, and the old name is removed, not kept as an alias.
The rename of 2026-11-27 did this for the lab tests, for example `wait_healthy_s` to `recovery_deadline_s` and `--baseline` to `--saved-output`.

## Why

The operator asked for one word everywhere.
An alias keeps the old word alive in lab files, saved results and agent output, and readers then meet two names for one thing.

## Considered options

- **Accept the old names with a warning for some releases.** Rejected: Networka has few users, all in contact with the operator, and two accepted names double what every loader and every doc must cover.

## Consequences

A lab file or a saved run written with the old names needs the release that wrote it: runs saved before 0.5.2 replay only with their own release.
The names `network_toolkit`, `device_type`, `--vendor` and the inventory `host` address stay, because they are not the avoided sense.

## Amendment of 2026-12-09

`--vendor` keeps its name only on `nw platforms list`, where its value is a vendor name such as `mikrotik`.
On `nw info` and `nw list sequences` the value is a platform name such as `mikrotik_routeros`, so the option there is renamed `--platform` (`-p`, as on `nw run`), with no alias.
