---
name: networka-release
description: Release a Networka version. Use when the operator asks to release, tag or publish a version; it completes CHANGELOG.md from the commits since the last tag, then tags and publishes.
---

# Release Networka

The release notes are what `[Unreleased]` holds when you tag.
[Building and releasing](../../../docs/development.md#building-and-releasing)
describes what the release scripts check.

1. **Complete the release notes.** Read every commit since the last tag, its
   body and its diff:
   `git log --no-merges --stat $(git describe --tags --abbrev=0 --match 'v*')..HEAD`.
   Following the [changelog rules](../../../CLAUDE.md#changelog), give each
   change users can notice one entry under `[Unreleased]`, written from the
   commit body and diff in [glossary](../../../GLOSSARY.md) terms. Mark each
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
3. **Commit and push the notes.** Commit `CHANGELOG.md` on its own, for
   example `docs(changelog): complete the notes for 0.8.0`, and push it:
   `pre-release-check.sh` requires `main` to equal `origin/main`.
4. **Check.** Run `./scripts/pre-release-check.sh`, then
   `./scripts/release.sh --version X.Y.Z --dry-run`. Both need tracked files
   without uncommitted changes; when another agent holds such edits, wait
   until that agent commits.
5. **Publish on the operator's word.** Show the operator the version, its
   reason and the `[Unreleased]` entries, and ask to publish: PyPI never
   accepts the same version twice. On a yes, run
   `./scripts/release.sh --version X.Y.Z`. It dates the section, sets the
   version, commits, and pushes `main` and the tag together; the Release
   workflow then tests and publishes the package and creates the GitHub
   release from the section.
6. **Confirm.** When the Release run ends (`gh run watch`), check that
   `gh release view vX.Y.Z` shows the section's entries, and report the
   release URL.
