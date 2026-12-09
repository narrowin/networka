---
name: networka-release
description: Release a Networka version. Use when the operator asks to release, tag or publish a version; it completes CHANGELOG.md from the commits since the last tag, then tags and publishes.
---

# Release Networka

GitHub shows the version's `CHANGELOG.md` section as the text of the release,
so the release notes are exactly what `[Unreleased]` holds when you tag.
[Building and releasing](../../../docs/development.md#building-and-releasing)
describes what the release scripts check.

1. **Complete the release notes.** Read every commit since the last tag, its
   body and its diff:
   `git log --no-merges --stat $(git describe --tags --abbrev=0 --match 'v*')..HEAD`.
   Following the [changelog rules](../../AGENTS.md#changelog), give each
   change users can notice one entry under `[Unreleased]`, written from the
   commit body and diff in [glossary](../../../GLOSSARY.md) terms. A fix to a
   change made since the tag folds into that change's entry. A released
   section that changed gets its tag's text back, and the change moves into
   `[Unreleased]`. Done when every commit is accounted for, by an entry or as
   invisible to users, and
   `uv run --locked python scripts/check_changelog.py --release` passes.
2. **Pick the version.** Use the version the operator names. Otherwise take
   the next minor version when `[Unreleased]` adds or removes something or
   asks users to act, and the next patch version otherwise; give the reason
   in one line.
3. **Commit and push the notes.** Commit `CHANGELOG.md` on its own, for
   example `docs(changelog): complete the notes for 0.8.0`, and push it:
   `pre-release-check.sh` requires `main` to equal `origin/main`.
4. **Check.** Run `./scripts/pre-release-check.sh`, then
   `./scripts/release.sh --version X.Y.Z --dry-run`. Both need tracked files
   without uncommitted changes; when another session holds such edits, wait
   until that session commits.
5. **Publish on the operator's word.** Show the operator the version and the
   `[Unreleased]` entries, and ask to publish: PyPI never accepts the same
   version twice. On a yes, run `./scripts/release.sh --version X.Y.Z`. It
   dates the section, sets the version, commits, and pushes `main` and the
   tag together; the Release workflow then tests and publishes the package
   and creates the GitHub release from the section.
6. **Confirm.** When the Release run ends (`gh run watch`), check that
   `gh release view vX.Y.Z` shows the section's entries, and report the
   release URL.
