# A stopped run fails when its valid pings already show an outage above the limit

A step whose traffic is otherwise diagnostic only, because the sender paused longer than the limit or the run stopped inside the step, still fails when one outage of a stream exceeds the limit on its lower bound alone and the sender kept its pace from the first to the last lost ping of that outage.
The step reports that lower bound, such as `at least 37.0774 s` against 4 s.
A run stopped by a run error, such as a recovery deadline that passed, is FAIL when such an outage, or any other stream FAIL of its judged steps, exists and every validity check passed; otherwise it stays ERROR.
A send pause inside the outage, no captured ping or a failed validity check keeps ERROR.
A transport stream that failed a step also makes a stopped run FAIL, without the validity checks: they prove the captures, and [ADR 0033](0033-a-transport-stream-is-judged-by-its-outage-against-a-limit-in-the-step-as-a-ping-stream-is.md) says what proves a transport stream.

## Why

The cable-packet-loss test of the MikroTik MLAG Small lab drops every frame leaving host1 on one cable and allows 4 s.
In five runs on 2026-11-28 and one GitHub run, host1-to-host2 lost every ping for at least 21.6 to 37.1 s while the sender kept its 100 ms pace; then the sender paused or the fault recovery deadline stopped the run.
Every run was ERROR, so the report said the evidence could not decide, although the captured pings already showed an outage more than five times the limit.
A pause or a stop after the last lost ping cannot shorten what the pings before it show, so ERROR understated a confirmed failure, which [ADR 0014](0014-a-check-has-three-verdicts-and-missing-evidence-never-passes.md) rejects for completed runs.
A lab repository that publishes only runs without ERROR was blocked by this one test.

## Considered options

- **Keep every stopped run ERROR.** Rejected: it hides an outage above the limit that valid pings show.
- **Use the lower bound even with a send pause inside the outage.** Rejected: the stream may have recovered and failed again during the pause, so the pings around it do not show one outage.
- **Let any FAIL of a stopped run count, including log rules.** Rejected for now: a required log message may be missing only because the run stopped, so only the verdicts of streams and transport streams decide, which rest on captured pings and worker records.

## Consequences

Replay of a saved run that has such a step gives FAIL instead of ERROR and differs from its saved `result.json` and `report.md`.
The rest of a stopped run, such as the final state check and the closing window, stays ERROR in the report.
Exit code 1 now also comes from a run that stopped early.
