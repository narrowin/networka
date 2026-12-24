# Shell Completions for nw

Press Tab to complete `nw` commands and the names of your devices, groups and
sequences. Completion supports Bash 4.0 or later with bash-completion 2.0 or
later, and Zsh, on Linux and macOS.

## What it completes

- **Commands**: The visible `nw` commands, read from the CLI itself
- **Subcommands**: Of `list`, `config`, `backup` and `firmware`
- **Device names**: Read from your active configuration
- **Device groups**: From the `groups:` key of your group files
- **Command sequences**: Global, platform, and device-specific sequences
- **Platforms**: Values of `--platform` (bash)
- **File paths**: Configuration files for `--config` (bash), and files to upload
- **Options**: The common options of `run`, `info`, `list`, `config`, `backup`,
  `firmware`, `diff`, `upload`, `download` and `cli` (bash); `--help` lists them all

## Installation

### With nw config init

Install completion with the configuration directory, for zsh:

```bash
nw config init --install-completions --shell zsh --activate-completions
```

Use `--shell bash` for bash. `--activate-completions` adds the source line to
your shell's rc file, `~/.bashrc` or `~/.zshrc`. Open a new shell, type `nw `
and press Tab twice to see the commands.

### Manual Installation (per shell)

The scripts `bash_completion_nw.sh` and `zsh_completion_nw.zsh` ship in the
package directory `network_toolkit/shell_completion/`; in a checkout they are
in `src/network_toolkit/shell_completion/`. For an
installation with `uv tool install`, print the installed directory with:

```bash
"$(uv tool dir)/networka/bin/python" -c "import network_toolkit, pathlib; print(pathlib.Path(network_toolkit.__file__).parent / 'shell_completion')"
```

Run the `cp` commands below in that directory.

#### Option 1: Source in your shell profile

Add this line to your `~/.bashrc`, `~/.bash_profile`, or `~/.profile`:

```bash
source "/path/to/bash_completion_nw.sh"
```

For zsh, copy `zsh_completion_nw.zsh` to one of your `$fpath` directories as `_nw`, e.g.:

```bash
mkdir -p ~/.zsh/completions
cp zsh_completion_nw.zsh ~/.zsh/completions/_nw
echo 'fpath+=$HOME/.zsh/completions' >> ~/.zshrc
echo 'autoload -Uz compinit && compinit' >> ~/.zshrc
```

#### Option 2: System-wide installation (bash)

Copy the completion file to the bash completion directory:

```bash
# Most Linux distributions
sudo cp bash_completion_nw.sh /etc/bash_completion.d/nw

# Some distributions use this path
sudo cp bash_completion_nw.sh /usr/share/bash-completion/completions/nw
```

#### Option 3: User-specific bash-completion

If you use bash-completion locally:

```bash
mkdir -p ~/.local/share/bash-completion/completions
cp bash_completion_nw.sh ~/.local/share/bash-completion/completions/nw
```

## Usage Examples

Once installed, you can use TAB completion with the `nw` command:

### Basic Command Completion

```bash
nw <TAB><TAB>
# Shows: info run upload download diff cli list config ...

nw list <TAB><TAB>
# Shows: devices groups sequences

nw config <TAB><TAB>
# Shows: init validate update

nw firmware <TAB><TAB>
# Shows: downgrade bios stage apply
```

### Device, Group, and Sequence Name Completion

```bash
nw info <TAB><TAB>
# Shows: core1br core2br vpn1br sw-acc1 sw-dist1 ... (devices)
#        access_switches core_devices dmz_devices ... (groups)
#        system_info backup_config health_check ... (sequences)

nw run sw-<TAB><TAB>
# Shows: sw-acc1 sw-acc2 sw-dist1
```

### Group Name Completion (as run target)

```bash
nw run <TAB><TAB>
# Shows device and group names
```

### Sequence Completion (via run)

```bash
nw run sw-acc1 <TAB><TAB>
# Shows: health_check system_info interface_monitoring security_audit ...
# Plus device-specific sequences: interface_status

nw run core_switches <TAB><TAB>
# Shows the sequences of the group's devices
```

### File and Option Completion

```bash
nw upload sw-acc1 <TAB>
# Shows file completion for local files

nw info sw-acc1 --<TAB><TAB>
# Shows: --platform --output-mode --config --verbose --help

nw info system_info --platform <TAB><TAB>
# Shows the platforms that have sequences

nw run sw-acc1 system_info --config <TAB><TAB>
# Shows directories and *.yml and *.yaml files (bash)
```

## Configuration File Detection

The completion scripts automatically detect your configuration file:

1. Looks for `--config` or `-c` options in the current command
2. Without them, the CLI uses its default: `NW_CONFIG_DIR`, then a `config/`
    directory, then the system app config directory
3. Asks the CLI for suggestions via a hidden `__complete` command

New devices, groups and sequences are available at once. If the configuration
is missing or invalid, completion offers no device or group names.

## Troubleshooting

### Completion Not Working

1. **Check if completion is loaded (bash):**

    ```bash
    complete -p nw
    # Should show: complete -F _nw nw
    ```

2. **Manually load completion:**

    ```bash
    source /path/to/bash_completion_nw.sh
    ```

3. **Check bash-completion is installed:**

    ```bash
    # Ubuntu/Debian
    sudo apt install bash-completion

    # RHEL/CentOS/Fedora
    sudo yum install bash-completion
    # or
    sudo dnf install bash-completion
    ```

### Configuration File Issues

1. **Verify YAML syntax:**

    ```bash
    nw config validate
    ```

2. **Check file permissions:**

    ```bash
    ls -la ~/.config/networka
    ```

3. **List the names completion should offer:**

    ```bash
    nw list devices --config /path/to/config
    ```

### Performance Issues

Completion uses the active configuration through the CLI. Compare with
a smaller inventory if loading a large configuration is slow.

## Files

- `src/network_toolkit/shell_completion/bash_completion_nw.sh` - Bash completion
- `src/network_toolkit/shell_completion/zsh_completion_nw.zsh` - Zsh completion
