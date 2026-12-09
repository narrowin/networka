# Release decisions for Networka: research

9 December 2026. This file records findings, not a decision. A checker
tested 21 key claims against their sources; the four it found wrong and the
one without a source are corrected here.

## 1. Question

How should Networka decide when to cut a release, and which version number
(major, minor or patch) a release gets?

## 2. Networka today

Each fact was checked in the repository on 9 December 2026.

| Fact | File |
| --- | --- |
| The changelog follows Keep a Changelog 1.0.0 and Semantic Versioning 2.0.0. | `CHANGELOG.md` (header) |
| GitHub shows each version's `CHANGELOG.md` section as the text of its release. | `CLAUDE.md` (Changelog) |
| The package is at 0.7.0 and declares "Development Status :: 4 - Beta". The version is read from `src/network_toolkit/__about__.py`. | `pyproject.toml`, `CHANGELOG.md` |
| "Release cycle: As needed, no fixed schedule". | `GOVERNANCE.md` line 8 |
| "API releases: Versioned with MAJOR.MINOR.PATCH. Release-specific compatibility commitments are recorded in the release plan." No file named a release plan exists. The nearest document is a qualification report for 0.2.0. | `GOVERNANCE.md` line 26; `docs/development/networka-release-qualification.md` |
| Security support covers the latest stable minor and the previous minor for 90 days after a new release. | `SECURITY.md` |
| "Change APIs, flags and file formats freely; keep old behaviour only when the operator asks for it." | `CLAUDE.md` line 4 |
| Every commit needs a changelog entry or a `Changelog: none` line, unless its type is docs, style, test, chore, ci or build and it is not breaking. The check reads the Conventional Commits type and the `!` marker. | `CLAUDE.md` (Changelog); `scripts/check_changelog.py` |
| The only version rule: use the version the operator names; otherwise the next minor when `[Unreleased]` adds or removes something or asks users to act; else the next patch. Nothing says when to cut a release or when a major or 1.0 is due. | `.agents/skills/networka-release/SKILL.md` step 2 |
| Releases run locally: `scripts/pre-release-check.sh`, then `scripts/release.sh --version X.Y.Z`. The script accepts `1.2.3` and the pre-releases `1.2.3a1`, `1.2.3b1` and `1.2.3rc1` (line 68) and pushes `main` and the tag in one atomic push (line 259). | `.agents/skills/networka-release/SKILL.md`; `scripts/release.sh` |
| The Release workflow parses the tag with PEP 440. It publishes stable versions to PyPI and pre-releases to TestPyPI. | `.github/workflows/release.yml` |
| Work goes straight to `main`, with no pull requests and no CI on pushes to `main`. `GOVERNANCE.md` says the opposite: "Community contributions: Welcome via pull requests" and "All changes reviewed before merge". | Operator practice; `CLAUDE.md` ("Work lands on `main` in this checkout"); `GOVERNANCE.md` |
| 0.5.2 shipped on 2026-11-27. 0.6.0, 0.6.1 and 0.7.0 all shipped on 2026-12-09. | `CHANGELOG.md` |
| 0.6.0 renamed lab file keys, CLI options and `result.json` fields and removed config keys, without deprecation. | `CHANGELOG.md` ([0.6.0]) |
| Saved **evidence** carries a format number that **replay** checks (`EVIDENCE_FORMAT`). `[Unreleased]` raises it from 2 to 3, so runs saved with 0.7.0 replay only with the nw that recorded them. | `src/network_toolkit/labtest.py` line 60; `CHANGELOG.md` ([Unreleased]) |

Users: network operators who run nw against **devices**, SDK users of
`NetworkaClient`, and **lab** users who **replay** saved **evidence**.

## 3. Version number rules

### SemVer 2.0.0

- A project must declare a public API; 1.0.0 defines it
  ([SemVer](https://semver.org/spec/v2.0.0.html)).
- For X > 0: a compatible fix bumps the patch, compatible new functionality
  bumps the minor, and any incompatible change to the public API bumps the
  major ([SemVer](https://semver.org/spec/v2.0.0.html)).
- Under 0.y.z "Anything MAY change at any time"; the bump rules do not apply
  ([SemVer](https://semver.org/spec/v2.0.0.html)).
- The FAQ suggests starting at 0.1.0 and bumping the minor for each later
  release. It does not separate breaking changes from features before 1.0
  ([SemVer](https://semver.org/spec/v2.0.0.html)).
- Release 1.0.0 when the software runs in production, users depend on a
  stable API, or you already worry about compatibility
  ([SemVer FAQ](https://semver.org/#faq)).
- A deprecation ships in a minor release; removal comes in a later major
  ([SemVer](https://semver.org/spec/v2.0.0.html)).
- An accidental break in a minor release is fixed by a new minor that
  restores compatibility. A shipped version is never modified
  ([SemVer](https://semver.org/spec/v2.0.0.html)).
- Updating dependencies without changing the public API is compatible
  ([SemVer](https://semver.org/spec/v2.0.0.html)).

### The 0.y.z gap and how others fill it

- Cargo treats a change in y of 0.y.z as breaking and a change in z as
  compatible: the left-most non-zero number acts as the major
  ([Cargo](https://doc.rust-lang.org/cargo/reference/semver.html)).
- This is a convention, not a SemVer rule.

### PEP 440 (Python versions)

- A release candidate is written `0.8.0rc1`. PEP 440 normalizes a hyphen
  form such as `0.8.0-rc.1` to `0.8.0rc1`; a `+` starts a local version label,
  which public indexes such as PyPI do not accept
  ([PEP 440](https://peps.python.org/pep-0440/)).
- Order within one release: `.devN`, `aN`, `bN`, `rcN`, final, `.postN`
  ([version specifiers](https://packaging.python.org/en/latest/specifications/version-specifiers/)).
- Installers skip pre-releases unless asked, so an rc reaches only testers
  who opt in
  ([Packaging guide](https://packaging.python.org/en/latest/discussions/versioning/)).
- Post-releases are for errors that do not change the software, such as
  release notes; bug fixes go in a new patch
  ([PEP 440](https://peps.python.org/pep-0440/)).
- `~= 0.7` matches `>= 0.7, == 0.*`, so SDK users who pin that way accept
  every later 0.x release, breaking ones included
  ([PEP 440](https://peps.python.org/pep-0440/)).
- The Packaging User Guide leaves the version choice to the maintainer and
  gives no 0.x guidance
  ([Packaging guide](https://packaging.python.org/en/latest/discussions/versioning/)).

### Yanking (PEP 592)

- A yanked release stays on PyPI. Installers skip it unless an exact `==` or
  `===` pin matches only it, and should warn. The yank can carry a reason and
  can be undone ([PEP 592](https://peps.python.org/pep-0592/)).
- Deleting a release breaks users who pinned it, which is why PEP 592 offers
  yanking instead ([PEP 592](https://peps.python.org/pep-0592/)).

### Keep a Changelog

- Keep `Unreleased` at the top and move it into a version section at release
  time ([Keep a Changelog](https://keepachangelog.com/en/1.1.0/)).
- Types: Added, Changed, Deprecated, Removed, Fixed, Security. Always list
  deprecations, removals and breaking changes
  ([Keep a Changelog](https://keepachangelog.com/en/1.1.0/)).
- A pulled version stays in the changelog, marked `[YANKED]`
  ([Keep a Changelog](https://keepachangelog.com/en/1.1.0/)).
- It sets no bump rules
  ([Keep a Changelog](https://keepachangelog.com/en/1.1.0/)).
- Networka cites version 1.0.0 of the format; these findings come from 1.1.0.
  The Deprecated and Security types and `[YANKED]` are in 1.1.0.

Gap: none of SemVer, PEP 440, the Packaging User Guide, PEP 592 or Keep a
Changelog says when or how often to release
([SemVer](https://semver.org/spec/v2.0.0.html)).

## 4. Tools that decide versions

All of these map Conventional Commits types to bumps: `fix` to patch, `feat`
to minor, `!` or `BREAKING CHANGE` to major
([Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/)).
Conventional Commits has no 0.x version rule; its FAQ advises proceeding during
initial development "as if you've already released the product"
([Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/)).

| Tool | 0.x options | How it runs | Changelog | Fit for straight-to-main, no PRs, local releases, hand-written notes |
| --- | --- | --- | --- | --- |
| git-cliff | `breaking_always_bump_major=false` makes a break bump the minor on 0.x; `features_always_bump_minor=false` makes `feat` bump the patch. Defaults not stated ([git-cliff bump](https://git-cliff.org/docs/configuration/bump)). | `--bumped-version` prints the next version locally ([git-cliff](https://git-cliff.org/docs/usage/bump-version)). | Rendered from commits; `--prepend` writes into an existing file ([git-cliff args](https://git-cliff.org/docs/usage/args)). | Good as an advisory check in `release.sh`. Depends on `!` markers. |
| commitizen | `major_version_zero` makes a break bump the minor on 0.x; no option makes `feat` bump the patch. `refactor` and `perf` give a patch ([cz bump](https://commitizen-tools.github.io/commitizen/commands/bump/)). | `cz bump --get-next` and `--dry-run` run locally ([cz bump](https://commitizen-tools.github.io/commitizen/commands/bump/)). | Incremental mode keeps manual edits ([cz changelog](https://commitizen-tools.github.io/commitizen/commands/changelog/)). | Good as an advisory check. Depends on `!` markers. |
| python-semantic-release | `major_on_zero=false` makes a break bump the minor on 0.x. `allow_zero_version` defaults to false since v10, so an unconfigured run jumps to 1.0.0 ([PSR config](https://python-semantic-release.readthedocs.io/en/latest/configuration/configuration.html)). | `version --print` or `--noop` locally; a full run commits, tags, pushes and creates a VCS release ([PSR commands](https://python-semantic-release.readthedocs.io/en/latest/api/commands.html)). | Inserts generated text at a marker ([PSR config](https://python-semantic-release.readthedocs.io/en/latest/configuration/configuration.html)). | Partial: `--print` fits; a full run would replace `release.sh` and compete with hand-written notes. |
| release-please | `bump-minor-pre-major` and `bump-patch-for-minor-pre-major`, both false by default ([manifest docs](https://github.com/googleapis/release-please/blob/main/docs/manifest-releaser.md)). | Opens and merges a Release PR through the GitHub API with a write token ([release-please](https://github.com/googleapis/release-please), [CLI](https://github.com/googleapis/release-please/blob/main/docs/cli.md)). | Notes are corrected only in squash-merged PR bodies ([release-please](https://github.com/googleapis/release-please)). | Poor: needs PRs and a bot or token. |
| towncrier | None; it does not pick the version ([towncrier](https://towncrier.readthedocs.io/en/stable/)). | Local; `towncrier check` verifies a branch adds a fragment ([towncrier CLI](https://towncrier.readthedocs.io/en/stable/cli.html)). | One file per change, written for users; pip uses it ([pip](https://pip.pypa.io/en/stable/development/contributing/)). | Moderate: keeps prose, avoids edit conflicts between agents; would change `check_changelog.py`. |
| changie | Each change kind sets a level; `changie batch auto` takes the highest. No 0.x handling documented ([changie](https://changie.dev/config/)). | Local. | One file per change. | Moderate: the bump comes from the prose kind, not the commit type; 0.x needs manual handling. |

Keep a Changelog calls commit-log diffs a bad changelog
([Keep a Changelog](https://keepachangelog.com/en/1.1.0/)), which argues
against letting a tool write Networka's notes.

## 5. How comparable projects decide

| Project | Before 1.0 | After 1.0 | Breaking changes and deprecation | Cadence and trigger |
| --- | --- | --- | --- | --- |
| ruff | Minor for breaking changes, patch for fixes and other changes; lists the minor triggers, such as removing a deprecated option or an incompatible config change ([ruff](https://docs.astral.sh/ruff/versioning/)). | Once the API is stable, "the major version number and semantic versioning will be used" ([ruff](https://docs.astral.sh/ruff/versioning/)). | Options and features are deprecated in a patch and removed in a minor; deprecating a lint rule is itself a minor change; new rules sit in preview for at least one minor ([ruff](https://docs.astral.sh/ruff/versioning/)). Breaking changes also go to `BREAKING_CHANGES.md` ([ruff CONTRIBUTING](https://github.com/astral-sh/ruff/blob/main/CONTRIBUTING.md)). | No schedule; frequent ad hoc releases; a script drafts the notes and a maintainer rewrites them ([ruff CONTRIBUTING](https://github.com/astral-sh/ruff/blob/main/CONTRIBUTING.md)). |
| uv | Minor for breaking changes; patch for fixes, enhancements and other non-breaking changes ([uv](https://docs.astral.sh/uv/reference/policies/versioning/)). | Not stated. | Care proportional to real-world impact; the `uv.lock` schema version is public API and changes only in a minor ([uv](https://docs.astral.sh/uv/reference/policies/versioning/)). | Not stated. |
| FastAPI / Typer | Breaking changes and features in minor, fixes in patch; pin to a minor range ([FastAPI](https://fastapi.tiangolo.com/deployment/versions/)). Typer lists Breaking Changes in 0.x minors ([Typer](https://typer.tiangolo.com/release-notes/)); applying FastAPI's page to Typer is an inference. | Not applicable. | Marked in release notes. | Not stated. |
| pydantic | Not covered. | No intentional breaks in V2 minors ([pydantic](https://pydantic.dev/docs/validation/latest/get-started/version-policy/)). | Deprecated features stay until V3; experimental features may change freely ([pydantic](https://pydantic.dev/docs/validation/latest/get-started/version-policy/)). | Not stated. |
| pip | CalVer `YY.N` ([pip](https://pip.pypa.io/en/stable/development/release-process/)). | Not applicable. | At least 6 months of deprecation with warnings; 3 months if fast-tracked ([pip](https://pip.pypa.io/en/stable/development/release-process/)). | Quarterly from `main`, skipped when empty; bugfix releases between ([pip](https://pip.pypa.io/en/stable/development/release-process/)). |
| ansible-core | Not applicable. | Feature and patch releases. | Deprecate over four feature releases, with a changelog fragment, porting-guide entry and `removed_in` version ([ansible](https://docs.ansible.com/ansible/latest/reference_appendices/release_and_maintenance.html), [module lifecycle](https://docs.ansible.com/ansible-core/devel/dev_guide/module_lifecycle.html)). | Feature release about every six months; patches every four weeks ([ansible](https://docs.ansible.com/ansible/latest/reference_appendices/release_and_maintenance.html)). |
| Django | Not applicable. | Feature releases; patches as needed. | Deprecation runs over at least two feature releases: a feature deprecated in release YYYY keeps working with warnings in YYYY+1 and is removed in YYYY+2; breaking changes merged before feature freeze ([Django](https://docs.djangoproject.com/en/dev/internals/release-process/)). | Patch only for security, data loss, crashes, major bugs in new features or regressions; rc at least two weeks before final ([Django](https://docs.djangoproject.com/en/dev/internals/release-process/)). |
| pytest | Not applicable. | Removals only in majors. | Deprecated for at least two minors ([pytest](https://docs.pytest.org/en/stable/backwards-compatibility.html)). | Not stated. |
| CPython | Not applicable. | Annual feature release. | At least two years of deprecation ([PEP 387](https://peps.python.org/pep-0387/)). | Every October; four betas and at least two rcs ([PEP 602](https://peps.python.org/pep-0602/)). |
| Black | Not covered. | Not covered. | Style changes only in the first release of each year; unstable changes behind `--preview` ([Black](https://black.readthedocs.io/en/stable/the_black_code_style/index.html)). | Not stated. |
| httpx | Broke the API in 0.x minors; 0.23.1 admitted a patch should have been a bump ([httpx](https://github.com/encode/httpx/blob/master/CHANGELOG.md)). | Not applicable. | No written policy. | Not stated. |
| netmiko | Not applicable (4.x). | Drops Python versions in minors ([netmiko](https://github.com/ktbyers/netmiko/releases)). | No written policy. | Not stated. |
| nornir | Not applicable. | 3.0.0 moved plugins out of core ([nornir](https://github.com/nornir-automation/nornir)). | No breaking marker; no removal timeline ([nornir changelog](https://nornir.readthedocs.io/en/3.0.0/changelog/index.html)). | Not stated. |
| scrapli | Calendar-style versions such as 2026.11.12 ([PyPI](https://pypi.org/project/scrapli/#history)). | Not applicable. | No written policy. | Not stated. |

The network-automation peers (netmiko, nornir, scrapli) publish no written
versioning or deprecation policy; ruff, uv and FastAPI do.

## 6. When to release

### Triggers

- On demand, with written triggers: Django issues patches "as needed" for
  security, data loss, crashes, major bugs in new features and regressions
  ([Django](https://docs.djangoproject.com/en/dev/internals/release-process/)).
- Ruff releases ad hoc and often
  ([ruff CONTRIBUTING](https://github.com/astral-sh/ruff/blob/main/CONTRIBUTING.md)).
- pip releases `main` on a calendar and skips empty months
  ([pip](https://pip.pypa.io/en/stable/development/release-process/)).

### Batching breaking changes

- Django merges all breaking changes and deprecations before feature freeze
  ([Django](https://docs.djangoproject.com/en/dev/internals/release-process/)).
- Ruff may delay promotions to land them in one minor
  ([ruff](https://docs.astral.sh/ruff/versioning/)).
- Black allows style changes only once a year
  ([Black](https://black.readthedocs.io/en/stable/the_black_code_style/index.html)).

### Cadence

- CPython: annual ([PEP 602](https://peps.python.org/pep-0602/)). pip:
  quarterly ([pip](https://pip.pypa.io/en/stable/development/release-process/)).
  ansible-core: six-monthly features, four-weekly patches
  ([ansible](https://docs.ansible.com/ansible/latest/reference_appendices/release_and_maintenance.html)).
- Ruff and uv publish no cadence
  ([ruff](https://github.com/astral-sh/ruff/blob/main/CONTRIBUTING.md),
  [uv](https://docs.astral.sh/uv/reference/policies/versioning/)).

### Release candidates

- pip's release manager decides per release whether to run a pre-release
  period ([pip](https://pip.pypa.io/en/stable/development/release-process/)).
- Django ships an rc at least two weeks before final
  ([Django](https://docs.djangoproject.com/en/dev/internals/release-process/));
  CPython at least two rcs ([PEP 602](https://peps.python.org/pep-0602/)).
- Pre-releases are excluded from version specifiers unless users opt in
  ([version specifiers](https://packaging.python.org/en/latest/specifications/version-specifiers/)).
- GitHub's pre-release flag marks a release as not ready for production
  ([GitHub](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)).
- Networka's workflow already sends `rc` tags to TestPyPI
  (`.github/workflows/release.yml`).

### Support windows

- Django gives security support to the two most recent series
  ([Django security](https://docs.djangoproject.com/en/dev/internals/security/)).
- Django aims to resolve reports within 90 days
  ([Django security](https://docs.djangoproject.com/en/dev/internals/security/)).
- Networka's `SECURITY.md` promises the previous minor for 90 days, but
  `release.sh` builds from `main` and no maintenance branch exists. No source
  shows a single maintainer keeping a multi-series promise (gap).

### 1.0 criteria

- SemVer: production use, users who depend on a stable API, or worry about
  compatibility ([SemVer FAQ](https://semver.org/#faq)).
- Neither ruff nor uv states when its 1.0 is due
  ([ruff](https://docs.astral.sh/ruff/versioning/),
  [uv](https://docs.astral.sh/uv/reference/policies/versioning/)).
- Operators already run nw against production **devices**, which by the
  SemVer FAQ suggests 1.0 is due. The `CLAUDE.md` rule to change APIs freely
  contradicts 1.0.

### Gaps

- No source gives a rule for one maintainer pushing straight to `main`
  ([GitHub](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)).
- No source sets a security-fix time target for ruff or uv, or a major
  frequency for pytest.

## 7. Options for Networka

Each option is built from the findings above. None is scored or recommended
here.

### A. Written 0.x rule in the skill and GOVERNANCE.md, judged by the agent

- **Which bump:** Cargo/ruff/uv rule. A breaking change to a listed public
  surface bumps 0.Y; everything else bumps 0.y.Z. Public surfaces: CLI
  commands and flags, config keys, **lab file** keys, `result.json` fields,
  the `NetworkaClient` SDK, the **evidence** format number, supported Python
  versions.
- **When:** written triggers. Release a patch at once for security, data
  loss, crash or regression in a released feature. Otherwise release when
  `[Unreleased]` has entries users can notice and the operator asks.
- **Where:** the rule and surface list in `GOVERNANCE.md` (replacing the
  missing release plan); the skill's step 2 points to it.
- **Tradeoffs:** smallest change and closest to today. The agent still judges
  "breaking" by reading prose, which is the drift the operator reported.

### B. A as policy, plus a script check that computes the bump

- **Which bump:** as A. Breaking commits carry `!` (already read by
  `check_changelog.py`), or `[Unreleased]` carries a required **Breaking**
  marker or Removed entry. `release.sh` computes the minimum level and
  refuses a version below it.
- **When:** as A.
- **Where:** `GOVERNANCE.md` for the rule; `scripts/check_changelog.py` or
  `scripts/release.sh` for the check; the skill names the check.
- **Tradeoffs:** turns the skill's prose into a refusal. Works only if `!`
  or the marker is set; 0.6.0's renames would have needed `!`. Can be done
  in the existing script or with git-cliff or commitizen as an advisory
  ([git-cliff](https://git-cliff.org/docs/configuration/bump),
  [cz bump](https://commitizen-tools.github.io/commitizen/commands/bump/)),
  which adds one dev tool.

### C. B plus batching and release candidates for breaking releases

- **Which bump:** as B.
- **When:** breaking changes wait under `[Unreleased]` and ship together in
  one 0.Y release, preceded by `0.Y.0rc1` on TestPyPI and one **lab** cycle
  or **replay** of saved **evidence**. Patches follow the A triggers.
  Broken releases are yanked on PyPI and marked `[YANKED]`, not deleted or
  re-tagged ([PEP 592](https://peps.python.org/pep-0592/),
  [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)).
- **Where:** as B, plus the rc and yank steps in the skill.
- **Tradeoffs:** would have avoided three versions in one day. Adds a step
  per breaking release, and fixes mixed in with held changes wait unless cut
  as a patch.

### D. Declare 1.0 with standard SemVer and a deprecation window

- **Which bump:** SemVer for X > 0: break means major, feature means minor,
  fix means patch ([SemVer](https://semver.org/spec/v2.0.0.html)).
  Deprecate with a warning in a minor, remove in a major.
- **When:** as C; 1.0 itself once the public surfaces are written and one
  release cycle passes without emergency fixes.
- **Where:** `GOVERNANCE.md`, `CLAUDE.md` (the "change freely" line must
  change), `SECURITY.md`, the skill and the check from B.
- **Tradeoffs:** matches the SemVer FAQ for software in production
  ([SemVer FAQ](https://semver.org/#faq)). One-way door: ends quick renames
  and makes every break a major.

### E. Change fragments with a bump level per kind

- **Which bump:** each change is a fragment file whose kind carries a level;
  `changie batch auto` takes the highest ([changie](https://changie.dev/config/)).
  For 0.x, a "breaking" kind would map to minor by hand.
- **When:** as A.
- **Where:** a `changes/` folder, changie config, a rewritten
  `check_changelog.py`, the skill.
- **Tradeoffs:** the bump comes from the prose the agent already writes and
  parallel agents stop editing one file. Replaces the current `CHANGELOG.md`
  workflow and adds a tool with no documented 0.x handling.

### Common to all options

- `SECURITY.md` either states "latest release only" or records a backport
  procedure; today it promises a window no branch supports.
- Tell SDK and **lab** users to pin to a minor range, for example
  `>=0.8.0,<0.9.0`, so a 0.Y bump signals "may break"
  ([FastAPI](https://fastapi.tiangolo.com/deployment/versions/),
  [PEP 440](https://peps.python.org/pep-0440/)).

## 8. Decision

On 2026-12-09 the operator chose option B: `scripts/check_changelog.py`
computes the lowest next version and `scripts/release.sh` enforces it. The
rule first went into `GOVERNANCE.md`. Later that day the operator asked for
Matt Pocock's layout, so the rule moved to
`docs/adr/0030-the-operator-decides-when-to-release-and-the-changelog-decides-the-version.md`, and
`CLAUDE.md` (Changelog) points to it.

## 9. Sources

- https://semver.org/spec/v2.0.0.html
- https://semver.org/
- https://semver.org/#faq
- https://doc.rust-lang.org/cargo/reference/semver.html
- https://peps.python.org/pep-0440/
- https://packaging.python.org/en/latest/specifications/version-specifiers/
- https://packaging.python.org/en/latest/discussions/versioning/
- https://peps.python.org/pep-0592/
- https://keepachangelog.com/en/1.1.0/
- https://www.conventionalcommits.org/en/v1.0.0/
- https://github.com/googleapis/release-please
- https://github.com/googleapis/release-please/blob/main/docs/manifest-releaser.md
- https://github.com/googleapis/release-please/blob/main/docs/cli.md
- https://python-semantic-release.readthedocs.io/en/latest/configuration/configuration.html
- https://python-semantic-release.readthedocs.io/en/latest/api/commands.html
- https://commitizen-tools.github.io/commitizen/commands/bump/
- https://commitizen-tools.github.io/commitizen/commands/changelog/
- https://git-cliff.org/docs/usage/bump-version
- https://git-cliff.org/docs/configuration/bump
- https://git-cliff.org/docs/usage/args
- https://towncrier.readthedocs.io/en/stable/
- https://towncrier.readthedocs.io/en/stable/cli.html
- https://pip.pypa.io/en/stable/development/contributing/
- https://pip.pypa.io/en/stable/development/release-process/
- https://changie.dev/config/
- https://docs.astral.sh/ruff/versioning/
- https://github.com/astral-sh/ruff/blob/main/CONTRIBUTING.md
- https://docs.astral.sh/uv/reference/policies/versioning/
- https://pydantic.dev/docs/validation/latest/get-started/version-policy/
- https://docs.ansible.com/ansible/latest/reference_appendices/release_and_maintenance.html
- https://docs.ansible.com/ansible-core/devel/dev_guide/module_lifecycle.html
- https://fastapi.tiangolo.com/deployment/versions/
- https://typer.tiangolo.com/release-notes/
- https://github.com/encode/httpx/blob/master/CHANGELOG.md
- https://github.com/ktbyers/netmiko/releases
- https://pypi.org/project/scrapli/#history
- https://github.com/nornir-automation/nornir
- https://nornir.readthedocs.io/en/3.0.0/changelog/index.html
- https://peps.python.org/pep-0602/
- https://peps.python.org/pep-0387/
- https://docs.djangoproject.com/en/dev/internals/release-process/
- https://docs.djangoproject.com/en/dev/internals/security/
- https://docs.pytest.org/en/stable/backwards-compatibility.html
- https://black.readthedocs.io/en/stable/the_black_code_style/index.html
- https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository
- https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases
