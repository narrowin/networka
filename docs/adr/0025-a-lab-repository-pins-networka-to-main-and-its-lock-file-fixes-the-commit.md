# A lab repository pins Networka to `main` and its lock file fixes the commit

A **lab repository** names Networka as a Git dependency on the branch `main` in its `pyproject.toml`.
Its `uv.lock` records the exact commit, so every `uv sync --locked` installs that commit until someone runs `uv lock --upgrade-package networka` and commits the new lock file.

```toml
[project]
dependencies = ["networka"]

[tool.uv.sources]
networka = { git = "https://github.com/narrowin/networka", branch = "main" }
```

## Why

Networka changes on `main` faster than it is released, and every build reported 0.5.2, so lab repositories carried hand-made source archives and operator hosts carried hand-made virtual environments checked by tree hash.
A branch source with a lock file gives one exact commit per lab repository, a reviewed one-line change to move it, and no files to copy.
`nw --version` names the commit of a Git install, so a run shows which Networka judged it.

## Considered options

- **Pin a release from PyPI.** Rejected: fixes reach the labs only after a release, and releases are rare.
- **Pin a commit or tag in `pyproject.toml`.** Rejected: the lock file already fixes the commit, and a second pin must be edited by hand on every move.
- **Vendor a source archive in the lab repository.** Rejected: the archive hides which commit it holds and must be rebuilt and copied for every fix.

## Consequences

Moving to a newer Networka is `uv lock --upgrade-package networka`, a check of the lab's tests, and a commit of `uv.lock`.
A lab repository that needs an unmerged Networka change points the source at a branch for that time and back at `main` afterwards.
