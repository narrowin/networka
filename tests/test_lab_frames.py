"""The frame-rate check: its file form and its verdicts on hand-made frames."""

import pytest

from network_toolkit import lab_frames, lab_schema

NS = lab_frames.SECOND_NS
RAW = {
    "name": "mlag-sync",
    "ethertype": 0x88B5,
    "points": ["switch1:eth1", "switch2:eth1"],
    "max_frames": 300,
    "window_s": 10,
}
A, B = "switch1:eth1", "switch2:eth1"


def _check(**change) -> lab_frames.Check:
    [check] = lab_frames.parse([{**RAW, **change}])
    return check


def _frames(count: int, span_s: float = 9.0, start_s: float = 100.0):
    """`count` frames spread evenly over `span_s` seconds, from two senders."""
    step = span_s * NS / max(count - 1, 1)
    return tuple(
        lab_frames.Frame(round(start_s * NS + n * step), f"52:54:00:00:00:0{n % 2}")
        for n in range(count)
    )


def _judge(a, b=lab_frames.MISSING, **change) -> dict:
    check = _check(**change)
    [result] = lab_frames.proof([check], {check.name: {A: a, B: b}})
    return result


def test_parse_reads_one_check() -> None:
    assert _check() == lab_frames.Check("mlag-sync", 0x88B5, (A, B), 300, 10.0)
    assert lab_frames.points([_check()]) == {A, B}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"ethertype": 0x05FF}, "ethertype must be a whole number from 0x0600"),
        ({"ethertype": "0x88B5"}, "ethertype must be a whole number"),
        ({"ethertype": True}, "ethertype must be a whole number"),
        ({"points": []}, "points must be a nonempty list"),
        ({"points": [A, A]}, "points repeat a point"),
        ({"points": ["switch1"]}, "written node:interface"),
        ({"max_frames": 0}, "max_frames must be a whole number of frames, 1 or more"),
        ({"max_frames": 1.5}, "max_frames must be a whole number"),
        ({"window_s": 0}, "window_s must be a number of seconds above 0"),
        ({"name": " "}, "name must be text"),
        ({"limit": 3}, "unknown field limit"),
    ],
)
def test_parse_refuses_a_wrong_check(change: dict, message: str) -> None:
    with pytest.raises((ValueError, lab_frames.lab.LabError), match=message):
        lab_frames.parse([{**RAW, **change}])


def test_parse_refuses_a_missing_field_and_a_repeated_name() -> None:
    with pytest.raises(ValueError, match="missing field window_s"):
        lab_frames.parse([{k: v for k, v in RAW.items() if k != "window_s"}])
    with pytest.raises(ValueError, match="'mlag-sync' is used twice"):
        lab_frames.parse([RAW, RAW])
    with pytest.raises(ValueError, match="needs a list of checks"):
        lab_frames.parse([])


def test_a_window_holds_the_frames_less_than_its_length_apart() -> None:
    at = [0, 4, 9.999, 10, 10.5, 30]
    frames = [lab_frames.Frame(round(s * NS), "a") for s in at]
    # 4 s to 10.5 s is the fullest 10 s; the frame at 10 s is outside the first.
    assert lab_frames.highest(frames, 10 * NS) == (4, 4 * NS)
    assert lab_frames.highest([], 10 * NS) == (0, None)


def test_the_limit_itself_passes_and_one_frame_more_fails() -> None:
    at_limit = _judge(lab_frames.Capture(_frames(300)))
    assert at_limit["verdict"] == "pass"
    assert "reason" not in at_limit
    assert at_limit["points"][0]["highest_window"] == 300

    above = _judge(lab_frames.Capture(_frames(301)))
    assert above["verdict"] == "fail"
    assert above["reason"] == f"{A}: 301 frames in 10 s, above the limit of 300"
    assert above["points"][0]["sources"] == {
        "52:54:00:00:00:00": 151,
        "52:54:00:00:00:01": 150,
    }


def test_frames_spread_wider_than_the_window_pass() -> None:
    # 600 frames in 30 s are 200 in any 10 s.
    spread = _judge(lab_frames.Capture(_frames(600, span_s=30)))
    assert spread["verdict"] == "pass"
    assert spread["points"][0]["highest_window"] == 200


def test_one_sound_point_decides_and_either_point_can_fail() -> None:
    sound = lab_frames.Capture(_frames(40))
    assert _judge(lab_frames.MISSING, sound)["verdict"] == "pass"
    assert (
        _judge(sound, lab_frames.Capture(_frames(40), "dropped"))["verdict"] == "pass"
    )
    storm = lab_frames.Capture(_frames(5000))
    assert _judge(sound, storm)["verdict"] == "fail"


def test_a_capture_in_doubt_is_error_below_the_limit_and_fail_above_it() -> None:
    doubt = "the capture dropped frames or reports no drop count"
    below = _judge(lab_frames.Capture(_frames(40), doubt))
    assert below["verdict"] == "error"
    assert below["reason"] == f"{A}: {doubt}; {B}: no capture"

    above = _judge(lab_frames.Capture(_frames(301), doubt))
    assert above["verdict"] == "fail"


def test_missing_evidence_is_error_and_never_pass() -> None:
    none_seen = _judge(lab_frames.Capture(()))
    assert none_seen["verdict"] == "error"
    assert "no frame of EtherType 0x88b5 in the whole capture" in none_seen["reason"]

    no_capture = _judge(lab_frames.MISSING, lab_frames.MISSING)
    assert no_capture["verdict"] == "error"
    assert no_capture["reason"] == f"{A}: no capture; {B}: no capture"

    one_stopped = _judge(lab_frames.STOPPED, lab_frames.MISSING)
    assert one_stopped["verdict"] == "error"


def test_a_cable_between_two_stopped_switches_gets_no_verdict() -> None:
    stopped = _judge(lab_frames.STOPPED, lab_frames.STOPPED)
    assert stopped["verdict"] is None
    assert stopped["reason"] == "not captured: the test stops the switch of every point"
    assert [row["verdict"] for row in stopped["points"]] == [None, None]

    # The other end still decides when the test stops one switch only.
    survivor = _judge(lab_frames.STOPPED, lab_frames.Capture(_frames(40)))
    assert survivor["verdict"] == "pass"


def test_the_lab_file_schema_knows_the_key() -> None:
    schema = lab_schema.lab_file_schema()
    assert "frame_rate" in schema["properties"]
    check = schema["$defs"]["frame_rate_check"]
    assert check["required"] == list(RAW)
    assert check["additionalProperties"] is False
