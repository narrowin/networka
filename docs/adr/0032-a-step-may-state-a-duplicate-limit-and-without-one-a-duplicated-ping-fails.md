# A step may state a duplicate limit, and without one a duplicated ping fails

A duplicated ping still fails a step, as before.
A step may name, under `max_duplicates`, the most duplicated pings that a stream may have in that step, with its reason in a comment, as a limit has.
A stream the step does not name allows none, and so do the quiet and closing windows.
A step whose stream has more duplicated pings than its duplicate limit fails, and the report shows the count and the limit.

## Why

The CVD lab on Cisco IOL-L2 17.18.2 duplicates up to 3 pings per stream when `dist1`'s `Port-channel1` returns, because IOL-L2 routes a flooded frame on every switch whose VLAN interface receives it.
Of the 18 saved CVD runs that failed, 12 failed on duplicated pings alone, and `access-uplink-loss` and `dist-switch-loss` failed in every run, so two of the five CVD tests could never pass.
A rule without an allowance measured the emulator correctly but left no way to state a known, explained behaviour and still catch a new one.
With a limit of 3 on the steps where IOL-L2 duplicates, 10 of the 12 failing runs of those two tests pass when judged again; the other two fail on other checks, and duplicates in steps without a limit still fail.
The operator chose this on 2026-12-11.

## Considered options

- **No allowance**, and the two tests stay failing with the cause documented. Rejected: a test that cannot pass on its lab stops showing anything new.
- **One allowance per stream for the whole test.** Rejected: it lets duplicates through in steps where none are expected.
- **An exact duplicate count per step.** Rejected: the count varies from 1 to 3 between runs of the same step.

## Consequences

A test file with `max_duplicates` needs a Networka with this change; an older one refuses the key.
Saved runs without the key replay as before.
A stream with a duplicate limit records it as `duplicate_limit` in `result.json`.
