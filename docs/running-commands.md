# Running commands

Run one command or a named sequence on a device, a group or a list of both. The examples use the devices `device1` and `router1` and groups from your [inventory](configuration.md). To run without an inventory, use an [IP address](ip-address-support.md).

## Inspect targets

```bash
# Device info
nw info device1
# Group info
nw info access_switches
# Sequence info
nw info system_info --device router1
```

`nw info` opens no session. For a device it prints a table with the address, the platform, the groups and the source of the credentials, and it stops with an error when no source gives a username or password. For a sequence it lists the commands that would run.

## Run commands

```bash
# Single command on a device
nw run device1 "/system/resource/print"

# Run on a group
nw run access_switches "show version"

# Multiple targets
nw run device1,access_switches "/system/identity/print"
```

Expected output for one device, with the reply left out:

```text
Executing command on device device1
Command: /system/resource/print

Device: device1
OK [device1] Success
...
Run Summary
  Target: device1
  Type: Command
  Operation: /system/resource/print
  Status: Success
```

## Run sequences

```bash
# Predefined sequence on a device
nw run device1 health_check

# On a group
nw run core_switches security_audit
```

`nw list sequences` shows the names you can use. Expected output, with the replies left out:

```text
Executing sequence 'health_check' on device device1

Device: device1
OK [device1] Success
[device1] Commands executed: 4

Command 1: /system/resource/print
...
Run Summary
  Target: device1
  Type: Sequence
  Operation: health_check
  Status: Success
```

## Exit status

`nw run` exits with code 0 when the command or sequence succeeded on every target device. It exits with code 1 when it failed on at least one device. This applies to a single device, a group and a device list. A group run prints the summary for all devices before it exits.

A command fails when Networka cannot connect, the login is rejected or the device rejects the command. A sequence stops on a device at its first failed command.

On RouterOS, Networka recognizes a rejected command by its message, because RouterOS prints it like any other output. It knows the messages of the RouterOS console, such as:

| Rejected because of | Example message |
| --- | --- |
| The command itself | `bad command name prnt (line 1 column 13)` |
| The value of an argument | `value of mtu out of range (0..65536)` |
| A missing item | `no such item` |
| Missing permissions | `not enough permissions (9)` |
| Another part of RouterOS | `failure: already have such address` |
| A script or import | `Script Error: ...` or `Cannot open import file, file does not exist` |

The message counts as the whole last line of the reply, and `failure:` and `Script Error:` also at its start. The last line also finds an import that stops partway and a failure after earlier output, such as `:put before; /ip/address/remove 99`.

The error includes the reply the device printed before the rejection. See [Output modes](output-modes.md) for where `nw run` prints errors.

The text has two limits:

- A script that stops with `:error "text"` prints only its own text, so `nw run` exits with 0. Start the text with `failure:` and keep it on one line to make the command fail, as in `:error "failure: no uplink"`.
- Output whose last line reads like a rejection exits with 1, such as `:put "failure: only text"` or a script that handles an error and prints it. Add your own words to the line, as in `:put "handled: $e"`.

## Upload and download

```bash
# Upload a file to a device
nw upload device1 firmware.npk

# Download a file from a device
nw download device1 config.backup ./config.backup
```

## Results and formatting

```bash
# Save results for a single run
nw run device1 system_info --store-results

# Override the target directory for this run (format comes from config)
nw run device1 system_info --store-results --results-dir ./maintenance

# Print plain text for scripts
nw run device1 system_info --output-mode raw
```

Notes:

- The results directory defaults to the value in `general.results_dir`; override per run with `--results-dir`.
- Choose the serialization format via `general.results_format` in `config.yml` (txt/json/yaml).

## Next steps

- [CLI reference](reference/cli.md)
- [Save output and compare with saved output](results.md)
- [Choose an output mode](output-modes.md)
- [Back up device configuration](backups.md)
