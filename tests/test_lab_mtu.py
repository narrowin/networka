"""The MTU check of an observe step: its file form and its verdicts from real captures.

The captures come from Linux network namespaces h1 - r1 =(MTU 1370)= r2 - h2 with
both hosts at MTU 1500 and nftables on r1 and r2 setting the MSS of every SYN
to 1330 (Debian kernel 7.2.12, iputils 20240905, tcpdump, 2026-12-18). h1e is
10.0.1.2 and h2e 10.0.2.2; r1 is 10.0.1.1 towards h1. h1 sent, in this order:

- ident 61441: 2 pings of 1400 bytes with `-M probe` (DF). r1 answered each with
  ICMP fragmentation needed, MTU 1370.
- ident 61442: 2 pings of 1400 bytes with `-M dont` while h1 still held the path
  MTU of 1370 that ident 61441 taught it, so h1 fragmented them itself.
- ident 61443: the same after `ip route flush cache`: they left whole, r1
  fragmented them, h2 answered and r2 fragmented the replies.
- ident 61444: 2 pings of 1300 bytes with `-M do`, delivered whole.
- one TCP connection to 10.0.2.2 port 9: the SYN left with MSS 1460 and arrived
  with 1330, and h2 refused it.
"""

import shutil
from pathlib import Path

import pytest

from network_toolkit import lab_mtu, labtest, traffic

CAPTURES = Path(__file__).parent / "fixtures" / "mtu"
RUN = Path(__file__).parent / "fixtures" / "lab-runs" / "cable-delay"
H1, H2 = "h1:h1e", "h2:h2e"
EVERYTHING = traffic.Window("Path MTU", 0, 1 << 62)

needs_tshark = pytest.mark.skipif(
    shutil.which("tshark") is None, reason="the check decodes captures with TShark"
)


def _ping(ident: int, **fields: object) -> lab_mtu.Ping:
    raw = {"from": H1, "to": H2, "size": 1400, "df": True, **fields}
    return lab_mtu.parse({"pings": [raw]}, ident).pings[0]


def _sent(ping: lab_mtu.Ping) -> dict[str, object]:
    return {
        "name": "mtu_ping",
        "step": EVERYTHING.name,
        "ident": ping.ident,
        "source": ping.source,
        "destination": ping.destination,
        "address": "10.0.2.2",
    }


def _connected(port: int = 9) -> dict[str, object]:
    return {
        "name": "mss_connect",
        "step": EVERYTHING.name,
        "source": H1,
        "destination": H2,
        "source_address": "10.0.1.2",
        "address": "10.0.2.2",
        "port": port,
    }


@pytest.fixture(scope="module")
def frames() -> dict[str, list[lab_mtu.Packet]]:
    if shutil.which("tshark") is None:
        pytest.skip("the check decodes captures with TShark")
    return {
        point: lab_mtu.decode(CAPTURES / f"{point.replace(':', '-')}.pcap")
        for point in (H1, H2)
    }


def _judge(
    check: lab_mtu.MtuCheck,
    frames: dict[str, list[lab_mtu.Packet]],
    events: list[dict[str, object]],
    invalid: dict[str, str] | None = None,
) -> dict:
    return lab_mtu.proof(check, events, frames, EVERYTHING, invalid or {})


@needs_tshark
def test_a_df_ping_gets_fragmentation_needed_with_the_next_hop_mtu(frames) -> None:
    ping = _ping(
        61441,
        outcome="fragmentation_needed",
        next_hop_mtu=1370,
        router="10.0.1.1",
    )
    check = lab_mtu.MtuCheck((ping,), ())

    result = _judge(check, frames, [_sent(ping)])

    assert result["verdict"] == "pass"
    [row] = result["pings"]
    assert row["sent"] == 2
    assert row["replies"] == 0
    assert row["fragmentation_needed"] == [{"router": "10.0.1.1", "mtu": 1370}]


@needs_tshark
def test_fragmentation_needed_fails_on_another_mtu_or_router(frames) -> None:
    ping = _ping(
        61441,
        outcome="fragmentation_needed",
        next_hop_mtu=1400,
        router="10.0.2.1",
    )

    result = _judge(lab_mtu.MtuCheck((ping,), ()), frames, [_sent(ping)])

    assert result["verdict"] == "fail"
    assert "MTU 1370 from 10.0.1.1" in result["reason"]


@needs_tshark
def test_a_ping_without_df_is_fragmented_on_the_way_and_answered(frames) -> None:
    ping = _ping(61443, df=False, outcome="fragmented")

    result = _judge(lab_mtu.MtuCheck((ping,), ()), frames, [_sent(ping)])

    assert result["verdict"] == "pass"
    [row] = result["pings"]
    assert (row["sent"], row["replies"], row["arrived_fragmented"]) == (2, 2, 2)


@needs_tshark
def test_a_fragmented_ping_fails_when_it_must_arrive_whole(frames) -> None:
    ping = _ping(61443, df=False, outcome="delivered")

    result = _judge(lab_mtu.MtuCheck((ping,), ()), frames, [_sent(ping)])

    assert result["verdict"] == "fail"
    assert "2 of 2 pings arrived at h2:h2e in fragments" in result["reason"]


@needs_tshark
def test_a_ping_the_sender_fragmented_itself_proves_nothing(frames) -> None:
    ping = _ping(61442, df=False, outcome="fragmented")

    result = _judge(lab_mtu.MtuCheck((ping,), ()), frames, [_sent(ping)])

    assert result["verdict"] == "error"
    assert "h1:h1e fragmented 2 of 2 pings itself" in result["reason"]


@needs_tshark
def test_a_ping_within_the_mtu_is_delivered_whole(frames) -> None:
    ping = _ping(61444, size=1300, outcome="delivered")

    result = _judge(lab_mtu.MtuCheck((ping,), ()), frames, [_sent(ping)])

    assert result["verdict"] == "pass"


@needs_tshark
def test_a_ping_of_another_size_than_asked_is_an_error(frames) -> None:
    ping = _ping(61444, size=1400, outcome="delivered")

    result = _judge(lab_mtu.MtuCheck((ping,), ()), frames, [_sent(ping)])

    assert result["verdict"] == "error"
    assert "1300 bytes" in result["reason"]


@needs_tshark
def test_the_mss_of_the_arriving_syn_is_clamped(frames) -> None:
    mss = lab_mtu.parse({"mss": [{"from": H1, "to": H2, "max": 1330}]}, 1).mss

    result = _judge(lab_mtu.MtuCheck((), mss), frames, [_connected()])

    assert result["verdict"] == "pass"
    [row] = result["mss"]
    assert (row["offered"], row["arrived"]) == ([1460], [1330])


@needs_tshark
def test_an_mss_above_the_limit_fails(frames) -> None:
    mss = lab_mtu.parse({"mss": [{"from": H1, "to": H2, "max": 1300}]}, 1).mss

    result = _judge(lab_mtu.MtuCheck((), mss), frames, [_connected()])

    assert result["verdict"] == "fail"
    assert "MSS 1330" in result["reason"]


@needs_tshark
def test_a_sender_offering_the_limit_cannot_show_clamping(frames) -> None:
    mss = lab_mtu.parse({"mss": [{"from": H1, "to": H2, "max": 1460}]}, 1).mss

    result = _judge(lab_mtu.MtuCheck((), mss), frames, [_connected()])

    assert result["verdict"] == "error"
    assert "offered MSS 1460" in result["reason"]


@needs_tshark
def test_an_unusable_capture_is_an_error(frames) -> None:
    ping = _ping(61444, size=1300, outcome="delivered")
    check = lab_mtu.MtuCheck((ping,), ())

    result = _judge(check, frames, [_sent(ping)], {H2: "the capture dropped packets"})

    assert result["verdict"] == "error"
    assert "h2:h2e: the capture dropped packets" in result["reason"]


def _observe_step(mtu: str) -> str:
    return f"""
  - name: Path MTU
    action: {{observe: true}}
    hold_s: 1
    max_outage_s: {{host1-to-host2: 0, host2-to-host3: 0}}
    expected: The tunnel MTU is enforced.
    mtu:
{mtu}"""


def _load(tmp_path: Path, step: str) -> labtest.LabTest:
    (tmp_path / "lab").mkdir()
    (tmp_path / "tests").mkdir()
    shutil.copy(RUN / "lab.yaml", tmp_path / "lab" / "lab.yaml")
    test = tmp_path / "tests" / "mtu.yaml"
    test.write_text((RUN / "test.yaml").read_text() + step)
    return labtest.load_test(test)


def test_a_step_takes_pings_and_mss_entries_with_their_own_idents(
    tmp_path: Path,
) -> None:
    pings = """      pings:
        - {from: host1:bond0, to: host2:bond0, size: 1400, df: true,
           outcome: fragmentation_needed, next_hop_mtu: 1370, router: 10.0.1.1}
        - {from: host1:bond0, to: host2:bond0, size: 1400, df: false, outcome: fragmented}
      mss:
        - {from: host1:bond0, to: host2:bond0, max: 1330}"""

    test = _load(tmp_path, _observe_step(pings))

    check = test.steps[-1].mtu
    assert check is not None
    assert [p.ident for p in check.pings] == [
        lab_mtu.FIRST_IDENT,
        lab_mtu.FIRST_IDENT + 1,
    ]
    assert check.pings[0] == lab_mtu.Ping(
        "host1:bond0",
        "host2:bond0",
        1400,
        True,
        "fragmentation_needed",
        lab_mtu.FIRST_IDENT,
        1370,
        "10.0.1.1",
    )
    assert check.mss == (lab_mtu.Mss("host1:bond0", "host2:bond0", 1330, 9),)
    assert lab_mtu.points(check) == {"host1:bond0", "host2:bond0"}


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (
            "{from: a:e1, to: b:e1, size: 1400, df: true, outcome: fragmented}",
            "fragmented needs df: false",
        ),
        (
            "{from: a:e1, to: b:e1, size: 1400, df: false, outcome: fragmentation_needed, next_hop_mtu: 1370}",
            "fragmentation_needed needs df: true",
        ),
        (
            "{from: a:e1, to: b:e1, size: 1400, df: true, outcome: fragmentation_needed}",
            "needs next_hop_mtu",
        ),
        (
            "{from: a:e1, to: b:e1, size: 1400, df: true, outcome: delivered, next_hop_mtu: 1370}",
            "next_hop_mtu belongs to outcome fragmentation_needed",
        ),
        (
            "{from: a:e1, to: b:e1, size: 40, df: true, outcome: delivered}",
            "size must be a whole number of bytes from 64 to 65535",
        ),
        (
            "{from: a:e1, to: b:e1, size: 1400, df: yes please, outcome: delivered}",
            "df must be true or false",
        ),
    ],
)
def test_a_ping_entry_is_refused_with_its_reason(
    tmp_path: Path, entry: str, message: str
) -> None:
    with pytest.raises(labtest.LabTestError, match=message):
        _load(tmp_path, _observe_step(f"      pings:\n        - {entry}"))


def test_mtu_requires_an_observe_step(tmp_path: Path) -> None:
    step = _observe_step(
        "      mss:\n        - {from: a:e1, to: b:e1, max: 1330}"
    ).replace("action: {observe: true}", "cable: host1:eth2\n    state: down")

    with pytest.raises(labtest.LabTestError, match="mtu requires an observe step"):
        _load(tmp_path, step)
