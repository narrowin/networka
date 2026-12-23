"""The MTU check of an observe step: its file form and its verdicts from a real run.

The fixture is one run of `lab_mtu.run` on a containerlab lab of four Alpine
nodes, h1 - r1 =(MTU 1370)= r2 - h2, with both hosts at MTU 1500 and nftables
on r1 and r2 setting the MSS of every SYN to 1330 (Debian kernel 7.2.12,
2026-12-18). h1:eth1 is 10.0.1.2 and h2:eth1 10.0.2.2; r1 is 10.0.1.1 towards
h1. The run checked the path h1:eth1 → h2:eth1 with `mtu: 1370`, `mss: 1330`
and `udp: true`, so it used identifiers 61441 to 61443. After it, h1 sent
three 1371-byte DF echo requests with identifier 61449, which taught it the path
MTU, then three without DF with identifier 61450 and without flushing its route
cache, so h1 fragmented those itself.
"""

import json
import shutil
from pathlib import Path

import pytest

from network_toolkit import lab_mtu, labtest, traffic

RUN = Path(__file__).parent / "fixtures" / "mtu"
LAB_RUN = Path(__file__).parent / "fixtures" / "lab-runs" / "cable-delay"
H1, H2 = "h1:eth1", "h2:eth1"
PATH = {
    "from": H1,
    "to": H2,
    "mtu": 1370,
    "router": "10.0.1.1",
    "mss": 1330,
    "udp": True,
}

needs_tshark = pytest.mark.skipif(
    shutil.which("tshark") is None, reason="the check decodes captures with TShark"
)


def _events() -> list[dict]:
    return [
        json.loads(line) for line in (RUN / "events.jsonl").read_text().splitlines()
    ]


def _window(events: list[dict]) -> traffic.Window:
    marks = {e["name"]: e["epoch_ns"] for e in events}
    return traffic.Window("Path MTU", marks["step_start"], marks["steps_end"])


@pytest.fixture(scope="module")
def frames() -> dict[str, list[lab_mtu.Packet]]:
    if shutil.which("tshark") is None:
        pytest.skip("the check decodes captures with TShark")
    return {p: lab_mtu.decode(RUN / f"{p.replace(':', '-')}.pcap") for p in (H1, H2)}


def _judge(frames, events=None, invalid=None, first=lab_mtu.FIRST_IDENT, **change):
    events = _events() if events is None else events
    raw = {key: value for key, value in {**PATH, **change}.items() if value is not None}
    paths = lab_mtu.parse([raw], first)
    return lab_mtu.proof(paths, events, frames, _window(_events()), invalid or {})


@needs_tshark
def test_a_path_with_the_mtu_fragmentation_and_clamping_passes(frames) -> None:
    result = _judge(frames)

    assert result["verdict"] == "pass"
    [path] = result["paths"]
    rows = {(r["protocol"], r["expect"]): r for r in path["sets"]}
    assert set(rows) == {
        (protocol, expect)
        for protocol in ("icmp", "udp")
        for expect in ("delivered", "fragmentation_needed", "fragmented")
    }
    needed = rows["icmp", "fragmentation_needed"]
    assert (needed["size"], needed["sent"], needed["answered"]) == (1371, 3, 0)
    assert needed["icmp"] == [{"router": "10.0.1.1", "mtu": 1370}]
    assert rows["udp", "fragmentation_needed"]["icmp"] == needed["icmp"]
    fragmented = rows["udp", "fragmented"]
    assert (fragmented["arrived_fragmented"], fragmented["answered"]) == (3, None)
    assert rows["icmp", "delivered"]["arrived_whole"] == 3
    assert [(r["from"], r["offered"], r["arrived"]) for r in path["mss"]] == [
        (H1, [1460], [1330]),
        (H2, [1460], [1330]),
    ]


@needs_tshark
def test_icmp_from_another_router_fails(frames) -> None:
    result = _judge(frames, router="10.0.2.1")

    assert result["verdict"] == "fail"
    assert (
        "ICMP gave MTU 1370 from 10.0.1.1, not MTU 1370 from 10.0.2.1"
        in result["reason"]
    )


@needs_tshark
def test_an_mss_above_the_limit_fails(frames) -> None:
    result = _judge(frames, mss=1300)

    assert result["verdict"] == "fail"
    assert "a SYN arrived at h2:eth1 with MSS 1330, above 1300" in result["reason"]


@needs_tshark
def test_a_sender_offering_the_limit_cannot_show_clamping(frames) -> None:
    result = _judge(frames, mss=1460)

    assert result["verdict"] == "error"
    assert "offered MSS 1460, within 1460" in result["reason"]


@needs_tshark
def test_packets_the_sender_fragmented_itself_prove_nothing(frames) -> None:
    events = _events()
    # Identifiers 61449 and 61450 are the second and third set of a path from 61448.
    for ident in (61449, 61450):
        events.append(
            {"name": "mtu_sent", "step": "Path MTU", "ident": ident, "protocol": "icmp"}
        )
    result = _judge(frames, events, first=61448, udp=None, mss=None)

    [path] = result["paths"]
    assert [r["verdict"] for r in path["sets"]] == ["error", "pass", "error"]
    assert (
        "ICMP 1371 bytes without DF: h1:eth1 fragmented 3 of 3 itself"
        in result["reason"]
    )


@needs_tshark
def test_packets_without_their_send_event_are_an_error(frames) -> None:
    events = [e for e in _events() if e["name"] != "mtu_sent"]

    result = _judge(frames, events)

    assert result["verdict"] == "error"
    assert "the packets were not sent" in result["reason"]


@needs_tshark
def test_an_unusable_capture_is_an_error(frames) -> None:
    result = _judge(frames, invalid={H2: "the capture dropped packets"})

    assert result["verdict"] == "error"
    assert "h2:eth1: the capture dropped packets" in result["reason"]


def _load(tmp_path: Path, mtu: str, action: str = "{observe: true}") -> labtest.LabTest:
    (tmp_path / "lab").mkdir()
    (tmp_path / "tests").mkdir()
    shutil.copy(LAB_RUN / "lab.yaml", tmp_path / "lab" / "lab.yaml")
    test = tmp_path / "tests" / "mtu.yaml"
    step = f"""
  - name: Path MTU
    action: {action}
    hold_s: 1
    max_outage_s: {{host1-to-host2: 0, host2-to-host3: 0}}
    expected: The tunnel MTU is enforced.
    mtu: {mtu}
"""
    test.write_text((LAB_RUN / "test.yaml").read_text() + step)
    return labtest.load_test(test)


def test_each_path_takes_three_identifiers(tmp_path: Path) -> None:
    mtu = "[{from: host1:bond0, to: host2:bond0, mtu: 1370}, {from: host2:bond0, to: host1:bond0, mtu: 1370, udp: true, mss: 1330, port: 502}]"

    test = _load(tmp_path, mtu)

    first, second = test.steps[-1].mtu
    assert first == lab_mtu.Path(
        "host1:bond0", "host2:bond0", 1370, lab_mtu.FIRST_IDENT
    )
    assert second.ident == lab_mtu.FIRST_IDENT + 3
    assert (second.mss, second.udp, second.port) == (1330, True, 502)
    assert [(c.protocol, c.size, c.df) for c in lab_mtu.packet_sets(first)] == [
        ("icmp", 1370, True),
        ("icmp", 1371, True),
        ("icmp", 1371, False),
    ]


@pytest.mark.parametrize(
    ("mtu", "message"),
    [
        (
            "[{from: a:e1, to: b:e1, mtu: 60}]",
            "mtu must be a whole number from 68 to 65534",
        ),
        ("[{from: 5, to: b:e1, mtu: 1370}]", "from must be written node:interface"),
        (
            "[{from: a:e1, to: b:e1, mtu: 1370, udp: yes please}]",
            "udp must be true or false",
        ),
        ("[{from: a:e1, to: b:e1, mtu: 1370, size: 1400}]", "unknown keys: size"),
        ("[]", "mtu needs a nonempty list of paths"),
    ],
)
def test_a_path_is_refused_with_its_reason(
    tmp_path: Path, mtu: str, message: str
) -> None:
    with pytest.raises(labtest.LabTestError, match=message):
        _load(tmp_path, mtu)


def test_mtu_requires_an_observe_step(tmp_path: Path) -> None:
    with pytest.raises(labtest.LabTestError, match="mtu requires an observe step"):
        _load(tmp_path, "[{from: a:e1, to: b:e1, mtu: 1370}]", "{power_off: switch1}")


def test_identifiers_beyond_65535_are_refused() -> None:
    paths = [{"from": "a:e1", "to": "b:e1", "mtu": 1370}] * 2

    with pytest.raises(ValueError, match="at most 1365 MTU paths"):
        lab_mtu.parse(paths, 65532)
