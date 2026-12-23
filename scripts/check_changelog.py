"""Check that CHANGELOG.md records every change users can see since a release.

A commit since the release tag must change CHANGELOG.md or carry a
``Changelog: none`` line, unless its type is docs, style, test, chore, ci or
build and it is not breaking. A commit without a Conventional Commits type
counts as needing an entry. A later commit accounts for a pushed commit that
has neither with a ``Changelog: none for HASH`` line. Each released section
must keep the text its tag shipped, unless a commit since the tag declares the
correction with a ``Changelog: amends X.Y.Z`` line. A commit marked
breaking needs an ``[Unreleased]`` entry that is marked ``**Breaking:**`` or
removes something. With --release, ``## [Unreleased]`` must have entries, as
they become the release notes.

The check prints the lowest next version the ``[Unreleased]`` entries allow,
following docs/adr/0030, and with --version VERSION it fails when VERSION is
lower; a pre-release of the lowest version counts as that version. With --notes VERSION it prints that version's section, the GitHub
release text, and fails when the section has no entries.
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
NO_ENTRY = re.compile(r"^Changelog: none\b(?! for [0-9a-f]{7})", re.MULTILINE)
NO_ENTRY_FOR = re.compile(r"^Changelog: none for ([0-9a-f]{7,40})\b", re.MULTILINE)
AMENDS = re.compile(r"^Changelog: amends (\S+)", re.MULTILINE)
BREAKING_ENTRY = re.compile(r"^\s*- \*\*Breaking(?::\*\*|\*\*:)", re.MULTILINE)
BREAKING_REASON = "an [Unreleased] entry removes something or is marked **Breaking:**"
VERSION_RULE = "docs/adr/0030-the-operator-decides-when-to-release-and-the-changelog-decides-the-version.md"
VERSION = re.compile(r"v?(\d+)\.(\d+)\.(\d+)((?:a|b|rc)\d+)?")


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


def marked_breaking(message: str) -> bool:
    """Tell whether a commit message declares a breaking change."""
    match = SUBJECT.match(message)
    return bool(match and match["breaking"]) or "BREAKING CHANGE:" in message


def needs_entry(message: str) -> bool:
    """Tell whether a commit message announces a change users can notice."""
    match = SUBJECT.match(message)
    if not match or marked_breaking(message):
        return True
    return match["type"] not in NO_ENTRY_TYPES


def has_entries(body: str, kind: str) -> bool:
    """Tell whether a changelog section has entries under ``### kind``."""
    return re.search(rf"^### {kind}\n+- ", body, re.MULTILINE) is not None


def section_is_breaking(body: str) -> bool:
    """Tell whether a changelog section removes something or marks an entry breaking."""
    return bool(BREAKING_ENTRY.search(body)) or has_entries(body, "Removed")


def parse_version(text: str) -> tuple[tuple[int, int, int], bool]:
    """Return the release numbers of a version and whether it is a pre-release."""
    match = VERSION.fullmatch(text)
    if not match:
        message = f"{text} is not a version such as 0.8.0 or 0.8.0rc1"
        raise SystemExit(message)
    return (int(match[1]), int(match[2]), int(match[3])), bool(match[4])


def lowest_next(since: str, unreleased: str) -> tuple[tuple[int, int, int], str]:
    """Return the lowest version ``unreleased`` allows after the tag ``since``, and why."""
    (major, minor, patch), pre = parse_version(since)
    if major:
        message = (
            f"{VERSION_RULE} has a version rule for 0.x only; add the rule for "
            f"{major}.x before releasing after {since}"
        )
        raise SystemExit(message)
    # A pre-release of 0.y.0 already allows breaking changes; one of 0.y.z does not.
    if section_is_breaking(unreleased) and not (pre and patch == 0):
        return (0, minor + 1, 0), BREAKING_REASON
    if pre:
        return (0, minor, patch), f"{since} is a pre-release of it"
    return (0, minor, patch + 1), "no [Unreleased] entry is breaking"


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
        "--version",
        help="also require VERSION to be at least the lowest next version",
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
    declared = {
        name for _, message, _ in history for name in NO_ENTRY_FOR.findall(message)
    }

    problems = [
        f"{sha} {message.partition('\n')[0]}: "
        "no CHANGELOG.md change and no 'Changelog: none' line"
        for sha, message, files in history
        if needs_entry(message)
        and CHANGELOG not in files
        and not NO_ENTRY.search(message)
        and not any(name.startswith(sha) or sha.startswith(name) for name in declared)
    ]
    problems += [
        f"[{name}] differs from the text {since} shipped; put a later change "
        f"under [Unreleased], or declare a correction with 'Changelog: amends {name}'"
        for name, body in shipped.items()
        if name != "Unreleased" and name not in amended and current.get(name) != body
    ]
    unreleased = current.get("Unreleased", "")
    problems += [
        f"{sha} {message.partition('\n')[0]}: marked breaking, but no "
        "[Unreleased] entry removes something or is marked **Breaking:**"
        for sha, message, _ in history
        if marked_breaking(message) and not section_is_breaking(unreleased)
    ]
    if args.release and not unreleased:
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
    lowest, reason = lowest_next(since, unreleased)
    lowest_text = ".".join(map(str, lowest))
    if args.version and parse_version(args.version)[0] < lowest:
        print(
            f"Version {args.version} is lower than {lowest_text}, the lowest "
            f"next version: {reason}. {VERSION_RULE} sets the version rule.",
            file=sys.stderr,
        )
        return 1
    if unreleased:
        print(f"The next version is {lowest_text} or higher: {reason}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
