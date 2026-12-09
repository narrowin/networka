# Contributing to Networka

Thank you for your interest in contributing to Networka!

For information about project governance, decision-making, and stability commitments, see [GOVERNANCE.md](GOVERNANCE.md).

## Development

Set up the checkout, run the checks and build the docs as the
[development guide](docs/development.md) describes.

## Commit Message Conventions

This project follows [Conventional Commits](https://www.conventionalcommits.org/) format:

```text
<type>(<scope>): <description>

[optional body]

[optional footer]
```

### Types

- **feat**: New feature
- **fix**: Bug fix
- **docs**: Documentation changes
- **style**: Code style changes (formatting, no logic change)
- **refactor**: Code refactoring (no feature or bug fix)
- **test**: Adding or updating tests
- **chore**: Maintenance tasks (dependencies, config)
- **ci**: CI/CD changes
- **perf**: Performance improvements
- **build**: Build system changes

### Examples

```text
feat(cli): add support for Nokia SR Linux
fix(transport): resolve SSH connection timeout
docs: update installation instructions
refactor(cli)!: rename the --old option to --new
ci(deps): bump astral-sh/setup-uv from 4 to 7
```

### Scope

Optional but recommended. Use component names like: `cli`, `transport`, `config`, `backup`, `deps`

### Breaking changes

A breaking change carries `!` after the type, as in the `refactor(cli)!` example, or a `BREAKING CHANGE:` line. [ADR 0030](docs/adr/0030-the-operator-decides-when-to-release-and-the-changelog-decides-the-version.md) says which changes are breaking.

### Changelog

A change users can notice adds its `CHANGELOG.md` entry in the same commit, following the [changelog rules](CLAUDE.md#changelog). `uv run --locked python scripts/check_changelog.py` lists the commits since the last release that miss one.

## Pull Request Process

1. Fork the repository
2. Create a feature branch
3. Verify your changes
4. Ensure all checks pass
5. Submit a pull request

## Reporting Issues

Use the GitHub issue templates. Report a vulnerability as
[SECURITY.md](SECURITY.md) describes.
