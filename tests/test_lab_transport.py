"""Transport verdicts keep socket continuity, loss and evidence quality distinct."""

import json
from pathlib import Path

import pytest

from network_toolkit import lab_transport

START = 10_000_000_000
STEP = START + 175_000_000
CUTOFF = START + 475_000_000
POINTS = [["198.51.100.20", 41061], ["192.0.2.20", 41000]]
IDENTITY = "1234567890abcdef1234567890abcdef"


def _spec(protocol: str) -> lab_transport.Spec:
    fields = (
        {"max_loss": 1, "arrival_ms": 60} if protocol == "udp" else {"max_gap_s": 0.06}
    )
    return lab_transport.parse(
        [
            {
                "name": "meter",
                "protocol": protocol,
                "from": "client:eth1",
                "to": "meter:eth1",
                "from_port": 41061,
                "to_port": 41000,
                **fields,
            }
        ]
    )[0]


def _event(kind: str, at: int, **data: object) -> dict:
    return {"event": kind, "mono_ns": at, **data}


def _evidence(
    folder: Path, *, missing: tuple[int, ...] = (), reset: bool = False
) -> list[dict]:
    directory = folder / "transport"
    directory.mkdir()
    for i, role in enumerate(("from", "to")):
        events = [
            _event(
                "opened",
                START,
                local=POINTS[i],
                peer=POINTS[1 - i],
                time_namespace_inode=9,
            )
        ]
        for n in range(10):
            stamp = START + n * 50_000_000
            # Only the judge of a TCP transport stream reads the queueing times.
            events.append(
                _event("sent", stamp, sequence=n, queued_ns=stamp + 1_000, late_ns=0)
            )
            if i == 0 or n not in missing:
                events.append(
                    _event("received", stamp + 2_000_000, sequence=n, identity=IDENTITY)
                )
        if reset and i == 0:
            events.append(_event("socket_error", STEP + 1, reason="connection reset"))
        events.extend(
            [
                _event("sender_end", CUTOFF + 5_000_000, count=10),
                _event("receiver_end", CUTOFF + 600_000_000, partial_bytes=0),
                _event("finished", CUTOFF + 600_000_000),
            ]
        )
        (directory / f"meter-{role}.jsonl").write_text(
            "".join(
                f"{json.dumps(dict(event, ordinal=number))}\n"
                for number, event in enumerate(events)
            )
        )
    return [
        {
            "name": "transport_started",
            "mono_ns": START,
            "time_namespace_inode": 9,
            "version": lab_transport.EVIDENCE_VERSION,
            "streams": {"meter": {"sockets": POINTS, "identity": IDENTITY}},
        },
        {"name": "quiet_checked", "transport_checked_at": STEP, "mono_ns": STEP},
        {"name": "step_start", "step": "Silent cut", "mono_ns": STEP},
        {"name": "steps_end", "mono_ns": CUTOFF - 50_000_000},
        {"name": "transport_cutoff", "mono_ns": CUTOFF},
    ]


def test_tcp_uses_complete_socket_evidence(tmp_path: Path) -> None:
    events = _evidence(tmp_path)
    result = lab_transport.proof([_spec("tcp")], tmp_path, events)["meter"]
    assert result["verdict"] == "pass"
    assert result["directions"]["forward"]["continuous"] is True
    assert (
        result["directions"]["forward"]["windows"]["Silent cut"]["max_receive_gap_s"]
        == 0.05
    )


def test_tcp_reset_is_fail(tmp_path: Path) -> None:
    events = _evidence(tmp_path, reset=True)
    before = {"name": "step_start", "step": "Before", "mono_ns": STEP - 50_000_000}
    events.insert(2, before)
    result = lab_transport.proof([_spec("tcp")], tmp_path, events)["meter"]
    assert result["verdict"] == "fail"
    assert result["continuous"] is False
    assert result["steps"] == {"Before": "pass", "Silent cut": "fail"}


@pytest.mark.parametrize(("missing", "expected"), [((3,), "pass"), ((4, 5), "fail")])
def test_udp_loss_counts_receiver_sequences(
    tmp_path: Path, missing: tuple[int, ...], expected: str
) -> None:
    events = _evidence(tmp_path, missing=missing)
    result = lab_transport.proof([_spec("udp")], tmp_path, events)["meter"]
    step = result["directions"]["forward"]["windows"]["Silent cut"]
    assert result["verdict"] == expected
    assert step["lost"] == len(missing)
    assert step["duplicates"] == 0
    assert step["outage_upper_s"] == pytest.approx((len(missing) + 1) * 0.05)
    reverse = result["directions"]["reverse"]
    assert reverse["windows"]["Silent cut"]["lost"] == 0


def test_missing_udp_evidence_is_error(tmp_path: Path) -> None:
    events = _evidence(tmp_path)
    (tmp_path / "transport" / "meter-to.jsonl").unlink()
    result = lab_transport.proof([_spec("udp")], tmp_path, events)["meter"]
    assert result["verdict"] == "error"


@pytest.mark.parametrize(
    "defect", ["missing receive row", "receive before send", "local overflow"]
)
def test_invalid_udp_measurement_is_error(tmp_path: Path, defect: str) -> None:
    events = _evidence(tmp_path)
    path = tmp_path / "transport" / "meter-to.jsonl"
    records = [json.loads(line) for line in path.read_text().splitlines()]
    row = next(r for r in records if r["event"] == "received" and r["sequence"] == 4)
    if defect == "missing receive row":
        records.remove(row)
    elif defect == "receive before send":
        row["mono_ns"] = START
    else:
        row.update(event="worker_error", reason="UDP receive queue overflow")
    path.write_text("".join(f"{json.dumps(record)}\n" for record in records))
    result = lab_transport.proof([_spec("udp")], tmp_path, events)["meter"]
    assert result["verdict"] == "error"


def test_udp_loss_in_settled_quiet_window_is_error(tmp_path: Path) -> None:
    events = _evidence(tmp_path, missing=(1,))
    result = lab_transport.proof([_spec("udp")], tmp_path, events)["meter"]
    assert result["verdict"] == "error"
    assert (
        result["directions"]["forward"]["windows"]["quiet window"]["verdict"] == "error"
    )


def test_tcp_start_coverage_is_required(tmp_path: Path) -> None:
    events = _evidence(tmp_path)
    events[0]["mono_ns"] -= 2_000_000_000
    result = lab_transport.proof([_spec("tcp")], tmp_path, events)["meter"]
    assert result["verdict"] == "error"
    assert "measurable pace in quiet window" in result["reason"]
    assert result["steps"]["Silent cut"] == "pass"
