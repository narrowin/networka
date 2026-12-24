# IP address support

Use an IP address to run commands before adding a device to inventory. A raw IP
needs a platform even if the same address appears in inventory. To use the
platform and other settings from inventory, target the configured device name.

## Run a command without configuration

For a RouterOS device, replace the example address with your device's address.
The interactive prompt supplies its access details.

```bash
nw run 192.0.2.10 "/system/identity/print" --platform mikrotik_routeros --interactive-auth
```

You can also inspect and run a packaged sequence.

```bash
nw info system_info --platform mikrotik_routeros
nw run 192.0.2.10 system_info --platform mikrotik_routeros --interactive-auth
```

The first command shows the selected commands and their source. The second
runs them on the device and ends with a summary that says `Status: Success`.

A target made up entirely of IP addresses needs no
configuration directory: the prompt supplies the access details, or
`NW_USER_DEFAULT` and `NW_PASSWORD_DEFAULT` do when you leave out
`--interactive-auth`. When a configuration directory exists, `nw run` reads
its settings, unless you pass `--interactive-auth`.

```bash
export NW_USER_DEFAULT=admin NW_PASSWORD_DEFAULT='...'
nw run 192.0.2.10 system_info --platform mikrotik_routeros
```

## Choose a platform

Use `nw platforms list` for the active Scrapli definition names and
`nw platforms info mikrotik_routeros` for the source, sequences, and available
platform operations. Installed definitions describe how to communicate with a
platform. Device qualification depends on the model, OS version, and operation.

Supply the network OS with `--platform`; Networka does not detect it. The names
`linux` and `generic` select Scrapli's generic `default` definition for shell
prompts. Use the actual platform name when you need its prompts or sequences.

## Multiple targets and connection options

A comma-separated list of raw IPs uses the same platform for every address.

```bash
nw run 192.0.2.10,192.0.2.11 system_info --platform mikrotik_routeros --interactive-auth
```

Do not mix addresses and names in one command: every target in the list must be
an IP address. Named devices and groups can share a command and use their
configured `device_type`.

Supply credentials through your configuration or
[environment variables](environment-variables.md), or prompt with
`--interactive-auth`. Add `--port 2222` for a non-default port. The
[transport guide](transport.md) explains SSH backend and host-key settings.

For interactive SSH panes, `nw cli` uses OpenSSH. Unlike `nw run`, it needs a
configuration directory even for an IP address.
For example, `nw cli 192.0.2.10 --platform mikrotik_routeros --auth interactive`.
See [tmux CLI sessions](tmux-ssh.md).

## Inspect and troubleshoot

If an IP target cannot resolve its platform, use `nw platforms list` and pass
an available name with `--platform`. If the definition directory is an
override, only definitions in that directory are available by name.

For Python usage, see [ad hoc targets](library/adhoc-targets.md).
