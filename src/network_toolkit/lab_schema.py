# SPDX-License-Identifier: Apache-2.0
"""Editor schemas for expanded lab and test files."""

from copy import deepcopy
from typing import Any

from network_toolkit import (
    intent,
    lab_distribution,
    lab_flood,
    lab_frame_counts,
    lab_frames,
    lab_guest,
    lab_mobile,
    lab_mtu,
    lab_paths,
    lab_transport,
    lab_transport_paths,
    lab_watch,
    labtest,
)
from network_toolkit.intent_inputs import MAC_PATTERN, NAME_PATTERN, full_match_pattern
from network_toolkit.intent_schema import (
    INTENT_ITEM_REF,
    JSON_SCHEMA_DRAFT,
    YAML_SCHEMA_LIMITS,
    intent_item_definitions,
)
from network_toolkit.platforms.linux.intent import LINUX_NAME

type Schema = dict[str, Any]
type Fields = tuple[tuple[str, ...], tuple[str, ...]]

TEXT = {"type": "string", "pattern": r"\S"}
OPTIONAL_TEXT = {"anyOf": [TEXT, {"type": "null"}]}
POINT = {"type": "string", "pattern": r"^[^:]+:[\s\S]+$", "title": "node:interface"}
NAME = {"type": "string", "pattern": full_match_pattern(labtest.NAME.pattern).pattern}
MAC = {"type": "string", "pattern": full_match_pattern(MAC_PATTERN).pattern}
SECONDS = {"type": "number", "minimum": 0}
POSITIVE_SECONDS = {"type": "number", "exclusiveMinimum": 0}
WHOLE = {"type": "integer", "minimum": 0}
TRUE = {"const": True}

_OCTET = r"(?:25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])"
IPV4 = {
    "type": "string",
    "format": "ipv4",
    "pattern": full_match_pattern(rf"(?:{_OCTET}\.){{3}}{_OCTET}").pattern,
}


def _object(fields: Fields, properties: dict[str, Schema], **rules: Any) -> Schema:
    required, optional = fields
    return {
        "type": "object",
        "properties": {key: properties[key] for key in (*required, *optional)},
        "required": list(required),
        "additionalProperties": False,
        **rules,
    }


def _list(items: Schema, **rules: Any) -> Schema:
    return {"type": "array", "items": items, "minItems": 1, **rules}


def _ref(name: str) -> Schema:
    return {"$ref": f"#/$defs/{name}"}


def _state_check() -> Schema:
    return _object(
        labtest.STATE_CHECK_FIELDS,
        {
            "name": TEXT,
            "source": OPTIONAL_TEXT,
            "checks": _list({"$ref": INTENT_ITEM_REF}),
        },
    )


def _file_schema(
    kind: str, description: str, fields: Schema, definitions: dict[str, Schema]
) -> Schema:
    return deepcopy(
        {
            "$schema": JSON_SCHEMA_DRAFT,
            "title": f"Networka {kind} file",
            "description": (
                f"{description} The schema describes YAML after environment expansion. "
                f"{YAML_SCHEMA_LIMITS}"
            ),
            **fields,
            "$defs": {
                "state_check": _state_check(),
                **definitions,
                **intent_item_definitions(scope=kind),
            },
        }
    )


def lab_file_schema() -> Schema:
    """Export the structure of a lab file."""
    stream = _object(
        labtest.STREAM_FIELDS,
        {
            "name": NAME,
            "from": POINT,
            "to": {
                "oneOf": [
                    POINT,
                    {
                        **IPV4,
                        "title": "Unicast IPv4 address",
                        "not": {"pattern": r"^(127\.|22[4-9]\.|23[0-9]\.|0\.0\.0\.0$)"},
                    },
                ]
            },
        },
    )
    port = {"type": "integer", "minimum": 1024, "maximum": 65535}
    transport = _object(
        lab_transport.FIELDS,
        {
            "name": NAME,
            "protocol": {"enum": ["tcp", "udp"]},
            "from": POINT,
            "to": POINT,
            "from_port": port,
            "to_port": port,
            "interval_ms": {**WHOLE, "minimum": 20, "maximum": 1000, "default": 50},
            "size": {**WHOLE, "minimum": 24, "maximum": 1200},
            "arrival_ms": {**WHOLE, "minimum": 1, "maximum": 5000, "default": 500},
        },
    )
    frame_rate = _object(
        lab_frames.FIELDS,
        {
            "name": TEXT,
            "ethertype": {
                "type": "integer",
                "minimum": lab_frames.ETHERTYPE_MIN,
                "maximum": lab_frames.ETHERTYPE_MAX,
                "description": "The outer EtherType to count, such as 0x88B5.",
            },
            "points": _list(POINT, uniqueItems=True),
            "max_frames": {
                "type": "integer",
                "minimum": 1,
                "description": "The most frames in any window of window_s seconds.",
            },
            "window_s": POSITIVE_SECONDS,
        },
    )
    return _file_schema(
        "lab",
        "State checks, streams and switch log shared by a lab's tests.",
        _object(
            labtest.LAB_FIELDS,
            {
                "state": _list(_ref("state_check")),
                "streams": {"type": "array", "items": _ref("stream")},
                "transport_streams": {
                    **_list(_ref("transport_stream")),
                    "maxItems": lab_transport.MAX_STREAMS,
                },
                "start_deadline_s": {**SECONDS, "default": 0},
                "frame_rate": _list(_ref("frame_rate_check")),
                "switch_log": {
                    "anyOf": [
                        {
                            **TEXT,
                            "pattern": r"^(?!/)(?!([\s\S]*/)?\.\.(?:/|$))[\s\S]*\S",
                            "description": "A path inside the containerlab lab folder.",
                        },
                        {"type": "null"},
                    ],
                },
            },
            anyOf=[
                {"properties": {"streams": {"minItems": 1}}},
                {"required": ["transport_streams"]},
            ],
        ),
        {
            "stream": stream,
            "transport_stream": transport,
            "frame_rate_check": frame_rate,
        },
    )


def _watch_schemas() -> dict[str, Schema]:
    object_name = {
        "type": "string",
        "pattern": full_match_pattern(NAME_PATTERN).pattern,
    }
    ingress_point = {**POINT, "not": {"pattern": r"[/\u0000]"}}
    properties = {
        "interval_s": POSITIVE_SECONDS,
        "devices": _list(
            {**object_name, "not": {"pattern": "/"}},
            uniqueItems=True,
        ),
        "bridge": object_name,
        "interface": object_name,
        "ports": {
            "type": "object",
            "minProperties": 1,
            "propertyNames": MAC,
            "additionalProperties": object_name,
            "description": "Map watched MAC addresses to their expected bridge ports.",
        },
        "ingress": {
            "type": "object",
            "minProperties": 1,
            "propertyNames": ingress_point,
            "additionalProperties": object_name,
            "description": "Map watched nodes' ingress capture points to bridge ports.",
        },
        "sync_points": _list(
            ingress_point,
            uniqueItems=True,
            description="Ingress points that also capture MLAG sync frames.",
        ),
        "bond": {"type": "string", "pattern": full_match_pattern(LINUX_NAME).pattern},
        "macs": _list(
            MAC,
            uniqueItems=True,
            description="Addresses must be distinct regardless of letter case.",
        ),
    }
    return {
        watch: _object(
            (
                fields,
                lab_watch.HOST_ENTRY_WATCH_OPTIONAL
                if watch == "watch_host_entries"
                else (),
            ),
            properties,
            **(
                {
                    "dependentRequired": {
                        "ingress": ["ports"],
                        "sync_points": ["ingress"],
                    }
                }
                if watch == "watch_host_entries"
                else {}
            ),
        )
        for watch, fields in lab_watch.WATCH_FIELDS.items()
    }


def _stream_map(values: Schema, **rules: Any) -> Schema:
    return {
        "type": "object",
        "propertyNames": NAME,
        "additionalProperties": values,
        **rules,
    }


def _path() -> Schema:
    kinds = lab_paths.KINDS
    entry = _object(
        ((), (*kinds, lab_paths.LOCATE)),
        {key: _list(POINT, uniqueItems=True) for key in (*kinds, lab_paths.LOCATE)},
        anyOf=[{"required": [kind]} for kind in kinds],
        description=(
            "A point can appear in both requests and replies. "
            "Use locate for points absent from both lists in the same stream. "
            "nw test check rejects overlap with locate."
        ),
    )
    return _stream_map(entry, minProperties=1)


def _transport_path() -> Schema:
    directions = lab_transport_paths.DIRECTIONS
    entry = _object(
        (directions, ()),
        {direction: _list(POINT, uniqueItems=True) for direction in directions},
        description="Points the transport stream must cross in both directions.",
    )
    return _stream_map(entry, minProperties=1)


def _mtu() -> Schema:
    path = _object(
        lab_mtu.FIELDS,
        {
            "from": POINT,
            "to": POINT,
            "mtu": {
                "type": "integer",
                "minimum": lab_mtu.MIN_MTU,
                "maximum": lab_mtu.MAX_MTU,
                "description": "The largest IP packet the path must carry whole.",
            },
            "router": {**IPV4, "description": "The address ICMP must come from."},
            "mss": {
                "type": "integer",
                "minimum": 1,
                "maximum": lab_mtu.MAX_MTU,
                "description": "The highest MSS a SYN may carry on arrival, each way.",
            },
            "udp": {"type": "boolean", "description": "Also send UDP datagrams."},
            "port": {"type": "integer", "minimum": 1, "maximum": 65535},
        },
    )
    return _list(path)


def _distribution() -> Schema:
    max_flows = lab_distribution.MAX_FLOWS
    group_size = lab_distribution.MEMBER_GROUP_SIZE
    return _object(
        (lab_distribution.FIELDS, lab_distribution.OPTIONAL),
        {
            "from": _list(POINT, uniqueItems=True, maxItems=max_flows),
            "to": POINT,
            "member_groups": _list(
                _list(
                    POINT, minItems=group_size, maxItems=group_size, uniqueItems=True
                ),
                uniqueItems=True,
            ),
            "ports": {"type": "integer", "minimum": 1, "maximum": max_flows},
            "companion": POINT,
            "continue_companion": {"type": "boolean"},
            "min_percent": {
                "type": ["integer", "null"],
                "minimum": 1,
                "maximum": lab_distribution.MAX_MIN_PERCENT,
            },
        },
        dependentRequired={"continue_companion": ["companion"]},
        description=(
            f"Sources must share a node, the destination uses another node, "
            f"and all capture points are distinct. Sources times ports cannot exceed "
            f"{max_flows} flows."
        ),
    )


def _actions() -> dict[str, Schema]:
    power_nodes = {"oneOf": [TEXT, _list(TEXT, uniqueItems=True)]}
    properties: dict[str, Schema] = {
        "reboot": TEXT,
        "cables": {"const": labtest.REBOOT_CABLES},
        "observe": TRUE,
        "power_off": power_nodes,
        "power_on": power_nodes,
        "pause_guest": TEXT,
        "resume_guest": TEXT,
        "impair": POINT,
        "direction": {"enum": list(labtest.IMPAIR_DIRECTIONS), "default": "out"},
        "loss_percent": {
            **SECONDS,
            "maximum": labtest.IMPAIR_MAX_LOSS,
            "multipleOf": 10**-labtest.IMPAIR_LOSS_DECIMALS,
        },
        "delay_ms": WHOLE,
        "jitter_ms": {**WHOLE, "description": "At most the value of delay_ms."},
        "delay_stream": OPTIONAL_TEXT,
        "cut_ping": NAME,
        "at": POINT,
        "silence_lacp": POINT,
        "bond": NAME,
        "active_member": POINT,
        "member": {"type": "string", "minLength": 1},
        "silence_host": POINT,
        "relearn_s": POSITIVE_SECONDS,
        "clear": TRUE,
    }
    actions = {
        kind: _object(fields, properties)
        for kind, fields in labtest.ACTION_FIELDS.items()
    }
    for kind, variants in lab_mobile.ACTION_FIELDS.items():
        actions[kind] = {
            "oneOf": [_object((required, ()), properties) for required in variants]
        }

    positive_delay = {
        "required": ["delay_ms"],
        "properties": {"delay_ms": {"exclusiveMinimum": 0}},
    }
    actions["impair"].update(
        anyOf=[
            {
                "required": ["loss_percent"],
                "properties": {"loss_percent": {"exclusiveMinimum": 0}},
            },
            positive_delay,
        ],
        **{
            "if": {
                "anyOf": [
                    {
                        "required": ["delay_stream"],
                        "properties": {"delay_stream": {"type": "string"}},
                    },
                    {
                        "required": ["jitter_ms"],
                        "properties": {"jitter_ms": {"exclusiveMinimum": 0}},
                    },
                ],
            },
            "then": positive_delay,
        },
    )
    return actions


def _step() -> Schema:
    actions = _actions()
    clear_actions = [
        _object(
            fields,
            {kind: actions[kind]["properties"][kind], "clear": TRUE},
        )
        for kind, fields in labtest.CLEAR_ACTION_FIELDS.items()
    ]
    observe = actions.pop("observe")
    recovery = [actions.pop(kind) for kind in labtest.RECOVERY_ACTION_FIELDS]
    power_off = actions.pop("power_off")
    pause_guest = actions.pop("pause_guest")
    no_cable = {"cable": False, "state": False}
    observe_only = {
        "distribution": False,
        "path": False,
        "mtu": False,
        "transport_path": False,
        "frame_counts": False,
    }
    return _object(
        labtest.STEP_FIELDS,
        {
            "name": {**TEXT, "not": {"enum": [labtest.QUIET, labtest.CLOSING]}},
            "hold_s": SECONDS,
            "max_outage_s": _stream_map(SECONDS),
            "max_rejoin_outage_s": _stream_map(
                SECONDS,
                minProperties=1,
                description="Additional ping stream limits from confirmed carrier up on the last reboot cable.",
            ),
            "control": {
                **NAME,
                "description": "Independent ping stream that must meet its outage limit for the other ping outages in this step to count.",
            },
            "outage_after_cable_up": _list(
                NAME,
                uniqueItems=True,
                description="Ping streams to measure from confirmed carrier up after a deliberate cable interruption.",
            ),
            "max_duplicates": _stream_map(WHOLE),
            "expected": TEXT,
            "cable": POINT,
            "state": {"enum": list(labtest.CABLE_STATES)},
            "action": {"type": "object"},
            "recovery_deadline_s": SECONDS,
            "log": _ref("log"),
            "check_state": _list(_ref("state_check")),
            "watch_state": _ref("watch_state"),
            "distribution": _ref("distribution"),
            "path": _ref("path"),
            "transport_path": _ref("transport_path"),
            "frame_counts": _list(
                _object(
                    lab_frame_counts.FIELDS,
                    {
                        "point": POINT,
                        "source_mac": MAC,
                        "ethertype": {
                            "type": "integer",
                            "minimum": lab_frames.ETHERTYPE_MIN,
                            "maximum": lab_frames.ETHERTYPE_MAX,
                        },
                        "min_frames": WHOLE,
                        "max_frames": WHOLE,
                    },
                    oneOf=[{"required": ["source_mac"]}, {"required": ["ethertype"]}],
                )
            ),
            "mtu": _ref("mtu"),
        },
        dependentSchemas={
            "control": {"properties": {"max_outage_s": {"minProperties": 2}}},
            "max_rejoin_outage_s": {
                "required": ["action"],
                "properties": {"action": {"required": ["reboot", "cables"]}},
            },
            "outage_after_cable_up": {
                "required": ["cable", "state"],
                "properties": {"state": {"const": "up"}, "hold_s": POSITIVE_SECONDS},
            },
        },
        oneOf=[
            {
                "title": "Cable",
                "required": ["cable", "state"],
                "properties": {
                    "action": False,
                    "recovery_deadline_s": False,
                    **observe_only,
                },
            },
            {
                "title": "Observe",
                "required": ["action"],
                "properties": {
                    "action": observe,
                    "recovery_deadline_s": False,
                    **no_cable,
                },
            },
            {
                "title": "Reboot, power on or resume a guest",
                "required": ["action", "recovery_deadline_s"],
                "properties": {
                    "action": {"oneOf": recovery},
                    "recovery_deadline_s": POSITIVE_SECONDS,
                    **no_cable,
                    **observe_only,
                },
            },
            {
                "title": "Clear a traffic fault",
                "required": ["action"],
                "properties": {
                    "action": {"oneOf": clear_actions},
                    **no_cable,
                    **observe_only,
                },
            },
            {
                "title": "Power off",
                "required": ["action"],
                "properties": {
                    "action": power_off,
                    "hold_s": POSITIVE_SECONDS,
                    "recovery_deadline_s": False,
                    **no_cable,
                    **observe_only,
                },
            },
            {
                "title": "Pause a guest",
                "required": ["action"],
                "properties": {
                    "action": pause_guest,
                    "hold_s": {
                        **SECONDS,
                        "minimum": lab_guest.MIN_HOLD_S,
                        "maximum": lab_guest.MAX_HOLD_S,
                    },
                    "check_state": False,
                    "recovery_deadline_s": False,
                    **no_cable,
                    **observe_only,
                },
            },
            {
                "title": "Start a traffic fault or move or silence a host",
                "required": ["action"],
                "properties": {
                    "action": {"oneOf": list(actions.values())},
                    "recovery_deadline_s": False,
                    **no_cable,
                    **observe_only,
                },
            },
        ],
    )


def test_file_schema() -> Schema:
    """Export the structure of a test file."""
    rule = _object(labtest.RULE_FIELDS, {"switch": TEXT, "text": TEXT})
    log = _object(
        labtest.LOG_FIELDS,
        {kind: _list(_ref("log_rule")) for kind in labtest.LOG_FIELDS[1]},
        minProperties=1,
    )
    flood = _object(
        (lab_flood.FIELDS, lab_flood.OPTIONAL_FIELDS),
        {
            "from": POINT,
            "to": POINT,
            "broadcast": IPV4,
            "unicast": IPV4,
            "unicast_mac": {
                "allOf": [MAC, {"pattern": r"^[0-9A-Fa-f][26AaEe]:"}],
                "description": "A locally administered unicast MAC address.",
            },
            "measure_delivery": {"type": "boolean"},
        },
    )
    return _file_schema(
        "test",
        "Ordered steps for a lab test. Use nw test check to resolve the lab file, "
        "stream names and action ordering.",
        _object(
            labtest.TEST_FIELDS,
            {
                "name": TEXT,
                "purpose": TEXT,
                "lab": TEXT,
                "steps": _list(
                    _ref("step"),
                    contains={"required": ["watch_state"]},
                    minContains=0,
                    maxContains=1,
                ),
                "source": OPTIONAL_TEXT,
                "log": _ref("log"),
                "flood": _ref("flood"),
                "watch_state": _ref("watch_state"),
                **{watch: _ref(watch) for watch in lab_watch.WATCH_FIELDS},
            },
            **{
                "if": {"required": ["watch_state"]},
                "then": {
                    "properties": {
                        "steps": {"items": {"not": {"required": ["watch_state"]}}}
                    }
                },
            },
        ),
        {
            "step": _step(),
            "watch_state": _list(
                _object(
                    (("name", "interval_s", "max_interval_s", "checks"), ("source",)),
                    {
                        "name": TEXT,
                        "source": OPTIONAL_TEXT,
                        "interval_s": intent.WATCH_SECONDS,
                        "max_interval_s": intent.WATCH_SECONDS,
                        "checks": _list(
                            {
                                "oneOf": [
                                    {
                                        "$ref": f"{INTENT_ITEM_REF}/$defs/mikrotik_routeros.{check}"
                                    }
                                    for check in (
                                        "mlag",
                                        "stp_bridge",
                                        "active_gateway",
                                    )
                                ]
                            }
                        ),
                    },
                ),
                maxItems=1,
            ),
            "log": log,
            "log_rule": rule,
            "flood": flood,
            "path": _path(),
            "transport_path": _transport_path(),
            "mtu": _mtu(),
            "distribution": _distribution(),
            **_watch_schemas(),
        },
    )
