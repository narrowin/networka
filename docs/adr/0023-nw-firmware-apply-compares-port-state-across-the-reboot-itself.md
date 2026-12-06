# `nw firmware apply` compares port state across the reboot itself

`apply` reads every Ethernet port of every device before the first reboot and compares it after each reboot.
Link status, rate, duplex and SFP module identity must match; optical power is saved and not judged.
A difference is read again until the recovery deadline and is FAIL after it, with the last **reading** kept in the **upgrade record**.
After the recovery deadline a saved result stands, and a rerun cannot turn it into PASS.

## Why

The spec of 2026-11-27 kept the upgrade separate from validation: the operator would collect state with `nw run` before and after and compare with `nw diff`.
On the service weekend of 2026-12-04 that separate collection went unused.
On 2026-12-05 the operator chose a comparison that cannot be forgotten, in the one command that already knows when the reboot happened.

## Considered options

- **Keep collection and comparison as separate commands only.** Rejected for the reason above. They remain for comparing the complete device state.
- **Judge optical power too.** Rejected for now: no pair of readings across a reboot exists yet for real optics.
- **A new recovery deadline on every rerun.** Rejected by the operator on 2026-12-05: a late rerun could replace a FAIL.

## Consequences

A powered device that restarts together with its switch counts as a difference unless the operator names its port with `--exclude-port`.
`apply` takes longer to fail when a link returns late, since it reads again until the deadline.
