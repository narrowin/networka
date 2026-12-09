---
template: home.html
title: Networka
---

## Quick start {#quick-start}

Install Networka with [uv](https://docs.astral.sh/uv/), which downloads
Python 3.15 when it is missing.

```bash
uv tool install --python 3.15 networka
```

Inspect a packaged RouterOS sequence.

```bash
nw info system_info --platform mikrotik_routeros
```

Replace the example IP with your RouterOS device and enter its credentials
when prompted.

```bash
nw run 192.0.2.10 system_info --platform mikrotik_routeros --interactive-auth
```

On a MikroTik MLAG pair in a containerlab lab: one command on both switches,
eight state checks, and the same verdict again from the saved evidence.

![Terminal recording: nw run on a group of two switches, nw intent run with eight passing state checks, and nw intent replay of the saved evidence](assets/gifs/networka-demo.gif)

See how to [run a reusable sequence](running-commands.md),
[save the output](results.md), [compare it with saved output](reference/cli.md#nw-diff),
and [check intended operating state](intent.md).

## Key features

- Multi-vendor automation (MikroTik, Cisco, Arista, Juniper, …)
- Flexible configuration (YAML/CSV), tags and groups
- Containerlab-friendly: consume generated `nornir-simple-inventory.yml` directly
- [Lab tests and state checks](lab-tests.md) check device state and measure traffic through cable changes, reboots and faults, in containerlab labs, with replay of the saved evidence.
- Vendor-aware sequences and backups
- Rich CLI output with selectable output modes
- Type-safe internals (mypy), clean CLI (Typer + Rich)

## Networka vs the alternatives

| | Networka | Ansible | Nornir |
|---|---|---|---|
| Primary interface | CLI commands | YAML playbooks | Python scripts |
| Time to first command | Seconds after install | After writing playbook + inventory | After writing Python script |
| Learning curve | Familiar CLI patterns | YAML, Jinja2, modules | Python programming |
| Execution | Concurrent by default | Sequential by default | Depends on implementation |
| Best for | Daily operations, ad-hoc commands | Infrastructure-as-code, compliance | Custom automation frameworks |

Networka is built for network engineers who want to run commands now. Ansible excels at declarative infrastructure-as-code. Nornir shines when you need full Python programmability. Different tools, each great at what they do.

## Project Model

- **License**: Apache 2.0 - unrestricted use
- **Cost**: Free, no paid features.
- **Development**: Open source, accepting contributions
- **Support**: Community via GitHub issues
- **Maintenance**: [narrowin](https://narrowin.ch/en/about.html) engineering team and community contributors

## Installation

Start with the [Installation Guide](getting-started.md#installation), then explore the User guide for config, environment variables, output modes, results, and more.

Python 3.15 or later is required.
