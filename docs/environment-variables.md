# Environment Variable Configuration

Set the username and password `nw` uses for your devices without writing them
into YAML files.

```bash
export NW_USER_DEFAULT=admin
export NW_PASSWORD_DEFAULT=your_secure_password_here
nw run router1 system_info
```

- Set one login for all devices as above, or in a [`.env` file](#option-1-environment-file-env-recommended).
- Override it for one device or one group with the variables below.
- For a single run, `--interactive-auth` prompts instead and [takes precedence over every variable](#credential-resolution-order).

## Required Environment Variables

### Default Credentials

`NW_USER_DEFAULT` and `NW_PASSWORD_DEFAULT` apply to every device that has no
credentials of its own.

### Device-Specific Credentials (Optional)

You can override credentials for specific devices using the pattern:

- `NW_USER_DEVICENAME` - Username for the specific device
- `NW_PASSWORD_DEVICENAME` - Password for the specific device

Device names should match those in your configuration and will be automatically converted to uppercase with hyphens replaced by underscores.

Examples:

```bash
# For device 'sw-acc1' in config
export NW_USER_SW_ACC1=admin
export NW_PASSWORD_SW_ACC1=switch1_password

# For device 'sw-acc2' in config
export NW_USER_SW_ACC2=admin
export NW_PASSWORD_SW_ACC2=switch2_password

# For device 'sw-dist1' in config
export NW_USER_SW_DIST1=admin
export NW_PASSWORD_SW_DIST1=distribution_password
```

### Group-Level Credentials

You can set credentials for entire device groups using the pattern:

- `NW_USER_GROUPNAME` - Username for all devices in the group
- `NW_PASSWORD_GROUPNAME` - Password for all devices in the group

Networka reads these variables only for a group that has a `credentials` key
in its group file. An empty mapping is enough, and `nw sync explorer` writes
one for each Explorer group:

```yaml
groups:
  access_switches:
    match_tags: [access]
    credentials: {}
```

Write the group name in uppercase, with hyphens replaced by underscores:

```bash
# For group 'access_switches' in groups.yml
export NW_USER_ACCESS_SWITCHES=switch_admin
export NW_PASSWORD_ACCESS_SWITCHES=access_layer_password

# For group 'critical_infrastructure' in groups.yml
export NW_USER_CRITICAL_INFRASTRUCTURE=critical_admin
export NW_PASSWORD_CRITICAL_INFRASTRUCTURE=critical_systems_password
```

## Setup Methods

### Option 1: Environment File (.env) - Recommended

Networka loads variables from `.env` files.

1. Create the configuration directory. `nw config init` writes an example
    `.env` into it and prints the path. If the directory exists already, create
    `.env` in it yourself.

    ```bash
    nw config init
    ```

2. Replace the example values in `.env` with your credentials:

    ```text
    NW_USER_DEFAULT=admin
    NW_PASSWORD_DEFAULT=your_secure_password_here
    ```

3. Let only your account read the file, for example on Linux:

    ```bash
    chmod 600 ~/.config/networka/.env
    ```

4. Run a command:

    ```bash
    nw run sw-acc1 system_info
    ```

#### .env File Locations

Networka automatically looks for `.env` files in the following order (highest to lowest precedence):

1. **Environment Variables** (Highest priority) - Variables already set in your shell
2. **Config Directory** - `.env` file in the same directory as your config files
3. **Current Working Directory** (Lowest priority) - `.env` file in your current directory

A value from a source higher in the list replaces the same variable from a lower one.

### Option 2: Export in Shell

Add to your `~/.bashrc` or `~/.zshrc`:

```bash
# Networka credentials
export NW_USER_DEFAULT=admin
export NW_PASSWORD_DEFAULT=your_secure_password

# Device-specific overrides
export NW_PASSWORD_SW_ACC1=switch1_password
export NW_PASSWORD_SW_ACC2=switch2_password
export NW_PASSWORD_SW_DIST1=distribution_password
```

Then reload your shell:

```bash
source ~/.bashrc
```

### Option 3: Runtime Export

Set variables for the current shell only:

```bash
export NW_USER_DEFAULT=admin
export NW_PASSWORD_DEFAULT=your_password
nw run sw-acc1 system_info
```

## Other variables

| Variable | Effect |
|---|---|
| `NW_CONFIG_DIR` | Configuration directory used when a command gets no `--config`. See [using nw from another repository](other-repositories.md). |
| `NW_OUTPUT_MODE` | Output mode when no `--output-mode` is given. See [output modes](output-modes.md). |
| `NW_EXPLORER_USER`, `NW_EXPLORER_PASSWORD` | Explorer login for `nw sync explorer`. See [Explorer inventory](explorer-inventory.md). |
| `NW_ENABLE_PASSWORD_<DEVICE>`, `NW_ENABLE_PASSWORD_DEFAULT` | Cisco IOS and IOS-XE enable password. See [transport settings](transport.md). |
| `SCRAPLI_DEFINITIONS_PATH` | Directory of Scrapli connection definitions that replaces the packaged ones. See [platform compatibility](platform-compatibility.md). |
| `NW_SHOW_PLAINTEXT_PASSWORDS` | When true, `nw info` shows passwords instead of masking them. |

## Security Best Practices

1. **Never commit `.env` files**: If your configuration directory is in a Git repository, add `.env` to its `.gitignore`
2. **Use strong passwords**: Generate unique, complex passwords for each device
3. **Limit environment access**: Only set these variables in environments where the tool runs
4. **Regular rotation**: Change passwords regularly and update environment variables accordingly
5. **Least privilege**: Create device-specific users with minimal required permissions

## Credential Resolution Order

Networka resolves credentials in this priority order:

1. **Interactive credentials** (Highest) - When `--interactive-auth` is used
2. **Device configuration** - Explicitly set credentials in device YAML files (supported but discouraged)
3. **Device-specific environment variables** - `NW_USER_DEVICENAME` and `NW_PASSWORD_DEVICENAME`
4. **Group-level credentials** - From the group's `credentials` in its group file, or `NW_USER_GROUPNAME` and `NW_PASSWORD_GROUPNAME` for a group that has a `credentials` key
5. **Default environment variables** (Lowest) - `NW_USER_DEFAULT` and `NW_PASSWORD_DEFAULT`

## Troubleshooting

### "Default username not found in environment"

No source gives a username for the device, and `NW_USER_DEFAULT` is not set. Set it using one of the methods above.

### "Default password not found in environment"

No source gives a password for the device, and `NW_PASSWORD_DEFAULT` is not set. Set it using one of the methods above.

### Device-specific credentials not working

Check that:

1. The environment variable name matches the device name in your config
2. Hyphens in device names become underscores in environment variables
3. Device names are converted to uppercase for environment variables
4. The variables are exported in your current shell session or set in a `.env` file that Networka loads

### Group credentials not being applied

Check that:

1. The group has a `credentials` key in its group file; `credentials: {}` is enough
2. The group name in the environment variable matches the group name in uppercase, with underscores for hyphens
3. The device is actually a member of the group (check with `nw list groups`)
4. Use the correct format: `NW_USER_GROUPNAME` and `NW_PASSWORD_GROUPNAME`
5. Group credentials have lower priority than device-specific credentials

### Verification

`nw info` shows which source supplies the username and the password of a device. It opens no session and masks the password.

```bash
nw info sw-acc1
```

The `Source` column names the variable, such as `env: NW_USER_DEFAULT`, for values from the shell and from `.env` files alike.

## Move credentials out of YAML files

If your device files contain `user` and `password`:

1. Set the values as environment variables, using the patterns above.
2. Remove the `user` and `password` lines from the device files. Values in a device file win over the environment variables.
3. Run `nw info <device>` to see the new source, then run a command to check the login.
