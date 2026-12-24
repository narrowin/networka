# tmux CLI sessions

To work on several devices by hand, open them side by side. `nw cli` opens one
interactive OpenSSH pane per selected device in tmux and sends what you type to
all of them. It uses the devices and groups in your
[configuration](configuration.md).

## Requirements

- Networka on a [compatible host](platform-compatibility.md).
- OpenSSH on your PATH.
- tmux on your PATH for panes. Without it, `nw cli` opens the sessions one
  after another.
- sshpass for `--auth password`, which stops without it. With the default
  `key-first` and a configured password, a missing sshpass only means that
  OpenSSH asks for the password in the pane.

## Usage

```bash
# One device
nw cli sw-acc1

# A group
nw cli office_switches

# Another layout
nw cli lab_devices --layout even-vertical

# Your own session and window name
nw cli core --session-name ops --window-name core-routers

# Type into one pane at a time
nw cli lab_devices --no-sync
```

## Synchronization Control

Synchronized typing is on by default: your keystrokes go to every pane. Start
with `--no-sync` to turn it off. To change it during a session:

1. Press Ctrl+b, then `:` to enter tmux command mode.
2. Type `set synchronize-panes off` or `set synchronize-panes on`.
3. Press Enter.

Networka adds no key binding or pane border for sync, and tmux shows no sign of
it by default. Turn sync off before a command that is meant for one device.

## Authentication modes

- `--auth key-first` is the default. OpenSSH tries public keys first and can
  fall back to a configured password when the SSH config allows it. With
  no configured password, OpenSSH uses keys only.
- `--auth key` requires public-key authentication. OpenSSH can prompt to unlock
  an encrypted key.
- `--auth password` uses password authentication and supplies a configured
  password through sshpass.
- `--auth interactive` lets OpenSSH choose authentication methods and prompt.

These modes apply to both tmux panes and sequential sessions.

## Layouts

Supported tmux layouts:

- tiled (default)
- even-horizontal
- even-vertical
- main-horizontal
- main-vertical

## Keyboard shortcuts

- **Ctrl+b, z:** Zoom/unzoom focused pane
- **Ctrl+b + Arrow keys:** Navigate between panes
- **Ctrl+b, d:** Detach from session
- **Click any pane:** Focus that pane
- **Ctrl+b, Space:** Cycle through layouts

Zoom leaves sync as it was. With sync on, keystrokes still go to every pane, so
turn sync off first to work on one device.

## Send a command to all panes

With sync on, type a command once and press Enter; every connected device runs
it. For example, `/system/identity/print` shows the name of each RouterOS
device in its pane. A command that changes or reboots a device also runs on all
of them.

## Security note on password authentication

Networka supplies passwords to sshpass through a private pipe. Passing
`--password` puts the value on the command line. Use the
[credential configuration](environment-variables.md) or an interactive
prompt for password authentication.
