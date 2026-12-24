# Nokia SR Linux

Supported identifiers: `nokia_srlinux`

The packaged Scrapli catalog includes `nokia_srlinux`. Run
`nw platforms info nokia_srlinux` to inspect the active definition.
Device behavior depends on the OS version and commands used.

## Quickstart

### Run

```bash
nw run --platform nokia_srlinux 198.51.100.40 "info from state system" --interactive-auth
```

### Validate (expected output, trimmed)

```
Interactive authentication mode enabled
Enter username for devices [admin]: admin
Enter password for devices:
OK Will use username: admin
...
Run Summary
  Target: ip_198_51_100_40
  Type: Command
  Operation: info from state system
  Status: Success
```

The reply of the device stands above the summary.

## Notes

- Networka ships no sequences for SR Linux. Add your own under
  `sequences/nokia_srlinux/` in your configuration directory; see the
  [user sequence examples](../../examples/user_sequences/README.md).
- `nw backup config` and `nw firmware` refuse SR Linux. To keep the output of a
  command, add `--store-results` to `nw run`; see [results](../../results.md).
