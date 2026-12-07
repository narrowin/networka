# A missed start deadline fails when the devices showed a wrong state

A run that misses its start deadline is FAIL when the last finished try of the lab state checks has every check answered by its device and each check that did not pass shows an observed value other than the expected one.
It stays ERROR when no try finished, a device could not be reached or answered with an error, or a check that did not pass has no observed value.
The run records the missed deadline as a `start_deadline_missed` event, and the judge replays the last finished try from `recovery/0/<try-number>/` and names each check that did not pass with its device, expected and observed value.
A run that stops before the start markers reports that the switch log window never started, and `result.json` marks that with `switch_log.started: false` instead of calling the log lost.

## Why

The MikroTik MLAG lab medium-rstp-access-root never reaches its start state on RouterOS 7.26beta7 to 7.26rc1: on every try until the 120 s deadline, the devices answer and the access switch reports its bridge port `uplink` as not forwarding, an RSTP agreement fault with the MLAG pair.
Every test of that lab was ERROR, which says the evidence cannot decide, although the devices showed the wrong state on every try.
A lab repository that publishes only runs without ERROR was blocked by this lab on every release.
The operator's rule is that a device that fails gives FAIL, and ERROR means only that the run could not prove a verdict.
The same run also reported "the switch log was not saved", so the workflow counted a lost switch log, while the run had stopped before the log window began.

## Considered options

- **Keep every missed start deadline ERROR**, as [ADR 0003](0003-a-lab-test-pushes-no-configuration-and-state-checks-prove-the-lab-state.md) decided. Rejected: it hides a device state the device itself reported, for as long as the lab had to form.
- **Judge the missed deadline from the time of the run error**, so that saved runs replay to FAIL. Rejected: a stop signal just before the deadline would read as a missed deadline.
- **FAIL on any failing check, with undecided checks beside it.** Rejected: a check that could not read a device may hide the real cause, so only a try whose checks all show the device's state proves the failure.

## Consequences

This narrows ADR 0003: a test that never started still took no action, but its FAIL now names the device state that kept it from starting, not a fault response.
Exit code 1 now also comes from a run that missed its start deadline.
Saved runs carry no `start_deadline_missed` event, so their verdict does not change on replay; a run saved before this change that stopped before the start markers replays with the new switch log reason and the `started` field, and differs from its saved files.
