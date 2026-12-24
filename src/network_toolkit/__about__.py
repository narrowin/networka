# SPDX-FileCopyrightText: 2025-present narrowin <info@narrowin.com>
#
# SPDX-License-Identifier: Apache-2.0
import json
from importlib import metadata

__version__ = "0.10.0"


def installed_commit() -> str | None:
    """The Git commit recorded by the installer in PEP 610 metadata, if any."""
    try:
        direct_url = metadata.distribution("networka").read_text("direct_url.json")
        commit = json.loads(direct_url or "{}").get("vcs_info", {}).get("commit_id")
    except (metadata.PackageNotFoundError, ValueError, AttributeError):
        return None
    return commit if isinstance(commit, str) and commit else None
