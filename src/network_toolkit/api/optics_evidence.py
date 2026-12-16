# SPDX-License-Identifier: Apache-2.0
"""Read Networka command and sequence evidence without opening sessions."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from network_toolkit.api.optics_models import CollectionIssue, Metadata, Source
from network_toolkit.intent import _UniqueKeyLoader, load_json

_MARKER = re.compile(
    r"(?:[A-Z][A-Z_0-9]*(?:\s+\d+)?\s+)?"
    r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d))"
)
_TERMINAL_TIME = re.compile(r"\[\d{2}:\d{2}:\d{2}\](?:\s|$)")
_JSON_SCALAR = re.compile(r"(?:null|true|false|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)")


@dataclass(frozen=True)
class Reply:
    device: str
    command: str
    output: str
    source: str


@dataclass
class Evidence:
    sources: dict[str, Source] = field(default_factory=dict)
    replies: list[Reply] = field(default_factory=list)
    device_sources: dict[str, list[str]] = field(
        default_factory=lambda: defaultdict(list)
    )
    issues: list[CollectionIssue] = field(default_factory=list)
    targets: set[str] = field(default_factory=set)
    scope_incomplete: bool = False
    summary_failures: dict[str, str] = field(default_factory=dict)


def load_metadata(path: Path | None) -> Metadata:
    if path is None:
        return Metadata()
    data = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader)  # noqa: S506 - SafeLoader subclass
    metadata = Metadata.model_validate({} if data is None else data)
    parts = [part_key(limit.maker, limit.part) for limit in metadata.receiver_limits]
    if len(parts) != len(set(parts)):
        msg = "duplicate published receiver limit for the same maker and part"
        raise ValueError(msg)
    aliases = {}
    for name, direct in metadata.aliases.items():
        target = direct
        visited = {name}
        while target in metadata.aliases and target != metadata.aliases[target]:
            if target in visited:
                msg = f"cyclic optics metadata alias for {name}"
                raise ValueError(msg)
            visited.add(target)
            target = metadata.aliases[target]
        aliases[name] = target
    metadata.aliases = aliases
    return metadata


def part_key(maker: str, part: str) -> tuple[str, str]:
    return maker.strip().casefold(), part.strip()


def _timestamp(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.utcoffset() is not None else None


def _records(path: Path) -> list[tuple[dict[str, Any], str, str | None]]:
    content = path.read_text(encoding="utf-8")
    lines = (
        enumerate(content.splitlines(), 1)
        if path.suffix == ".jsonl"
        else [(0, content)]
    )
    records = []
    marker = None
    for number, text in lines:
        locator = f"{path}:{number}" if number else str(path)
        if number:
            line = text.strip()
            if _MARKER.fullmatch(line):
                marker = line
                continue
            # Older captures can include Rich's terminal messages between objects.
            if _TERMINAL_TIME.match(line) or not (
                line.startswith(("{", "[", '"')) or _JSON_SCALAR.fullmatch(line)
            ):
                continue
        try:
            data = load_json(text)
        except ValueError as error:
            msg = f"{locator}: invalid saved JSON ({error})"
            raise ValueError(msg) from error
        if not isinstance(data, dict):
            msg = f"{locator}: expected a saved Networka result object"
            raise ValueError(msg)
        if "schema_version" in data:
            msg = f"{locator}: expected saved replies, found a versioned document"
            raise ValueError(msg)
        records.append((data, locator, marker))
    if not records:
        msg = f"{path}: no saved Networka records"
        raise ValueError(msg)
    return records


def _summary_members(
    entry: dict[str, Any], batch: set[str], evidence: Evidence
) -> set[str]:
    if "succeeded_device_list" in entry or "failed_device_list" in entry:
        groups = [
            entry.get(key, [])
            for key in ("succeeded_device_list", "failed_device_list")
        ]
        listed = {
            name
            for group in groups
            if isinstance(group, list)
            for name in group
            if isinstance(name, str)
        }
        total = entry.get("total_devices")
    elif isinstance(entry.get("devices"), list):
        listed = {name for name in entry["devices"] if isinstance(name, str)}
        total = entry.get("total", len(listed))
    else:
        total = entry.get("total", 1)
        listed = batch
        target = entry.get("target")
        if isinstance(target, str):
            explicit = {name.strip() for name in target.split(",") if name.strip()}
            if len(explicit) == total and batch <= explicit:
                listed = explicit
    if type(total) is not int or len(listed) != total:
        evidence.scope_incomplete = True
    return listed


def load_evidence(paths: list[Path], metadata: Metadata) -> Evidence:
    files = sorted(
        {
            child
            for path in paths
            for child in (path.rglob("*.json") if path.is_dir() else [path])
            if not child.is_dir()
        }
    )
    empty = next(
        (path for path in paths if path.is_dir() and not any(path.rglob("*.json"))),
        None,
    )
    if empty is not None:
        msg = f"{empty}: no saved Networka JSON results"
        raise ValueError(msg)
    evidence = Evidence()
    for path in files:
        batch: set[str] = set()
        _load_file(path, metadata, evidence, batch)
    explicit = {issue.device for issue in evidence.issues}
    evidence.issues.extend(
        CollectionIssue(
            device=name, source=source, error="saved summary reports a device failure"
        )
        for name, source in sorted(evidence.summary_failures.items())
        if name not in explicit
    )
    return evidence


def _load_file(
    path: Path, metadata: Metadata, evidence: Evidence, batch: set[str]
) -> None:
    recognized = False
    for entry, locator, marker in _records(path):
        reported = entry.get("device", entry.get("device_name"))
        command = entry.get(
            "cmd",
            entry.get("command", entry.get("command_or_sequence", entry.get("name"))),
        )
        summary = entry.get("event") == "summary" or "total_devices" in entry
        device_summary = "commands_executed" in entry and "results_summary" in entry
        failure = entry.get("error") is not None
        reply = entry.get("event") == "result" or (
            "nw_command" in entry and "output" in entry
        )
        if not (summary or device_summary or failure or reply):
            continue
        recognized = True
        if (not summary or reported is not None) and not isinstance(reported, str):
            msg = f"{locator}: saved reply or outcome requires a device name"
            raise ValueError(msg)
        if (
            reply
            and not failure
            and (
                not isinstance(command, str) or not isinstance(entry.get("output"), str)
            )
        ):
            msg = f"{locator}: saved reply requires a command and output"
            raise ValueError(msg)
        device = metadata.aliases.get(reported, reported) if reported else None
        timestamp = entry.get("timestamp")
        reported_time = timestamp if isinstance(timestamp, str) else marker
        if isinstance(timestamp, str):
            at = _timestamp(timestamp)
            basis = (
                ("file-write" if "nw_command" in entry else "recorded")
                if at
                else "unknown"
            )
        elif marker:
            at = _timestamp(marker.split()[-1])
            basis = "batch-marker" if at else "unknown"
        else:
            at = None
            basis = "unknown"
        source_id = f"reply-{len(evidence.sources) + 1}"
        evidence.sources[source_id] = Source.model_validate(
            {
                "kind": "collection"
                if summary or device_summary or failure
                else "device_reply",
                "locator": locator,
                "command": command if isinstance(command, str) else None,
                "device_as_collected": reported,
                "device": device,
                "time_basis": basis,
                "collected_at": at,
                "time_reported": reported_time,
            }
        )
        if summary:
            for name in sorted(_summary_members(entry, batch, evidence)):
                member = metadata.aliases.get(name, name)
                evidence.targets.add(member)
                evidence.device_sources[member].append(source_id)
            failures = entry.get("failed_device_list")
            if isinstance(failures, list):
                for name in failures:
                    if isinstance(name, str):
                        evidence.summary_failures[metadata.aliases.get(name, name)] = (
                            source_id
                        )
            elif entry.get("succeeded") is False and isinstance(
                entry.get("target"), str
            ):
                name = entry["target"]
                evidence.summary_failures[metadata.aliases.get(name, name)] = source_id
            batch.clear()
        elif isinstance(device, str) and isinstance(reported, str):
            evidence.device_sources[device].append(source_id)
            batch.add(reported)
            if failure:
                evidence.issues.append(
                    CollectionIssue(
                        device=device, source=source_id, error=str(entry["error"])
                    )
                )
            elif reply and isinstance(command, str):
                evidence.replies.append(
                    Reply(device, command, entry["output"], source_id)
                )
    if not recognized:
        msg = f"{path}: no saved Networka replies or device outcomes"
        raise ValueError(msg)
