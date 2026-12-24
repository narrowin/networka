# Arista EOS

Supported identifiers: `arista_eos`

Networka runs commands and packaged sequences on EOS through the packaged
Scrapli definition. EOS has no platform operations in Networka, so
`nw firmware` and `nw backup config` refuse it.
Inspect the active definition and the sequences with
`nw platforms info arista_eos`.

## Quickstart

```bash
nw run --platform arista_eos 198.51.100.30 "show version" --interactive-auth
nw run eos1 "show version"
```

The first command needs no inventory and prompts for the login. The second uses the
device `eos1` from your [inventory](../../configuration.md) and its
[credentials](../../environment-variables.md).

## Packaged sequences

- `system_info`: `show version`, `show inventory`, `show clock`,
  `show environment`, `show processes top once`
- `health_check`: `show processes top once`, `show memory`, `show clock`,
  `show interfaces status`, `show logging last 10`
- `interface_status`: `show interfaces status`, `show interfaces counters`,
  `show interfaces description`, `show interfaces transceiver details`
- `routing_info`: `show ip route`, `show ip ospf neighbor`,
  `show ip bgp summary`, `show bfd neighbors`
- `security_audit`: `show running-config section username`, `show aaa`,
  `show ip access-lists`, `show logging`
- `backup_config`: `show running-config`, `show startup-config`,
  `show version`

```bash
nw run eos1 health_check
nw info health_check --platform arista_eos
```

Add your own EOS sequences under `sequences/arista_eos/` in your
configuration directory; see the
[user sequence examples](../../examples/user_sequences/README.md).

## Backups

To keep the configuration, run the `backup_config` sequence and store its
output in the results directory:

```bash
nw run eos1 backup_config --store-results
```

The command prints the directory of the saved files as `Results directory`.
See [results](../../results.md).
