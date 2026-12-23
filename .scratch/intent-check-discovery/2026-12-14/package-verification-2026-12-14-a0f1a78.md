# Frozen package verification

Verified on 2026-12-14 against Networka
`a0f1a788c3abb75a06cbee346ea7cdcdbf4dc58a` (base
`375f4114c5875215eb8e17dc0243f4d27b289a99`). All rows use that candidate.
The spec SHA-256 is
`e1101992d1233e2231750d8beb97519ba180b193f5d8c8707f1dfb6ffd1ea2ac`.
The tests used macOS arm64, CPython 3.15.2 and uv 0.13.15.
The built CLI reported Networka 0.8.2. The independent validator used
`jsonschema` 4.26.0 on CPython 3.14.7 in a separate environment.

Evidence paths are relative to
`/private/tmp/networka-frozen-package.6Gmknn/`. The package was built from
`git archive` into an environment outside the checkout. The archive's
embedded commit ID matched the frozen revision and the committed files
were exported twice, once for development commands and once for builds
and documentation comparisons. The archive's SHA-256 is
`0387752f31c0c1447d177b0bb3d2ca776960fe636ef730e9100654150ed58204`.
The modified review skill, `CLAUDE.md`, local documentation guidelines
and untracked files from the shared checkout were outside the export.

## Development and package

| Input and expected result | Observed result and exit | Evidence |
| --- | --- | --- |
| `git archive`, `git get-tar-commit-id` and `git diff --check` for the candidate and working diff. The archive identifies the candidate and the diff has no whitespace defects. | Pass, exit 0. The archive identified the full revision and both diff checks were clean. | `source.tar` |
| `uv sync --locked --group dev --extra docs` on the archive. The locked environment resolves and installs. | Pass, exit 0. Installed 109 packages, including the editable package from the export. | `logs/sync-default-cache.log` |
| `uv run --locked ruff check .`, `uv run --locked ruff format --check .` and `uv run --locked mypy src/`. Each check passes. | Pass, exits 0. Ruff reported 205 files already formatted. Mypy checked 122 source files. | `logs/ruff-check.log`, `logs/ruff-format.log`, `logs/mypy.log` |
| `uv run --locked pytest`. Existing cases pass, including recorded intent and lab replay checks. | Pass, exit 0. All 1,260 cases passed with zero skips. The sandboxed run first returned exit 1 because it denied the existing loopback bind. With local loopback available, that case passed along with all others. | `logs/pytest.log`, `logs/pytest-loopback.log` |
| Run `generate_cli_docs.py`, `generate_platform_docs.py` and the config schema generator twice with `uv run --locked`. Outputs match each other and the commit. | Pass, exit 0. The CLI reference, all four generated Markdown pages and all three committed configuration schemas matched on both runs. | `logs/generated-1.sha256`, `logs/generated-2.sha256`, `committed/docs/`, `committed/schemas/` |
| `uv run --locked --extra docs mkdocs build --strict`. The candidate site builds with strict checking. | Pass, exit 0. The theme announced its end-of-life date and MkDocs listed pages outside navigation. | `logs/mkdocs.log` |
| Bash offline walkthrough from `docs/development.md`. The generated configuration, help, sequence sources and redirected output checks pass. | Pass, exit 0. The bad option returned 2. `health_check` used the generated `config/sequences/sequences.yml` and listed `/system resource print` and `/interface print brief`. `system_info` used `~/Library/Application Support/networka/sequences/mikrotik_routeros/common.yml`. Its displayed `identity`, `resource`, `routerboard`, `clock` and `package` commands matched that file. | `logs/walkthrough.log` |
| `bash scripts/test-local-install.sh`. The newly built wheel and source archive install separately, start the CLI, import the SDK and provide packaged resources. | Pass, exit 0. Each fresh environment had 30 compatible packages. Help, version, SDK and Scrapli imports, typing marker, built-in YAML, packaged Cisco TextFSM templates and `ntc-templates` checks passed. | `logs/clean-install-default-cache.log` |
| Rebuild artifacts and run `uv run --locked twine check` on both. Hashes match the install script and metadata is valid. | Pass, exits 0. Retained artifacts matched both script hashes and both passed Twine. | `logs/artifacts.log`, `logs/twine.log`, `dist/` |

The builds used `SOURCE_DATE_EPOCH=1797235200` to reproduce the artifacts.
The install script used an offline uv cache and the runtime constraints
from the locked project. The constraints matched a fresh export of the
candidate lockfile. The retained wheel was installed in a third clean
environment for the CLI checks below.

| Artifact | SHA-256 |
| --- | --- |
| `networka-0.8.2-py3-none-any.whl` | `4319b1b16083d9f6ac1e2ee18617a04777bb5d3f95d07849631ddfbb793aa50c` |
| `networka-0.8.2.tar.gz` | `60cb1a9f98187f2f7ccb917f4e348e4567a2c9f10704f657a44caddd2e048cad` |

## Installed CLI and schemas

| Acceptance input and expected result | Observed result and exit | Evidence |
| --- | --- | --- |
| List intent platforms from an empty working directory. Compare `switch1` from the Small lab inventory with `mikrotik_routeros`. Unknown device, platform and check yield actionable errors. | Pass. Discovery exited 0 with the same sorted checks and the same definitions for the three detailed lookups. Platform lookup succeeded from the empty directory with a missing config path. Each unknown choice exited 2 with empty stdout and an applicable command in stderr. | `logs/installed-platforms.txt`, `logs/installed-empty-dir-platform.json`, `outside/device-checks.json`, `outside/routeros-checks.json`, `logs/installed-unknown-*.stderr` |
| Ask for `interface_up`, `lacp_member` and `ping` in text and JSON. Validate the guide's two items. | Pass, exits 0. Carrier was Boolean and LACP exposed all eight Boolean flags with matching examples. Ping required `dest` and integer `count` from 1 through 100, offered optional `interface` and `vrf`, and accepted `received` as an integer and `reachable` as a Boolean. Both guide items validated. | `logs/installed-interface_up.txt`, `logs/installed-lacp_member.txt`, `logs/installed-ping.txt`, `logs/installed-example.txt`, `logs/independent-schema.log` |
| Compare RouterOS and IOS XE `bridge_port`; check Linux and Cumulus differences. | Pass. The RouterOS item with `loop_guard` returned 1 and exposed its four allowed fields. A mixed four-platform intent file including the IOS XE guard item with `Ethernet0/1` returned 0. Linux and Cumulus rejected partner priority, combined ping interface and VRF, and slash-containing bond, ping interface and VRF names, all exit 1. | `logs/installed-routeros-guard.stderr`, `logs/installed-mixed.txt`, `logs/installed-negative-cases.log` |
| Validate the Small lab test at `c0c909ccd5c7df70abeec62daa216736e91c90cd` with `CHR_VERSION=7.26beta7`. Try the bad RouterOS item standalone, in lab state and in the last step before any deployment work. | Pass. The unchanged test returned 0. Each invalid location returned 1 from the check command with its item position, device, platform and field. Both embedded versions returned 2 from `nw test run` with the same field error and created no save directory. | `logs/installed-small-test.txt`, `logs/installed-routeros-guard.stderr`, `logs/installed-negative-cases.log` |
| Export four scoped schemas, the mixed intent schema, the lab schema and the test schema. Validate against Draft 2020-12 using local references and an independent implementation. | Pass, exports and validator exit 0. All seven exports passed. All 45 installed check examples validated against their detail, scoped and mixed schemas. Their generated names and descriptions matched. Valid scalar, list and nullable expectations passed. Unknown keys, empty field selections, wrong types and invalid platform combinations failed. The expanded Small lab and test files passed and each rejected a bad embedded item. | `outside/schemas/`, `logs/independent-schema.log` |
| Check the documented YAML limits. The strict loader rejects a duplicate key and an integer written as `1.0`, while JSON Schema can accept the parsed values. | Pass. Both CLI checks exited 1. The independent validator accepted both parsed values as documented. | `logs/installed-duplicate-key.stderr`, `logs/installed-decimal-int.stderr`, `logs/independent-schema.log` |

Editor completion and replay of new live runs require the separate
offline and live records. This package record covers the existing replay
checks and the installed CLI's offline commands.
