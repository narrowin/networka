# Library API Overview

Networka provides both a CLI and a Python library. Use the library when you need custom automation logic, parallel operations, or integration with existing Python applications.

## CLI vs Library

**Use the CLI when:**

- Running ad-hoc commands or sequences
- Working interactively with devices
- Standard workflows fit your needs

**Use the Library when:**

- Building custom automation workflows
- Integrating with existing Python applications
- Implementing custom business logic or validation
- Running parallel operations across devices
- Parsing and processing command output programmatically

## Feature Support

Each `nw` command and its Python entry point. `client` is a
`NetworkaClient`; the functions come from `network_toolkit.api`. A command
marked CLI only has no Python entry point.

| CLI command | Python entry point |
|-------------|--------------------|
| `nw run` | `client.run()`, `run_commands()` |
| `nw upload` | `client.upload()`, `upload_file()` |
| `nw download` | `client.download()`, `download_file()` |
| `nw backup config` | `client.backup()`, `run_backup()` |
| `nw diff` | `client.diff()`, `diff_targets()`, `diff_files()`; `--structured` is CLI only |
| `nw info` | `get_info()` |
| `nw list devices` | `client.devices`, `get_device_list()` |
| `nw list groups` | `client.groups`, `get_group_list()` |
| `nw list sequences` | `get_sequence_list()` |
| `nw platforms list` | `list_platforms()` |
| `nw platforms info` | `get_platform_details()` |
| `nw firmware stage`, `nw firmware apply` | CLI only |
| `nw firmware downgrade` | CLI only |
| `nw firmware bios` | CLI only |
| `nw cli` | CLI only (interactive) |
| `nw config ...` | CLI only |
| `nw sync ssh-config`, `nw sync explorer` | CLI only |
| `nw intent run`, `nw intent check`, `nw intent replay` | CLI only |
| `nw test run`, `nw test check`, `nw test replay`, `nw test summary` | CLI only |
| `nw report optics` | CLI only |

## Key Classes

### NetworkaClient

The client loads inventory and connection settings and reuses sessions across supported operations. Use it as a context manager to close its pool when finished.

```python
from network_toolkit import NetworkaClient

# Reuse a connection for successive commands.
with NetworkaClient() as client:
    client.run("router1", "show version")
    client.run("router1", "show ip int brief")
```

See [NetworkaClient API reference](../reference/api.md#network_toolkit.client.NetworkaClient)

### DeviceSession

Low-level persistent connection manager. Generally you should use `NetworkaClient` as a context manager instead, as it handles session pooling automatically.

```python
from network_toolkit import NetworkaClient, DeviceSession

# Only use DeviceSession directly if you need to bypass the client's session management
client = NetworkaClient()
with DeviceSession("router1", client.config) as session:
    version = session.execute_command("show version")
```

See [DeviceSession API reference](../reference/api.md#network_toolkit.device.DeviceSession)

## Quick Links

- [Quickstart](quickstart.md) - Run a command or packaged sequence
- [Persistent sessions](sessions.md) - Efficient multi-command workflows
- [Ad-hoc IP targeting](adhoc-targets.md) - Connect without configuration
- [Code recipes](recipes.md) - Common patterns and examples

## Installation

For installation instructions, please refer to the [Getting Started Guide](../getting-started.md#installation).

## Next Steps

Start with the [quickstart guide](quickstart.md) to run your first commands, then explore [sessions](sessions.md) for more advanced patterns.
