# Interactive Credentials Feature

## Overview

Use `--interactive-auth`, or the short `-i`, when you want `nw` to ask for the username and password instead of reading them from files or environment variables. `nw run`, `nw intent run` and `nw test run` take it.

## How It Works

Networka prompts once for a username and a password and uses them for every device of the invocation. They take precedence over all other sources; see the [credential resolution order](environment-variables.md#credential-resolution-order). To store credentials instead, set [environment variables](environment-variables.md).

With `--output-mode raw` the prompts appear without the surrounding messages.

## Examples

```console
$ nw run sw-acc1,sw-acc2 '/system/clock/print' -i
Interactive authentication mode enabled
Enter username for devices [admin]: opsuser
Enter password for devices:
OK Will use username: opsuser
Executing command on targets 'sw-acc1,sw-acc2' (2 devices)
...
```

The password is not echoed. Press Enter at the username prompt to use `admin`.

Press `Ctrl+C` at a prompt to stop before Networka connects to any device. `Ctrl+C` or end of input at the username or password prompt prints `Aborted.`; `nw intent run` and `nw test run` then exit 2, which is not a verdict, and other commands exit 1.
