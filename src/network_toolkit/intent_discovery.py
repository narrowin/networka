# SPDX-License-Identifier: Apache-2.0
"""Structured discovery of the installed intent checks."""

import json
from typing import Any, NotRequired, TypedDict

from network_toolkit.__about__ import __version__, installed_commit
from network_toolkit.intent import PLATFORMS, IntentError, checks_for_platform
from network_toolkit.intent_schema import intent_item_schema


class CheckSummary(TypedDict):
    name: str
    description: str


class CheckDetail(CheckSummary):
    schema: dict[str, Any]
    example: dict[str, Any]
    conditions: list[str]


class CheckDiscovery(TypedDict):
    format_version: str
    networka_version: str
    commit: NotRequired[str]
    platform: NotRequired[str]
    device: NotRequired[str]
    platforms: NotRequired[list[str]]
    checks: NotRequired[list[CheckSummary]]
    check: NotRequired[CheckDetail]


def discover_checks(
    platform: str | None = None, check: str | None = None, *, device: str | None = None
) -> CheckDiscovery:
    """Describe the installed platforms, one platform's checks, or one check."""
    result: CheckDiscovery = {"format_version": "1.0", "networka_version": __version__}
    if commit := installed_commit():
        result["commit"] = commit
    if platform is None:
        result["platforms"] = sorted(PLATFORMS)
        return result

    available = checks_for_platform(platform)
    result["platform"] = platform
    if device is not None:
        result["device"] = device
    if check is None:
        result["checks"] = [
            {"name": name, "description": definition.description}
            for name, definition in sorted(available.items())
        ]
        return result

    definition = available.get(check)
    if definition is None:
        msg = f"Platform {platform!r} does not support check {check!r}."
        raise IntentError(msg)
    schema = intent_item_schema(platform, check)
    example = schema["examples"][0]
    if device is not None:
        example["device"] = device
    result["check"] = {
        "name": check,
        "description": definition.description,
        "schema": schema,
        "example": example,
        "conditions": list(definition.conditions),
    }
    return result


def schema_node(node: dict[str, Any], definitions: dict[str, Any]) -> dict[str, Any]:
    """Follow local references while retaining their sibling keywords."""
    reference = node.get("$ref")
    if reference is None:
        return node
    target = schema_node(definitions[reference.rsplit("/", 1)[-1]], definitions)
    return target | {key: value for key, value in node.items() if key != "$ref"}


def schema_alternatives(
    node: dict[str, Any], definitions: dict[str, Any]
) -> list[dict[str, Any]]:
    """Resolve the direct alternatives of a value, or just the value itself."""
    node = schema_node(node, definitions)
    return [schema_node(entry, definitions) for entry in node.get("anyOf", [node])]


def _value_type(node: dict[str, Any], definitions: dict[str, Any]) -> str:
    node = schema_node(node, definitions)
    if alternatives := node.get("anyOf"):
        return " or ".join(_value_type(entry, definitions) for entry in alternatives)
    if choices := node.get("enum"):
        return " or ".join(json.dumps(value) for value in choices)
    if "const" in node:
        return json.dumps(node["const"])
    kind = node.get("type", "value")
    if isinstance(kind, list):
        return " or ".join(kind)
    if kind == "array":
        return f"list of ({_value_type(node['items'], definitions)}) values"
    if kind == "object" and isinstance(node.get("additionalProperties"), dict):
        return f"mapping to ({_value_type(node['additionalProperties'], definitions)}) values"
    return str(node.get("format", kind))


def describe_value(node: dict[str, Any], definitions: dict[str, Any]) -> str:
    """Describe the type and constraints of a field in an intent item schema."""
    node = schema_node(node, definitions)
    parts = [_value_type(node, definitions)]
    for keyword, label in (
        ("minimum", "at least"),
        ("maximum", "at most"),
        ("minLength", "minimum length"),
        ("maxLength", "maximum length"),
        ("minProperties", "minimum entries"),
        ("pattern", "matches"),
    ):
        if keyword in node:
            parts.append(f"{label} {node[keyword]}")
    if key_schema := node.get("propertyNames"):
        parts.append(f"keys are {describe_value(key_schema, definitions)}")
    return ", ".join(parts)
