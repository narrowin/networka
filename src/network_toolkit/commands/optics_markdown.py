# SPDX-License-Identifier: Apache-2.0
"""Format text and tables for the optics Markdown reports."""

from collections.abc import Iterable
from html import escape
from re import sub


def markdown_text(value: str) -> str:
    """Keep values from saved replies on one line as literal text."""
    return sub(
        r"([\\|`*_\[\]!~])", r"\\\1", escape(" ".join(value.split()), quote=False)
    )


def markdown_table(
    headers: tuple[str, ...],
    rows: Iterable[tuple[str, ...]],
    *,
    right: tuple[int, ...] = (),
) -> list[str]:
    """Render a GFM table with modest padding for plain-text readers."""
    body = [tuple(markdown_text(value) for value in row) for row in rows]
    if not body:
        return []
    widths = [
        max(4, len(heading), min(36, max(len(row[index]) for row in body)))
        for index, heading in enumerate(headers)
    ]

    def line(values: tuple[str, ...]) -> str:
        cells = [
            value.rjust(width) if index in right else value.ljust(width)
            for index, (value, width) in enumerate(zip(values, widths, strict=True))
        ]
        return "| " + " | ".join(cells) + " |"

    rules = tuple(
        "-" * (width - 1) + ":" if index in right else "-" * width
        for index, width in enumerate(widths)
    )
    return [line(headers), line(rules), *(line(row) for row in body), ""]
