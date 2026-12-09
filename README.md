<div align="center">
  <img src="https://narrowin.github.io/networka/assets/images/networka_readme.png" alt="Networka logo" width="280"/>
  <h3>Run commands across network devices</h3>
  <p>
    <a href="https://narrowin.github.io/networka/getting-started/">Get started</a> ·
    <a href="https://narrowin.github.io/networka/">Documentation</a> ·
    <a href="https://narrowin.github.io/networka/reference/cli/">CLI reference</a> ·
    <a href="https://github.com/narrowin/networka/blob/main/CHANGELOG.md">Changelog</a>
  </p>
  <p>
    <a href="https://pypi.org/project/networka/"><img src="https://img.shields.io/pypi/v/networka.svg" alt="PyPI version"/></a>
    <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/python-3.15%2B-blue.svg" alt="Python 3.15+"/></a>
    <a href="https://www.apache.org/licenses/LICENSE-2.0"><img src="https://img.shields.io/badge/License-Apache_2.0-blue.svg" alt="License: Apache-2.0"/></a>
    <a href="https://narrowin.github.io/networka/"><img src="https://img.shields.io/github/actions/workflow/status/narrowin/networka/docs.yml?label=docs" alt="Docs"/></a>
    <a href="https://github.com/narrowin/networka"><img src="https://img.shields.io/github/stars/narrowin/networka.svg" alt="GitHub stars"/></a>
  </p>
</div>

Networka is a lightweight CLI and Python library for network engineers. Run
one command or a named sequence on a device or a whole group over SSH, save
the output, and later compare a device with that saved output.

Use Networka for on-demand troubleshooting and before-and-after checks. Pair it
with continuous monitoring for alerting, telemetry, and ongoing checks.

## Install

```bash
uv tool install --python 3.15 networka
```

Networka needs Python 3.15, and [uv](https://docs.astral.sh/uv/) downloads it
when it is missing. Networka runs on Linux (x86-64 and arm64) and on macOS with
Apple Silicon. To try it without installing:

```bash
uvx --python 3.15 --from networka nw platforms list
```

## First run

You need no inventory for a first run. Name the address and the platform, and
enter the device's credentials when prompted. Replace the example address with
a RouterOS device you can reach.

```bash
nw run 192.0.2.10 "/system/identity/print" --platform mikrotik_routeros --interactive-auth
```

A sequence is a named list of commands, chosen by the device's platform.
Inspect a packaged sequence, then run it.

```bash
nw info system_info --platform mikrotik_routeros
```

The output, trimmed:

```text
┃ Property      ┃ Value                                                                ┃
│ Description   │ Complete system information gathering                                │
│ Origin        │ builtin                                                              │
│ Command Count │ 5                                                                    │
│ Platform      │ mikrotik_routeros                                                    │
│ Command 1     │ /system/identity/print                                               │
│ Command 2     │ /system/resource/print                                               │
│ Command 3     │ /system/routerboard/print                                            │
│ Command 4     │ /system/clock/print                                                  │
│ Command 5     │ /system/package/print                                                │
```

```bash
nw run 192.0.2.10 system_info --platform mikrotik_routeros --interactive-auth
```

For another platform, change `--platform` and the command, for example
`--platform cisco_iosxe` with `"show version"`. For recurring work,
`nw config init` creates a configuration directory, and you then target
devices and groups by name. [Getting started](https://narrowin.github.io/networka/getting-started/)
walks through both.

## What you can do

- **Run a command or a sequence on devices and groups**:
  `nw run access_switches "show version"`.
  [Running commands](https://narrowin.github.io/networka/running-commands/)
- **Save the output and compare it later**: `nw run router1 system_info --store-results`,
  then `nw diff` against the saved output or another device.
  [Results](https://narrowin.github.io/networka/results/)
- **Back up configuration**: `nw backup config office_switches`.
  [Backups](https://narrowin.github.io/networka/backups/)
- **Reuse the inventory you have**: `nw sync ssh-config` builds devices from
  your [SSH config](https://narrowin.github.io/networka/ssh-config-sync/), and
  Networka reads a [Nornir SimpleInventory](https://narrowin.github.io/networka/nornir-inventory/),
  including the one containerlab writes.
- **Open interactive SSH panes**: `nw cli office_switches` opens one pane per
  device in [tmux](https://narrowin.github.io/networka/tmux-ssh/).
- **Upgrade in stages**: `nw firmware stage` uploads and verifies the packages
  for a group, and `nw firmware apply` reboots the group and checks each
  device afterwards, for [RouterOS](https://narrowin.github.io/networka/routeros-upgrade/)
  and [Cumulus Linux](https://narrowin.github.io/networka/cumulus-upgrade/).
- **Check device state and test labs**: `nw intent` checks that devices are in
  the planned state, and `nw test` measures traffic in containerlab labs while
  the network changes.
  [Lab tests and state checks](https://narrowin.github.io/networka/lab-tests/)
- **Use it from Python**: `NetworkaClient` runs commands, transfers files,
  backs up and diffs.
  [Library](https://narrowin.github.io/networka/library/)

## Platforms

`nw platforms list` shows the platforms of your installed version.

| Platform | Status | Config backup | Staged firmware |
|---|---|---|---|
| `mikrotik_routeros` | Implemented | ✓ | ✓ |
| `cisco_ios` | Implemented | ✓ | — |
| `cisco_iosxe` | Implemented | ✓ | — |
| `arista_eos` | Sequences only | — | — |
| `cisco_nxos` | Sequences only | — | — |
| `juniper_junos` | Sequences only | — | — |
| `linux` | Experimental | — | ✓ |
| `cumulus_linux` | Experimental | — | ✓ |
| `cisco_iosxr` | Planned | — | — |
| `nokia_srlinux` | Planned | — | — |

A platform with the status Sequences only has packaged sequences and runs
commands, without backup or firmware operations. See
[platform compatibility](https://narrowin.github.io/networka/platform-compatibility/)
and [multi-vendor support](https://narrowin.github.io/networka/multi-vendor-support/).

## Networka, Ansible and Nornir

| | Networka | Ansible | Nornir |
|---|---|---|---|
| Primary interface | CLI commands | YAML playbooks | Python scripts |
| Time to first command | Seconds after install | After writing playbook + inventory | After writing Python script |
| Learning curve | Familiar CLI patterns | YAML, Jinja2, modules | Python programming |
| Best for | Daily operations, ad-hoc commands | Infrastructure-as-code, compliance | Custom automation frameworks |

Networka is built for network engineers who want to run commands now. Ansible
excels at declarative infrastructure-as-code. Nornir shines when you need full
Python programmability. Different tools, each great at what they do.

## Python library

```python
from network_toolkit import NetworkaClient, DeviceSession

client = NetworkaClient()

with DeviceSession("router1", client.config) as session:
    output = session.execute_command("show version")
    print(output)
```

The [library documentation](https://narrowin.github.io/networka/library/)
covers sessions, targets without an inventory, credentials and recipes.

## Community

- Report a bug or request a feature in [GitHub Issues](https://github.com/narrowin/networka/issues).
- Read [CONTRIBUTING.md](https://github.com/narrowin/networka/blob/main/CONTRIBUTING.md)
  before you open a pull request, and [SECURITY.md](https://github.com/narrowin/networka/blob/main/SECURITY.md)
  to report a vulnerability.
- If Networka saves you time, a [star on GitHub](https://github.com/narrowin/networka)
  helps other network engineers find it.

## License

Apache License 2.0: free for commercial and personal use, with no paid tiers.
Networka is maintained by [narrowin](https://narrowin.ch/en/about.html); see
[GOVERNANCE.md](https://github.com/narrowin/networka/blob/main/GOVERNANCE.md).

Networka builds on [Scrapli](https://github.com/carlmontanari/scrapli),
[Typer](https://github.com/fastapi/typer), [Pydantic](https://github.com/pydantic/pydantic)
and [Rich](https://github.com/Textualize/rich).
