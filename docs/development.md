# Development Guide

Use this guide to set up a checkout, check a change and prepare a release.
For project governance, see
[GOVERNANCE.md](https://github.com/narrowin/networka/blob/main/GOVERNANCE.md).

## Quick start

Install git and a [uv](https://docs.astral.sh/uv/) version in the range that
`required-version` in `pyproject.toml` accepts. uv selects the Python release in `.python-version`. Networka
requires Python 3.12 or later; development and CI use Python 3.15, and ruff
and mypy check the code against Python 3.12.

```bash
git clone https://github.com/narrowin/networka.git
cd networka
uv sync --locked --group dev --extra docs
uv run --locked pre-commit install
```

## Development checks

```bash
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy src/
uv run --locked pytest
```

For a targeted check, run an existing file or test, such as
`uv run --locked pytest tests/test_api_run.py`. When investigating coverage,
use `uv run --locked pytest --cov=network_toolkit --cov-report=term-missing`.
Choose cases that assert the public result, output, or lifecycle that changed.

Run `bash scripts/test-like-ci.sh` for local lint, format, type, and coverage
checks. Use `task test:ci` for the coverage run alone. If editing workflows,
run `actionlint` when available.

### Documentation

Regenerate the CLI reference after changing help or commands. MkDocs uses
the generated file in `docs/reference/cli.md`: change the help text,
regenerate, and commit the file with the CLI change.

```bash
uv run --locked python scripts/generate_cli_docs.py
uv run --locked --extra docs mkdocs build --clean --strict
```

After a change to the platform registry or an intent check declaration,
regenerate the platform tables, intent check tables and guide links in
`docs/.generated/` with
`uv run --locked python scripts/generate_platform_docs.py`.

With go-task, use `task docs` to regenerate the references and build the
site, or `task docs:serve` to preview it.

After changing the config models in `config.py`, regenerate the
repository's `schemas/` directory:

```bash
uv run --locked python -c "from pathlib import Path; from network_toolkit.config import write_json_schemas; write_json_schemas(Path('schemas'))"
```

Review the generated diff alongside the change that explains it. To verify
a candidate commit from a clean checkout, run the applicable generators
above, then check that the tracked outputs still match the commit:

```bash
git diff --exit-code HEAD -- docs/reference/cli.md docs/.generated/ schemas/
```

### Link checks

Use Lychee 0.24.2 from the Networka checkout. Build into a temporary
`networka/` directory so root-relative media paths resolve as they do on
GitHub Pages. Check the rendered pages and stylesheets, plus the README.
The copied files under `overrides/` are Jinja source templates. Their links
are checked through the pages that render them.

```bash
link_check=$(mktemp -d)
uv run --locked --extra docs mkdocs build --clean --strict \
  --site-dir "$link_check/networka"
find "$link_check/networka" -type f \
  \( -name '*.html' -o -name '*.css' \) \
  ! -path "$link_check/networka/overrides/*" > "$link_check/inputs"
printf '%s\n' README.md >> "$link_check/inputs"

lychee --offline --root-dir "$link_check" --index-files index.html \
  --include-fragments=anchor-only \
  --remap "^https://narrowin\.github\.io/networka file://$link_check/networka" \
  --format json --output "$link_check/internal.json" \
  --files-from "$link_check/inputs"

lychee --root-dir "$link_check" --scheme https --scheme http \
  --exclude-all-private --include-fragments=anchor-only \
  --max-concurrency 24 --host-concurrency 2 --max-retries 0 --timeout 10 \
  --format json --output "$link_check/external.json" \
  --files-from "$link_check/inputs"
```

The offline check resolves Pages URLs against the candidate build. The
HTTP check contacts the deployed Pages site and third-party destinations.
Run the HTTP check again after deployment to verify newly published URLs.
For a persistent 404 or missing heading, confirm the destination and update
the link. Retry rate limits, server errors and timeouts separately, at lower
concurrency. Review access blocks and JavaScript-generated headings in the
browser. For video, also play and seek the recording and enable captions.

## Functional verification

### Offline CLI walkthrough

From the checkout after the locked setup, run this Bash block. It uses
a temporary configuration and keeps optional sequences, schema,
and shell completion installation disabled. It clears color overrides
inside the block to exercise default rendering with redirected output.

```bash
(
    set -eu
    work_dir=$(mktemp -d "${TMPDIR:-/tmp}/networka-offline.XXXXXX")
    trap 'rm -rf -- "$work_dir"' EXIT
    export COLUMNS=200
    unset FORCE_COLOR NO_COLOR NW_OUTPUT_MODE

    config_dir="$work_dir/config"
    uv run --locked nw config init "$config_dir" --yes \
        --no-install-sequences --no-install-completions \
        --no-activate-completions --no-install-schemas
    uv run --locked nw config validate --config "$config_dir" > "$work_dir/validate.txt"
    uv run --locked nw list devices --config "$config_dir" > "$work_dir/devices.txt"
    uv run --locked nw list groups --config "$config_dir" > "$work_dir/groups.txt"
    uv run --locked nw list sequences --config "$config_dir" --platform mikrotik_routeros \
        > "$work_dir/sequences.txt"
    uv run --locked nw info health_check --config "$config_dir" > "$work_dir/health-check.txt"
    uv run --locked nw info system_info --config "$config_dir" --platform mikrotik_routeros \
        > "$work_dir/system-info.txt"

    uv run --locked nw --help > "$work_dir/help.txt"
    uv run --locked nw platforms --help > "$work_dir/platforms-help.txt"
    uv run --locked nw run -h > "$work_dir/run-help.txt"
    status=0
    uv run --locked nw run --not-an-option > "$work_dir/bad-option.txt" 2>&1 || status=$?
    test "$status" -eq 2
    grep -F -- 'No such option: --not-an-option' "$work_dir/bad-option.txt"

    grep -F 'Configuration is valid!' "$work_dir/validate.txt"
    grep -Fw office "$work_dir/groups.txt"
    grep -Fw critical "$work_dir/groups.txt"
    grep -Fw system_info "$work_dir/sequences.txt"
    grep -F 'Usage:' "$work_dir/help.txt" "$work_dir/platforms-help.txt" "$work_dir/run-help.txt"
    grep -F -- '--port' "$work_dir/run-help.txt"
    grep -F '/system resource print' "$work_dir/health-check.txt"
    grep -F '/interface print brief' "$work_dir/health-check.txt"
    grep -F "$(cd "$config_dir" && pwd -P)/sequences/sequences.yml" "$work_dir/health-check.txt"
    if LC_ALL=C grep -l $'\033' "$work_dir/"*.txt; then
        printf 'Unexpected ANSI escape in redirected output\n' >&2
        exit 1
    fi
    cat "$work_dir/system-info.txt"
)
```

Record the `Source` and commands from the displayed `system_info` table.
A temporary inventory still consults user-level sequences. Compare the
commands to the reported file, or to
`src/network_toolkit/builtin_sequences/mikrotik_routeros/common.yml` if
the table reports the built-in file. The `health_check` tests check
the generated, global sequence and its temporary source.

### Clean installation

```bash
bash scripts/test-local-install.sh
```

The script builds the current working tree with `uv build --no-sources`.
It installs the exact new wheel and source archive into separate temporary
uv environments outside the checkout. Package dependencies resolve from the
configured index or uv cache. The script reports SHA-256 hashes, the tested
Python version, dependency consistency, CLI help and version, SDK and native
Scrapli imports, and packaged typing and YAML resources.

### Authorized lab check

For an explicitly approved device and operation, pass the lab config and
exact target name. Inspect the actual identity and OS version output.

```bash
uv run --locked python scripts/lab_validation.py --config /path/to/lab-config --target lab-router
```

The script checks for command errors and nonempty output. With `--list` it
only lists configured devices. For live checks, keep `--target` explicit.
Without either selector the script connects to nothing and exits 1, and
`--tag` can select several devices.

| Check | Evidence |
| --- | --- |
| Unit and service tests | Named code contracts with the boundaries used by the cases |
| Offline CLI walkthrough | Startup, parsing, config generation and loading, sequence inspection, and redirected output |
| Clean artifact installation | Packaging, dependencies, resources, imports, and startup for the tested Python and OS |
| Authorized lab check | Results from the specific commands on the recorded device and OS |

## Code and project structure

- `src/network_toolkit/cli.py` registers the Typer application. Command
  implementations in `commands/` own parsing and Rich presentation.
- `src/network_toolkit/api/` returns structured results to CLI and SDK
  callers. `config.py` owns the Pydantic models and configuration loading.
- `src/network_toolkit/device.py`, `session_pool.py`, and `transport/`
  handle sessions, native Scrapli CLI transport, and Paramiko SFTP.
- `src/network_toolkit/platforms/` and `builtin_sequences/` hold
  platform-specific operations and packaged YAML.
- `tests/`, `docs/`, and `scripts/` contain the existing tests,
  documentation, and development automation.

Follow existing typing, exception, and session lifecycle patterns. Keep
vendor-specific behavior in its existing layer. Change APIs, flags and file
formats freely; keep old behavior only when the maintainer asks for it. See
[CONTRIBUTING.md](https://github.com/narrowin/networka/blob/main/CONTRIBUTING.md)
for contribution and commit conventions.

## Rollback and recovery before a push

When a change needs a recovery step, give the operator the trigger, the
steps to recover, and the check that confirms recovery. Include them in the
affected guide and summarize them in the pull request or commit body.

- For a code regression on `main`, identify the commit to revert. Start with
  a clean `main` that matches `origin/main`, run `git revert <commit>`, and
  repeat the checks for the affected behavior before pushing the revert.
- For an installed release, record the exact version and installation command
  for recovery. If an older version brings back a security issue, prefer a
  workaround that keeps the fix. For example, if Networka refuses a storage
  location, set `general.backup_dir` or `--results-dir` to a private directory
  and verify that the run reports the expected path and creates an owner-only
  directory. See [Backups](backups.md) and [Results](results.md).
- For a change on a device, record the off-device backup and the platform's
  restore procedure. See [RouterOS configuration restore](backups.md#restore-a-routeros-configuration).

## Building and releasing

For local distribution checks, use `uv build --no-sources` followed by
`uv run --locked twine check dist/*` on the resulting artifacts. Use the
clean installation check to verify package behavior from the working tree.

For an authorized release, first complete `## [Unreleased]` in
`CHANGELOG.md` on the intended branch, following the
[changelog rules](https://github.com/narrowin/networka/blob/main/AGENTS.md#changelog):
GitHub shows that section as the release notes. The changelog check names
each commit since the last tag that needs an entry and has none, each
released section that differs from what its tag shipped without a declared
correction, and an empty `[Unreleased]`. It then prints the lowest next
version the `[Unreleased]` entries allow under
[ADR 0030](adr/0030-the-operator-decides-when-to-release-and-the-changelog-decides-the-version.md).

```bash
uv run --locked python scripts/check_changelog.py --release
```

Then start from a clean checkout and run the pre-release quality checks and
dry run for the intended version.

```bash
./scripts/pre-release-check.sh
./scripts/release.sh --version 1.0.0 --dry-run
```

`pre-release-check.sh` needs go-task (`task`) and no uncommitted changes to
tracked files. On `main`, the local branch must equal `origin/main`. It runs
the changelog check, `task lint`, `task format:check`, `task typecheck`,
`task test:ci` and `task test:min-python`, which runs the tests on Python 3.12
in `.venv-min-python`, then writes the checked commit to
`.pre-release-passed`.

`release.sh` needs the same clean tree, the release branch checked out
(`main`, or the one named with `--branch`), a `.pre-release-passed` for the
current commit, a version such as `1.2.3` or `1.2.3rc1` without an existing
`v` tag, and a `CHANGELOG.md` that passes the changelog check with a version
no lower than the one it prints. The dry run checks all of these too.
`--force` skips the branch and marker checks, not the changelog check. A real
release updates the version in `src/network_toolkit/__about__.py`,
`CHANGELOG.md`, `CITATION.cff` and `uv.lock`, commits them, and pushes the
branch and the `v` tag in one atomic push.

Before publication, GitHub Actions installs each freshly built wheel and
source archive in its own environment on Ubuntu and macOS with Python 3.12
and 3.15. Its `uv pip install --exclude-newer "3 days"` limits dependency
files from PyPI to uploads at least three days old. The local distribution
under test is installed directly. Each installation must pass `uv pip check`,
`nw --version` and `nw --help`. The local clean installation script above
checks additional package contents and uses normal index resolution.

The workflow routes stable and prerelease publication to their respective
indexes. It stops before publishing when the
version's `CHANGELOG.md` section has no entries, and otherwise creates the
GitHub release with that section as its text. For previous release evidence, see
[Networka release qualification](development/networka-release-qualification.md).

## Getting help

Use the GitHub issue template for bugs, questions, and feature requests.
Follow [SECURITY.md](https://github.com/narrowin/networka/blob/main/SECURITY.md)
for vulnerability reports.
