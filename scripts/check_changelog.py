"""Check that CHANGELOG.md records every change users can see since a release.

A commit since the release tag must change CHANGELOG.md or carry a
``Changelog: none`` line, unless its type is docs, style, test, chore, ci or
build and it is not breaking. A commit without a Conventional Commits type
counts as needing an entry. Each released section
must keep the text its tag shipped, unless a commit since the tag declares the
correction with a ``Changelog: amends X.Y.Z`` line. With --release,
``## [Unreleased]`` must have entries, as they become the release notes.
With --notes VERSION it prints that version's section, the GitHub release
text, and fails when the section has no entries.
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
NO_ENTRY_TYPES = {"docs", "style", "test", "chore", "ci", "build"}
NO_ENTRY = re.compile(r"^Changelog: none\b", re.MULTILINE)
AMENDS = re.compile(r"^Changelog: amends (\S+)", re.MULTILINE)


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


def commits(since: str) -> list[tuple[str, str, list[str]]]:
    """Return the short hash, message and changed files of each commit after ``since``."""
    log = git(
        "log",
        "--no-merges",
        "--format=%x1e%h%x1f%B%x1f",
        "--name-only",
        f"{since}..HEAD",
    )
    found = []
    for record in log.split("\x1e")[1:]:
        sha, message, files = record.split("\x1f")
        found.append((sha, message, files.splitlines()))
    return found


def needs_entry(message: str) -> bool:
    """Tell whether a commit message announces a change users can notice."""
    match = SUBJECT.match(message)
    if not match or match["breaking"] or "BREAKING CHANGE:" in message:
        return True
    return match["type"] not in NO_ENTRY_TYPES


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
    parser.add_argument(
        "--notes",
        metavar="VERSION",
        help="print the section of VERSION and check nothing else",
    )
    args = parser.parse_args()
    current = sections((REPO_ROOT / CHANGELOG).read_text(encoding="utf-8"))
    if args.notes:
        notes = current.get(args.notes)
        if not notes:
            print(f"CHANGELOG.md has no entries under [{args.notes}]", file=sys.stderr)
            return 1
        print(notes)
        return 0

    since = (
        args.since or git("describe", "--tags", "--abbrev=0", "--match", "v*").strip()
    )
    shipped = sections(git("show", f"{since}:{CHANGELOG}"))
    history = commits(since)
    amended = {name for _, message, _ in history for name in AMENDS.findall(message)}

    problems = [
        f"{sha} {message.partition(chr(10))[0]}: "
        "no CHANGELOG.md change and no 'Changelog: none' line"
        for sha, message, files in history
        if needs_entry(message)
        and CHANGELOG not in files
        and not NO_ENTRY.search(message)
    ]
    problems += [
        f"[{name}] differs from the text {since} shipped; put a later change "
        f"under [Unreleased], or declare a correction with 'Changelog: amends {name}'"
        for name, body in shipped.items()
        if name != "Unreleased" and name not in amended and current.get(name) != body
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
