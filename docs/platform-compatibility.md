# Platform compatibility

Check here whether Networka runs on your machine, and how to find out what it supports on your devices.

Networka on `main` installs `scrapli==2026.12.26` (Scrapli 2.0.5). Its wheels include libscrapli 0.0.10. See the [RouterOS checks and known limitations](development/scrapli-2-0-5.md) before automating imports or restarts. The table lists the available wheels and the checks recorded across Networka releases.

| Your machine | Compatibility and verification |
| --- | --- |
| macOS arm64 | Upstream wheel available. The native CLI, commands, and literal confirmation were exercised on this system. |
| Linux x86-64 and arm64 | Upstream wheels exist for glibc and musl. Clean installation and CLI startup were exercised on both architectures. Cable and reboot tests were exercised on Linux arm64 in the Small MLAG lab. |
| Windows with WSL2 | Install as on Linux. Networka has not been tested on WSL2. |
| Native Windows and Intel macOS | No compatible upstream wheel for the current driver. |

The package requires Python 3.12 or later. Development and CI use Python 3.15, and the release checks also run on Python 3.12. Install OpenSSH to use the system transport and tmux for multi-pane sessions.

[Scrapli 2026.12.26 release files](https://pypi.org/project/scrapli/2026.12.26/#files) · [Transport selection](transport.md) · [Earlier release qualification](development/networka-release-qualification.md) · [Measured Small lab runs](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/main/docs/walkthrough-networka-tests.md)

## Inspect connection definitions and capabilities

Run these commands from a clean installation to browse the active Scrapli
catalog and inspect a specific platform.

```bash
nw platforms list
nw platforms info mikrotik_routeros
```

The list separates the operations registry from the active definition names.
The definition source is the packaged Scrapli catalog or the directory selected
by `SCRAPLI_DEFINITIONS_PATH`. An override replaces the packaged catalog for
lookup. Registry filters apply to the operations table.

Platform details show the definition and source selected by the platform name,
any connection alias, registered platform operations, and applicable sequence names
with their source. For a sequence's commands, run
`nw info <sequence> --platform <platform>`. The sequence view uses the same default
configuration discovery as the regular inspection commands. A configured sequence
can take precedence over a packaged sequence.

Device qualification depends on the hardware, OS version, and the operation
tested. A definition can be available for a platform with no registered vendor
operations or packaged sequences.
