# SPDX-License-Identifier: Apache-2.0
"""Compare numeric software releases, including RouterOS prereleases."""

import re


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
