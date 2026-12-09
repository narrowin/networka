# Demo recording

The files the README demo is recorded from. The tape is
`docs/assets/gifs/networka-demo.tape` and renders
`docs/assets/gifs/networka-demo.gif`.

- `config/` is the inventory: the two RouterOS switches of an MLAG pair in a
  local containerlab lab, as `switch1` and `switch2` in the group `mlag_pair`.
  On 2026-12-09 these were the nodes `p1` and `p2` of the lab `nwfull1124`,
  RouterOS 7.26beta7, reached from macOS through a port forward:
  `ssh -N -L 2211:<p1 address>:22 -L 2212:<p2 address>:22 debian-clab@orb`.
- `intent.yaml` holds the eight items the recording checks.

Record again from the repository root, with the lab credentials in
`NW_USER_DEFAULT` and `NW_PASSWORD_DEFAULT`:

```bash
PATH="$PWD/.venv/bin:$PATH" vhs docs/assets/gifs/networka-demo.tape
```

The recording only reads from the switches. `nw intent run` writes
`.scratch/demo-recording/saved`; delete it afterwards.
