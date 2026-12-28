# SPDX-License-Identifier: Apache-2.0
"""Editor schemas derived from the installed intent check definitions."""

from copy import deepcopy
from typing import Any

from network_toolkit.intent import (
    PLATFORMS,
    WATCH_SECONDS,
    Check,
    IntentError,
    check_definition,
    checks_for_platform,
)

JSON_SCHEMA_DRAFT = "https://json-schema.org/draft/2020-12/schema"
YAML_SCHEMA_LIMITS = (
    "JSON Schema sees parsed YAML and may miss duplicate keys. It also accepts "
    "1.0 as an integer where Networka requires a YAML integer. "
    "Use Networka to validate the original file and resolve its inventory."
)
INTENT_ITEM_REF = "#/$defs/intent_item"


def _item_schema(
    platform: str,
    name: str,
    check: Check,
    parent_ref: str = "#",
    *,
    scope: str = "intent",
) -> dict[str, Any]:
    schema = check.inputs.model_json_schema(
        mode="validation", ref_template=f"{parent_ref}/$defs/{{model}}"
    )
    properties = schema["properties"]
    label = {"type": ["string", "null"]}
    schema["properties"] = {
        "device": {"type": "string", "minLength": 1},
        "check": {"const": name},
        "params": properties["params"],
        "expected": properties["expected"],
        "name": label,
        "source": label.copy(),
    }
    schema["required"] = ["device", "check", "expected"]
    params = properties["params"]
    while "$ref" in params and not params.get("required"):
        params = schema["$defs"][params["$ref"].rsplit("/", 1)[-1]]
    if params.get("required"):
        schema["required"].append("params")
    if scope == "intent":
        schema["properties"]["control"] = {
            "type": "string",
            "pattern": r"\S",
            "description": "A required check by name on the same device. Unless it passes this item gives ERROR.",
        }
    if check.watchable and scope == "intent":
        schema["not"] = {"required": ["control", "watch"]}
        timing = ["interval_s", "max_interval_s", "duration_s"]
        schema["properties"]["watch"] = {
            "type": "object",
            "additionalProperties": False,
            "required": timing,
            "properties": dict.fromkeys(timing, WATCH_SECONDS),
            "description": "Check every reading over duration_s, including coverage at both ends.",
        }
    if check.unchanged and scope != "lab":
        schema["required"].remove("expected")
        schema["anyOf"] = [{"required": ["expected"]}, {"required": ["compare"]}]
        reference: dict[str, Any] = {"const": "test_start"}
        if scope == "intent":
            reference = {
                "type": "object",
                "required": ["run"],
                "additionalProperties": False,
                "properties": {"run": {"type": "string", "pattern": r"\S"}},
            }
        schema["properties"]["compare"] = {
            "type": "object",
            "additionalProperties": False,
            "required": ["with", "unchanged"],
            "properties": {
                "with": reference,
                "unchanged": {
                    "type": "array",
                    "uniqueItems": True,
                    "minItems": 1,
                    "items": {"enum": list(check.unchanged)},
                },
            },
        }
        schema["allOf"] = [
            {
                "not": {
                    "required": ["expected", "compare"],
                    "properties": {
                        "expected": {"required": [field]},
                        "compare": {
                            "properties": {"unchanged": {"contains": {"const": field}}}
                        },
                    },
                }
            }
            for field in check.unchanged
        ]
    schema["title"] = f"{name} ({platform})"
    schema["description"] = check.description
    schema["examples"] = [deepcopy(check.example)]
    return schema


def intent_item_schema(platform: str, check: str) -> dict[str, Any]:
    """Export a self-contained schema for one check on one platform."""
    definition = check_definition(platform, check)
    if definition is None:
        msg = f"{platform} does not support {check!r}"
        raise IntentError(msg)
    schema = _item_schema(platform, check, definition)
    schema["description"] = f"{definition.description}\n\n{YAML_SCHEMA_LIMITS}"
    return {"$schema": JSON_SCHEMA_DRAFT, **schema}


def intent_item_definitions(
    platform: str | None = None, *, scope: str = "intent"
) -> dict[str, Any]:
    """Build root `$defs` entries for a schema that uses `INTENT_ITEM_REF`."""
    variants: dict[str, Any] = {}
    by_name: dict[str, list[dict[str, str]]] = {}
    for selected in sorted(PLATFORMS) if platform is None else (platform,):
        for name, check in sorted(checks_for_platform(selected).items()):
            key = f"{selected}.{name}"
            ref = f"{INTENT_ITEM_REF}/$defs/{key}"
            variants[key] = _item_schema(selected, name, check, ref, scope=scope)
            by_name.setdefault(name, []).append({"$ref": ref})

    # Different names are exclusive. Variants of the same check can overlap.
    return {
        "intent_item": {
            "oneOf": [
                refs[0] if len(refs) == 1 else {"anyOf": refs}
                for _, refs in sorted(by_name.items())
            ],
            "$defs": variants,
        }
    }


def intent_file_schema(platform: str | None = None) -> dict[str, Any]:
    """Export the schema for a standalone intent file."""
    scope = (
        f"Items use the checks declared by {platform}."
        if platform is not None
        else "Each item must match at least one complete platform definition."
    )
    return {
        "$schema": JSON_SCHEMA_DRAFT,
        "title": "Networka intent file",
        "description": f"{scope} {YAML_SCHEMA_LIMITS}",
        "type": "array",
        "minItems": 1,
        "items": {"$ref": INTENT_ITEM_REF},
        "$defs": intent_item_definitions(platform),
    }
