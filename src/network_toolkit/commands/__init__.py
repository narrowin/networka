# SPDX-FileCopyrightText: 2025-present narrowin <info@narrowin.com>
#
# SPDX-License-Identifier: Apache-2.0
"""Command modules for Networka CLI.

Each module exposes a `register(app: typer.Typer) -> None` function
that attaches its command(s) to the shared Typer application.
"""

CONFIG_HELP = "Configuration directory or config.yml path"
