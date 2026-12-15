# SPDX-License-Identifier: Apache-2.0
"""Compare numeric software releases, including RouterOS prereleases."""

import re


def cumulus_version(os_release: str) -> str:
    """Read Cumulus Linux's version from its os-release reply."""
    fields = dict(line.split("=", 1) for line in os_release.splitlines() if "=" in line)
    release = fields.get("VERSION_ID", "").strip("'\042")
    if fields.get("ID", "").strip("'\042") != "cumulus-linux" or not re.fullmatch(
        r"\d+\.\d+\.\d+", release
    ):
        msg = "Expected a Cumulus Linux release in /etc/os-release"
        raise ValueError(msg)
    return release


def version_key(value: str) -> tuple[int, int, int, int, int]:
    """Sort alpha, beta and release candidates before the corresponding release."""
    match = re.fullmatch(
        r"([0-9]+)\.([0-9]+)(?:\.([0-9]+))?(?:(alpha|beta|rc)([0-9]+))?", value
    )
    if match is None:
        msg = f"Invalid software version '{value}'"
        raise ValueError(msg)
    major, minor, patch, stage, build = match.groups()
    return (
        int(major),
        int(minor),
        int(patch or 0),
        {"alpha": 0, "beta": 1, "rc": 2, None: 3}[stage],
        int(build or 0),
    )
