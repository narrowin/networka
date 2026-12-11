# A check has three verdicts, and missing evidence never passes

Every check, step, run and test ends as PASS, FAIL or ERROR.
FAIL is a confirmed wrong state; ERROR means the evidence cannot decide; PASS needs evidence that shows the expected state.
Absence needs positive proof: a normalizer reports an empty value only from a reply that shows the object exists, and an empty, mismatched or failed reply is ERROR.
Across the items of a completed run the overall verdict is fail-first: any FAIL makes the run FAIL, and the ERROR items stay listed with their reasons.

## Why

Archived MLAG runs showed a reply lost to an SSH timeout reported like a real `no-link`, and an interrupted run reported zero lost pings.
A check that could not see the state has not verified it.
nornir-salt has the same three outcomes, and ANTA and pyATS also keep an error apart from a failure; both rank an error above a failure, which Networka does not.
Fail-first keeps a confirmed failure from being hidden by an item that could not be checked.

## Considered options

- **Pass and fail only**, where a missing field or a timeout passes or fails silently. Rejected.
- **Error-first overall**, where one unverifiable item hides a confirmed failure. Rejected.

## Consequences

A test whose starting state check fails is not a completed run; it is ERROR, as [ADR 0003](0003-a-lab-test-pushes-no-configuration-and-state-checks-prove-the-lab-state.md) records, unless it missed its start deadline while every failing check showed the device's state, which is FAIL ([ADR 0028](0028-a-missed-start-deadline-fails-when-the-devices-showed-a-wrong-state.md)).
Exit codes follow the verdict: 0 for PASS, 1 for FAIL and 2 for ERROR.
A run that stopped early is ERROR, except that an outage above its limit shown by valid pings makes it FAIL, as [ADR 0027](0027-a-stopped-run-fails-when-its-valid-pings-already-show-an-outage-above-the-limit.md) records.
