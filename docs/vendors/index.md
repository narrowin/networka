# Vendor support

Networka provides a common interface across multiple network operating systems. Vendor guides document platform nuances, supported operations, and recommended workflows.

<!-- AUTO-GENERATED: Do not edit the vendor list manually -->
<!-- Generated from src/network_toolkit/platforms/registry.py -->
<!-- Run: uv run python scripts/generate_platform_docs.py -->

--8<-- "docs/.generated/vendor_list.md"

## Command-Line Status Check

Use the registry capability filters to find implementations in your build.

```bash
nw platforms list --capability staged_firmware
nw platforms list --capability config_backup
```

A vendor page covers what its platform status allows:

- MikroTik and Cisco, with platform operations: identifiers, supported operations, backups, packaged sequences, examples and tips; MikroTik also firmware management.
- Arista and Juniper, with sequences only: packaged sequences, and how to keep a configuration without `nw backup config`.
- Nokia SR Linux, planned: running commands.

When adding a vendor page, follow the page of a platform with the same status.
