# Vendor support

Find your platform below to see its `device_type`, what Networka can do on it, and the guide for it.

<!-- AUTO-GENERATED: Do not edit the vendor list manually -->
<!-- Generated from src/network_toolkit/platforms/registry.py -->
<!-- Run: uv run python scripts/generate_platform_docs.py -->

--8<-- "docs/.generated/vendor_list.md"

## Command-Line Status Check

List the platforms that support one operation in your installed version:

```bash
nw platforms list --capability staged_firmware
nw platforms list --capability config_backup
```

A vendor page covers what its platform status allows:

- MikroTik and Cisco, with platform operations: identifiers, supported operations, backups, packaged sequences, examples and tips; MikroTik also firmware management.
- Arista and Juniper, with sequences only: packaged sequences, and how to keep a configuration without `nw backup config`.
- Cumulus Linux, experimental: packaged optics sequences, intent checks, ONIE upgrades and lab power loss.
- Nokia SR Linux, planned: running commands.

When adding a vendor page, follow the page of a platform with the same status.
