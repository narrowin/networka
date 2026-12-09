# Networka runs on Python 3.12 and later and uses uv for all Python work

Networka requires Python 3.12 or later, and development pins Python 3.15.2, the latest stable release.
Every project command, check, test and Python subprocess runs through `uv`, with one locked workflow for development and CI.
ruff and mypy check the code against Python 3.12, the pre-release check runs the tests on Python 3.12 as well as 3.15, and the Release workflow installs the built package on both.

## Why

From 2026-11-25 Networka required Python 3.15: the operator asked during the repository cleanup "why don't we go with the latest stable Python?", and one interpreter kept development and verification simple.
That requirement put `--python 3.15` into the install command.
uv chooses the interpreter before it reads a package's Python requirement, so `uv tool install networka` on a machine whose default Python was 3.11 to 3.14 installed Networka 0.3.0, the last release for those versions, without a warning.
On 2026-12-09 the operator asked "How come we require Python 3.15?" and lowered the requirement to Python 3.12.
The code needed no rewrite: all 1077 tests passed on Python 3.12, 3.13 and 3.14 once eleven `except` clauses had their parentheses back.

## Considered options

- **Keep Python 3.15 and later.** Rejected: the install command then needs `--python 3.15`, and leaving it out installs Networka 0.3.0.
- **Python 3.11 and later.** Rejected: Python 3.11 cannot parse the four generic functions in `src`, such as `def poll[T](...)`, which would have to be rewritten.
- **Test every supported Python.** Rejected: the lowest and the newest version bound the others, and a CI matrix of five versions was dropped on 2026-11-25 as more than the user base needs.

## Consequences

Code uses only the syntax and standard library of Python 3.12; ruff and mypy report anything newer.
A machine whose default Python is 3.11 still gets Networka 0.3.0 from `uv tool install networka`, and the installation page tells its user to add `--python 3.12`.
Lab repositories run Networka through `uv` too.
