# SPDX-License-Identifier: Apache-2.0
"""Cisco IOS-XE platform operations implementation."""

from __future__ import annotations

from typing import ClassVar

from network_toolkit.platforms.cisco_ios.operations import CiscoIOSOperations


class CiscoIOSXEOperations(CiscoIOSOperations):
    """Cisco IOS-XE operations: backup and platform metadata from CiscoIOSOperations."""

    device_type: ClassVar[str] = "cisco_iosxe"
