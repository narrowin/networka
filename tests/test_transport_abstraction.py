"""Test the transport abstraction implementation."""

import os
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from scrapli import AuthOptions, Cli, SessionOptions, TransportBinOptions
from scrapli.exceptions import OperationException

from network_toolkit.config import DeviceConfig, GeneralConfig, NetworkConfig
from network_toolkit.exceptions import DeviceConnectionError, OperationUnconfirmedError
from network_toolkit.transport.interfaces import Transport
from network_toolkit.transport.openssh import ssh_command
from network_toolkit.transport.scrapli_sync import (
    ScrapliSyncTransport,
    _answer_licence_on_pty,
    _OpenScreen,
    _transport_options,
)

_MODULE = "network_toolkit.transport.scrapli_sync"


class TestTransportAbstraction:
    """Test suite for transport abstraction."""

    @patch.dict(
        os.environ, {"NW_USER_DEFAULT": "admin", "NW_PASSWORD_DEFAULT": "test_password"}
    )
    def test_scrapli_transport_creation(self):
        """Test creating a Scrapli transport instance."""
        # Set up environment variables for credential resolution
        os.environ["NW_USER_DEFAULT"] = "test_user"
        os.environ["NW_PASSWORD_DEFAULT"] = "test_pass"

        try:
            config = NetworkConfig(
                general=GeneralConfig(),
                devices={"test_device": DeviceConfig(host="192.168.1.1")},
            )

            connection_params = config.get_device_connection_params("test_device")

            # Mock Scrapli to avoid actual connection
            with patch("network_toolkit.transport.scrapli_sync.Cli") as mock_scrapli:
                mock_driver = MagicMock()
                mock_scrapli.return_value = mock_driver

                transport = ScrapliSyncTransport.from_connection_params(
                    connection_params
                )

                assert transport is not None
                assert isinstance(transport, Transport)
        finally:
            # Clean up environment variables
            for key in ["NW_USER_DEFAULT", "NW_PASSWORD_DEFAULT"]:
                if key in os.environ:
                    del os.environ[key]

    @patch.dict(
        os.environ, {"NW_USER_DEFAULT": "admin", "NW_PASSWORD_DEFAULT": "test_password"}
    )
    def test_config_connection_params(self):
        """Test connection parameter generation."""
        # Set up environment variables for credential resolution
        os.environ["NW_USER_DEFAULT"] = "test_user"
        os.environ["NW_PASSWORD_DEFAULT"] = "test_pass"

        try:
            config = NetworkConfig(
                general=GeneralConfig(),
                devices={
                    "test_device": DeviceConfig(
                        host="192.168.1.1",
                        port=2222,
                    )
                },
            )

            params = config.get_device_connection_params("test_device")

            assert params["host"] == "192.168.1.1"
            assert params["port"] == 2222
            assert params["timeout_socket"] == 30
        finally:
            # Clean up environment variables
            for key in ["NW_USER_DEFAULT", "NW_PASSWORD_DEFAULT"]:
                if key in os.environ:
                    del os.environ[key]


class TestScrapliSyncTransport:
    """Reply handling and SSH options of the native Scrapli session."""

    @staticmethod
    def _transport(reply: str, *, routeros: bool = True) -> ScrapliSyncTransport:
        driver = MagicMock()
        driver.send_input.return_value = MagicMock(result=reply, failed=False)
        return ScrapliSyncTransport(driver, 1, routeros=routeros)

    @pytest.mark.parametrize(
        "reply",
        [
            "/foo\nbad command name foo (line 1 column 2)",
            "/ip/address/print x\nsyntax error (line 1 column 19)",
            "/interface/set ether9 disabled=yes\nno such item",
            "/x\r\n  failure: already have such address",
            (
                "/interface bridge set [find where name=bridge] mlag-priority=200\r\n"
                "value of mlag-priority out of range (0..128)\r\n"
            ),
        ],
    )
    def test_routeros_error_reply_is_failed(self, reply: str) -> None:
        command = reply.partition("\n")[0].strip()
        result = self._transport(reply).send_command(command)
        assert result.failed is True

    @pytest.mark.parametrize(
        ("command", "reply"),
        [
            (
                "/ip/address/add address=999.1.1.1/24 interface=ether1",
                "invalid value for argument address",
            ),
            (
                "/interface/bridge/add name=b admin-mac=zz:zz",
                "invalid value of admin-mac, mac address required",
            ),
            (
                "/system/scheduler/add name=s interval=soon",
                "invalid time value for argument interval",
            ),
            (
                "/queue/simple/add name=q target=1.1.1.1 max-limit=abc/1",
                "invalid value abc for upload-max-limit, an integer required",
            ),
            (
                "/routing/ospf/instance/add name=o router-id=nope",
                (
                    "invalid value for argument router-id:\r\n"
                    "    invalid value for argument ip\r\n"
                    "    input does not match any value of id"
                ),
            ),
            ("/ip/dns/set servers=abc", "invalid or unexpected argument base"),
            (
                "/ip/pool/add name=p ranges=abc",
                "value of range expects range of ip addresses",
            ),
            ("/system/clock/set date=foo", "invalid date"),
            ("/system/identity/set name=x", "not enough permissions (9)"),
            (
                "/import file-name=nope.rsc",
                "Cannot open import file, file does not exist",
            ),
            (
                "/import file-name=bad.rsc",
                (
                    "first\r\nScript Error: input does not match any value of interface"
                    " (/ip/address/add (interface); line 2)"
                ),
            ),
            (":put (1 / 0)", "division by zero"),
            (':if ("x") do={ :put a }', "conditional is not boolean"),
            (
                ':put ("a" + 1)',
                "Script Error: cannot add string to integer number",
            ),
            (
                ":put before; /system/identity/prnt",
                "before\r\nbad command name prnt (line 1 column 31)",
            ),
            (":put before; /ip/address/remove 99", "before\r\nno such item"),
            (
                '/tool/fetch url="http://127.0.0.1:9/x" output=none',
                (
                    "      status: failed\r\n  downloaded: 0KiB  \r\n"
                    "failure: Connection refused"
                ),
            ),
            (
                "/ip/address/print where disabled=maybe",
                "expected yes or no (line 1 column 34)",
            ),
            (":put before; = 1", "before\r\nexpected command name (line 1 column 14)"),
            (
                "/interface/bridge/add name=b forward-delay=1s",
                "value of forward-delay is out of range (00:00:04 .. 00:00:30)",
            ),
            (
                "/system/ssh 1.1.1.1 port=zz",
                "value of port contains invalid trailing characters",
            ),
            (
                "/ip/firewall/filter/add chain=input src-address=1.1.1.1-",
                "value of range cannot begin or end with '-'",
            ),
            (
                "/ip/firewall/filter/add chain=input protocol=tcp dst-port=9-1",
                "start value of range should be less than end value, like 1-9",
            ),
            (
                "/ip/firewall/filter/add chain=input place-before=*FF",
                "item referred by 'place-before' does not exist (11)",
            ),
            (
                "/interface/print order-by=a,b,c,d",
                (
                    "ambiguous value of value-name, more than one possible value"
                    " matches input"
                ),
            ),
            (
                "/interface/print follow order-by=name",
                "follow and order-by cannot be used together",
            ),
            ("/interface/get [find] name", "invalid internal item number"),
            ("/export file=/nosuch/dir/x", "invalid file name"),
            (':put [:deserialize from=json value="{"]', "invalid json"),
            (
                ":put before; /routing/ospf/instance/add name=o router-id=nope",
                (
                    "before\r\ninvalid value for argument router-id:\r\n"
                    "    invalid value for argument ip\r\n"
                    "    input does not match any value of id"
                ),
            ),
            (
                "/system/script/run nwloop",
                "maximum execution depth reached in 'nwloop' script",
            ),
            ("/system/script/run nwok", "not enough permissions to run script nwok"),
            (
                ":global f do={ :global f; [$f] }; $f",
                "Console has crashed, attempting to reconnect... success",
            ),
            (":local a 5; :set ($a->1) 5", "cannot make shallow copy"),
            (":put [:serialize to=dsv value={1;2}]", "delimiter not specified"),
            (
                ':put [:serialize to=json value={1} delimiter=";"]',
                "delimiter parameter has no effect in json mode",
            ),
            (
                ':put [:deserialize from=dsv value="\\"a;b" delimiter=";"]',
                "quote mismatch, line 1",
            ),
            (
                "/interface/print order-by=name,name",
                'column "name" already used in order-by',
            ),
            (
                "/import file-name=nope.rsc",
                "cannot open import file, \t\t    file does not exist",
            ),
            (
                "/system/backup/save name=x",
                (
                    "Saving system configuration\r\n"
                    "Failed to save system configuration backup"
                ),
            ),
            (
                '/interface/ethernet/set ether1 mtu="15 x"',
                "invalid value 15 x for mtu, an integer required",
            ),
            (
                '/interface/ethernet/set ether1 mtu=""',
                "invalid value  for mtu, an integer required",
            ),
            (
                ':put before; /interface/ethernet/set ether1 mtu="15\\nx"',
                "before\r\ninvalid value 15\r\nx for mtu, an integer required",
            ),
            (
                "/import file-name=nwvalue.rsc",
                (
                    "before\r\nScript Error: invalid value 15\r\nx for mtu, an integer"
                    " required (/interface/ethernet/set (mtu); line 2)"
                ),
            ),
            ("/file/edit nwdir contents", '"nwdir" is a directory'),
            ("/file/edit nwbig.txt contents", '"nwbig.txt" is too large for editing'),
            (
                ':for i from=1 to=12 do={/task/add source=":delay 50s"}',
                "interrupted",
            ),
        ],
    )
    def test_routeros_chr_rejection_is_failed(self, command: str, reply: str) -> None:
        """Replies read from CHR 6.49.24 and 7.20.8 to 7.26rc4."""
        result = self._transport(f"{command}\r\n{reply}\r\n").send_command(command)
        assert result.failed is True

    @pytest.mark.parametrize(
        "reply",
        [
            "a note\nno such item in stock",
            "a note\nbad command name prnt",
            "a note about a failure: Connection refused",
            " 0 R name=v1 comment=failure: Connection refused",
            " 0 name=nwbad source=\n      no such item",
            "a note about the value of mtu out of range",
            "a note\ninvalid value for argument router-id:\n    see below\nready",
            "(<%% bad command name nosuch (line 1 column 2) x)",
            "a note\nerror",
            "a note\nno internal error",
            "a note\nthe upgrade was interrupted",
            "invalid value of temperature may indicate a faulty sensor",
            "no such item in stock",
            "bad parameter names are listed below\nready",
            "handled: division by zero",
            "a note on what to do for mtu, an integer required",
            'a note\n;;; "flash" is a directory on ether1',
        ],
    )
    def test_routeros_error_phrase_inside_output_is_not_failed(
        self, reply: str
    ) -> None:
        assert self._transport(reply).send_command("/log/print").failed is False

    @pytest.mark.parametrize(
        "reply",
        [
            "item already exists",
            "system is busy",
            "error - contact MikroTik support and send a supout file (2)",
            (
                "action timed out - try again, if error continues contact MikroTik"
                " support and send a supout file (13)"
            ),
            "missing value(s) of argument(s) address interface",
            "while resolving address: name does not exist",
            "cannot open output file",
            "error (8)",
            "failure",
            "failure:",
            "failure: no uplink",
            "internal error",
            "could not run script nightly: not enough permissions",
            "not enough permissions to run script nightly",
        ],
    )
    def test_routeros_console_message_is_failed(self, reply: str) -> None:
        """Messages read from the console program of RouterOS 7.20.8 to 7.26rc4."""
        assert self._transport(f"before\r\n{reply}\r\n").send_command("/x").failed

    def test_routeros_normal_reply_is_not_failed(self) -> None:
        reply = "/ip/address/print\n 0 10.0.0.1/24  10.0.0.0  ether1"
        result = self._transport(reply).send_command("/ip/address/print")
        assert result.failed is False
        assert result.result == " 0 10.0.0.1/24  10.0.0.0  ether1"

    def test_routeros_error_text_later_in_reply_is_not_failed(self) -> None:
        reply = "/log/print\n12:00:00 system,error no such item"
        assert self._transport(reply).send_command("/log/print").failed is False

    @pytest.mark.parametrize(
        "reply",
        [
            "value of mlag-priority out of range (0..128) in a note",
            "value of mlag-priority out of range (0..128)\nmore text",
        ],
    )
    def test_routeros_range_error_must_be_the_whole_reply(self, reply: str) -> None:
        assert self._transport(reply).send_command("/log/print").failed is False

    @pytest.mark.parametrize(
        "reply", ["syntax error", "value of mlag-priority out of range (0..128)"]
    )
    def test_error_prefix_ignored_for_other_platforms(self, reply: str) -> None:
        result = self._transport(reply, routeros=False).send_command("x")
        assert result.failed is False

    def test_lost_session_raises_unconfirmed_and_forces_close(self) -> None:
        driver = MagicMock()
        driver.send_input.side_effect = OSError("connection reset")
        transport = ScrapliSyncTransport(driver, 1, routeros=True)
        with pytest.raises(OperationUnconfirmedError):
            transport.send_command("/system/identity/print")
        transport.close()
        driver.close.assert_called_once_with(force=True)

    def test_known_hosts_file_passed_to_system_transport(self) -> None:
        options = _transport_options({"ssh_known_hosts_file": "~/lab/known_hosts"})
        assert options.known_hosts_path == os.path.expanduser("~/lab/known_hosts")

    def test_disabled_strict_checking_ignores_known_hosts_file(self) -> None:
        options = _transport_options(
            {"auth_strict_key": False, "ssh_known_hosts_file": "~/lab/known_hosts"}
        )
        assert options.enable_strict_key is False
        assert options.known_hosts_path is None

    def test_ssh_config_host_becomes_the_destination(self) -> None:
        argv = ssh_command(
            {
                "host": "10.9.9.9",
                "ssh_destination": "lab-rtr",
                "auth_username": "admin",
            }
        )
        assert argv[-1] == "admin@lab-rtr"
        assert "10.9.9.9" not in argv

    def test_without_an_ssh_config_host_the_address_is_the_destination(self) -> None:
        argv = ssh_command({"host": "10.9.9.9", "auth_username": "admin"})
        assert argv[-1] == "admin@10.9.9.9"

    def test_configured_password_is_tried_before_agent_keys(self) -> None:
        argv = ssh_command(
            {"host": "10.9.9.9", "auth_username": "admin", "auth_password": "pw"},
            unattended=True,
        )
        assert "PreferredAuthentications=password,keyboard-interactive,publickey" in (
            argv
        )

    def test_without_a_password_keys_alone_are_offered(self) -> None:
        argv = ssh_command(
            {"host": "10.9.9.9", "auth_username": "admin"}, unattended=True
        )
        assert "PreferredAuthentications=publickey" in argv

    @patch.dict(
        os.environ, {"NW_USER_DEFAULT": "admin", "NW_PASSWORD_DEFAULT": "test_password"}
    )
    @patch("network_toolkit.inventory.ssh_config.ssh_config_states")
    def test_connection_params_carry_the_ssh_config_host(
        self, states: MagicMock
    ) -> None:
        states.return_value = True
        config = NetworkConfig(
            general=GeneralConfig(),
            devices={
                "r1": DeviceConfig(host="10.9.9.9", ssh_config_host="lab-rtr"),
            },
        )

        params = config.get_device_connection_params("r1")

        assert params["ssh_destination"] == "lab-rtr"
        assert params["host"] == "10.9.9.9"

    @patch.dict(
        os.environ, {"NW_USER_DEFAULT": "admin", "NW_PASSWORD_DEFAULT": "test_password"}
    )
    @patch("network_toolkit.inventory.ssh_config.ssh_config_states")
    def test_params_keep_the_address_when_the_config_omits_the_host(
        self, states: MagicMock
    ) -> None:
        states.return_value = False
        config = NetworkConfig(
            general=GeneralConfig(),
            devices={
                "r1": DeviceConfig(host="10.9.9.9", ssh_config_host="lab-rtr"),
            },
        )

        params = config.get_device_connection_params("r1")

        assert "ssh_destination" not in params
        assert params["host"] == "10.9.9.9"

    @patch.dict(
        os.environ, {"NW_USER_DEFAULT": "admin", "NW_PASSWORD_DEFAULT": "test_password"}
    )
    @patch("network_toolkit.inventory.ssh_config.ssh_config_states")
    def test_params_keep_the_address_when_openssh_reads_no_config(
        self, states: MagicMock
    ) -> None:
        states.return_value = True
        config = NetworkConfig(
            general=GeneralConfig(ssh_config_file=False),
            devices={
                "r1": DeviceConfig(host="10.9.9.9", ssh_config_host="lab-rtr"),
            },
        )

        params = config.get_device_connection_params("r1")

        assert "ssh_destination" not in params

    def test_disabled_strict_checking_reads_no_known_hosts_file(self) -> None:
        argv = ssh_command(
            {
                "host": "r1",
                "auth_strict_key": False,
                "ssh_known_hosts_file": "~/lab/known_hosts",
            }
        )
        assert "StrictHostKeyChecking=no" in argv
        assert f"UserKnownHostsFile={os.devnull}" in argv
        assert f"GlobalKnownHostsFile={os.devnull}" in argv
        assert not any(
            "lab/known_hosts" in arg or arg.endswith("=none") for arg in argv
        )

    def test_known_hosts_file_unset_keeps_default(self) -> None:
        assert _transport_options({}).known_hosts_path is None
        strict_ssh2 = _transport_options(
            {"transport": "ssh2", "ssh_config_file": False, "auth_strict_key": True}
        )
        assert strict_ssh2.known_hosts_path == str(Path.home() / ".ssh/known_hosts")

    def test_known_hosts_file_passed_to_strict_ssh2_transport(self) -> None:
        params = {
            "transport": "ssh2",
            "ssh_config_file": False,
            "auth_strict_key": True,
            "ssh_known_hosts_file": "/etc/lab_known_hosts",
        }
        assert _transport_options(params).known_hosts_path == "/etc/lab_known_hosts"

    def test_known_hosts_setting_reaches_connection_params(self) -> None:
        config = NetworkConfig(
            general=GeneralConfig(ssh_known_hosts_file="/etc/lab_known_hosts"),
            devices={"r1": DeviceConfig(host="192.168.1.1", user="u", password="p")},
        )
        params = config.get_device_connection_params("r1")
        assert params["ssh_known_hosts_file"] == "/etc/lab_known_hosts"


# Stands in for an SSH login to a fresh RouterOS: it asks the licence question,
# then shows the CLI prompt and records every reply it reads.
_FRESH_ROUTEROS = """
import sys
from pathlib import Path

log = Path(sys.argv[1])
sys.stdout.write("MikroTik RouterOS\\r\\nDo you want to see the software license? [Y/n]: ")
sys.stdout.flush()
log.write_text(sys.stdin.readline().strip() + "\\n")
sys.stdout.write("\\r\\n[admin@CHR] > ")
sys.stdout.flush()
with log.open("a") as out:
    out.write(sys.stdin.readline().strip() + "\\n")
"""


# A fresh RouterOS CLI on a terminal: the licence question, then a prompt for
# every line it reads. Each line is recorded.
_FRESH_ROUTEROS_CLI = """
import sys
from pathlib import Path

log = Path(sys.argv[1])
sys.stdout.write("MikroTik RouterOS\\r\\nDo you want to see the software license? [Y/n]: ")
sys.stdout.flush()
for line in sys.stdin:
    with log.open("a") as out:
        out.write(line.strip() + "\\n")
    sys.stdout.write("\\r\\n[admin@CHR] > ")
    sys.stdout.flush()
"""


class _Interrupt(BaseException):
    """A non-Exception exit such as a signal deadline."""


class TestRouterOSLicencePrompt:
    """The first-login licence question and an interrupted open."""

    @staticmethod
    def _seen_prompt() -> _OpenScreen:
        screen = _OpenScreen()
        screen("Do you want to see the software license? [Y/n]: ")
        return screen

    def test_open_declines_licence_as_soon_as_it_is_asked(self, tmp_path: Path) -> None:
        device = tmp_path / "device.py"
        device.write_text(_FRESH_ROUTEROS_CLI)
        log = tmp_path / "replies"
        screen = _OpenScreen()
        # The system transport runs this command on a terminal instead of ssh.
        driver = Cli(
            "r1",
            definition_file_or_name="mikrotik_routeros",
            auth_options=AuthOptions(username="admin+ct511w4098h"),
            transport_options=TransportBinOptions(
                override_open_args=[sys.executable, str(device), str(log)]
            ),
            session_options=SessionOptions(
                return_char="\r",
                operation_timeout_ns=20 * 1_000_000_000,
                recorder_callback=screen,
            ),
        )
        screen.driver = driver
        transport = ScrapliSyncTransport(
            driver, 5 * 1_000_000_000, routeros=True, open_screen=screen
        )
        started = time.monotonic()
        try:
            transport.open()
            # Well inside the open timeout, which an unanswered question uses up.
            assert time.monotonic() - started < 10
        finally:
            transport._force_close = True
            transport.close()
        assert log.read_text().splitlines()[0] == "n"
        assert screen.driver is None

    def test_screen_answers_the_question_once(self) -> None:
        screen = _OpenScreen()
        screen.driver = MagicMock()
        screen("Do you want to see the software license? [Y/n]: ")
        screen("\r\nDo you want to see the software license? [Y/n]: ")
        screen.driver.write_and_return.assert_called_once_with("n")

    def test_screen_without_driver_only_records(self) -> None:
        screen = self._seen_prompt()
        assert screen.answered is False

    def test_login_declines_licence_and_quits(self, tmp_path: Path) -> None:
        device = tmp_path / "device.py"
        device.write_text(_FRESH_ROUTEROS)
        log = tmp_path / "replies"
        command = [sys.executable, str(device), str(log)]
        assert _answer_licence_on_pty(command, 10) is True
        assert log.read_text().splitlines() == ["n", "/quit"]

    def test_login_without_prompt_fails_at_timeout(self) -> None:
        command = [sys.executable, "-c", "import time; time.sleep(30)"]
        assert _answer_licence_on_pty(command, 0.5) is False

    def test_open_declines_licence_once_and_reopens(self) -> None:
        driver = MagicMock(ptr=None)
        driver.open.side_effect = OperationException("TimeoutExceeded")
        params = {"host": "r1", "platform": "mikrotik_routeros"}
        transport = ScrapliSyncTransport(
            driver,
            1,
            routeros=True,
            open_screen=self._seen_prompt(),
            licence_params=params,
        )
        fresh = ScrapliSyncTransport(MagicMock(), 1, routeros=True)
        with (
            patch(f"{_MODULE}._decline_routeros_licence", return_value=True) as answer,
            patch.object(
                ScrapliSyncTransport, "from_connection_params", return_value=fresh
            ) as rebuild,
        ):
            transport.open()
        assert answer.call_args.args[0] is params
        rebuild.assert_called_once_with(params)
        assert transport._driver is fresh._driver

    def test_open_without_answer_names_the_prompt(self) -> None:
        driver = MagicMock(ptr=None)
        driver.open.side_effect = OperationException("TimeoutExceeded")
        transport = ScrapliSyncTransport(
            driver, 1, routeros=True, open_screen=self._seen_prompt()
        )
        with pytest.raises(DeviceConnectionError, match="licence prompt"):
            transport.open()

    def test_failed_answer_names_the_prompt(self) -> None:
        driver = MagicMock(ptr=None)
        driver.open.side_effect = OperationException("TimeoutExceeded")
        transport = ScrapliSyncTransport(
            driver,
            1,
            routeros=True,
            open_screen=self._seen_prompt(),
            licence_params={"host": "r1"},
        )
        with (
            patch(f"{_MODULE}._decline_routeros_licence", return_value=False),
            pytest.raises(DeviceConnectionError, match="licence prompt"),
        ):
            transport.open()

    def test_interrupted_open_is_cancelled_and_closed(self) -> None:
        driver = MagicMock(ptr=object())
        driver.open.side_effect = _Interrupt()

        def close(*, force: bool) -> None:
            driver.ptr = None

        driver.close.side_effect = close
        transport = ScrapliSyncTransport(driver, 1, routeros=True)
        with pytest.raises(_Interrupt):
            transport.open()
        assert driver.open.call_args.kwargs["cancel"].cancelled is True
        driver.close.assert_called_once_with(force=True)
