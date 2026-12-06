"""Confirmation patterns for device commands that ask one yes/no question.

``DeviceSession.send_prompted`` and ``DeviceSession.reboot`` answer the prompt.
"""

from __future__ import annotations


class ConfirmationPattern:
    """A confirmation pattern for interactive device commands."""

    def __init__(
        self, prompt: str, response: str, is_reboot_operation: bool = False
    ) -> None:
        """Initialize confirmation pattern.

        Parameters
        ----------
        prompt : str
            The exact prompt text to expect from the device
        response : str
            The response to send (empty string means press Enter)
        is_reboot_operation : bool
            Whether this pattern is for a reboot/restart operation
        """
        self.prompt = prompt
        self.response = response
        self.is_reboot_operation = is_reboot_operation
