# User-defined Sequences

Give a set of commands you run often its own name. A user sequence can also
replace a packaged sequence of the same name on one platform. See the
[resolution order](../../multi-vendor-support.md#sequence-resolution-order)
for project, user, device-local, and global definitions. The examples below
use the default Linux configuration directory. On macOS, use
`~/Library/Application Support/networka` as the root.

## Create your first user sequence

1. Create the directory.

    ```bash
    mkdir -p ~/.config/networka/sequences/mikrotik_routeros
    ```

2. Add a file `~/.config/networka/sequences/mikrotik_routeros/custom.yml`.

    ```yaml
    sequences:
      my_quick_diag:
        description: "Quick diagnostics"
        category: "troubleshooting"
        timeout: 30
        commands:
          - "/system/resource/print"
          - "/interface/print brief"
    ```

3. Check that Networka finds the sequence. `Origin` shows `user`, and `Source`
   names your file.

    ```bash
    nw info my_quick_diag --platform mikrotik_routeros
    ```

4. Run the sequence on a RouterOS device of your
   [inventory](../../configuration.md).

    ```bash
    nw run router1 my_quick_diag
    ```

## Example files in this folder

- [`mikrotik_routeros/custom.yml`](https://github.com/narrowin/networka/blob/main/docs/examples/user_sequences/mikrotik_routeros/custom.yml): example user sequence for RouterOS
- [`arista_eos/custom.yml`](https://github.com/narrowin/networka/blob/main/docs/examples/user_sequences/arista_eos/custom.yml): example user sequence for Arista EOS
