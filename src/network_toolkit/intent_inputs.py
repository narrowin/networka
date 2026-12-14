# SPDX-License-Identifier: Apache-2.0
"""Shared input types selected by the platform's intent checks."""

import ipaddress
import re
from typing import Annotated, Any, Literal, NotRequired, TypedDict

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    WithJsonSchema,
)


def full_match_pattern(pattern: str) -> re.Pattern[str]:
    """Anchor a pattern at the absolute end in Python and JSON Schema."""
    # Unlike $, this cannot match before a final newline in Python.
    return re.compile(rf"^(?:{pattern})(?![\s\S])")


def schema_node(node: dict[str, Any], definitions: dict[str, Any]) -> dict[str, Any]:
    """Follow local references while retaining their sibling keywords."""
    reference = node.get("$ref")
    if reference is None:
        return node
    target = schema_node(definitions[reference.rsplit("/", 1)[-1]], definitions)
    return target | {key: value for key, value in node.items() if key != "$ref"}


NAME_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_./-]{0,63}"
type ObjectName = Annotated[
    str, StringConstraints(pattern=full_match_pattern(NAME_PATTERN))
]
MAC_PATTERN = r"[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}"
PING_COUNT_MIN, PING_COUNT_MAX = 1, 100
VLAN_ID_MIN, VLAN_ID_MAX = 1, 4094
GATEWAY_GROUP_MIN, GATEWAY_GROUP_MAX = 0, 4095

type VlanId = Annotated[int, Field(ge=VLAN_ID_MIN, le=VLAN_ID_MAX)]
type PingCount = Annotated[int, Field(ge=PING_COUNT_MIN, le=PING_COUNT_MAX)]
type GatewayGroupId = Annotated[int, Field(ge=GATEWAY_GROUP_MIN, le=GATEWAY_GROUP_MAX)]
type JsonScalar = str | int | bool | None
RoutingProtocol = Literal["ospf"]


def ip_address(value: str) -> str:
    """Validate an address while preserving the spelling a reader expects."""
    try:
        # A scope is selected through the explicit interface or VRF input.
        ipaddress.ip_address(value if "%" not in value else "")
    except ValueError:
        msg = "must be an IPv4 or IPv6 address without a scope identifier"
        raise ValueError(msg) from None
    return value


type IPAddress = Annotated[
    str,
    AfterValidator(ip_address),
    WithJsonSchema(
        {
            "anyOf": [{"format": "ipv4"}, {"format": "ipv6"}],
            "type": "string",
            "pattern": "^[^%]+$",
        }
    ),
]


def ipv4_address(value: str) -> str:
    """Validate a router ID while preserving its spelling."""
    try:
        ipaddress.IPv4Address(value)
    except ValueError:
        msg = "must be an IPv4 router ID, such as 10.0.0.1"
        raise ValueError(msg) from None
    return value


type RouterId = Annotated[
    str,
    AfterValidator(ipv4_address),
    WithJsonSchema({"type": "string", "format": "ipv4"}),
]


def _quote_mac(value: Any) -> Any:
    if type(value) is int:
        msg = "was read as a number. Please quote it in the intent file"
        raise ValueError(msg)
    return value


type MacAddress = Annotated[
    str,
    StringConstraints(pattern=full_match_pattern(MAC_PATTERN)),
    BeforeValidator(_quote_mac),
    Field(description="Six colon-separated hex byte pairs, in either case"),
]


def _min_properties(schema: dict[str, Any]) -> None:
    # Pydantic exports the length of a TypedDict as a string constraint.
    schema["minProperties"] = schema.pop("minLength")


type ExpectedFields[T] = Annotated[
    T, Field(min_length=1, json_schema_extra=_min_properties)
]


class CheckInputs(BaseModel):
    """The strict parameters and expectation of a platform check."""

    model_config = ConfigDict(extra="forbid", strict=True)

    params: Any
    expected: Any


class BridgePortExpected(TypedDict, total=False):
    """Expected spanning-tree fields shared by RouterOS and IOS XE."""

    forwarding: Annotated[bool, Field(description="Whether the port is forwarding")]
    edge: Annotated[
        bool, Field(description="Whether spanning tree treats it as an edge port")
    ]
    bpdu_guard: Annotated[bool, Field(description="Whether BPDU guard is on")]


class StpBridgeExpected(TypedDict, total=False):
    bridge_id: str
    root_bridge_id: str
    root_bridge: Annotated[bool, Field(description="Whether this bridge is the root")]
    root_port: Annotated[
        str | None, Field(description="The root port, or null on the root bridge")
    ]


class LacpExpected(TypedDict, total=False):
    # The declaration order is also the LACP port state bit order.
    activity: Annotated[bool, Field(description="Whether LACP is active")]
    timeout: Annotated[
        bool, Field(description="Whether the short timeout is requested")
    ]
    aggregation: Annotated[bool, Field(description="Whether the port can aggregate")]
    synchronization: bool
    collecting: bool
    distributing: bool
    defaulted: bool
    expired: bool


LACP_FLAGS = tuple(LacpExpected.__annotations__)


class LacpPartnerMacExpected(TypedDict, total=False):
    mac: Annotated[
        str,
        StringConstraints(pattern=full_match_pattern(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}")),
        BeforeValidator(_quote_mac),
        Field(description="Partner MAC in lower case, with colons"),
    ]


class EmptyParams(TypedDict):
    pass


class VersionInputs(CheckInputs):
    params: EmptyParams
    expected: str


class InterfaceParams(TypedDict):
    interface: ObjectName


class InterfaceUpInputs(CheckInputs):
    params: InterfaceParams
    expected: bool


class PingTargetParams(TypedDict):
    dest: Annotated[IPAddress, Field(description="IPv4 or IPv6 destination address")]
    count: Annotated[PingCount, Field(description="Number of pings to send")]


class PingParams(PingTargetParams):
    interface: NotRequired[Annotated[ObjectName, Field(description="Source interface")]]
    vrf: NotRequired[
        Annotated[ObjectName, Field(description="Routing instance to use")]
    ]


class PingExpected(TypedDict, total=False):
    received: Annotated[int, Field(description="Number of pings that received a reply")]
    reachable: Annotated[bool, Field(description="Whether every ping received a reply")]


class PingInputs(CheckInputs):
    params: PingParams
    expected: ExpectedFields[PingExpected]


class VlanMembershipParams(TypedDict):
    port: ObjectName
    vlan: VlanId


VlanMembership = Literal["tagged", "untagged", "absent"]


class VlanMembershipInputs(CheckInputs):
    params: VlanMembershipParams
    expected: VlanMembership
