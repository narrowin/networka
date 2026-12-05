# Local test targets

Use these to verify device behaviour yourself. They need no authorization.

## Containerlab labs

Labs run in the OrbStack VM `debian-clab`, not on macOS.

```bash
orb -m debian-clab containerlab inspect --all
orb -m debian-clab bash -lc '<command>'
```

`uv` and `tshark` are installed in the VM. Start a stopped lab from its lab
repository with that repository's own instructions, and run `nw test run` there
as [docs/lab-tests.md](../docs/lab-tests.md) describes.

## Narrowin Explorer

Local Explorer instances answer on `https://localhost:9443` and
`https://localhost:9444` when they are running. The test login is in
`../nwos-build-customers/docker/nwos-controller/fastapi/hurl/vars.env`. Use them
for `nw sync explorer`.

## Everything else

Any device outside this page is live. It needs the operator's authorization
with a named target and operation.
