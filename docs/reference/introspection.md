# Config Introspection

When a device uses a value you did not expect, config introspection shows which file, environment variable, group or default set it.

## CLI Usage

`nw info` shows the source of each value with the file name. Add `--trace` for the full path:

```bash
nw info sw-acc1 --trace
```

Example output (trimmed):

```
Device: sw-acc1
Property     Value              Source
Host         192.168.1.10       config/devices/switches.yml
Device Type  cisco_iosxe        config/devices/_defaults.yml
SSH Port     22                 -
Username     admin              env: NW_USER_DEFAULT
Timeout      30s                default
Groups       access             computed
```

For sequences, use `nw info system_info --platform mikrotik_routeros` for the
platform choice or `nw info system_info --device router1` for a device's
choice. Both show the selected commands and source.

## Source Types

The `Source` column shows where each value originated:

| Source | Description |
|--------|-------------|
| `config/path/file.yml` | Value from a devices or groups file |
| `config: path/file.yml` | User name or password from that file |
| `env: NW_VAR_NAME` | Value from an environment variable, also one read from `.env` |
| `group: group-name` | User name or password from a device group |
| `default` | Built-in default. A file that states the same value also shows as `default`. |
| `computed` | Worked out by Networka, such as the groups of a device |
| `-` | No source recorded, for example for a value that is not set |

## Python API

For programmatic access, use the introspection classes directly.

### Querying Field History

```python
from network_toolkit.config import load_config

config = load_config("config/")
device = config.devices["sw-acc1"]

# Get the current source for a field
source = device.get_field_source("host")
if source:
    print(f"host = {source.value}")
    print(f"  from: {source.format_source()}")
    print(f"  loader: {source.loader}")

# Get full history (all values that were set)
history = device.get_field_history("device_type")
for entry in history:
    print(f"  {entry.value} <- {entry.format_source()}")
```

### Core Classes

#### LoaderType

Enum identifying the source type:

```python
from network_toolkit.introspection import LoaderType

# Recorded today
LoaderType.CONFIG_FILE  # YAML/CSV config file
LoaderType.ENV_VAR  # Environment variable
LoaderType.GROUP  # Device group inheritance
LoaderType.PYDANTIC_DEFAULT  # Model default
LoaderType.CLI  # User name or password passed as an override

# Defined, but no value records them yet
LoaderType.SSH_CONFIG  # SSH config file
LoaderType.DOTENV  # .env file
LoaderType.INTERACTIVE  # Interactive prompt
```

#### FieldHistory

Immutable record of a single field value assignment:

```python
from network_toolkit.introspection import FieldHistory, LoaderType

entry = FieldHistory(
    field_name="host",
    value="192.168.1.1",
    loader=LoaderType.CONFIG_FILE,
    identifier="config/devices/routers.yml",
    line_number=15,
)

# File name only, as in `nw info`
print(entry.format_source())  # "routers.yml"

# Full path and line, as in `nw info --trace`
print(entry.format_source(verbose=True))  # "config/devices/routers.yml:15"
```

#### ConfigHistory

Container tracking history for multiple fields:

```python
from network_toolkit.introspection import ConfigHistory, LoaderType

history = ConfigHistory()

# Record field values
history.record_field("host", "10.0.0.1", LoaderType.PYDANTIC_DEFAULT)
history.record_field(
    "host", "192.168.1.1", LoaderType.CONFIG_FILE, identifier="devices.yml"
)

# Query
current = history.get_current("host")  # Most recent value
all_entries = history.get_history("host")  # Full history
fields = history.get_all_fields()  # All tracked field names
```

### ConfigHistoryMixin

`DeviceConfig`, `DeviceGroup`, and `GeneralConfig` all include the `ConfigHistoryMixin` which provides:

- `record_field(name, value, loader, identifier?, line_number?)` - Record a value
- `get_field_history(name)` - Get all historical values
- `get_field_source(name)` - Get the current (most recent) source, or `None` when none is recorded

Loading a configuration records the fields of devices and groups. It records
nothing for `GeneralConfig` and no line numbers.

```python
from network_toolkit.config import load_config

config = load_config("config/")
device = config.devices["router1"]

# These methods come from ConfigHistoryMixin
source = device.get_field_source("host")
if source:
    print(f"host came from {source.format_source()}")
```
