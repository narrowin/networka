# Transport settings

Networka uses Scrapli 2 through the `scrapli==2026.11.12` distribution. This lets the resolver replace the legacy `scrapli` distribution in the same environment. Use a fresh environment if an early preview installed the separate `scrapli2` distribution.

Networka connects through Scrapli only
([ADR 0017](adr/0017-networka-uses-scrapli-2-and-takes-the-platform-from-the-inventory-without-autodetection.md)).
Set the connection backend with `general.transport` or a device's
`overrides.transport`.

The inventory's `device_type` or the IP target's `--platform` supplies the
connection definition. Scrapli selects a named definition from its packaged
catalog or the active override directory. The generic `default` definition
handles shell prompts for the existing `linux` and `generic` aliases.
Use [platform inspection](platform-compatibility.md#inspect-connection-definitions-and-capabilities)
to see the exact names and sources.

| Backend | Configuration and behavior |
| --- | --- |
| `system` (default) | Uses the system OpenSSH executable. `ssh_config_file: true` reads its normal configuration. Set the flag to false to bypass it. |
| `ssh2` | Uses bundled libssh2. Set `ssh_config_file: false` and supply a directly reachable host. Strict mode checks the user's `~/.ssh/known_hosts`. |
| `telnet` | Uses native Telnet. Set the inventory port explicitly, normally 23. |
| Legacy `paramiko`, `asyncssh`, `asynctelnet` | Choose a supported backend for CLI sessions. |

OpenSSH-backed command sessions and SFTP transfers use the inventory's
`host` as the OpenSSH destination. This may be an SSH alias. Networka passes a
configured username or port to SSH. Omit them to use the OpenSSH configuration.
With no configured password, unattended sessions use public-key authentication
without prompting. Load encrypted keys into an agent for unattended use.
With a configured password, unattended sessions try the password first and
public keys after it. A device closes the session after a few failed attempts,
three on Cisco IOS by default and six on OpenSSH servers, so keys first would
use up those attempts when the agent holds several keys.

OpenSSH applies its configured host-key policy when
`general.ssh_strict_host_key_checking` is omitted. Set it to `true` to require
an already trusted key, or `false` to use permissive checking in a lab.
`general.ssh_known_hosts_file` selects a user known-hosts file when provided.
Explicitly disabling strict checking, including with
`--no-strict-host-key-checking`, skips the user and system known-hosts files.
Uploads and downloads on non-system command backends use direct Paramiko
SFTP. These transfers require a username and password.

`general.timeout` sets the session opening deadline. `general.command_timeout` sets the command deadline. Prompted operations can set their own deadline. An interrupted operation can already have reached the device. Check device state before repeating it.

Networka uses RouterOS plain-console login and a single carriage return to keep command replies aligned. The command adapter adds the RouterOS console suffix to the SSH username. Match the destination alias with `Host` for rules shared by commands and SFTP. RouterOS 7.20.6 and 7.25.2 and Cisco IOL 17.18.02 were qualified in disposable labs. Cisco IOS and IOS-XE accept a separate enable secret from `NW_ENABLE_PASSWORD_<DEVICE>` or `NW_ENABLE_PASSWORD_DEFAULT`. The device-specific value takes precedence. Device names use the same uppercase form as `NW_PASSWORD_<DEVICE>`. [Release qualification](development/networka-release-qualification.md)
