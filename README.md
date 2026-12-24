<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://narrowin.github.io/networka/assets/images/networka_readme_dark.png"/>
    <img src="https://narrowin.github.io/networka/assets/images/networka_readme.png" alt="Networka logo" width="260"/>
  </picture>
  <h3>Network automation CLI</h3>
  <p>
    The <code>Eierlegende Wollmilchsau</code> of network operations — optimized
    for your daily workflows.
  </p>
  <p>
    Run commands on every device, check the state you intended, test a change
    in a lab, and upgrade a whole group with checks before and after the
    reboot. One CLI, over SSH.
  </p>
  <p>
    <strong><a href="https://narrowin.github.io/networka/routeros-upgrade/#watch">▶ Watch the two-device RouterOS pilot in a 46-device rollout (1:19)</a></strong>
  </p>
  <p>
    <a href="https://narrowin.github.io/networka/getting-started/">Get started</a> ·
    <a href="https://narrowin.github.io/networka/">Documentation</a> ·
    <a href="https://narrowin.github.io/networka/reference/cli/">CLI reference</a> ·
    <a href="https://github.com/narrowin/networka/blob/main/CHANGELOG.md">Changelog</a>
  </p>
  <p>
    <a href="https://pypi.org/project/networka/"><img src="https://img.shields.io/pypi/v/networka.svg" alt="PyPI version"/></a>
    <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/python-3.12%2B-blue.svg" alt="Python 3.12+"/></a>
    <a href="https://www.apache.org/licenses/LICENSE-2.0"><img src="https://img.shields.io/badge/License-Apache_2.0-blue.svg" alt="License: Apache-2.0"/></a>
    <a href="https://narrowin.github.io/networka/"><img src="https://img.shields.io/github/actions/workflow/status/narrowin/networka/docs.yml?label=docs" alt="Docs"/></a>
    <a href="https://github.com/narrowin/networka"><img src="https://img.shields.io/github/stars/narrowin/networka.svg" alt="GitHub stars"/></a>
  </p>
</div>

Did every port come back after the reboot? In a separate RouterOS lab run,
Networka reported FAIL on `switch2` and named `ether3`. Its status had changed
from `link-ok` to `no-link`.

Networka at work on a MikroTik MLAG pair in a containerlab lab: one command
on both switches, eight intent items, and the same verdict again from the saved
evidence, without the switches.

<img src="https://narrowin.github.io/networka/assets/gifs/networka-demo.gif" alt="Terminal recording: nw run on a group of two switches, nw intent run with eight passing intent items, and nw intent replay of the saved evidence" width="880"/>

## _The Networka Monologue_

_“People ask the question…_ <br>
**what’s a Networka?** <br>

And I tell 'em — <br>
it's **not** about cables, configs, and pings. <br>
_Oh no._ <br>
There’s more to it than that, my friend. <br>

We all like a bit of the good life — <br>
some the uptime, some the security, <br>
others the automation, the visibility, or the compliance. <br>

But a **Networka**, oh, they're different. <br>
Why? <br>
Because a real **Networka** wants the f\*ing lot.”<br><br>
(inspired by: [RockNRolla](https://www.youtube.com/watch?v=s4YLBqMJYOo))

## Install

```bash
uv tool install networka
```

Networka runs on Python 3.12 or later, on Linux and on macOS with Apple
Silicon. [uv](https://docs.astral.sh/uv/) downloads a Python when the machine
has none.

## Run a command

No inventory and no files. Give the address and the platform, and enter the
credentials when prompted. If this machine has never connected to the device,
run `ssh admin@192.0.2.10` once first and accept its host key.

```bash
nw run 192.0.2.10 "/system/identity/print" --platform mikrotik_routeros --interactive-auth
```

With an inventory, the same runs on a whole group, and a named sequence runs
several commands at once.

```bash
nw run access_switches "show version"
nw run access_switches system_info --store-results
```

[Getting started](https://narrowin.github.io/networka/getting-started/) shows
how to add an inventory and credentials; `nw sync ssh-config` builds an
inventory from your SSH config.

## Check the state you planned

List the checks available for `switch1` in your inventory.

```bash
nw intent checks --device switch1
```

Save the state you expect as `intent.yaml`.

```yaml
- name: MLAG peer up
  device: switch1
  check: mlag
  params: {bridge: bridge}
  expected: {connected: true}
- name: RSTP enabled
  device: switch1
  check: stp_mode
  params: {bridge: bridge}
  expected: rstp
```

```bash
nw intent check intent.yaml
nw intent run intent.yaml --save saved
nw intent replay saved
```

`check` validates the file against your inventory without connecting. `run`
reads the devices, judges every item and saves what the devices returned.
`replay` judges that saved evidence again, without the devices, and exits 2 if
the results differ from the saved ones.

- Every item is `pass`, `fail` or `error`. A check that could not read the
  state is `error`, never `pass`.
- The installed platform determines which checks are available. Networka
  supports intent on MikroTik RouterOS, Linux, Cumulus Linux and Cisco IOS XE.
  It uses structured replies where available and reads Cisco IOS XE CLI text
  through TextFSM templates.

[Write and migrate intent](https://narrowin.github.io/networka/schema-driven-intent/) · [Checks by platform](https://narrowin.github.io/networka/intent-checks/)

## Upgrade a group

```bash
nw firmware stage upgrade_group packages.json upgrade.json
nw firmware apply upgrade.json --intent recovery.yml \
  --lead 120 --max-clock-skew 5 --recovery-deadline 600
```

- **Before the reboot** it verifies every staged file against its SHA-256,
  compares the device clocks and reads the state of every port.
- **Scheduled reboot** on every switch at the same target time. Each switch
  triggers its own reboot, even if its management path goes through another
  switch in the group.
- **After the reboot** every device must run the planned release, and every
  port must be as it was: status, rate, duplex, SFP module. Then your own
  intent file runs.
- **RouterBOOT** can also be upgraded on physical MikroTik devices. Networka
  verifies the running RouterBOOT version after a second reboot where needed.
- **A record** keeps the plan, every reading and every verdict.

[Watch two CHR devices upgrade from RouterOS 7.24.7 to 7.25.2 (1:19, captioned)](https://narrowin.github.io/networka/routeros-upgrade/#watch).

The guides for [RouterOS](https://narrowin.github.io/networka/routeros-upgrade/)
and [Cumulus Linux](https://narrowin.github.io/networka/cumulus-upgrade/) list
the prerequisites and show how to write the plan, `packages.json` here.

## Try the change in a lab first

`nw test` runs against a containerlab lab: it takes cables down, reboots
switches, and measures with pings every 100 ms how long traffic stops.
[Lab tests](https://narrowin.github.io/networka/lab-tests/)

See it at work in the
[MikroTik MLAG test suite](https://github.com/narrowin/mikrotik-mlag-testsuite),
which measures how long traffic stops when a switch or a link of an MLAG pair
fails, on RouterOS itself, release by release.

## Also included

- `nw diff` compares a device with its saved output or with another device.
  [Results](https://narrowin.github.io/networka/results/)
- `nw backup config office_switches` backs up a group.
  [Backups](https://narrowin.github.io/networka/backups/)
- `nw cli office_switches` opens one SSH pane per device in tmux.
  [tmux](https://narrowin.github.io/networka/tmux-ssh/)
- It reads a [Nornir SimpleInventory](https://narrowin.github.io/networka/nornir-inventory/),
  including the one containerlab writes.
- A [Python library](https://narrowin.github.io/networka/library/):
  `from network_toolkit import NetworkaClient`.

## Platforms

- **Checks and staged upgrades:** MikroTik RouterOS; Linux and Cumulus Linux
  are experimental.
- **Checks without staged upgrades:** Cisco IOS XE.
- **Commands, sequences and backup:** MikroTik RouterOS, Cisco IOS and IOS XE.
- **Commands and sequences:** Arista EOS, Cisco NX-OS, Juniper Junos.

`nw platforms list` shows the platforms of your installed version.
[Platform compatibility](https://narrowin.github.io/networka/platform-compatibility/)

## Networka, Ansible and Nornir

Ansible is for declarative infrastructure-as-code, and Nornir is for writing
your own automation in Python. Networka is for the engineer at the terminal
during a change: no playbook and no Python file to write first.

## Community

- Report a bug or request a feature in [GitHub Issues](https://github.com/narrowin/networka/issues).
- Read [CONTRIBUTING.md](https://github.com/narrowin/networka/blob/main/CONTRIBUTING.md)
  before a pull request and [SECURITY.md](https://github.com/narrowin/networka/blob/main/SECURITY.md)
  to report a vulnerability.
- If Networka saves you time, a [star on GitHub](https://github.com/narrowin/networka)
  helps other network engineers find it.

Apache License 2.0, free, no paid tiers. Maintained by
[narrowin](https://narrowin.ch/en/about.html)
([governance](https://github.com/narrowin/networka/blob/main/GOVERNANCE.md)).
Built on [Scrapli](https://github.com/carlmontanari/scrapli),
[Typer](https://github.com/fastapi/typer), [Pydantic](https://github.com/pydantic/pydantic)
and [Rich](https://github.com/Textualize/rich).
