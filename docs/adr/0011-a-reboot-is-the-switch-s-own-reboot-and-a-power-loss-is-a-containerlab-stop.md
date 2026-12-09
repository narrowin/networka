# A reboot is the switch's own reboot, and a power loss is a containerlab stop

A reboot action sends the switch's own reboot command once over its session, `:execute {/system reboot}` on RouterOS.
It proves a fresh boot by a lower uptime that fits within the time since dispatch, and then waits for every state check to pass within the step's recovery deadline.
A power loss action stops every named switch, RouterOS CHR or Cumulus VX, with `containerlab stop` and starts it with `containerlab start`. A Linux node keeps running while Networka holds its data cables down.
At the end of the power loss Networka restores the nodes and cables, proves a fresh boot of each switch and waits for every state check.

## Why

The two faults reach the network differently.
In a reboot the data links can keep carrier while the switch is gone, so its neighbours notice only through protocol timeouts.
In a power loss every neighbour sees its cable go down at once.
On 2026-11-25 the operator asked whether the reboot test was needed at all: "So yeah, we should use the power loss case then, not do the reboot at all, right?"
On 2026-11-27 he kept both as separate tests: "No, I guess reboot is fine from the speed, so that is okay."

Until 2026-12-06 a RouterOS CHR power loss paused the guest through its QEMU monitor and reset it, while Cumulus VX already used containerlab.
Measured on a CHR, `containerlab stop` parks the data interfaces admin down, so every neighbour loses carrier, and the stock launcher kills QEMU on SIGTERM, a power cut for the guest; `containerlab start` restores the links and RouterOS boots fresh.
That is the same fault, so the operator chose one path: "One path: containerlab".

## Considered options

- **Power loss only.** Rejected: it drops the fault where the switch is gone while its links still show carrier.
- **Freeze the guest when its management address stops answering after a reboot.** Rejected: the freeze lands while the switch still shuts down, which is a hung switch, a different fault.
- **Pause and reset the CHR guest through its QEMU monitor.** Replaced: it duplicated `containerlab stop` and `start` and needed a second replay proof.
- **Stop Linux nodes too.** Rejected: their streams and captures run in the node's network namespace, which a stop replaces, and their kernel would lose bond and neighbour state.

## Consequences

A RouterOS guest ignores carrier on its container interface, so Networka still sets the guest NIC of each RouterOS neighbour that faces a powered node through that neighbour's QEMU monitor.
A capture point on a powered switch would end with its container, so `nw test run` refuses one.
A queue or filter on a powered switch's interfaces is lost when containerlab parks them.
A recovery that misses its deadline stops the remaining steps with ERROR.
On 2026-12-09 the reboot gained `cables: down`, for a switch on hardware whose ports lose carrier while it reboots. It does not freeze the guest: RouterOS keeps running its shutdown and boot, and only the cables go down, from the first missing SSH greeting until the greeting returns. The greeting is a stand-in, as Networka reads no signal of the guest's ports themselves. It goes about 60 ms after dispatch, while the shutdown still runs, and it returns at a time unrelated to when RouterOS starts its ports, so the cables do not follow a switch's own port timing; the boot-time `link up` lines of the switch log arrive in a batch or not at all and cannot time them either.
