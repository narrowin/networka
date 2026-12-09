# Project Governance

## Maintenance Model

- **Primary maintainers**: [narrowin](https://narrowin.ch/en/about.html) engineering team
- **Community contributions**: Welcome via pull requests
- **Code review**: Maintainers review community pull requests before merging and commit their own changes to `main` after the local checks
- **Release cycle**: As needed, no fixed schedule; see [Releases and versions](#releases-and-versions)

## Support

- **Community support**: GitHub Discussions and Issues
- **Bug reports**: GitHub Issues with reproduction steps
- **Feature requests**: GitHub Issues with use case description
- **Security issues**: See SECURITY.md

## Decision Making

- **Feature requests**: Community discussion in GitHub issues
- **User-facing changes**: Documented in the release notes
- **Major architectural changes**: Public RFC process in GitHub Discussions

## Stability Commitments

- **License**: Will remain Apache 2.0 (any change requires fork)
- **Security updates**: Addressed within 30 days of responsible disclosure

## Releases and versions

The maintainers release when they decide. A fix for a security issue, data
loss, a wrong action on a device, a crash or a regression in a released
version calls for a release right away.

A change is breaking when users must change a command, an option, a key in a
config, test or lab file, a `result.json` or evidence field, or an SDK call,
or when saved evidence no longer replays. Its `CHANGELOG.md` entry starts
with `**Breaking:**`, and its commit carries `!` after the type or a
`BREAKING CHANGE:` line.

Each release's version follows its `CHANGELOG.md` section:

- **0.x**: a release with a Removed entry or an entry marked **Breaking:**
  raises the minor version, as 0.7.0 to 0.8.0. Any other release, new
  features included, raises the patch version, as 0.7.0 to 0.7.1.
- **1.0.0**: comes when the maintainers decide, together with the rules for
  the versions after it.

`scripts/check_changelog.py` prints the lowest version a release allows, and
`scripts/release.sh` refuses a lower one; a pre-release of that version, such
as 0.8.0rc1, counts as that version.

## Contributing

- All community contributions reviewed for code quality and alignment with project goals
- See CONTRIBUTING.md for technical requirements
- Contributors retain copyright, grant Apache 2.0 license
