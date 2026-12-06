# TODO

## Firmware upgrades are inconsistent across platforms

- RouterOS has two firmware paths:
  - `nw firmware upgrade`, `downgrade` and `bios` run through the platform
    operations (`platforms/mikrotik_routeros/operations.py`, `api/firmware.py`).
    They confirm the running version, or RouterBOOT, after a
    fresh boot, but compare no port state and keep no record.
  - `nw firmware stage` and `apply` run through `api/routeros_upgrade.py`. Only
    this path compares port state across the reboot, runs intent checks and
    keeps a record. It works on a group, refuses a release that is not newer,
    and so has no downgrade.
- Cisco IOS and IOS-XE have only the platform-operations path. It uploads the
  image, sets the boot image or runs install, reloads and reports success
  without checking that the device came back with the new image.
- Cisco NX-OS has no firmware support; Networka only has command sequences
  for it.
- Target: one checked upgrade flow for every platform (preflight, stage,
  reboot, wait for recovery, compare ports and state, write a record), where
  each platform supplies only how to stage an image, activate it and read the
  running version. The RouterOS pieces exist in `api/routeros_upgrade.py`.
  Pull the shared flow out of it when Cisco upgrades are needed, then retire
  the platform-operations firmware path.

## Other open items

- Docs: replace the hand-written output blocks with output from real runs
  on the local labs: vendors/mikrotik, vendors/cisco, vendors/nokia,
  running-commands.md, interactive-credentials.md and
  reference/introspection.md.
- README: the feature list still says "upgrade, downgrade, and BIOS" and
  omits staged upgrades with port comparison, Explorer sync and
  structured diff.
- mkdocs.yml: the User guide is a flat list of 24 pages; group it by
  task (inventory, running commands, firmware, lab tests and intent,
  sessions).
- The license headers name the copyright holder as "Network Team"; replace it
  with the legal name.
- Two lab proofs still run TShark themselves: `lab_mobile._stamps` (ARP and
  host frames) and `lab_distribution._packets` (UDP). No saved run covers
  them, so a change there cannot be checked by replay yet.
- The Cisco reload path through `DeviceSession.reboot` has not run on a
  device.
