"""Check that CHANGELOG.md records every change users can see since a release.

A feat, fix or perf commit, or a breaking one, since the release tag must
change CHANGELOG.md or carry a ``Changelog: none`` line. Each released section
must keep the text its tag shipped. With --release, ``## [Unreleased]`` must
have entries, as they become the release notes.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CHANGELOG = "CHANGELOG.md"
SUBJECT = re.compile(r"(?P<type>[a-z]+)(?:\([^)]*\))?(?P<breaking>!)?: ")
NEEDS_ENTRY = {"feat", "fix", "perf"}
NO_ENTRY = re.compile(r"^Changelog: none\b", re.MULTILINE)


def git(*args: str) -> str:
    """Run git in the repository and return its output."""
    return subprocess.run(
        ["git", "-C", str(REPO_ROOT), *args],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def sections(text: str) -> dict[str, str]:
    """Map each ``## [name]`` heading of a changelog to the text below it."""
    found: dict[str, str] = {}
    for part in re.split(r"^## ", text, flags=re.MULTILINE)[1:]:
        heading, _, body = part.partition("\n")
        if match := re.match(r"\[([^\]]+)\]", heading):
            found[match.group(1)] = body.strip()
    return found


def commits_without_entry(since: str) -> list[str]:
    """List the commits after ``since`` that need an entry and have none."""
    log = git(
        "log",
        "--no-merges",
        "--format=%x1e%h%x1f%B%x1f",
        "--name-only",
        f"{since}..HEAD",
    )
    missing = []
    for record in log.split("\x1e")[1:]:
        sha, message, files = record.split("\x1f")
        subject = message.partition("\n")[0]
        match = SUBJECT.match(subject)
        breaking = bool(match and match["breaking"]) or "BREAKING CHANGE:" in message
        if not breaking and not (match and match["type"] in NEEDS_ENTRY):
            continue
        if CHANGELOG in files.splitlines() or NO_ENTRY.search(message):
            continue
        missing.append(f"{sha} {subject}")
    return missing


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--since",
        help="release tag to compare with (default: the latest v tag before HEAD)",
    )
    parser.add_argument(
        "--release",
        action="store_true",
        help="also require entries under ## [Unreleased]",
    )
    args = parser.parse_args()
    since = (
        args.since or git("describe", "--tags", "--abbrev=0", "--match", "v*").strip()
    )
    current = sections((REPO_ROOT / CHANGELOG).read_text(encoding="utf-8"))
    shipped = sections(git("show", f"{since}:{CHANGELOG}"))

    problems = [
        f"{commit}: no CHANGELOG.md change and no 'Changelog: none' line"
        for commit in commits_without_entry(since)
    ]
    problems += [
        f"[{name}] differs from the text {since} shipped; "
        "put a later change under [Unreleased]"
        for name, body in shipped.items()
        if name != "Unreleased" and current.get(name) != body
    ]
    if args.release and not current.get("Unreleased"):
        problems.append(
            "[Unreleased] has no entries, so the release would have no notes"
        )

    if problems:
        print(f"CHANGELOG.md is incomplete since {since}:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        print(
            "Add each change under ## [Unreleased]; "
            ".agents/skills/networka-release/SKILL.md describes how.",
            file=sys.stderr,
        )
        return 1
    print(f"CHANGELOG.md records every change since {since}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
