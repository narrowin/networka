# TODO

## RouterOS has two firmware paths

- `nw firmware downgrade` and `bios` run through the platform operations
  (`platforms/mikrotik_routeros/operations.py`). They confirm the running
  version, or RouterBOOT, after a fresh boot, but compare no port state and
  keep no record.
- `nw firmware stage` and `apply` run through `api/routeros_upgrade.py`. Only
  this path compares port state across the reboot, runs intent checks and
  keeps a record. It works on a group, refuses a release that is not newer,
  and so has no downgrade.

## Other open items

- Docs: replace the hand-written output blocks with output from real runs
  on the local labs: vendors/mikrotik, vendors/cisco, vendors/nokia,
  running-commands.md, interactive-credentials.md and
  reference/introspection.md.
- mkdocs.yml: the User guide is a flat list of 24 pages; group it by
  task (inventory, running commands, firmware, lab tests and intent,
  sessions).
- Two lab proofs still run TShark themselves: `lab_mobile._stamps` (ARP and
  host frames) and `lab_distribution._packets` (UDP). No saved run covers
  them, so a change there cannot be checked by replay yet.
- The Cisco reload path through `DeviceSession.reboot` has not run on a
  device.
