#!/usr/bin/env python3
"""Generate platform documentation from the registry and intent discovery.

This script generates markdown documentation files from the platform registry
that can be included in the main documentation via pymdownx.snippets.

Generated files:
- docs/.generated/platform_support_table.md - Main platform support table
- docs/.generated/platform_capabilities.md - Detailed capability matrix
- docs/.generated/vendor_list.md - List of supported vendors
- docs/.generated/intent_checks.md - Intent check tables
"""

from pathlib import Path
from typing import Any

from network_toolkit.intent_discovery import (
    CheckDetail,
    describe_value,
    discover_checks,
    schema_alternatives,
)
from network_toolkit.intent_inputs import schema_node
from network_toolkit.platforms.registry import PLATFORM_REGISTRY, PlatformStatus


def get_status_indicator(status: PlatformStatus) -> str:
    """Get text-based status indicator for a platform.

    Args:
        status: Platform status enum value

    Returns:
        Status indicator string with brackets
    """
    indicators = {
        PlatformStatus.IMPLEMENTED: "[I]",
        PlatformStatus.SEQUENCES_ONLY: "[S]",
        PlatformStatus.PLANNED: "[P]",
        PlatformStatus.EXPERIMENTAL: "[E]",
    }
    return indicators.get(status, "[?]")


def generate_platform_support_table() -> str:
    """Generate the main platform support table.

    Returns:
        Markdown table showing all platforms with their support status
    """
    lines = [
        "## Supported Platforms",
        "",
        "| Platform          | Vendor   | Status | Staged Firmware | Backup | Docs                                  |",
        "| ----------------- | -------- | ------ | --------------- | ------ | ------------------------------------- |",
    ]

    for _device_type, info in sorted(
        PLATFORM_REGISTRY.items(), key=lambda x: (x[1].vendor, x[1].display_name)
    ):
        status = get_status_indicator(info.status)
        firmware = "Yes" if info.capabilities.staged_firmware else "No"
        backup = (
            "Yes"
            if info.capabilities.config_backup or info.capabilities.comprehensive_backup
            else "No"
        )

        if info.docs_path:
            docs = f"[Guide]({info.docs_path})"
        else:
            docs = "-"

        lines.append(
            f"| {info.display_name:<17} | {info.vendor:<8} | {status:<6} | {firmware:<15} | {backup:<6} | {docs:<37} |"
        )

    lines.extend(
        [
            "",
            "Status Legend:",
            "",
            "- [I] IMPLEMENTED - Full platform support with operations and sequences",
            "- [S] SEQUENCES_ONLY - Command sequences available, operations in development",
            "- [P] PLANNED - On roadmap, not yet implemented",
            "- [E] EXPERIMENTAL - Partial implementation, unstable",
            "",
        ]
    )

    return "\n".join(lines)


def generate_capability_matrix() -> str:
    """Generate detailed capability matrix.

    Returns:
        Markdown table showing detailed capabilities for each platform
    """
    lines = [
        "## Platform Capabilities Matrix",
        "",
        "| Platform          | Staged Firmware | Firmware Downgrade | BIOS Upgrade | Config Backup | Comprehensive Backup |",
        "| ----------------- | --------------- | ------------------ | ------------ | ------------- | -------------------- |",
    ]

    for _device_type, info in sorted(
        PLATFORM_REGISTRY.items(), key=lambda x: (x[1].vendor, x[1].display_name)
    ):
        if info.status != PlatformStatus.IMPLEMENTED:
            continue

        caps = info.capabilities
        staged = "Yes" if caps.staged_firmware else "No"
        fw_down = "Yes" if caps.firmware_downgrade else "No"
        bios = "Yes" if caps.bios_upgrade else "No"
        cfg_bak = "Yes" if caps.config_backup else "No"
        comp_bak = "Yes" if caps.comprehensive_backup else "No"

        lines.append(
            f"| {info.display_name:<17} | {staged:<15} | {fw_down:<18} | {bios:<12} | {cfg_bak:<13} | {comp_bak:<20} |"
        )

    lines.extend(
        [
            "",
            "Note: Only fully implemented platforms are shown in this matrix.",
            "",
        ]
    )

    return "\n".join(lines)


def generate_vendor_list() -> str:
    """Generate list of supported vendors with their platforms.

    This file is included from docs/vendors/index.md, so links need to be
    relative to that location (strip the 'vendors/' prefix from docs_path).

    Returns:
        Markdown list of vendors and their platforms
    """
    vendors = {}
    for _device_type, info in PLATFORM_REGISTRY.items():
        if info.vendor not in vendors:
            vendors[info.vendor] = []
        vendors[info.vendor].append(info)

    lines = [
        "## Supported Vendors",
        "",
    ]

    for vendor in sorted(vendors.keys()):
        lines.append(f"### {vendor}")
        lines.append("")

        for info in sorted(vendors[vendor], key=lambda x: x.display_name):
            status = get_status_indicator(info.status)
            lines.append(f"- **{info.display_name}** {status}")
            lines.append(f"  - Device Type: `{info.device_type}`")
            lines.append(f"  - Status: {info.status.value}")
            if info.description:
                lines.append(f"  - {info.description}")
            if info.docs_path:
                # Strip 'vendors/' prefix since this file is included from vendors/index.md
                relative_path = info.docs_path
                if relative_path.startswith("vendors/"):
                    relative_path = relative_path[len("vendors/") :]
                lines.append(f"  - [Documentation]({relative_path})")
            lines.append("")

    return "\n".join(lines)


def _field_list(
    properties: dict[str, Any], names: list[str], definitions: dict[str, Any]
) -> str:
    fields = "<br>".join(
        f"`{name}` (`{describe_value(properties[name], definitions)}`)"
        for name in names
    )
    return fields or "—"


def _expected_value(node: dict[str, Any], definitions: dict[str, Any]) -> str:
    if fields := node.get("properties"):
        return _field_list(fields, list(fields), definitions)
    return f"`{describe_value(node, definitions)}`"


def _intent_check_row(detail: CheckDetail) -> str:
    schema = detail["schema"]
    definitions = schema.get("$defs", {})
    properties = schema["properties"]
    params = schema_node(properties["params"], definitions)
    fields = params.get("properties", {})
    required = params.get("required", [])
    optional = [name for name in fields if name not in required]
    alternatives = schema_alternatives(properties["expected"], definitions)
    description = detail["description"].replace("|", r"\|")
    cells = [
        f"`{detail['name']}`<br>{description}",
        _field_list(fields, required, definitions),
        _field_list(fields, optional, definitions),
        "<br>or ".join(_expected_value(node, definitions) for node in alternatives),
    ]
    return "| " + " | ".join(cells) + " |"


def generate_intent_checks() -> str:
    """Render the same parameter and expectation types shown by discovery."""
    lines = ["<!-- Generated by scripts/generate_platform_docs.py. -->", ""]
    for platform in discover_checks()["platforms"]:
        info = PLATFORM_REGISTRY.get(platform)
        lines.extend(
            [
                f"## {info.display_name if info else platform}",
                "",
                f"Use `{platform}` as the inventory's `device_type`.",
                "",
                "| Check | Required parameters | Optional parameters | Expected value or fields |",
                "| --- | --- | --- | --- |",
            ]
        )
        for check in discover_checks(platform)["checks"]:
            detail = discover_checks(platform, check["name"])["check"]
            lines.append(_intent_check_row(detail))
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    """Generate all platform documentation files."""
    # Create output directory
    output_dir = Path("docs/.generated")
    output_dir.mkdir(parents=True, exist_ok=True)

    # Generate platform support table
    table_content = generate_platform_support_table()
    table_file = output_dir / "platform_support_table.md"
    table_file.write_text(table_content, encoding="utf-8")
    print(f"Generated: {table_file}")

    # Generate capability matrix
    matrix_content = generate_capability_matrix()
    matrix_file = output_dir / "platform_capabilities.md"
    matrix_file.write_text(matrix_content, encoding="utf-8")
    print(f"Generated: {matrix_file}")

    # Generate vendor list
    vendor_content = generate_vendor_list()
    vendor_file = output_dir / "vendor_list.md"
    vendor_file.write_text(vendor_content, encoding="utf-8")
    print(f"Generated: {vendor_file}")

    intent_file = output_dir / "intent_checks.md"
    intent_file.write_text(generate_intent_checks(), encoding="utf-8")
    print(f"Generated: {intent_file}")

    print("\nPlatform documentation generated successfully!")
    print(f"Total platforms: {len(PLATFORM_REGISTRY)}")

    # Print summary
    status_counts = {}
    for info in PLATFORM_REGISTRY.values():
        status_counts[info.status] = status_counts.get(info.status, 0) + 1

    print("\nStatus breakdown:")
    for status, count in sorted(status_counts.items(), key=lambda x: x[0].value):
        print(f"  {status.value}: {count}")


if __name__ == "__main__":
    main()
