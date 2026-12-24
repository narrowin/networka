# Juniper JunOS

Supported identifiers: `juniper_junos`

Networka runs commands and packaged sequences on JunOS through the packaged
Scrapli definition. JunOS has no platform operations in Networka, so
`nw firmware` and `nw backup config` refuse it.
Inspect the active definition and the sequences with
`nw platforms info juniper_junos`.

## Quickstart

```bash
nw run --platform juniper_junos 203.0.113.10 "show system information" --interactive-auth
nw run router1 "show system information"
```

The first command needs no inventory and prompts for the login. The second uses the
device `router1` from your [inventory](../../configuration.md) and its
[credentials](../../environment-variables.md).

## Packaged sequences

- `system_info`: `show version`, `show chassis hardware`, `show system uptime`,
  `show system alarms`
- `health_check`: `show chassis routing-engine`, `show system alarms`,
  `show system uptime`, `show interfaces terse`, `show log messages | last 10`
- `interface_status`: `show interfaces terse`, `show interfaces statistics`,
  `show interfaces descriptions`, `show chassis hardware`
- `routing_info`: `show route`, `show ospf neighbor`, `show bgp summary`,
  `show route protocol`
- `security_audit`: `show configuration system login`,
  `show configuration system services`, `show firewall`,
  `show log messages | match security`
- `backup_config`: `show configuration`, `show version`, `show system uptime`

```bash
nw run router1 health_check
nw info health_check --platform juniper_junos
```

Add your own JunOS sequences under `sequences/juniper_junos/` in your
configuration directory; see the
[user sequence examples](../../examples/user_sequences/README.md).

## Backups

To keep the configuration, run the `backup_config` sequence and store its
output in the results directory:

```bash
nw run router1 backup_config --store-results
```

The command prints the directory of the saved files as `Results directory`.
See [results](../../results.md).
