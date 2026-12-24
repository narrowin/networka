---
template: home.html
title: Networka
---

## Quick start {#quick-start}

Install Networka with [uv](https://docs.astral.sh/uv/), which downloads a
Python when the machine has none.

```bash
uv tool install networka
```

Inspect a packaged RouterOS sequence.

```bash
nw info system_info --platform mikrotik_routeros
```

Replace the example IP with your RouterOS device and enter its credentials
when prompted. If this machine has never connected to the device, run
`ssh admin@192.0.2.10` once first and accept its host key.

```bash
nw run 192.0.2.10 system_info --platform mikrotik_routeros --interactive-auth
```

On a MikroTik MLAG pair in a containerlab lab: one command on both switches,
eight intent items, and the same verdict again from the saved evidence.

![Terminal recording: nw run on a group of two switches, nw intent run with eight passing intent items, and nw intent replay of the saved evidence](assets/gifs/networka-demo.gif)

[Getting started](getting-started.md) continues with an inventory. See also how to [run a reusable sequence](running-commands.md),
[save the output](results.md), [compare it with saved output](reference/cli.md#nw-diff),
and [check intended operating state](intent.md).

## Key features

- [Commands and sequences](running-commands.md) on MikroTik, Cisco, Arista, Juniper and [other platforms](platform-compatibility.md).
- [Inventory](configuration.md) in YAML or CSV, with tags and groups.
- The `nornir-simple-inventory.yml` that containerlab generates [works as an inventory](nornir-inventory.md).
- [Lab tests and state checks](lab-tests.md) check device state and measure traffic through cable changes, reboots and faults, in containerlab labs, with replay of the saved evidence.
- [Sequences](multi-vendor-support.md) selected by the device's platform, and [configuration backups](backups.md).
- [Output modes](output-modes.md) for terminals, scripts and JSON.

## Networka vs the alternatives

| | Networka | Ansible | Nornir |
|---|---|---|---|
| Primary interface | CLI commands | YAML playbooks | Python scripts |
| Time to first command | Seconds after install | After writing playbook + inventory | After writing Python script |
| What you need to know | Shell commands | YAML, Jinja2, modules | Python programming |
| Execution | All devices of a group in parallel | Batches of hosts, 5 by default (`forks`) | Depends on the runner |
| Best for | Daily operations, ad-hoc commands | Infrastructure-as-code, compliance | Custom automation frameworks |

Networka is for the engineer at the terminal during a change. Ansible is for declarative infrastructure-as-code. Nornir is for writing your own automation in Python.

## Project Model

- **License**: Apache 2.0 - unrestricted use
- **Cost**: Free, no paid features.
- **Development**: Open source, accepting contributions
- **Support**: Community via GitHub issues
- **Maintenance**: [narrowin](https://narrowin.ch/en/about.html) engineering team and community contributors

## Installation

Python 3.12 or later is required. The [installation guide](getting-started.md#installation) covers the supported operating systems and the first run.
