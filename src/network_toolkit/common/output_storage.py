# SPDX-License-Identifier: Apache-2.0
"""Create private directories for backups and saved results."""

from __future__ import annotations

import os
import stat
from pathlib import Path
from tempfile import mkdtemp

from network_toolkit.exceptions import ConfigurationError


def create_private_output_directory(base: Path, name: str) -> Path:
    """Create a fresh, owner-only output directory in a trusted location."""
    if not name or Path(name).name != name or name == "..":
        msg = f"Invalid output directory name {name!r}"
        raise ConfigurationError(msg)

    root = trusted_output_root(base)
    output_dir = root / name
    try:
        output_dir.mkdir(mode=0o700)
    except FileExistsError:
        # Separate runs in the same second must never share a directory.
        return Path(mkdtemp(prefix=f"{name}_", dir=root))
    return output_dir


def trusted_output_root(base: Path) -> Path:
    """Resolve or create an output parent other users cannot modify."""
    base = base.absolute()
    # Resolve system aliases such as macOS's temporary-directory prefix while
    # preserving the final component for the directory check below.
    root = base.parent.resolve() / base.name
    if root.name == "..":
        root = root.resolve()

    if os.name == "posix":
        trusted_owners = (0, os.geteuid())
        # Check top down so another user cannot replace a directory after it
        # has been checked. Sticky ancestors protect the checked child entry.
        for directory in (*reversed(root.parents), root):
            try:
                entry = directory.lstat()
            except FileNotFoundError:
                directory.mkdir(mode=0o700, exist_ok=True)
                entry = directory.lstat()

            shared_write = entry.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
            sticky_ancestor = directory != root and entry.st_mode & stat.S_ISVTX
            if (
                not stat.S_ISDIR(entry.st_mode)
                or entry.st_uid not in trusted_owners
                or (shared_write and not sticky_ancestor)
            ):
                msg = (
                    f"Unsafe output directory {directory}. Choose a location "
                    "that other users cannot modify."
                )
                raise ConfigurationError(msg)
    else:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)

    return root
