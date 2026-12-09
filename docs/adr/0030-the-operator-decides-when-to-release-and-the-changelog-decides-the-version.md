# The operator decides when to release, and the changelog decides the version

The version of a release follows the `[Unreleased]` section of `CHANGELOG.md` that becomes its release notes, and `scripts/release.sh` refuses a lower version than that section allows.
Before this, the agent that ran a release chose the number by reading the changelog, and nothing checked the choice.

- **Breaking change.** A change is breaking when users must change a command, an option, a key in a config, test or lab file, a `result.json` or evidence field, or an SDK call, or when saved evidence no longer replays.
- **Before 1.0.0.** A release with a Removed entry or an entry marked `**Breaking:**` raises the minor version, as 0.7.0 to 0.8.0. Any other release, new features included, raises the patch version, as 0.7.0 to 0.7.1.
- **1.0.0.** The operator decides when it comes, together with the rule for the versions after it.
- **When to release.** The operator decides. A fix for a security issue, data loss, a wrong action on a device, a crash or a regression in a released version calls for a release right away.
- **The changelog check.** `scripts/check_changelog.py` prints the lowest version the section allows. A pre-release of that version, such as 0.8.0rc1, counts as that version.

## Why

Semantic Versioning leaves every 0.x version free to change anything, so a 0.x project has to say what its numbers mean.
ruff and uv number their 0.x releases this way, and it lets a user who pins `>=0.8.0,<0.9.0` upgrade inside that range without changing anything.
The changelog is the input because every change users can notice already has an entry there, written for the operator who upgrades, and the release reads every commit since the last tag against it.

## Considered options

- **A written rule that the releasing agent applies by judgement.** Rejected: the agent still judges each release, and nothing refuses a wrong number.
- **A tool that takes the version from commit types**, such as commitizen, git-cliff or python-semantic-release. Rejected: they judge by commit type alone, and the breaking renames of 0.6.0 were plain `refactor` commits.
- **Declare 1.0.0 with deprecation periods.** Rejected: Networka changes commands, options and file formats freely, and after 1.0.0 each such change is a major version.
- **One file per change, joined at release with changie or towncrier.** Rejected: neither has a rule for 0.x, and it replaces `CHANGELOG.md` and its check.

## Consequences

A patch release can add commands and options before 1.0.0.
After a 1.x tag the changelog check stops until a decision record states the rule for 1.x.
Marking an entry `**Breaking:**` is a judgement at commit time. The release skill backs it up by reading every commit since the last tag against the definition above, and the changelog check fails a commit marked breaking that has no such entry.
