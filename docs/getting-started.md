# Installation

Networka requires Python 3.12 or later. Use Linux x86-64 or ARM64, or Apple
Silicon macOS. See [platform compatibility](platform-compatibility.md).

Install the published release with [uv](https://docs.astral.sh/uv/), which
downloads a Python when the machine has none.

```bash
uv tool install networka
nw --version
```

If `nw --version` prints 0.3.0, the default Python of the machine is 3.11, and
uv installed the last release that ran on it. Install again with a newer
Python:

```bash
uv tool install --python 3.12 networka
```

These pages describe the `main` branch, which can be ahead of the published
release; the [changelog](https://github.com/narrowin/networka/blob/main/CHANGELOG.md)
lists what is unreleased. To follow the pages exactly, install from a
checkout of the repository instead.

```bash
uv tool install .
```

To use the project environment of the checkout, run `uv sync --locked` and
prefix the examples with `uv run --locked`.

## Run your first sequence

Inspect the active definitions and the packaged RouterOS sequence.

```bash
nw platforms list
nw info system_info --platform mikrotik_routeros
```

If this machine has never connected to the device, log in once with OpenSSH
and accept its host key. Networka refuses a key OpenSSH does not know and
reports `host key verification failed`.

```bash
ssh admin@192.0.2.10
```

Replace the example IP with a RouterOS device you can access. Enter the
username and password when prompted.

```bash
nw run 192.0.2.10 system_info --platform mikrotik_routeros --interactive-auth
```

The inspection shows the commands and source. The run prints the reply to each
command and ends with a summary.

```text
Run Summary
  Target: ip_192_0_2_10
  Type: Sequence
  Operation: system_info
  Status: Success
```

Learn more about [IP targets](ip-address-support.md) and [stored results](results.md).

## Add inventory for recurring work

Create a configuration directory to reuse named devices or groups.

```bash
nw config init
```

The command asks which extras to install and prints the directory it created:
`~/.config/networka` on Linux, `~/Library/Application Support/networka` on
macOS. In that directory, add the device under `devices/`, in a file such as
`devices/router1.yml`.

```yaml
devices:
  router1:
    host: 192.0.2.10
    device_type: mikrotik_routeros
```

Then run the sequence by name. The inventory supplies the platform.

```bash
nw run router1 system_info --interactive-auth
```

To run without the prompt, replace the example `NW_USER_DEFAULT` and
`NW_PASSWORD_DEFAULT` in the `.env` file of the same directory.

See [configuration](configuration.md) for file locations and inventory sources
and [environment variables](environment-variables.md) for credentials per
device or group.

## Next steps

- [Run commands and sequences](running-commands.md)
- [Save results and compare with saved output](results.md)
- [Open interactive SSH panes with tmux](tmux-ssh.md)
- [Troubleshoot installation or connections](troubleshooting.md)
