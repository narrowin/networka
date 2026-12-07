# Test and lab files take environment variables, and a run saves them expanded

`nw test check` and `nw test run` replace `${NAME}` and `${NAME:-default}` in a test file and its lab file with values from the environment before reading the YAML, as containerlab does in a topology file.
An unset variable without a default is an error that names the variable, the file and the line.
A run saves both files with the values filled in, and replay and `nw test summary` read the saved files as they are, without expanding them.

## Why

On 2026-12-07 the MikroTik MLAG lab repository pinned its CHR image in one file and passed it to containerlab as `${CHR_IMAGE}`, while five lab files still wrote the expected RouterOS version by hand in a `version` check.
A variable lets the lab repository derive that version from the same pin, so a new build changes one file.
Saving the expanded files keeps replay independent of the environment, so a run judged today replays byte for byte later ([ADR 0006](0006-replay-judges-saved-evidence-again-and-must-give-a-byte-identical-result.md)).

## Considered options

- **Keep the values in the files and let a lab repository rewrite them with a script.** Rejected: a lab repository holds only its description, and a generated copy of every lab file is one more thing to keep in step.
- **Expand only values, after reading the YAML.** Rejected: containerlab replaces text, and the same rule in both files is easier to explain than two.
- **Give an unset variable an empty value, as a shell does.** Rejected: an empty expected value fails a check for a reason that the report does not show.
- **Expand saved files on replay too.** Rejected: replay would then depend on the environment of the reader.

## Consequences

The values stay exact once expanded, so [ADR 0002](0002-a-test-is-a-yaml-file-of-exact-values-and-running-it-needs-no-ai.md) holds for every saved run.
A value that YAML reads as a number, such as `7.21`, needs quotes around the variable.
A file that must contain the literal text `${NAME}` has no way to escape it.
`sudo` drops the caller's environment, so a run under `sudo` passes the variables explicitly.
