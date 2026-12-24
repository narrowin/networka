# Networka repository guidance

Networka is a multi-vendor device automation CLI (`nw`) and Python SDK
(`NetworkaClient`). Change APIs, flags and file formats freely; keep old
behaviour only when the operator asks for it.

## Repository map

- `src/network_toolkit/cli.py` registers the Typer app and global options.
  `commands/` implements commands, using Rich for presentation.
- `src/network_toolkit/api/` implements operations and returns structured
  results. `client.py` exposes them through the SDK and owns the session pool.
- `src/network_toolkit/config.py` owns Pydantic models and config loading.
  `inventory/` handles inventory import, including Nornir's simple inventory.
- `src/network_toolkit/device.py`, `session_pool.py`, and `transport/` handle
  connection lifecycle, the native Scrapli command transport, and Paramiko SFTP.
- `src/network_toolkit/platforms/` and `builtin_sequences/` contain platform
  operations and packaged command sequences.
- `tests/` contains pytest cases. `docs/` is the MkDocs site.
  `scripts/` and `Taskfile.yml` provide development checks.

## Setup and checks

Run every Python command through uv. `pyproject.toml` sets the uv range and
`.python-version` the Python release.

```bash
uv sync --locked --group dev --extra docs
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy src/
uv run --locked pytest
```

For a change users can see, update the affected guide and its applicable
[changelog](#changelog) entry in the same commit. Check README examples
when the change affects what they promise. Regenerate the CLI reference
for help changes, the platform tables for registry changes, and the schemas
for config model changes. Review the generated diff with the source change.
Use output from real runs and identify the device and version behind a
verification claim. For documentation changes, run
`uv run --locked --extra docs mkdocs build --strict`.
See the [development guide](docs/development.md#documentation) for the
generators and the [documentation guidelines](docs/documentation-guidelines.md#verification)
for checking links and recordings.

## Code boundaries and tests

- Keep command parsing and presentation in the CLI. Reuse shared command
  context and output handling. Check exit status and the applicable stdout,
  stderr, raw, and JSON behavior when it changes.
- Keep API results structured. Put config data and shared validation in existing
  models. Verify config discovery and sequence precedence when changing them.
- Make first use work from a clean install on a qualified platform. Bundle a
  qualified starter sequence and use the installed platform definition by
  default. Require target and access details, plus the platform when inventory
  cannot supply it. Keep custom YAML, driver overrides, and catalog management
  optional. Show the selected command, source, and result, and make errors
  actionable.
- Follow the existing sync and async boundaries. Close device sessions
  explicitly through the client, pool, or transport that owns them.
- Review the contract in the existing tests before choosing a check.
  `test_api_run.py` covers operation results, and `test_cli.py` and
  `test_output_manager.py` cover CLI and output behavior.
  `test_client_session_reuse.py` and `test_session_pool.py` cover connection
  ownership. `test_nornir_simple_inventory_import.py` covers inventory mapping.
- Repair existing tests and use existing entry points. Assert specific results
  and isolate network access at the boundary where a case needs it.

## Scope and completion evidence

- Before editing or reviewing, run `git fetch` and compare `main` with
  `origin/main`. Fast-forward when behind, and base every review on
  `origin/main`. Work lands on `main` in this checkout and is pushed from here.
- Inspect git status and the relevant diff before editing. Preserve unrelated
  changes and untracked files. Keep ordinary local fixes focused and proceed.
- Before changing a feature, read `.scratch/<feature>/spec.md` when it exists.
  It records the operator's settled decisions; change one only on the
  operator's word, and record the change in the spec.
- Verify device behaviour on the local labs and local Explorer instances in
  [local-test-targets.md](.agents/local-test-targets.md) without asking. Obtain
  explicit authorization, with a named target and operation, for any other
  device, and for pushes, deployments, or publication.
- Use [networka-verify](.agents/skills/networka-verify/SKILL.md) to verify a
  code or package change.
- Agents share this checkout: commit only your own files, one agent at a
  time, after the relevant checks. A review runs when the operator asks for
  one.
- Run `git diff --check` before handing off changes. For commit and contribution
  conventions, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Words and decisions

- Before writing or reviewing Markdown, read the [documentation guidelines](docs/documentation-guidelines.md). Use [perfect-docs](https://github.com/mattpocock/skills/blob/dc4eb4d7e5e8c7a6720fb10d7823984ad11b49bf/skills/in-progress/perfect-docs/SKILL.md) for reader-facing Markdown and [writing-for-agents](https://github.com/mattpocock/skills/blob/dc4eb4d7e5e8c7a6720fb10d7823984ad11b49bf/skills/productivity/writing-for-agents/SKILL.md) for agent instructions. Read the installed skill when available, otherwise read the linked version.
- [GLOSSARY.md](GLOSSARY.md) gives the one word for each thing in Networka.
  Read it before writing docs, reports, help text or any other text, use its
  terms, and never use a word on an _Avoid_ line. If a term is missing or
  disputed, ask the operator instead of inventing one.
- [docs/adr/](docs/adr/) records why Networka is shaped as it is. Read the
  matching ADR before changing what it covers, and do not reopen a decision
  without new evidence.
- _Avoid_ lines govern prose, CLI flags, help text, YAML keys, `result.json`
  and evidence fields, report text and code names alike. Name a new flag, key,
  field or identifier with the glossary term, and keep no alias for an old one.
  The Python package `network_toolkit`, the `device_type` key, `--vendor` of
  `nw platforms list`, the inventory `host` address and the `calibration`
  field of the optics inventory keep their names, as they are not the avoided
  sense.

## Changelog

`CHANGELOG.md` is the release notes: GitHub shows each version's section as
the text of its release. Write each entry under `## [Unreleased]`, in Added,
Changed, Removed or Fixed, for the operator who upgrades: what happens now,
what happened before, and any step they must take. Start the entry of a
breaking change with `**Breaking:**`, and after a fix that calls for a
release right away, ask the operator whether to release it;
[ADR 0030](docs/adr/0030-the-operator-decides-when-to-release-and-the-changelog-decides-the-version.md)
says which changes and fixes these are. A later change to unreleased work
updates its entry. A commit users cannot notice ends its
message with the line `Changelog: none`; a `docs`, `style`, `test`, `chore`,
`ci` or `build` commit that is not breaking needs neither. When a pushed
commit lacks both, a later commit carries the line
`Changelog: none for HASH`, once the change has its entry or when users
cannot notice it. Released sections
keep the text their tag shipped; a deliberate correction, such as an entry
the notes missed, carries the line `Changelog: amends X.Y.Z` and gets the
same change in that version's GitHub release.

## Agent skills

Use [networka-review](.agents/skills/networka-review/SKILL.md) when the
operator asks for a review, and
[networka-release](.agents/skills/networka-release/SKILL.md) when the
operator asks for a release.

### Issue tracker

Each feature has one spec at `.scratch/<feature>/spec.md` and no ticket files.
See [issue-tracker.md](docs/agents/issue-tracker.md).

### Triage labels

The five default roles. See
[triage-labels.md](docs/agents/triage-labels.md).

### Domain docs

One context: `GLOSSARY.md` and `docs/adr/`. See
[domain.md](docs/agents/domain.md) before adding a term or a decision record.
