# A control stream validates ping outages in one step

A step may name one independent ping stream as its `control`. The control must meet its own outage limit for Networka to judge the other ping outages in that step. The operator chooses a path that the action leaves unaffected.

## Why

A delay on the lab host can make several paths miss their deadlines together. Previously, a zero limit on an unaffected stream made it another possible FAIL. It gave no way to mark the other measurements as unreliable. [Issue 73](https://github.com/narrowin/networka/issues/73) asks for that distinction.

The control is optional. The [built-in validity checks](0012-validity-checks-prove-the-measurement.md) still run in every lab. No lab needs another stream or cable to keep its current behaviour.

## Consequences

If the control exceeds its limit or the evidence cannot establish that it met the limit, all ping outages in this step give ERROR, including the control’s own outage. Networka keeps the counts and bounds. Neither a completed run nor a [stopped run](0027-a-stopped-run-fails-when-its-valid-pings-already-show-an-outage-above-the-limit.md) can use those outages to establish FAIL.

A [duplicated ping](0032-a-step-may-state-a-duplicate-limit-and-without-one-a-duplicated-ping-fails.md) above its limit is separate evidence. [Transport streams](0033-a-transport-stream-is-judged-by-its-outage-against-a-limit-in-the-step-as-a-ping-stream-is.md) have their own timing evidence. These and other independently proved failures keep their [existing precedence](0014-a-check-has-three-verdicts-and-missing-evidence-never-passes.md).

The saved test file and captures contain everything needed for [replay](0006-replay-judges-saved-evidence-again-and-must-give-a-byte-identical-result.md). Steps without `control` keep their previous results and reports.
