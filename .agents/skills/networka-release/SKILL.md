---
name: networka-release
description: Release a Networka version. Use when the operator asks to release, tag or publish a version; it completes CHANGELOG.md from the commits since the last tag, then tags and publishes.
---

# Release Networka

The release notes are what `[Unreleased]` holds when you tag.
[Building and releasing](../../../docs/development.md#building-and-releasing)
describes what the release scripts check.

1. **Complete the release notes.** Treat the changelog as user-facing
   documentation. Follow the
   [documentation guidelines](../../../docs/documentation-guidelines.md) and
   use the installed `perfect-docs` skill. Read every
   commit since the last tag, its body and its diff:
   `git log --no-merges --stat $(git describe --tags --abbrev=0 --match 'v*')..HEAD`.
   Following the [changelog rules](../../../AGENTS.md#changelog), give each
   change users can notice one entry under `[Unreleased]`, written from the
   commit body and diff in [glossary](../../../GLOSSARY.md) terms. Lead with
   what the user can do or what they need to change. Give the affected command
   or setting and the upgrade step. Use a short example when it helps the
   reader act. Order entries within each section by impact on users. Put major
   new workflows first in Added, urgent upgrade steps first in Changed or
   Removed, and fixes for wrong actions or data loss first in Fixed. Use short
   bold lead-ins for entries users need to spot quickly. Keep implementation
   details in the guide or reference. Mark each
   entry `**Breaking:**` that
   [ADR 0030](../../../docs/adr/0030-the-operator-decides-when-to-release-and-the-changelog-decides-the-version.md)
   calls breaking. A fix to a
   change made since the tag folds into that change's entry. A released
   section that changed without a `Changelog: amends X.Y.Z` line gets its
   tag's text back, and the change moves into `[Unreleased]`. Done when every
   commit is accounted for, by an entry or as
   invisible to users, and
   `uv run --locked python scripts/check_changelog.py --release` passes.
2. **Pick the version.** The check from step 1 prints the lowest next
   version and its reason. Release that version unless the operator names a
   higher one; 1.0 is the operator's decision.
3. **Check the user docs.** For each user-facing release note, follow the
   affected README, guide and reference links. Use a clean installation of
   the candidate to run the changed examples and verify command names,
   accepted inputs, output, defaults and upgrade steps. Regenerate affected
   reference or schema files and check the rendered links. Identify the
   recorded runs or source behind claims about behavior you cannot exercise.
   Fix stale instructions before publication and record what you verified.
4. **Commit and push the notes.** Commit `CHANGELOG.md` on its own, for
   example `docs(changelog): complete the notes for 0.8.0`, and push it:
   `pre-release-check.sh` requires `main` to equal `origin/main`.
5. **Check.** Run `./scripts/pre-release-check.sh`, then
   `./scripts/release.sh --version X.Y.Z --dry-run`, both in the checkout
   that has `main` checked out. Both need tracked files without uncommitted
   changes; when another agent holds such edits, wait until that agent
   commits. Build the docs with
   `uv run --locked --extra docs mkdocs build --strict` when the release
   changes user-facing pages.
6. **Publish on the operator's word.** Show the operator the version, its
   reason and the `[Unreleased]` entries, and ask to publish: PyPI never
   accepts the same version twice. On a yes, run
   `./scripts/release.sh --version X.Y.Z`. It dates the section, sets the
   version, commits, and pushes `main` and the tag together; the Release
   workflow then tests and publishes the package and creates the GitHub
   release from the section.
7. **Verify publication.** Wait for the Release workflow with `gh run watch`
   and check that `gh release view vX.Y.Z` includes the tagged changelog
   entries. Compare the SHA-256 digests of the wheel and source archive on
   GitHub and the destination index. In an empty directory, install the exact
   version from PyPI with `uv run --no-project --with 'networka==X.Y.Z' nw --version`
   and run one command that exercises the released change. Use TestPyPI for
   prereleases. If user guides changed, open the live pages and confirm
   their release-specific examples. Report the GitHub release, package and
   guide links with the checks that passed.
