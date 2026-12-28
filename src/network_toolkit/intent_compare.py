# SPDX-License-Identifier: Apache-2.0
"""Compare the rows of two saved RouterOS readings against a change plan."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Annotated, Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from network_toolkit import intent
from network_toolkit.platforms.mikrotik_routeros.intent import menu_print

FILE = "comparison.json"
type Row = dict[str, Any]
type Identity = dict[str, str | int | bool]
type Name = Annotated[str, Field(pattern=r"\S")]


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Reading(_Strict):
    reader: Literal["read_print"]
    args: list[str | Identity]

    @model_validator(mode="after")
    def check_args(self) -> Self:
        if len(self.args) not in (1, 3) or not isinstance(self.args[0], str):
            msg = "use [menu] or [menu, where, name] for read_print"
            raise ValueError(msg)
        menu_print(self.args[0])
        if len(self.args) == 3 and not (
            isinstance(self.args[1], dict)
            and self.args[1]
            and isinstance(self.args[2], str)
        ):
            msg = "expected a selection and property name after the menu"
            raise ValueError(msg)
        return self


def _key(row: Row, fields: list[str]) -> str:
    """A stable key that keeps true, 1 and "1" distinct."""
    values = {}
    for name in fields:
        value = row.get(name)
        if type(value) not in (str, int, bool) or value == "":
            msg = f"missing or invalid key field {name!r}"
            raise ValueError(msg)
        values[name] = value
    return json.dumps(values, sort_keys=True)


class Table(_Strict):
    device: Name
    item: Name | None = None
    reading: Reading | None = None
    key: list[Name] = Field(min_length=1)
    add: list[Identity] = Field(default_factory=list)
    remove: list[Identity] = Field(default_factory=list)
    unchanged: list[Name] = Field(default_factory=list)
    nondecreasing: list[Literal["uptime"]] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_fields(self) -> Self:
        if (self.item is None) == (self.reading is None):
            msg = "select exactly one item or reading"
            raise ValueError(msg)
        fields = self.key + self.unchanged + self.nondecreasing
        if len(fields) != len(set(fields)):
            msg = "each field must occur once across key, unchanged and nondecreasing"
            raise ValueError(msg)
        seen = set()
        for row in self.add + self.remove:
            if set(row) != set(self.key):
                msg = "each addition and removal needs exactly the key fields"
                raise ValueError(msg)
            identity = _key(row, self.key)
            if identity in seen:
                msg = f"duplicate or contradictory planned change for {identity}"
                raise ValueError(msg)
            seen.add(identity)
        return self


class Plan(_Strict):
    tables: list[Table] = Field(min_length=1)


class Selected(_Strict):
    device: str
    platform: Literal["mikrotik_routeros"]
    item: str | None
    reading: Reading
    replies: Row


class Source(_Strict):
    name: str
    verdict: Literal["pass", "fail", "error"]
    tables: list[Selected]


class Comparison(_Strict):
    format: Literal[1]
    plan: Plan
    before: Source
    after: Source


def _select(table: Table, report: intent.IntentReport) -> Selected:
    device = report.evidence["devices"].get(table.device)
    if not isinstance(device, dict) or device.get("device_type") != "mikrotik_routeros":
        msg = f"{table.device}: expected a saved RouterOS device"
        raise ValueError(msg)
    items = [i for i, _ in report.results if i.device == table.device]
    if table.item is not None:
        items = [i for i in items if i.name == table.item]
        if len(items) != 1:
            msg = f"{table.device}: expected one item named {table.item!r}, found {len(items)}"
            raise ValueError(msg)
    matches = []
    for item in items:
        if item.watch or item.check not in (
            "property",
            "property_count",
            "property_all",
        ):
            continue
        check = intent.check_definition("mikrotik_routeros", item.check)
        if check is None:
            continue
        key = intent._reading(check, item)
        if table.reading and not intent.same(key, table.reading.model_dump()):
            continue
        control = getattr(item, "control", None)
        if control is not None:
            controls = [
                r.verdict
                for i, r in report.results
                if i.device == table.device and i.name == control
            ]
            if controls != ["pass"]:
                msg = f"{table.device}: control {control!r} did not pass"
                raise ValueError(msg)
        matches.append(key)
    if not matches or any(not intent.same(k, matches[0]) for k in matches):
        msg = f"{table.device}: select one complete property reading"
        raise ValueError(msg)
    identity = Reading.model_validate(matches[0])
    readings = device.get("readings")
    if not isinstance(readings, list):
        msg = "missing device readings"
        raise ValueError(msg)
    found = [
        r
        for r in readings
        if isinstance(r, dict)
        and r.get("reader") == identity.reader
        and intent.same(r.get("args"), identity.args)
    ]
    if len(found) != 1 or "error" in found[0]:
        msg = f"{table.device}: missing, failed or ambiguous reading for {identity.args!r}"
        raise ValueError(msg)
    return Selected(
        device=table.device,
        platform="mikrotik_routeros",
        item=table.item,
        reading=identity,
        replies=found[0]["replies"],
    )


def _source(folder: Path, plan: Plan) -> Source:
    report, differs = intent.replay_directory(folder)
    if differs:
        msg = f"{folder}: replay differs from the saved results"
        raise ValueError(msg)
    if report.evidence["format"] not in (intent.EVIDENCE_FORMAT, intent.WATCH_FORMAT):
        msg = "select a single reading, not a repeated intent run"
        raise ValueError(msg)
    return Source(
        name=folder.name,
        verdict=report.verdict,
        tables=[_select(t, report) for t in plan.tables],
    )


def _index(table: Table, selected: Selected) -> dict[str, Row]:
    if (
        selected.device != table.device
        or selected.item != table.item
        or (
            table.reading
            and not intent.same(
                table.reading.model_dump(), selected.reading.model_dump()
            )
        )
    ):
        msg = "saved selection differs from the plan"
        raise ValueError(msg)
    command = menu_print(str(selected.reading.args[0]))
    raw = intent.load_json(intent.reply_output(selected.replies, command))
    rows = [raw] if isinstance(raw, dict) else raw
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        msg = "expected a complete JSON table"
        raise ValueError(msg)
    result = {}
    for row in rows:
        key = _key(row, table.key)
        if key in result:
            msg = f"duplicate row key {key}"
            raise ValueError(msg)
        result[key] = row
    return result


def _uptime(value: Any) -> int:
    """Compare RouterOS durations in nanoseconds, without a wall clock."""
    match = re.fullmatch(
        r"(?:(\d+)w)?(?:(\d+)d)?(\d+):([0-5]\d):([0-5]\d)(?:\.(\d{1,9}))?",
        value if isinstance(value, str) else "",
    )
    if not match:
        msg = f"unrecognized RouterOS uptime {value!r}"
        raise ValueError(msg)
    weeks, days, hours, minutes, seconds = (int(n or 0) for n in match.groups()[:5])
    whole = (((weeks * 7 + days) * 24 + hours) * 60 + minutes) * 60 + seconds
    return whole * 1_000_000_000 + int((match[6] or "").ljust(9, "0"))


def _judge(table: Table, before: Selected, after: Selected) -> Row:
    if before.reading.args[0] != after.reading.args[0]:
        msg = "the selected readings are for different menus"
        raise ValueError(msg)
    old, new = _index(table, before), _index(table, after)
    failures: list[str] = []
    errors: list[str] = []
    for label, planned, actual in (
        ("addition", table.add, new.keys() - old.keys()),
        ("removal", table.remove, old.keys() - new.keys()),
    ):
        required = {_key(r, table.key) for r in planned}
        failures.extend(f"missing {label}: {k}" for k in sorted(required - actual))
        failures.extend(f"unexpected {label}: {k}" for k in sorted(actual - required))
    for key in sorted(old.keys() & new.keys()):
        for field in table.unchanged + table.nondecreasing:
            left, right = old[key].get(field), new[key].get(field)
            if left is None or right is None:
                errors.append(f"{key}: missing {field}")
                continue
            try:
                if field in table.unchanged:
                    wrong = not intent.same(left, right)
                else:
                    wrong = _uptime(right) < _uptime(left)
            except ValueError as error:
                errors.append(f"{key}: {error}")
                continue
            if wrong:
                failures.append(f"{key}: {field} changed from {left!r} to {right!r}")
    return {
        "before": len(old),
        "after": len(new),
        "added": [json.loads(k) for k in sorted(new.keys() - old.keys())],
        "removed": [json.loads(k) for k in sorted(old.keys() - new.keys())],
        "failures": failures,
        "errors": errors,
        "verdict": "fail" if failures else "error" if errors else "pass",
    }


def judge(saved: Comparison) -> Row:
    """Use exactly the same table comparison when reading a saved comparison."""
    results = []
    for table, before, after in zip(
        saved.plan.tables, saved.before.tables, saved.after.tables, strict=True
    ):
        try:
            result = _judge(table, before, after)
        except ValueError as error:
            result = {"verdict": "error", "errors": [str(error)], "failures": []}
        results.append(
            {"device": table.device, "menu": before.reading.args[0], **result}
        )
    verdicts = {r["verdict"] for r in results}
    return {
        "verdict": "fail"
        if "fail" in verdicts
        else "error"
        if "error" in verdicts
        else "pass",
        "before": {"name": saved.before.name, "verdict": saved.before.verdict},
        "after": {"name": saved.after.name, "verdict": saved.after.verdict},
        "tables": results,
    }


def _encode(value: Row) -> bytes:
    return (
        json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode()


def compare(
    before: Path, after: Path, plan_file: Path, save: Path | None = None
) -> Row:
    """Compare two ordinary intent runs, saving just the selected evidence if requested."""
    plan = Plan.model_validate(
        yaml.load(plan_file.read_text(encoding="utf-8"), Loader=intent._UniqueKeyLoader)  # noqa: S506 - SafeLoader with duplicate checks
    )
    saved = Comparison(
        format=1, plan=plan, before=_source(before, plan), after=_source(after, plan)
    )
    result = judge(saved)
    if save is not None:
        for folder in (before, after):
            if save.resolve().is_relative_to(folder.resolve()):
                msg = "save the comparison outside both source runs"
                raise ValueError(msg)
        save.mkdir(mode=0o700, parents=True, exist_ok=False)
        (save / FILE).write_bytes(_encode(saved.model_dump()))
        (save / intent.RESULTS_FILE).write_bytes(_encode(result))
    return result


def replay(folder: Path) -> Row:
    """Re-evaluate the selected raw replies without opening either source directory."""
    saved = Comparison.model_validate(
        intent.load_json((folder / FILE).read_text(encoding="utf-8"))
    )
    result = judge(saved)
    if _encode(result) != (folder / intent.RESULTS_FILE).read_bytes():
        msg = "comparison replay differs from results.json"
        raise ValueError(msg)
    return result
