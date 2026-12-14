# Intent checks by platform

Choose the `device_type` from your inventory. Each table lists the parameters
and expected values that platform's checks accept. Put the parameters under
`params`. When `expected` is a mapping, choose at least one of the listed
fields. For a copyable item and conditions on the device reading, ask the
installed CLI for the check details.

```sh
nw intent checks lacp_member --platform mikrotik_routeros
```

[CLI discovery](reference/cli.md#nw-intent-checks) · [Check carrier and LACP on the same port](intent.md#check-carrier-and-lacp-on-the-same-port)

--8<-- "docs/.generated/intent_checks.md"
