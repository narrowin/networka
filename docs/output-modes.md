# Output modes

Choose how `nw` prints: colors for your terminal, plain text for scripts, or
JSON for other programs. Use `--output-mode` on commands that have the option;
`nw <command> --help` lists it. Set
`general.output_mode` in `config.yml` to `default`, `light`, `dark`,
`no-color`, `raw`, or `json` for a shared default.

| Mode | Output |
| --- | --- |
| `default` | Adaptive terminal styling |
| `light` | Colors for light terminals |
| `dark` | Colors for dark terminals |
| `no-color` | Readable output without ANSI colors |
| `raw` | Minimal decoration for scripts |
| `json` | JSONL status and command output records on supported commands |

Output mode selection follows this order.

1. The command's `--output-mode` option.
2. A nonempty `NO_COLOR`.
3. `NW_OUTPUT_MODE`.
4. `general.output_mode`.

Redirected styled output is plain by default. `FORCE_COLOR` requests ANSI
color in redirected styled output.

```bash
nw info router1 --output-mode raw
nw run router1 system_info --output-mode json
```

`nw run` sends text errors to standard error. In raw mode, standard output contains successful replies, including those from commands that completed before a later command failed. In JSON mode, standard output contains one JSON object per line for command output, errors, summaries, and warnings about skipped targets.

Set `general.results_format` to choose the format of
[stored result files](results.md).
