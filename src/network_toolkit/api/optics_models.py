# SPDX-License-Identifier: Apache-2.0
"""The on-disk contract for a Networka optics inventory."""

from __future__ import annotations

from typing import Annotated, Any, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    field_validator,
    model_validator,
)

SCHEMA_VERSION: Literal[1] = 1
Endpoint = tuple[str, str]
Medium = Literal["fiber", "copper", "unknown"]
Assembly = Literal[
    "optical_transceiver",
    "active_optical_cable",
    "passive_copper_cable",
    "active_copper_cable",
    "twisted_pair_transceiver",
    "unknown",
]
PowerBasis = Literal["average", "OMA", "OMAouter", "unspecified"]
Scope = Literal["module", "media_lane", "host_lane", "unassigned"]
Nonnegative = Annotated[int, Field(ge=0)]
CounterValue = Nonnegative | list[Nonnegative]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Source(_Record):
    kind: Literal["device_reply", "collection", "specification", "catalog"]
    locator: str
    command: str | None = None
    device_as_collected: str | None = None
    device: str | None = None
    collected_at: AwareDatetime | None = None
    time_basis: Literal[
        "recorded", "batch-marker", "file-write", "unknown", "specification"
    ]
    time_reported: str | None = None

    def at_or_after(self, earlier: Source) -> bool:
        """Establish order from dated replies or fields in the same reply."""
        return self is earlier or (
            self.collected_at is not None
            and earlier.collected_at is not None
            and self.time_basis != "unknown"
            and earlier.time_basis != "unknown"
            and self.collected_at > earlier.collected_at
        )

    def reference(self) -> dict[str, Any]:
        return {
            "source": self.locator,
            "command": self.command,
            "at": self.collected_at.isoformat() if self.collected_at else None,
            "time_basis": self.time_basis,
        }


class DeviceResult(_Record):
    device: str
    platform: str
    os_version: str | None = None
    status: Literal["responded", "partial", "failed", "unmeasured"]
    sources: list[str]
    reason: str | None = None


class CollectionIssue(_Record):
    device: str
    source: str
    error: str


class Gap(_Record):
    field: str
    reason: str
    source: str | None = None


class Identity(_Record):
    identifier_raw: str | None = None
    identifier_code: Nonnegative | None = None
    extended_identifier_code: Nonnegative | None = None
    form_factor: str | None = None
    vendor_name: str | None = None
    vendor_oui: str | None = None
    part_number: str | None = None
    revision: str | None = None
    serial_number: str | None = None
    date_code_raw: str | None = None
    date_reported_raw: str | None = None
    lot_code: str | None = None
    manufactured_on: str | None = None
    management_format: str | None = None
    management_revision_raw: str | None = None
    encoding: str | None = None
    power_class: str | None = None
    connector_reported: str | None = None
    connector_code: Nonnegative | None = None
    wavelength_nm: FiniteFloat | None = None
    tx_wavelength_nm: FiniteFloat | None = None
    rx_wavelength_nm: FiniteFloat | None = None
    grid_channel: str | None = None
    channel_spacing_ghz: FiniteFloat | None = None
    checksum_status: str | None = None
    diagnostic_capability: str | None = None
    calibration: str | None = None
    raw_module_modes: list[str] | None = None
    reach: list[dict[str, Any]] | None = None
    cable_length_m: FiniteFloat | None = None
    raw_codes: list[dict[str, Any]] | None = None
    eeprom_blocks: list[dict[str, Any]] | None = None
    maximum_module_power_w: FiniteFloat | None = None
    nominal_bit_rate_bps: Nonnegative | None = None
    nominal_signaling_rate_bd: Nonnegative | None = None
    media_technology_raw: str | None = None
    raw: dict[str, Any] | None = None
    sources: list[str] = Field(min_length=1)


class Application(_Record):
    name: str
    state: Literal["advertised", "selected", "catalog_supported"]
    sources: list[str]
    nominal_rate_bps: Nonnegative | None = None
    raw: dict[str, Any] | None = None


class ClassificationClaim(_Record):
    assembly_type: Assembly = "unknown"
    medium: Medium = "unknown"
    standard: str | None = None
    basis: Literal[
        "device_field", "standard_decode", "part_specification", "insufficient_evidence"
    ]
    sources: list[str]


class Classification(ClassificationClaim):
    status: Literal["resolved", "unknown", "conflicting"]
    claims: list[ClassificationClaim] = Field(default_factory=list)

    @property
    def excludes_optical_power(self) -> bool:
        return self.medium == "copper" or (
            self.medium == "unknown"
            and any(claim.medium == "copper" for claim in self.claims)
        )


class Interface(_Record):
    name: str
    sources: list[str]
    admin_state: Literal["up", "down"] | None = None
    carrier: bool | None = None
    speed_bps: Nonnegative | None = None
    fec_active: str | None = None
    fec_configured: str | None = None
    host_supported_modes: list[str] | None = None
    local_advertised_modes: list[str] | None = None
    partner_advertised_modes: list[str] | None = None
    breakout_mode: str | None = None
    host_lanes: list[str] | None = None
    media_lanes: list[str] | None = None
    counter_eligible: bool = False


class InterfaceSample(Interface):
    source: str
    occupancy: Nonnegative | None = None


class Measurement(_Record):
    name: str
    value: FiniteFloat
    unit: Literal[
        "dBm", "mW", "mA", "V", "degC", "ratio", "dB", "nm", "GHz", "s", "packets"
    ]
    scope: Scope
    lane: str | None = None
    queue: str | None = None
    power_basis: PowerBasis | None = None
    low_alarm: FiniteFloat | None = None
    low_warning: FiniteFloat | None = None
    high_warning: FiniteFloat | None = None
    high_alarm: FiniteFloat | None = None
    status_flag: str | None = None
    source: str
    interface: str
    occupancy: Nonnegative | None = None
    applicability: Literal["applicable", "unverified", "inapplicable"] | None = None


class Flags(_Record):
    scope: Scope
    source: str
    interface: str
    occupancy: Nonnegative | None = None
    lane: str | None = None
    rx_los: bool | None = None
    tx_fault: bool | None = None
    tx_los: bool | None = None
    tx_disable: bool | None = None
    semantics: Literal["current", "latched", "unspecified"] = "unspecified"


class CounterSample(_Record):
    name: str
    native_name: str
    direction: Literal["rx", "tx", "unknown"]
    value: CounterValue
    unit: str
    layer: Literal["interface", "driver", "asic", "queue", "phy", "fec"]
    scope: Literal["interface", "lane", "queue", "unassigned"] = "interface"
    interface: str
    source: str
    series: str
    occupancy: Nonnegative | None = None
    occupancy_inferred: bool = False
    lane: str | None = None
    queue: str | None = None
    discontinuity_id: str | None = None
    width_bits: Nonnegative | None = None


class PhySample(_Record):
    interface: str
    source: str
    occupancy: Nonnegative | None = None
    values: dict[str, Any]


class PublishedLimit(_Record):
    direction: Literal["rx"] = "rx"
    quantity: Literal["optical-power"] = "optical-power"
    kind: Literal["receiver-sensitivity"] = "receiver-sensitivity"
    basis: PowerBasis
    unit: Literal["dBm"] = "dBm"
    value: FiniteFloat
    sources: list[str]
    maker: str
    part: str
    application: str | None = None
    rate_bps: Nonnegative | None = None
    lane_scope: str | None = None
    test_conditions: str | None = None


class Occupancy(_Record):
    id: Nonnegative
    first_source: str
    last_source: str
    identity: Identity | None = None
    identity_samples: list[Identity]
    classification: Classification
    applications: list[Application]
    published_limits: list[PublishedLimit]


class Cage(_Record):
    device: str
    platform: str
    os_version: str | None = None
    cage: str
    mapping: Literal["physical", "as-reported"]
    presence: Literal["present", "absent", "unknown"]
    presence_source: str | None = None
    active_occupancy: Nonnegative | None = None
    identity: Identity | None = None
    classification: Classification | None = None
    interfaces: list[Interface]
    interface_samples: list[InterfaceSample]
    occupancies: list[Occupancy]
    measurements: list[Measurement]
    flags: list[Flags]
    counter_samples: list[CounterSample]
    phy_samples: list[PhySample]
    gaps: list[Gap]


class OpticsInventory(_Record):
    model_config = ConfigDict(hide_input_in_errors=True)

    schema_version: Literal[1]
    collection_id: str
    sources: dict[str, Source] = Field(min_length=1)
    device_results: list[DeviceResult] = Field(min_length=1)
    cages: list[Cage]
    target_count: Nonnegative | None
    issues: list[CollectionIssue]

    @field_validator("schema_version", mode="before")
    @classmethod
    def validate_schema_version(cls, value: Any) -> int:
        if type(value) is not int or value != SCHEMA_VERSION:
            msg = f"unsupported optics inventory schema version {value!r}; expected {SCHEMA_VERSION}"
            raise ValueError(msg)
        return value

    @model_validator(mode="after")
    def validate_references(self) -> Self:
        keys = self.sources.keys()
        required = {issue.source for issue in self.issues}
        endpoints = set()
        for device in self.device_results:
            required.update(device.sources)
            for source_id in device.sources:
                source = self.sources.get(source_id)
                if (
                    source
                    and source.kind == "device_reply"
                    and source.device is not None
                    and source.device != device.device
                ):
                    msg = "inventory device result references a reply from a different device"
                    raise ValueError(msg)
        for cage in self.cages:
            key = (cage.device, cage.cage)
            if key in endpoints:
                msg = "inventory repeats a cage on one device"
                raise ValueError(msg)
            endpoints.add(key)
            occupied = {item.id for item in cage.occupancies}
            if len(occupied) != len(cage.occupancies):
                msg = "inventory repeats an occupancy in one cage"
                raise ValueError(msg)
            if (
                cage.active_occupancy is not None
                and cage.active_occupancy not in occupied
            ):
                msg = "inventory names an unknown active occupancy"
                raise ValueError(msg)
            if cage.presence_source:
                required.add(cage.presence_source)
            if cage.identity:
                required.update(cage.identity.sources)
            if cage.classification:
                required.update(cage.classification.sources)
                for claim in cage.classification.claims:
                    required.update(claim.sources)
            for interface in cage.interfaces:
                required.update(interface.sources)
            for occupancy in cage.occupancies:
                required.update((occupancy.first_source, occupancy.last_source))
                required.update(occupancy.classification.sources)
                if occupancy.identity:
                    required.update(occupancy.identity.sources)
                required.update(
                    source
                    for item in occupancy.identity_samples
                    for source in item.sources
                )
                required.update(
                    source for item in occupancy.applications for source in item.sources
                )
                required.update(
                    source
                    for item in occupancy.classification.claims
                    for source in item.sources
                )
                for limit in occupancy.published_limits:
                    if not limit.sources:
                        msg = "stored receiver limit requires a source"
                        raise ValueError(msg)
                    required.update(limit.sources)
            for gap in cage.gaps:
                if gap.source:
                    required.add(gap.source)
            for interface_sample in cage.interface_samples:
                required.update(interface_sample.sources)
            samples: list[
                InterfaceSample | CounterSample | Measurement | Flags | PhySample
            ] = [
                *cage.interface_samples,
                *cage.counter_samples,
                *cage.measurements,
                *cage.flags,
                *cage.phy_samples,
            ]
            for sample in samples:
                required.add(sample.source)
                source = self.sources.get(sample.source)
                if (
                    source
                    and source.device is not None
                    and source.device != cage.device
                ):
                    msg = "inventory sample references a reply from a different device"
                    raise ValueError(msg)
                if sample.occupancy is not None and sample.occupancy not in occupied:
                    msg = "inventory sample names an unknown occupancy"
                    raise ValueError(msg)
        if required - keys:
            msg = "inventory contains references to unknown sources"
            raise ValueError(msg)
        return self

    def as_json_object(self) -> dict[str, Any]:
        """Export the versioned inventory with an explicit unknown target count."""
        result = self.model_dump(mode="json", exclude_none=True)
        result["target_count"] = self.target_count
        return result


class Link(_Record):
    endpoints: tuple[Endpoint, Endpoint]
    expected_up: bool | None = None
    lanes: list[tuple[str, str]] = Field(default_factory=list)
    source: str | None = None


class ReceiverLimit(_Record):
    maker: str
    part: str
    sensitivity_dbm: FiniteFloat
    source: str
    basis: PowerBasis = "unspecified"
    application: str | None = None
    rate_bps: Nonnegative | None = None
    lane_scope: str | None = None
    test_conditions: str | None = None


class Part(_Record):
    maker: str
    part: str
    source: str
    assembly_type: Assembly = "unknown"
    medium: Medium = "unknown"
    standard: str | None = None


class Metadata(_Record):
    aliases: dict[str, str] = Field(default_factory=dict)
    links: list[Link] = Field(default_factory=list)
    receiver_limits: list[ReceiverLimit] = Field(default_factory=list)
    parts: list[Part] = Field(default_factory=list)
