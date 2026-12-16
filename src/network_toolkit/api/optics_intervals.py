# SPDX-License-Identifier: Apache-2.0
"""Compare like-for-like counter samples in a stored optics inventory."""

from collections import defaultdict
from datetime import datetime
from itertools import pairwise
from typing import Any

from network_toolkit.api.optics_models import CounterSample, CounterValue, Source

SampleKey = tuple[str, str, str, str, str, str | None, str | None, str]
Frame = dict[SampleKey, CounterSample]


def _counter_key(sample: CounterSample) -> SampleKey:
    return (
        sample.interface,
        sample.name,
        sample.native_name,
        sample.direction,
        sample.scope,
        sample.lane,
        sample.queue,
        sample.unit,
    )


def _values(
    frame: Frame,
) -> dict[SampleKey, tuple[CounterValue, str | None, int | None, bool, int | None]]:
    return {
        key: (
            sample.value,
            sample.discontinuity_id,
            sample.occupancy,
            sample.occupancy_inferred,
            sample.width_bits,
        )
        for key, sample in frame.items()
    }


def _delta(before: Any, after: Any) -> int | list[int] | None:
    if isinstance(before, int) and isinstance(after, int):
        return after - before
    if (
        isinstance(before, list)
        and isinstance(after, list)
        and len(before) == len(after)
    ):
        return [b - a for a, b in zip(before, after, strict=True)]
    return None


def _decreased(delta: int | list[int]) -> bool:
    return any(value < 0 for value in delta) if isinstance(delta, list) else delta < 0


def _interval(
    first: dict[str, Frame],
    last: dict[str, Frame],
    *,
    layer: str,
    seconds: float,
    sources: dict[str, Source],
    clear_times: dict[str, float],
    occupancy_starts: dict[int, Source],
) -> dict[str, Any]:
    before_id, before = next(iter(first.items()))
    after_id, after = next(iter(last.items()))
    changes: list[dict[str, Any]] = []
    status = "comparable"
    if any(_values(frame) != _values(before) for frame in first.values()) or any(
        _values(frame) != _values(after) for frame in last.values()
    ):
        status = "conflicting-samples"
    elif before.keys() != after.keys():
        status = "counter-layout-changed"
    elif after_id in clear_times and (
        clear_times[after_id] < clear_times.get(before_id, 0)
        or seconds >= clear_times[after_id] + 60
    ):
        status = "counter-clear"
    else:
        for key, left in before.items():
            right = after[key]
            delta = _delta(left.value, right.value)
            start = (
                occupancy_starts.get(left.occupancy)
                if left.occupancy is not None
                else None
            )
            if left.discontinuity_id != right.discontinuity_id:
                status = "interface-identity-changed"
            elif (
                left.occupancy is None
                or right.occupancy is None
                or left.occupancy_inferred
                or right.occupancy_inferred
                or start is None
                or not sources[before_id].at_or_after(start)
            ):
                status = "occupancy-unconfirmed"
            elif left.occupancy != right.occupancy:
                status = "occupancy-changed"
            elif delta is None or left.width_bits != right.width_bits:
                status = "counter-layout-changed"
            elif _decreased(delta):
                status = "counter-decrease"
            else:
                changes.append(
                    {
                        "name": left.name,
                        "native_name": left.native_name,
                        "direction": left.direction,
                        "lane": left.lane,
                        "queue": left.queue,
                        "unit": left.unit,
                        "scope": left.scope,
                        "before": left.value,
                        "after": right.value,
                        "delta": delta,
                        "occupancy_inferred": False,
                    }
                )
            if status != "comparable":
                break
    if status != "comparable":
        changes = []
    deltas = {change["name"]: change["delta"] for change in changes}
    return {
        "before": sources[before_id].reference(),
        "after": sources[after_id].reference(),
        "before_counts": {sample.name: sample.value for sample in before.values()},
        "after_counts": {sample.name: sample.value for sample in after.values()},
        "seconds": seconds,
        "status": status,
        "layer": layer,
        "series": sources[after_id].command,
        "occupancy": next(iter(after.values())).occupancy,
        "changes": changes,
        "deltas": deltas,
        "per_second": {
            name: round(delta / seconds, 6)
            if isinstance(delta, int)
            else [round(value / seconds, 6) for value in delta]
            for name, delta in deltas.items()
        },
    }


def counter_intervals(
    samples: list[CounterSample],
    sources: dict[str, Source],
    clear_times: dict[str, float],
    occupancy_starts: dict[int, Source],
) -> list[dict[str, Any]]:
    """Compare adjacent, time-compatible samples of each counter layer and command."""
    series: dict[tuple[str, str, str], dict[datetime, dict[str, Frame]]] = defaultdict(
        lambda: defaultdict(dict),
    )
    for sample in samples:
        source = sources[sample.source]
        if source.collected_at is None or source.time_basis == "unknown":
            continue
        at = source.collected_at
        frames = series[sample.series, sample.layer, source.time_basis][at]
        frames.setdefault(sample.source, {})[_counter_key(sample)] = sample
    intervals = [
        _interval(
            frames[start],
            frames[end],
            layer=layer,
            seconds=(end - start).total_seconds(),
            sources=sources,
            clear_times=clear_times,
            occupancy_starts=occupancy_starts,
        )
        for (_, layer, _), frames in sorted(series.items())
        for start, end in pairwise(sorted(frames))
    ]
    return sorted(
        intervals,
        key=lambda item: (
            item["after"]["at"],
            item["before"]["at"],
            item["series"],
            item["layer"],
        ),
        reverse=True,
    )
