"""RouterOS ping and menu checks, including their saved reading keys."""

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from network_toolkit import intent
from network_toolkit.api.run import DeviceCommandResult
from network_toolkit.config import DeviceConfig, NetworkConfig
from network_toolkit.platforms.mikrotik_routeros.intent import (
    check_property,
    menu_print,
    ping_command,
)

ROS = "mikrotik_routeros"
BFD = "/routing/bfd/session"
BGP = "/routing/bgp/session"


def _run_and_replay(
    folder: Path, items: list[intent.IntentItem], command: str, rows: list[dict]
) -> tuple[list[intent.IntentResult], list]:
    """Require one command and one saved reading for these items."""
    client = MagicMock()
    client.config = NetworkConfig(
        devices={"r1": DeviceConfig(host="192.0.2.1", device_type=ROS)}
    )
    client.run.return_value = MagicMock(
        command_results=[DeviceCommandResult("r1", command, json.dumps(rows))]
    )
    report = intent.run_intent(client, items, folder)
    client.run.assert_called_once()
    assert client.run.call_args.args == ("r1", command)
    replay, differences = intent.replay_directory(folder)
    assert not differences
    assert report.results == replay.results
    evidence = json.loads((folder / "evidence.json").read_text())
    (reading,) = evidence["devices"]["r1"]["readings"]
    assert json.loads(reading["replies"][command]["output"]) == rows
    return [result for _, result in report.results], reading["args"]


def test_df_refusal_from_intermediate_router(tmp_path: Path) -> None:
    # CHR 7.26rc4, Small lab. The first reply has a TTL and a time despite the refusal.
    rows = [
        {
            ".id": "*0",
            "host": "10.0.10.1",
            "seq": 0,
            "size": 576,
            "status": "fragmentation needed and DF set",
            "time": "00:00:00",
            "ttl": 64,
        },
        {".id": "*1", "seq": 1, "status": "packet too large and cannot be fragmented"},
        {".id": "*2", "seq": 2, "status": "packet too large and cannot be fragmented"},
    ]
    params = {
        "dest": "198.51.100.6",
        "count": 3,
        "interval_ms": 200,
        "src_address": "10.0.10.251",
        "size": 1371,
        "do_not_fragment": True,
    }
    command = (
        ":put [:serialize to=json options=json.no-string-conversion "
        "[/ping address=198.51.100.6 count=3 interval=200ms src-address=10.0.10.251 "
        "size=1371 do-not-fragment as-value]]"
    )
    lost = {"received": 0, "reachable": False}
    items = [
        intent.IntentItem("r1", "ping", {"received": 3, "reachable": True}, params),
        intent.IntentItem("r1", "ping", lost, params),
    ]
    results, args = _run_and_replay(tmp_path / "df", items, command, rows)
    assert args == ["198.51.100.6", 3, None, None, 200, "10.0.10.251", 1371, True]
    assert [(r.verdict, r.observed) for r in results] == [
        ("fail", lost),
        ("pass", lost),
    ]


@pytest.mark.parametrize(
    ("df", "host", "status"),
    [
        (False, "10.0.10.1", "fragmentation needed and DF set"),
        (True, "10.0.10.1", "echo reply"),
        (True, "unknown", "fragmentation needed and DF set"),
    ],
)
def test_unrelated_ping_reply_is_error(df: bool, host: str, status: str) -> None:
    command = ping_command("198.51.100.6", 1, do_not_fragment=df)
    row = {"seq": 0, "host": host, "status": status}
    evidence = {
        command: {"command": command, "output": json.dumps([row]), "error": None}
    }
    result = intent.check_ping(
        evidence, ROS, "198.51.100.6", 1, None, {"received": 0}, do_not_fragment=df
    )
    assert result.verdict == "error"


def test_ping_source_and_size_without_df() -> None:
    assert "count=3 as-value" in ping_command("198.51.100.5", 3)
    command = ping_command(
        "198.51.100.5", 3, src_address="10.0.10.251", size=1371, do_not_fragment=False
    )
    assert "count=3 src-address=10.0.10.251 size=1371 as-value" in command
    command = ping_command(
        "2001:db8:10::1", 3, src_address="2001:db8:10::251", size=1370
    )
    assert "count=3 src-address=2001:db8:10::251 size=1370 as-value" in command


@pytest.mark.parametrize(
    "options",
    [
        {"src_address": "::1"},
        {"size": 27},
        {"dest": "::1", "size": 47},
        {"size": 65536},
        {"size": "1370"},
        {"do_not_fragment": 1},
        {"dest": "::1", "do_not_fragment": False},
    ],
)
def test_invalid_ping_options(options: dict) -> None:
    params = {"dest": "198.51.100.5", "count": 3, **options}
    with pytest.raises(intent.IntentError):
        intent.validate_check(ROS, "ping", params, {"received": 3})


@pytest.mark.parametrize("dest, size", [("192.0.2.1", 28), ("::1", 48), ("::1", 65535)])
def test_ping_size_includes_bounds(dest: str, size: int) -> None:
    params = {"dest": dest, "count": 1, "size": size}
    intent.validate_check(ROS, "ping", params, {"received": 1})
    assert f"size={size} as-value" in ping_command(**params)


def test_property_uses_literal_keys_and_preserves_reading_key(tmp_path: Path) -> None:
    rows = [
        {".id": "*1", "remote.address": "192.0.2.1", "remote.as": 64512},
        {".id": "*2", "remote.address": "192.0.2.2", "remote.as": 64512},
    ]
    where = {"remote.address": "192.0.2.1"}
    params = {"menu": BGP, "where": where, "name": "remote.as"}
    item = intent.IntentItem("r1", "property", 64512, params)
    command = menu_print(BGP)
    results, args = _run_and_replay(tmp_path / "bgp", [item], command, rows)
    assert args == [BGP, where, "remote.as"]
    assert results[0].verdict == "pass"
    evidence = {
        command: {"command": command, "output": json.dumps(rows), "error": None}
    }
    assert check_property(evidence, BGP, where, ".id", "*1").verdict == "pass"
    for selector in ({"remote.as": 64512}, {"remote.address": "192.0.2.3"}):
        assert check_property(evidence, BGP, selector, ".id", "*1").verdict == "error"


@pytest.mark.parametrize("key", ["remote..as", "remote.", "..id"])
def test_property_rejects_empty_segments(key: str) -> None:
    params = {"menu": BGP, "where": {".id": "*1"}, "name": "remote.as"}
    for invalid in ({"name": key}, {"where": {key: 64512}}):
        with pytest.raises(intent.IntentError):
            intent.validate_check(ROS, "property", params | invalid, 64512)


@pytest.mark.parametrize("expected", [False, -1, "0", 1.5])
def test_property_count_requires_nonnegative_integer(expected: object) -> None:
    params = {"menu": BFD, "where": {"state": "down"}}
    with pytest.raises(intent.IntentError):
        intent.validate_check(ROS, "property_count", params, expected)


def test_property_count_and_all_share_one_complete_menu(tmp_path: Path) -> None:
    rows = [
        {"vrf": "swa", "state": "up"},
        {"vrf": "swa", "state": "down"},
        {"vrf": "swb", "state": "up"},
    ]
    items = [
        intent.IntentItem(
            "r1", "property_count", 2, {"menu": BFD, "where": {"state": "up"}}
        ),
        intent.IntentItem(
            "r1", "property_count", 0, {"menu": BFD, "where": {"state": "down"}}
        ),
        intent.IntentItem(
            "r1",
            "property_all",
            "up",
            {"menu": BFD, "where": {"vrf": "swa"}, "name": "state"},
        ),
        intent.IntentItem(
            "r1",
            "property_all",
            "up",
            {"menu": BFD, "where": {"vrf": "swb"}, "name": "state"},
        ),
    ]
    results, args = _run_and_replay(tmp_path / "bfd", items, menu_print(BFD), rows)
    assert args == [BFD]
    assert [(r.verdict, r.observed) for r in results] == [
        ("pass", 2),
        ("fail", 1),
        ("fail", "down"),
        ("pass", "up"),
    ]


@pytest.mark.parametrize(
    ("check", "rows", "where", "verdict"),
    [
        ("property_count", [{"state": "up"}], {"state": "down"}, "pass"),
        ("property_count", [], {"state": "down"}, "error"),
        ("property_count", [{"state": "up"}, {}], {"state": "down"}, "error"),
        ("property_count", [{"state": "up"}], {"state": False}, "error"),
        ("property_count", [{"vrf": "swa"}], {"vrf": "missing"}, "error"),
        ("property_all", [{"state": "up"}], {"state": "down"}, "error"),
        ("property_all", [{"vrf": "swa"}], {"vrf": "swa"}, "error"),
        (
            "property_all",
            [{"vrf": "swa"}, {"vrf": "swa", "state": "down"}],
            {"vrf": "swa"},
            "fail",
        ),
    ],
)
def test_property_row_evidence(
    check: str, rows: list, where: dict, verdict: str
) -> None:
    params = {"menu": BFD, "where": where}
    expected = 0 if check == "property_count" else "up"
    if check == "property_all":
        params["name"] = "state"
    command = menu_print(BFD)
    evidence = {
        command: {"command": command, "output": json.dumps(rows), "error": None}
    }
    definition = intent.validate_check(ROS, check, params, expected)
    result = definition.evaluate(evidence, ROS, params, expected)
    assert result.verdict == verdict


@pytest.mark.parametrize(
    ("check", "bound", "limit", "values", "verdict"),
    [
        ("property_number", "below", 180, [179.9], "pass"),
        ("property_number", "below", 180, [180], "fail"),
        ("property_number", "above", -1.5, [-1.5], "fail"),
        ("property_number", "at_most", 180, [180, 179], "pass"),
        ("property_number", "at_least", 0, [0, 1], "pass"),
        ("property_number", "at_least", 0, [None, -1], "fail"),
        ("property_number", "below", 180, [True], "error"),
        ("property_number", "below", 180, ["170"], "error"),
        ("property_number", "below", 180, [], "error"),
        ("property_duration", "below", "3m", ["00:02:59.999999999"], "pass"),
        ("property_duration", "below", "3m", ["00:03:00"], "fail"),
        ("property_duration", "at_most", "180s", ["00:03:00"], "pass"),
        ("property_duration", "at_most", "180s", ["00:03:00.000000001"], "fail"),
        ("property_duration", "above", "1w", ["1w1d00:00:01"], "pass"),
        ("property_duration", "at_least", "10ms", ["00:00:00.010"], "pass"),
        ("property_duration", "below", "3m", ["never"], "error"),
        ("property_duration", "below", "3m", ["00:02:60"], "error"),
        ("property_duration", "below", "3m", [120], "error"),
        ("property_duration", "below", "3m", [None], "error"),
        ("property_duration", "below", "3m", ["not a time", "00:03:01"], "fail"),
    ],
)
def test_property_limits(
    check: str, bound: str, limit: object, values: list, verdict: str
) -> None:
    params = {"menu": BFD, "where": {"state": "up"}, "name": "value", bound: limit}
    rows = [{"state": "up", "value": value} for value in values]
    if values == [None]:
        rows[0].pop("value")
    command = menu_print(BFD)
    evidence = {
        command: {"command": command, "output": json.dumps(rows), "error": None}
    }
    definition = intent.validate_check(ROS, check, params, True)
    result = definition.evaluate(evidence, ROS, params, True)
    assert result.verdict == verdict
    assert result.observed is {"pass": True, "fail": False, "error": None}[verdict]
    if verdict == "fail":
        assert bound in result.reason and "value=" in result.reason


@pytest.mark.parametrize(
    ("check", "limits"),
    [
        ("property_number", {}),
        ("property_number", {"above": 0, "below": 10}),
        ("property_number", {"below": True}),
        ("property_number", {"below": "10"}),
        ("property_number", {"below": float("inf")}),
        ("property_number", {"below": float("nan")}),
        ("property_duration", {"below": 180}),
        ("property_duration", {"below": "3"}),
        ("property_duration", {"below": "-3m"}),
        ("property_duration", {"below": "3minutes"}),
        ("property_duration", {"below": "3m\n"}),
        ("property_duration", {"below": "0s", "at_most": "4m"}),
    ],
)
def test_invalid_property_limits(check: str, limits: dict) -> None:
    with pytest.raises(intent.IntentError):
        intent.validate_check(
            ROS,
            check,
            {"menu": BFD, "where": {"state": "up"}, "name": "uptime", **limits},
            True,
        )


def test_property_limits_share_menu_and_replay(tmp_path: Path) -> None:
    menu = "/interface/wireguard/peers"
    items = intent.load_intent(
        "limits.yaml",
        contents="""
- device: r1
  check: property_duration
  params: {menu: /interface/wireguard/peers, where: {disabled: false}, name: last-handshake, below: 3m}
  expected: true
- device: r1
  check: property_number
  params: {menu: /interface/wireguard/peers, where: {disabled: false}, name: rx, below: 0.5}
  expected: false
- device: r1
  check: property_count
  params: {menu: /interface/wireguard/peers, where: {disabled: false}}
  expected: 2
""",
    )
    rows = [
        {"disabled": False, "last-handshake": "00:00:21", "rx": 1},
        {"disabled": False, "last-handshake": "00:01:57", "rx": 2},
        {"disabled": True},
    ]
    results, args = _run_and_replay(tmp_path / "limits", items, menu_print(menu), rows)
    assert args == [menu]
    assert [r.verdict for r in results] == ["pass", "pass", "pass"]
