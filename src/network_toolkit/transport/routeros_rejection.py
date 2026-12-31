# SPDX-License-Identifier: Apache-2.0
"""Recognize a command that RouterOS rejected from the text of its reply.

On a terminal RouterOS prints a rejection like any other output, so its text is
the only sign. The messages here were read from the RouterOS console program:
`/nova/bin/parser` in each v7 long-term release from 7.20.7 to 7.24.8, 7.25.3 and
7.26rc4, and `/nova/bin/console` in 6.49.24. A few come from `/nova/bin/login` and
from the command data in `/nova/lib/console`.

Pinned m2ir console-error catalog:
https://github.com/tikoci/m2ir/blob/e84bc7445491d573e9babe25da8bf97e44d40cbb/profiles/winbox-ipc/console-errors.yaml

For a new RouterOS release, compare its console messages with the catalog.
Check new or changed patterns against live terminal replies, then update the
patterns and the catalog pin together.

When another part of RouterOS reports an error, the console prints its text behind
`failure: `. An error without text prints as a message with its number, such as
`no such item (4)`, or as `error (8)` when the console has no message for it.
"""

from __future__ import annotations

import re

# A reply that starts with one of these is a rejected command, whatever follows,
# because their text can have more than one line.
_PREFIXES = ("failure:", "Script Error:")

# Messages that RouterOS prints on a line of their own. NAME stands for one word,
# such as an argument, and `...` for any text. Networka compares the whole line,
# because output may quote a part of one.
_MESSAGES = (
    # Any command, script or import
    "failure: ...",
    "failure:",
    "failure",
    "interrupted",
    "Script Error: ...",
    "Cannot open import file, ...",
    "Cannot read import file",
    "Cannot read import file, ...",
    "cannot open import file, ...",
    "no such item",
    "item already exists",
    "item with this name already exists",
    "item with such name already exists",
    "item referred by 'place-before' does not exist",
    "destination item in source list",
    "invalid internal item number",
    "not enough permissions",
    "action failed",
    "action timed out - try again, ...",
    "request timed out",
    "system is busy",
    "internal error",
    "out of memory",
    "runtime limit exceeded",
    "action cancelled",
    "action cancelled, ...",
    "Console has crashed, ...",
    "Could not reconnect to the console",
    "this command requires user input",
    "incomplete input: ...",
    "ambiguous input (...)",
    "no such command or directory (...)",
    "unknown parameter",
    "unknown parameter NAME",
    "error - contact MikroTik support and send a supout file",
    "cannot open file",
    "cannot open output file",
    "cannot write file",
    '"..." is a directory',
    '"..." is too large for editing',
    "file operation error",
    "Failed to save system configuration backup",
    "Failed to restore system configuration",
    "setup aborted, missing page information",
    "cannot execute setup in safe mode",
    "Failed to determine file size",
    "failed to write file contents",
    'invalid path "..."',
    "cannot set NAME",
    # The value of an argument
    "input does not match any value of NAME",
    "ambiguous value of NAME, more than one possible value matches input",
    "invalid value for argument NAME",
    "invalid time value for argument NAME",
    "invalid or unexpected ...",
    "invalid interface value",
    "invalid prefix route distinguisher value",
    "unexpected interface value",
    "unexpected route distinguisher value",
    "invalid value of NAME, ...",
    'invalid value of "counter"',
    "invalid netmask value NAME for NAME",
    "incorrectly formed hexadecimal value of NAME",
    "incorrectly formed value of NAME",
    "separator character should not be last in the value of NAME",
    "NAME must be an even number",
    "value of NAME out of range",
    "value of NAME out of range (...)",
    "value of NAME is out of range",
    "value of NAME is out of range (...)",
    "value of NAME expects ...",
    "value of NAME contains ...",
    "value of NAME cannot ...",
    "value of NAME must ...",
    "value of NAME should ...",
    "start value of NAME should be less ...",
    "while resolving NAME: could not get answer from dns server",
    "while resolving NAME: name does not exist",
    "missing value of argument NAME",
    "missing value(s) of argument(s) ...",
    "missing values",
    "invalid date",
    "invalid time",
    "invalid file name",
    "invalid filename",
    "invalid log topic",
    "invalid regex pattern",
    "incorrect usage, a comma-separated list is expected",
    # Options of print and import
    "NAME and NAME cannot be used together",
    "config and default-config flags cannot be used together",
    "group-by is to be used with count-only or show-ids",
    "order-by can be used with up to three columns",
    'column "NAME" already used in order-by',
    '"about" already used in order-by',
    "unknown column name NAME",
    "maximum of 3 arguments can be used in group-by",
    "cannot use both as-value and filename parameters",
    "dry-run parameter cannot be used in non-verbose mode",
    # Scripts
    "script not found",
    "could not run script ...",
    "not enough permissions to run script ...",
    "cannot run script ...",
    "maximum execution depth reached in '...' script",
    "conditional is not boolean",
    "conditional not boolean",
    "division by zero",
    "shift count is negative",
    "shift count out of range",
    "shift count too big",
    ":break is not in a loop",
    ":continue is not in a loop",
    "invalid variable",
    "invalid variable count",
    "invalid variable type",
    "step value of ':for' loop can't be zero",
    "invalid array index",
    "invalid assignment target",
    "invalid json",
    "invalid json options",
    "invalid script",
    "invalid delimiter",
    "invalid delimiter specified",
    "invalid delimiter value",
    "delimiter not specified",
    "NAME parameter has no effect in json mode",
    "unsupported options",
    "invalid options",
    "unsupported mode",
    "quote mismatch, line NAME",
    "column/value count mismatch, line NAME",
    "column name not a string",
    "order is not an array",
    "input not an array",
    "input is not a string",
    "not an array",
    "array size mismatch",
    "cannot make shallow copy",
    "cannot dereference unique destrination",
    "afraid to create strings larger than 64kB",
    "not enough random values left on device",
    "size of the ranged array is too large (max ...)",
    "value out of range",
    "too many parallel jobs",
    "not allowed to change script owner",
    "user's policy does not allow ...",
    # Serial ports and containers
    "could not start NAME on this port",
    "NAME already running on this port",
    "NAME not in use on this port",
    "port not open in NAME mode",
    "failed to release port, ...",
    "container not running",
)

# The command parser ends each of its messages with the position.
_PARSER = r"(?:syntax error|(?:bad|expected|missing) .+) \(line [0-9]+ column [0-9]+\)"


def _pattern(message: str) -> str:
    return re.escape(message).replace("NAME", r"\S+").replace(r"\.\.\.", ".+")


# Some messages carry the number of the RouterOS error, as in `no such item (4)`.
_ERROR_LINE = re.compile(
    rf"{_PARSER}|error \([0-9]+\)|(?:{'|'.join(map(_pattern, _MESSAGES))})(?: \([0-9]+\))?"
)
# When every accepted form of a value fails, RouterOS indents the reason for each.
_NESTED_ERROR = re.compile(r"invalid value for argument \S+:(?:\r?\n {4,}\S.*)+\Z")

# RouterOS repeats a rejected number as typed, so `invalid value 15 x for mtu, an
# integer required` can have spaces or line breaks in the value, or no value. An
# import adds the prefix and the location.
_TYPED_VALUE_START = re.compile(r"^(?:Script Error: )?invalid value ", re.MULTILINE)
_TYPED_VALUE_END = re.compile(
    r"(?:.* )?for \S+, an integer required(?: \(/.+; line [0-9]+\))?"
)


def routeros_rejected(output: str) -> bool:
    """Return whether a RouterOS reply reports a rejected command.

    RouterOS stops at the first rejection, so its message is the last line, also
    after earlier output, as in an import that stops partway.
    """
    reply = output.strip()
    last_line = reply.rpartition("\n")[2]
    if reply.startswith(_PREFIXES) or _ERROR_LINE.fullmatch(last_line):
        return True
    if _TYPED_VALUE_END.fullmatch(last_line) and _TYPED_VALUE_START.search(reply):
        return True
    nested = f"\n{reply}".rfind("\ninvalid value for argument ")
    return nested >= 0 and _NESTED_ERROR.match(reply, nested) is not None
