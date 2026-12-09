"""Programmatic API for platform operations."""

from __future__ import annotations

from dataclasses import dataclass

from network_toolkit.platforms.registry import (
    PLATFORM_REGISTRY,
    PlatformCapabilities,
    PlatformInfo,
    PlatformStatus,
    get_platforms_by_vendor,
)

STATUSES = [status.value for status in PlatformStatus]
CAPABILITIES = list(PlatformCapabilities.model_fields)


@dataclass
class PlatformListOptions:
    """Options for listing platforms."""

    status: str | None = None
    vendor: str | None = None
    capability: str | None = None


@dataclass
class PlatformSummary:
    """Summary information about a platform for list display."""

    device_type: str
    display_name: str
    vendor: str
    status: PlatformStatus
    config_backup: bool
    staged_firmware: bool
    comprehensive_backup: bool


@dataclass
class PlatformListResult:
    """Result of listing platforms."""

    platforms: list[PlatformSummary]
    total_count: int


@dataclass
class PlatformDetails:
    """Detailed information about a specific platform."""

    device_type: str
    display_name: str
    vendor: str
    description: str
    status: PlatformStatus
    operations_class: str | None
    firmware_extensions: list[str]
    capabilities: PlatformCapabilities
    docs_path: str | None


class PlatformFilterError(Exception):
    """Error when filtering platforms with invalid parameters."""

    def __init__(self, message: str, valid_values: list[str] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.valid_values = valid_values


def list_platforms(options: PlatformListOptions | None = None) -> PlatformListResult:
    """List platforms, keeping those that match every filter given.

    Args:
        options: Filtering options for status, vendor, and capability

    Returns:
        PlatformListResult with matching platforms

    Raises:
        PlatformFilterError: If filter value is invalid
    """
    if options is None:
        options = PlatformListOptions()

    platform_dict: dict[str, PlatformInfo] = dict(PLATFORM_REGISTRY)

    if options.status:
        status = options.status.lower()
        if status not in STATUSES:
            msg = f"Invalid status: {options.status}"
            raise PlatformFilterError(msg, valid_values=STATUSES)
        platform_dict = {
            k: v for k, v in platform_dict.items() if v.status.value == status
        }

    if options.vendor:
        vendor_types = {p.device_type for p in get_platforms_by_vendor(options.vendor)}
        if not vendor_types:
            msg = f"No platforms found for vendor: {options.vendor}"
            raise PlatformFilterError(msg)
        platform_dict = {k: v for k, v in platform_dict.items() if k in vendor_types}

    if options.capability:
        if options.capability not in CAPABILITIES:
            msg = f"Invalid capability: {options.capability}"
            raise PlatformFilterError(msg, valid_values=CAPABILITIES)
        platform_dict = {
            k: v
            for k, v in platform_dict.items()
            if getattr(v.capabilities, options.capability)
        }

    # Convert to summary objects, sorted by vendor then name
    summaries = []
    for device_type in sorted(
        platform_dict.keys(),
        key=lambda p: (platform_dict[p].vendor, p),
    ):
        info = platform_dict[device_type]
        summaries.append(
            PlatformSummary(
                device_type=device_type,
                display_name=info.display_name,
                vendor=info.vendor,
                status=info.status,
                config_backup=info.capabilities.config_backup,
                staged_firmware=info.capabilities.staged_firmware,
                comprehensive_backup=info.capabilities.comprehensive_backup,
            )
        )

    return PlatformListResult(platforms=summaries, total_count=len(summaries))


def get_platform_details(device_type: str) -> PlatformDetails | None:
    """Get detailed information about a specific platform.

    Args:
        device_type: The platform device type identifier

    Returns:
        PlatformDetails if found, None otherwise
    """
    if device_type not in PLATFORM_REGISTRY:
        return None

    info = PLATFORM_REGISTRY[device_type]

    return PlatformDetails(
        device_type=device_type,
        display_name=info.display_name,
        vendor=info.vendor,
        description=info.description,
        status=info.status,
        operations_class=info.operations_class,
        firmware_extensions=info.firmware_extensions,
        capabilities=info.capabilities,
        docs_path=info.docs_path,
    )
