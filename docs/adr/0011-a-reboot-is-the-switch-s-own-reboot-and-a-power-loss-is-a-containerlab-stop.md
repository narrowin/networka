# A reboot is the switch's own reboot, and a power loss is a containerlab stop

A reboot action sends the switch's own reboot command once over its session, `:execute {/system reboot}` on RouterOS.
It proves a fresh boot by a lower uptime that fits within the time since dispatch, and then waits for every state check to pass within the step's recovery deadline.
With `cables: down` the reboot also takes the switch's cables down when its QEMU guest resets and brings each back when the guest starts that port, both read from the switch's QEMU monitor.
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

On 2026-12-09 the reboot gained `cables: down`, for a switch on hardware whose ports lose carrier while it reboots, which a CHR's never do.
It does not freeze the guest: RouterOS keeps running its shutdown and boot, and only the cables change.
At first the SSH greeting stood in for the ports: the cables went down at the first missing greeting and came back when the greeting returned.
A hardware result showed that this timing had the wrong order.
In MikroTik forum topic 274744, post #76, two CRS318-16P-2S+ on 7.26rc1 with hosts at `lacp-rate=1sec` had their MLAG primary rebooted with `/system reboot`.
The surviving peer left `mlag-state` connected 0.5 s after the reboot command, and the outages began at that notice, about 15 s before the primary's ports went down.
The stream through the primary stopped for 0.9 to 1.6 s; the stream through the secondary stopped for 1.2 to 1.8 s with `mlag-lacp-fallback=yes` and not at all with `no`.
The survivor was connected again about 60 s after the command.
So on hardware the pair first handles the peer's reboot notice with carrier up, then the ports go down, and they return when the booted switch starts them.
The greeting stopped while RouterOS was still shutting down, about 60 ms after dispatch in the lab runs of that day, so the cables went down before the pair could handle the notice with carrier up.
It returned only after RouterOS had started its ports, 0.8 to 2.9 s after them in four probe reboots of a Small lab on 7.26rc1 in an arm64 VM.
The same day the cables were made to follow the guest instead.
QEMU reports the guest's restart after the RouterOS shutdown as a `RESET` event, and it reports the first receive filter change of each NIC after that as `NIC_RX_FILTER_CHANGED`, which a guest makes when it starts the port.
In those probe reboots `RESET` came 0.85 to 0.92 s after the command, each data NIC gave one filter event after the boot, and the guest's first frame on the peer port followed its event by 23 to 89 ms.

## Considered options

- **Power loss only.** Rejected: it drops the fault where the switch is gone while its links still show carrier.
- **Freeze the guest when its management address stops answering after a reboot.** Rejected: the freeze lands while the switch still shuts down, which is a hung switch, a different fault.
- **Pause and reset the CHR guest through its QEMU monitor.** Replaced: it duplicated `containerlab stop` and `start` and needed a second replay proof.
- **Take the cables down at the first missing SSH greeting and bring them back with the greeting.** Replaced the day it was built: the cables went down before the guest reset and came back after RouterOS had started its ports, which is not the order of a reboot on hardware.
- **Fixed delays copied from the hardware result**, about 15 s to ports down and about 60 s to connected. Rejected: a CHR resets within a second and starts its ports seconds later, so the delays would contradict what the guest does, and stretching the guest's own timing needs the hold that the lab's ADR 0015 rejected.
- **Poll the guest's virtio driver status** with `x-query-virtio-status`. Rejected: the command is unstable, and the driver was ready 1.8 to 3.1 s before the port started in the probe reboots.
- **Follow the launcher's log line for the reset.** Rejected: it depends on the launcher's wording and gives no port start.
- **Stop Linux nodes too.** Rejected: their streams and captures run in the node's network namespace, which a stop replaces, and their kernel would lose bond and neighbour state.

## Consequences

A RouterOS guest ignores carrier on its container interface, so Networka still sets the guest NIC of each RouterOS neighbour that faces a powered node through that neighbour's QEMU monitor.
A capture point on a powered switch would end with its container, so `nw test run` refuses one.
A queue or filter on a powered switch's interfaces is lost when containerlab parks them.
A recovery that misses its deadline stops the remaining steps with ERROR.
A reboot with `cables: down` follows the order of a reboot on hardware, not its durations: a CHR resets and starts its ports much sooner than the CRS318 of the forum result.
A QEMU monitor serves one client at a time, so Networka holds one connection from before the reboot command until the last cable is up, and its cable changes of that switch go through it.
A missing reset or port start ends the step with ERROR at the recovery deadline; no greeting and no fixed delay stands in.
The launcher of a `mikrotik_chr` node cannot re-plug a NIC that RouterOS rejected at boot while Networka holds the monitor, and a port the startup config disables never starts; both end in that ERROR.
The events `reboot_reset`, `reboot_ports_watched` and `reboot_port_started` replaced `reboot_silent` and `reboot_answering`. Replay no longer proves the greeting timing: no archived run keeps the `events.jsonl` it would need, so evidence format 3 dropped it, and runs saved with it replay only with the nw that recorded them.
The probe reboots behind the signals ran on arm64 under TCG. On x86 with KVM both signals arrive in the same way: in the thirteen Lab calibration runs of the mikrotik-mlag-testsuite on GitHub-hosted runners on 7.26rc1 archived at its commit `ab5d0a3`, three Small (48301044912, 48301073746, 48301100440) and ten Medium (48300781359 to 48301018565), QEMU reported the reset at +0.278188 to +0.316899 s after dispatch and the port starts at +4.92048 to +7.80353 s, and in Medium run 48301018565 at +16.938 to +16.9462 s.
