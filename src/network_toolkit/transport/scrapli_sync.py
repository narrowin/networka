"""Synchronous Networka sessions backed by Scrapli 2's native CLI."""

from __future__ import annotations

import logging
import os
import re
import select
import subprocess
from contextlib import ExitStack
from importlib.resources import files
from pathlib import Path
from threading import Lock, Timer, get_ident
from time import monotonic
from typing import Any

from scrapli import (
    AuthOptions,
    Cli,
    LookupKeyValue,
    ReadCallback,
    SessionOptions,
    TransportBinOptions,
    TransportSsh2Options,
    TransportTelnetOptions,
)
from scrapli.exceptions import (
    EOFException,
    OperationException,
    ScrapliException,
    TransportException,
)
from scrapli.ffi_types import Cancel
from scrapli.transport import Options

from network_toolkit.exceptions import (
    DeviceConnectionError,
    DeviceExecutionError,
    OperationUnconfirmedError,
)
from network_toolkit.transport.cancellation import current_cancel
from network_toolkit.transport.interfaces import CommandResult
from network_toolkit.transport.openssh import (
    effective_ssh_config,
    ssh_command,
    ssh_launcher,
)
from network_toolkit.transport.recovery_logging import (
    report_native_retries,
    retry_reporter,
)

logger = logging.getLogger(__name__)
_ROUTEROS_SUFFIX = "+ct511w4098h"
_LEGACY_ROUTEROS_SUFFIX = "+cet511w4098h"
_NS_PER_SECOND = 1_000_000_000
# A device cannot reboot and accept SSH again within this idle time, so a
# session used more recently is reused without reading the prompt.
_IDLE_BEFORE_PROMPT_READ_SECONDS = 5.0
_PROMPT_READ_TIMEOUT_NS = 5 * _NS_PER_SECOND
# A fresh RouterOS asks this before its first CLI prompt, so authentication waits.
_ROUTEROS_LICENCE_PROMPT = "Do you want to see the software license?"
_ROUTEROS_LICENCE_MESSAGE = (
    "The device shows its RouterOS first-login licence prompt. "
    "Log in once with an interactive SSH client and answer it, then retry."
)
_ROUTEROS_LICENCE_QUESTION = re.compile(rb"software license\? \[Y/n\]:?\s*$")
_ROUTEROS_X86_TRIAL_PROMPT = re.compile(
    rb'ROUTER HAS NO SOFTWARE KEY.*?Please press "Enter" to continue!\s*$', re.DOTALL
)
_ROUTEROS_CLI_PROMPT = re.compile(rb"\][^\r\n\]]{0,16}>\s*$")
# Drivers whose native open could not be stopped; their callbacks must stay alive.
_ABANDONED_DRIVERS: list[Cli] = []
# On a terminal RouterOS prints a rejection like any other output, so its text is
# the only sign. A reply that starts with one of these is a rejected command.
_ROUTEROS_ERROR_PREFIXES = (
    "syntax error",
    "bad command name",
    "bad parameter",
    "expected end of command",
    "input does not match any value",
    "invalid value for argument",
    "invalid value of",
    "invalid time value for argument",
    "invalid or unexpected argument",
    "failure:",
    "no such item",
    "not enough permissions",
    "Script Error:",
    "Cannot open import file",
)

# RouterOS stops at the first rejection, so it can also follow earlier output as
# the last line. Only a whole message counts there, because output may quote one.
_ROUTEROS_ERROR_LINE = re.compile(
    r"(?:syntax error|bad command name \S+|bad parameter \S+|expected end of command)"
    r" \(line [0-9]+ column [0-9]+\)"
    r"|input does not match any value of \S+"
    r"|invalid (?:time )?value for argument \S+"
    r"|invalid value of \S+, .+"
    r"|invalid value \S+ for \S+, .+"
    r"|invalid or unexpected argument \S+"
    r"|value of [a-zA-Z0-9_-]+ out of range \(-?[0-9]+\.\.-?[0-9]+\)"
    r"|value of [a-zA-Z0-9_-]+ expects .+"
    r"|(?:no such item|not enough permissions)(?: \([0-9]+\))?"
    r"|(?:failure|Script Error): .+"
    r"|Cannot open import file, .+"
    r"|invalid date"
    r"|division by zero"
    r"|conditional is not boolean"
)

# None lets Scrapli select its default and preserves generic connection options.
SCRAPLI_PLATFORM_ALIASES: dict[str, str | None] = {
    "cisco_ios": "cisco_iosxe",
    "linux": None,
    "generic": None,
}


def get_scrapli_definition_catalog() -> tuple[set[str], Path | None]:
    """Return exact YAML names and the active override directory, if configured."""
    from scrapli.cli import CLI_DEFINITIONS_PATH_OVERRIDE

    # Use the same path construction as Scrapli, which replaces the packaged
    # directory whenever the override is set.
    override = (
        Path(f"{CLI_DEFINITIONS_PATH_OVERRIDE}/")
        if CLI_DEFINITIONS_PATH_OVERRIDE is not None
        else None
    )
    definitions = override if override is not None else files("scrapli.definitions")
    if not definitions.is_dir():
        return set(), override

    names = {
        entry.name.removesuffix(".yaml")
        for entry in definitions.iterdir()
        if entry.name.endswith(".yaml") and entry.is_file()
    }
    return names, override


def _transport_options(params: dict[str, Any]) -> Options:
    backend = (params.get("transport") or "system").lower()
    strict = params.get("auth_strict_key", False)
    ssh_config = params.get("ssh_config_file", True)
    known_hosts = params.get("ssh_known_hosts_file")
    if known_hosts:
        known_hosts = os.path.expanduser(known_hosts)
    if backend == "system":
        # Without a path Scrapli sends UserKnownHostsFile=/dev/null. With a path,
        # a changed key there still fails although strict checking is off.
        if params.get("auth_strict_key") is False:
            known_hosts = None
        return TransportBinOptions(
            enable_strict_key=strict,
            ssh_config_path=None if ssh_config else os.devnull,
            known_hosts_path=known_hosts,
            override_open_args=ssh_command(params, unattended=True)
            if "ssh_port" in params
            else None,
        )
    if backend == "ssh2":
        if ssh_config:
            msg = "ssh2 requires ssh_config_file: false. Use system for OpenSSH configuration."
            raise ValueError(msg)
        return TransportSsh2Options(
            known_hosts_path=(known_hosts or str(Path.home() / ".ssh/known_hosts"))
            if strict
            else None
        )
    if backend == "telnet":
        return TransportTelnetOptions()
    msg = (
        f"Unsupported Scrapli 2 transport {backend!r}. Choose system, ssh2, or telnet."
    )
    raise ValueError(msg)


def _routeros_rejected(output: str) -> bool:
    """Return whether a RouterOS reply reports a rejected command."""
    reply = output.strip()
    last_line = reply.rpartition("\n")[2].rstrip("\r")
    return (
        reply.startswith(_ROUTEROS_ERROR_PREFIXES)
        or _ROUTEROS_ERROR_LINE.fullmatch(last_line) is not None
    )


class _LicencePromptError(Exception):
    """The session did not open because RouterOS asked its licence question."""


def _decline_routeros_licence(params: dict[str, Any], timeout: float) -> bool:
    """Answer "n" to the RouterOS licence question in one interactive OpenSSH login.

    RouterOS asks once per device, before the first CLI prompt, and only an
    interactive login clears it. Returns whether the login reached the CLI prompt.
    """
    argv = ssh_command(params, unattended=True)
    password = params.get("auth_password")
    argv[1:1] = ["-tt", "-o", "NumberOfPasswordPrompts=1"] if password else ["-tt"]
    with ssh_launcher(argv, password) as command:
        return _answer_licence_on_pty(command, timeout)


def _answer_licence_on_pty(command: list[str], timeout: float) -> bool:
    primary, secondary = os.openpty()
    try:
        process = subprocess.Popen(
            command,
            stdin=secondary,
            stdout=secondary,
            stderr=secondary,
            start_new_session=True,
        )
    finally:
        os.close(secondary)
    screen = b""
    end = monotonic() + timeout
    quit_sent = False
    try:
        while (left := end - monotonic()) > 0:
            ready, _, _ = select.select([primary], [], [], min(left, 0.5))
            if not ready:
                if process.poll() is not None:
                    return False
                continue
            try:
                chunk = os.read(primary, 4096)
            except OSError:
                return False
            if not chunk:
                return False
            screen = (screen + chunk)[-512:]
            if _ROUTEROS_LICENCE_QUESTION.search(screen):
                os.write(primary, b"n\r")
                screen = b""
            elif _ROUTEROS_CLI_PROMPT.search(screen):
                os.write(primary, b"/quit\r")
                quit_sent = True
                return True
        return False
    finally:
        try:
            process.wait(timeout=5 if quit_sent else 0)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        os.close(primary)


class _OpenScreen:
    """Read and answer known RouterOS startup prompts before the session opens."""

    def __init__(self) -> None:
        self.text = ""
        self.active = True
        self.driver: Cli | None = None
        self.answered = False
        self.acknowledged_trial_notice = False

    def __call__(self, chunk: str) -> None:
        if not self.active:
            return
        self.text = (self.text + chunk)[-512:]
        driver = self.driver
        if driver is None:
            return
        screen = self.text.encode()
        if not self.answered and _ROUTEROS_LICENCE_QUESTION.search(screen):
            self.answered = True
            reply = "n"
        elif not self.acknowledged_trial_notice and _ROUTEROS_X86_TRIAL_PROMPT.search(
            screen
        ):
            self.acknowledged_trial_notice = True
            reply = ""
        else:
            return
        # libscrapli calls the recorder on its read thread while open still owns
        # the session, and its writes take no read lock, so the reply goes out now.
        try:
            if reply:
                driver.write_and_return(reply)
            else:
                driver.write_return()
        except Exception:
            logger.debug("Could not answer the RouterOS startup prompt", exc_info=True)
            return
        if reply:
            logger.info("Declined the RouterOS first-login licence text")
        else:
            logger.info("Acknowledged the RouterOS x86 trial notice")


class ScrapliSyncTransport:
    """Serialize access to each native session, including open and close."""

    def __init__(
        self,
        driver: Cli,
        command_timeout_ns: int,
        *,
        routeros: bool = False,
        ssh_resources: ExitStack | None = None,
        open_screen: _OpenScreen | None = None,
        licence_params: dict[str, Any] | None = None,
    ) -> None:
        self._driver = driver
        # Connection parameters for declining the RouterOS licence question once.
        self._licence_params = licence_params
        self._open_screen = open_screen
        self._command_timeout_ns = command_timeout_ns
        self._routeros = routeros
        self._force_close = False
        self._ssh_resources = ssh_resources
        self._lock = Lock()
        self._last_answer = monotonic()

    @classmethod
    def from_connection_params(cls, params: dict[str, Any]) -> ScrapliSyncTransport:
        platform = params.get("platform")
        routeros = platform == "mikrotik_routeros"
        username = params["auth_username"]
        if routeros:
            if username is None:
                timeout = params["timeout_socket"]
                cancel = current_cancel()
                if cancel is not None:
                    timeout = cancel.remaining_timeout(timeout)
                username = effective_ssh_config(ssh_command(params), timeout)["user"]
            # RouterOS can redraw an intermediate prompt with the legacy console mode.
            username = username.removesuffix(_LEGACY_ROUTEROS_SUFFIX)
            if not username.endswith(_ROUTEROS_SUFFIX):
                username += _ROUTEROS_SUFFIX
        open_seconds = min(
            params.get("timeout_socket", 30), params.get("timeout_transport", 30)
        )
        enable_password = params.get("auth_enable_password")
        password = params["auth_password"]
        options = _transport_options({**params, "auth_username": username})
        logging_uid = (
            f"recovery-{get_ident()}" if retry_reporter.get() is not None else None
        )
        open_screen = _OpenScreen() if routeros else None
        with ExitStack() as resources:
            if isinstance(options, TransportBinOptions) and options.override_open_args:
                argv = options.override_open_args
                if password:
                    argv[1:1] = ["-o", "NumberOfPasswordPrompts=1"]
                options.override_open_args = resources.enter_context(
                    ssh_launcher(argv, password, native=True)
                )
                # SSH_ASKPASS only supplies the password to the final SSH process.
                password = None
            # Scrapli needs the initial timeout before allocating its native pointer.
            driver = Cli(
                params["host"],
                port=params.get("port"),
                definition_file_or_name=platform,
                auth_options=AuthOptions(
                    username=username,
                    password=password,
                    lookups=[LookupKeyValue("enable", enable_password)]
                    if enable_password
                    else None,
                ),
                transport_options=options,
                session_options=SessionOptions(
                    return_char="\r" if routeros else None,
                    operation_timeout_ns=int(open_seconds * _NS_PER_SECOND),
                    recorder_callback=open_screen,
                ),
                logging_uid=logging_uid,
            )
            if open_screen is not None:
                open_screen.driver = driver
            if enable_password:
                # Keep the resolved enable reply out of native debug logs.
                driver.logger.setLevel(logging.WARNING)
            return cls(
                driver,
                int(params.get("timeout_ops", 30) * _NS_PER_SECOND),
                routeros=routeros,
                ssh_resources=resources.pop_all(),
                open_screen=open_screen,
                licence_params={**params, "auth_username": username}
                if routeros and isinstance(options, TransportBinOptions)
                else None,
            )

    def open(self) -> None:
        try:
            self._open_native()
        except _LicencePromptError as exc:
            params, self._licence_params = self._licence_params, None
            if params is None:
                raise DeviceConnectionError(_ROUTEROS_LICENCE_MESSAGE) from exc
            timeout = min(
                params.get("timeout_socket", 30), params.get("timeout_transport", 30)
            )
            cancel = current_cancel()
            if cancel is not None:
                timeout = cancel.remaining_timeout(timeout)
            if not _decline_routeros_licence(params, timeout):
                raise DeviceConnectionError(_ROUTEROS_LICENCE_MESSAGE) from exc
            logger.info("Declined the RouterOS first-login licence text")
            # The SSH launcher answers one password prompt, so reopen from scratch.
            fresh = self.from_connection_params(params)
            fresh._licence_params = None
            fresh.open()
            self._driver = fresh._driver
            self._open_screen = fresh._open_screen
            self._ssh_resources = None

    def _open_native(self) -> None:
        with self._lock, report_native_retries(self._driver.logger):
            current = current_cancel()
            cancel = current.native if current is not None else Cancel()
            try:
                self._driver.open(cancel=cancel)
                self._force_close = False
                self._last_answer = monotonic()
            except Exception as exc:
                self._close_partial_open()
                screen = self._open_screen
                if screen is not None and _ROUTEROS_LICENCE_PROMPT in screen.text:
                    raise _LicencePromptError from exc
                raise
            except BaseException:
                # A signal deadline or Ctrl-C leaves libscrapli opening on its own
                # thread with callbacks into Python; stop it before they are freed.
                cancel.cancel()
                self._close_partial_open()
                if self._driver.ptr is not None:
                    _ABANDONED_DRIVERS.append(self._driver)
                raise
            finally:
                if self._open_screen is not None:
                    self._open_screen.active = False
                    self._open_screen.driver = None
                if self._ssh_resources is not None:
                    self._ssh_resources.close()

    def _close_partial_open(self) -> None:
        if self._driver.ptr is not None:
            try:
                self._driver.close(force=True)
            except Exception:
                logger.debug(
                    "Could not close the partially opened session", exc_info=True
                )

    def close(self) -> None:
        with self._lock:
            if self._driver.ptr is not None:
                cancel = current_cancel()
                deadline = cancel.deadline if cancel is not None else None
                # A deadline-bound read should not wait for a logout reply.
                self._driver.close(force=self._force_close or deadline is not None)

    def send_command(self, command: str) -> CommandResult:
        with self._lock:
            try:
                cancel = current_cancel()
                cancel_options: dict[str, Any] = (
                    {"cancel": cancel.native} if cancel is not None else {}
                )
                result = self._driver.send_input(
                    command,
                    operation_timeout_ns=self._command_timeout_ns,
                    **cancel_options,
                )
            except (ScrapliException, OSError) as exc:
                # The session state is unknown, so do not wait for a clean logout.
                self._force_close = True
                msg = "Device did not acknowledge the command"
                raise OperationUnconfirmedError(msg, command=command) from exc
            self._last_answer = monotonic()
        output = result.result
        failed = result.failed
        if self._routeros:
            first, _, remainder = output.partition("\n")
            first = first.rstrip("\r").strip()
            if first == command or re.fullmatch(
                r"\[[^\]\r\n]+\][^>\r\n]*>\s*" + re.escape(command), first
            ):
                output = remainder
            failed = failed or _routeros_rejected(output)
        return CommandResult(result=output, failed=failed)

    def answers(self) -> bool:
        """Return whether the session still answers, reading the prompt after idle.

        A device that rebooted since the last command closed its end of the
        session; reading the prompt finds that out without sending a command.
        """
        with self._lock:
            if monotonic() - self._last_answer < _IDLE_BEFORE_PROMPT_READ_SECONDS:
                return True
            cancel = current_cancel()
            cancel_options: dict[str, Any] = (
                {"cancel": cancel.native} if cancel is not None else {}
            )
            try:
                self._driver.get_prompt(
                    operation_timeout_ns=min(
                        self._command_timeout_ns, _PROMPT_READ_TIMEOUT_NS
                    ),
                    **cancel_options,
                )
            except (ScrapliException, OSError):
                # The session state is unknown, so do not wait for a clean logout.
                self._force_close = True
                return False
            self._last_answer = monotonic()
            return True

    def send_interactive(
        self,
        interact_events: list[tuple[str, str, bool]],
        timeout_ops: float,
        *,
        expect_disconnect: bool = False,
    ) -> str:
        if (
            len(interact_events) != 2
            or not interact_events[0][1]
            or interact_events[1][1]
        ):
            msg = "Scrapli 2 expects a command with one exact prompt and one reply"
            raise DeviceExecutionError(msg)
        command, prompt, _ = interact_events[0]
        reply, _, hidden = interact_events[1]
        with self._lock:
            if expect_disconnect:
                if hidden:
                    msg = "A restart confirmation must use a non-secret reply"
                    raise DeviceExecutionError(msg)
                return self._confirm_disconnect(command, prompt, reply, timeout_ops)
            try:
                result = self._driver.send_prompted_input(
                    command,
                    prompt,
                    "",
                    reply,
                    hidden_response=hidden,
                    operation_timeout_ns=int(timeout_ops * _NS_PER_SECOND),
                )
            except (ScrapliException, OSError) as exc:
                msg = "Device did not acknowledge the interactive operation"
                raise OperationUnconfirmedError(msg, command=command) from exc
            self._last_answer = monotonic()
        if result.failed:
            msg = "Device rejected the interactive operation"
            raise DeviceExecutionError(
                msg, command=command, details={"error": result.result}
            )
        return result.result

    def _confirm_disconnect(
        self, command: str, prompt: str, reply: str, timeout_ops: float
    ) -> str:
        """Send the reply once and distinguish a subsequent EOF from a lost prompt."""
        cancel = Cancel()
        reply_sent = False

        def confirm(driver: Cli, _recent: str, _output: str) -> None:
            nonlocal reply_sent
            if cancel.cancelled:
                msg = "Restart confirmation deadline exceeded"
                raise OperationException(msg)
            driver.write_and_return(reply)
            reply_sent = True

        timeout = Timer(timeout_ops, cancel.cancel)
        timeout.daemon = True
        timeout.start()
        try:
            self._driver.read_with_callbacks(
                [
                    ReadCallback(
                        name="restart confirmation",
                        contains=prompt,
                        search_depth=len(prompt) * 2,
                        once=True,
                        callback=confirm,
                    )
                ],
                initial_input=command,
                cancel=cancel,
                operation_timeout_ns=int(timeout_ops * _NS_PER_SECOND),
            )
        except (ScrapliException, OSError) as exc:
            ssh2 = isinstance(self._driver.transport_options, TransportSsh2Options)
            if reply_sent and (
                isinstance(exc, EOFException)
                or (ssh2 and isinstance(exc, TransportException))
            ):
                self._force_close = True
                return "Restart confirmation sent and the session ended"
            # The session state is unknown, so do not wait for a clean logout.
            self._force_close = True
            msg = "Device did not acknowledge the restart confirmation"
            raise OperationUnconfirmedError(msg, command=command) from exc
        finally:
            timeout.cancel()

        # The device kept the session open after the restart command, so its
        # state is unknown; do not wait for a clean logout.
        self._force_close = True
        msg = "Device did not acknowledge the restart confirmation"
        raise OperationUnconfirmedError(msg, command=command)
