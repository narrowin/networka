# A reboot is the switch's own reboot, and a power loss pauses the guest and withdraws carrier

A reboot action sends the switch's own reboot command once over its session, `:execute {/system reboot}` on RouterOS.
It proves a fresh boot by a lower uptime that fits within the time since dispatch, and then waits for every state check to pass within the step's recovery deadline.
For RouterOS CHR, a power loss action pauses each named guest through its QEMU monitor and takes its data cables down. For Cumulus VX, Containerlab stops the node and keeps the cables for restoration. A Linux node keeps running while its data cables are down.
At the end of the power loss Networka restores the nodes and cables, proves a fresh boot of each switch and waits for every state check.

## Why

The two faults reach the network differently.
In a reboot the data links can keep carrier while the switch is gone, so its neighbours notice only through protocol timeouts.
In a power loss every neighbour sees its cable go down at once.
On 2026-11-25 the operator asked whether the reboot test was needed at all: "So yeah, we should use the power loss case then, not do the reboot at all, right?"
On 2026-11-27 he kept both as separate tests: "No, I guess reboot is fine from the speed, so that is okay."

## Considered options

- **Power loss only.** Rejected: it drops the fault where the switch is gone while its links still show carrier.
- **Freeze the guest when its management address stops answering after a reboot.** Rejected: the freeze lands while the switch still shuts down, which is a hung switch, a different fault.

## Consequences

RouterOS CHR power loss uses the QEMU monitor. Cumulus VX power loss uses Containerlab stop and start because its stock launcher owns the QEMU monitor connection. Linux nodes keep running while their data cables are down.
A recovery that misses its deadline stops the remaining steps with ERROR.
