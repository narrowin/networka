# Using nw from another repository

This page is for a **lab repository** or any other repository that runs `nw`.
Call the installed `nw` command. Do not read Networka's source to learn it, wrap it in scripts or import private functions; `nw <command> --help` and the [CLI reference](reference/cli.md) describe every command.

## Install from `main`

On an operator's machine, install `nw` as a uv tool from the `main` branch:

```bash
uv tool install --reinstall --python 3.15 git+https://github.com/narrowin/networka@main
```

Run the same command again to move to the newest `main`.
`nw --version` names the commit of a Git install, for example `Networka (nw) version 0.5.2 (commit 2f2e9402a228)`.

## Pin in a lab repository

A lab repository pins Networka to `main` in its `pyproject.toml`, and `uv.lock` fixes the commit ([ADR 0025](adr/0025-a-lab-repository-pins-networka-to-main-and-its-lock-file-fixes-the-commit.md)):

```toml
[project]
dependencies = ["networka"]

[tool.uv.sources]
networka = { git = "https://github.com/narrowin/networka", branch = "main" }
```

```bash
uv sync --locked
uv run --locked nw --version
```

To move to the newest `main`, run `uv lock --upgrade-package networka`, run the lab's tests, and commit `uv.lock`.

## Where the inventory is

`nw` takes its **devices** and **groups** from the first configuration directory it finds:

1. the `--config` option of the command;
2. the directory in `NW_CONFIG_DIR`;
3. a `config/` directory in the current directory or one of its parents;
4. the default directory, `~/.config/networka` on Linux and `~/Library/Application Support/networka` on macOS.

A containerlab inventory in the current directory or in a `clab-*` directory below it is added on its own, and `--inventory <path>` adds another one.
`nw list devices` and `nw list groups` show what was loaded.
See [configuration](configuration.md), [Nornir & Containerlab inventory](nornir-inventory.md) and [Explorer inventory](explorer-inventory.md).

## Common commands

| Task | Command |
|---|---|
| Show the loaded inventory | `nw list devices`, `nw list groups` |
| Run a command or a sequence | `nw run <device-or-group> "<command or sequence>"` |
| Check device state against an intent file | `nw intent run <file> --save <dir>` ([intent](intent.md)) |
| Run lab tests | `sudo nw test run <tests>... --lab clab-<name> --save <dir>` ([lab tests](lab-tests.md)) |
| Judge a saved run again | `nw test replay <dir>`, `nw intent replay <dir>` |
| Upgrade RouterOS | `nw firmware stage`, then `nw firmware apply` ([RouterOS upgrade](routeros-upgrade.md)) |
| Copy devices from Explorer | `nw sync explorer` ([Explorer inventory](explorer-inventory.md)) |

Exit status 0 is PASS, 1 is FAIL and 2 is ERROR for `nw intent` and `nw test`.
EOF
