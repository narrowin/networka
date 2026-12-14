# SPDX-License-Identifier: Apache-2.0
"""Prepare the qualified Cumulus Linux ONIE payload without invoking ONIE."""

from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
from contextlib import suppress
from ipaddress import IPv4Address, IPv4Interface
from pathlib import Path, PurePosixPath
from shlex import quote
from typing import TYPE_CHECKING, Annotated, Any

import yaml
from pydantic import Field

from network_toolkit import intent
from network_toolkit.api.cumulus_upgrade import (
    EvidenceFile,
    Input,
    Report,
    Text,
    _atomic_write,
    _identity,
    _read,
    _remote_artifact,
    _same_boot,
    digest,
    now,
)
from network_toolkit.device_transfers import calculate_file_checksum
from network_toolkit.inventory.resolve import (
    require_selected_devices,
    resolve_named_targets,
    select_named_target,
)
from network_toolkit.transport.openssh import (
    effective_ssh_config,
    ssh_command,
    ssh_launcher,
)
from network_toolkit.transport.sftp import open_sftp

if TYPE_CHECKING:
    from collections.abc import Iterable

    from network_toolkit.client import NetworkaClient

SOURCE = "5.14.0"
RELEASE = "5.11.5"
IMAGE = f"cumulus-linux-{RELEASE}-mlx-amd64.bin"
# NVIDIA signed Mellanox AMD64 installer used for the qualified downgrade.
IMAGE_SHA256 = "bcae5d6225c42b9044d64d4cf0891eb786327dd59d9bb66528b69ff9077c09e9"  # pragma: allowlist secret
MODE = "onie-ssh"
HOST_KEY = re.compile(r"ssh_host_[A-Za-z0-9_]+_key(?:\.pub)?")
HOST_KEY_GLOBS = "ssh_host_*_key ssh_host_*_key.pub"
HOST_KEYS = "ssh-host-keys.tgz"
AUTHORIZED_KEYS = "authorized_keys"
DeviceName = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]*$")]


class PreloadDevice(Input):
    serial: Text
    model: Text
    startup: Path
    address: IPv4Interface
    gateway: IPv4Address


class Preload(Input):
    target: Text
    provenance: EvidenceFile
    devices: Annotated[dict[DeviceName, PreloadDevice], Field(min_length=1)]


class SshSession:
    """Run checked shell commands and transfers using the same OpenSSH settings."""

    def __init__(
        self,
        client: NetworkaClient,
        name: str,
        *,
        bootstrap: bool = False,
        sudo_tty: bool = False,
    ) -> None:
        auth = "key-first" if bootstrap else "key"
        params = client.config.get_device_connection_params(name, ssh_auth=auth)
        if params["transport"] == "telnet" or params["auth_strict_key"] is not True:
            msg = f"{name} requires SSH with ssh_strict_host_key_checking: true"
            raise ValueError(msg)
        params["auth_username"] = params["auth_username"] or "cumulus"
        if params["auth_username"] != "cumulus":
            msg = f"{name} requires the cumulus SSH user"
            raise ValueError(msg)
        self.params = params
        self.timeout = client.config.general.command_timeout
        self.sudo_tty = sudo_tty
        self.sudo = "sudo" if sudo_tty else "sudo -n"
        self.argv = ssh_command(params, unattended=True)
        self.argv[1:1] = [
            "-T",
            "-o",
            f"ConnectTimeout={params['timeout_socket']}",
            "-o",
            "ClearAllForwardings=yes",
            "-o",
            "PermitLocalCommand=no",
            "-o",
            "UpdateHostKeys=no",
        ]

    def destination(self) -> dict[str, str]:
        effective = effective_ssh_config(self.argv, self.params["timeout_socket"])
        target = {
            "address": self.params["host"],
            "hostname": effective["hostname"],
            "port": effective["port"],
            "user": effective["user"],
        }
        # A jump host leaves address, hostname, port and user alone, so the
        # route belongs in what a later apply compares against. OpenSSH prints
        # it only when one is configured, keeping direct records as they were.
        if route := effective.get("proxyjump", ""):
            target["proxyjump"] = route
        return target

    def run(
        self,
        command: str,
        *,
        tty: bool = False,
        timeout: float | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        timeout = self.timeout if timeout is None else min(self.timeout, timeout)
        if tty and self.sudo_tty:
            return self._run_tty(command, timeout)
        with ssh_launcher(
            [*self.argv, f"LC_ALL=C sh -c {quote(command)}"],
            self.params["auth_password"],
        ) as argv:
            return subprocess.run(
                argv,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                check=False,
                timeout=timeout,
            )

    def _run_tty(
        self, command: str, timeout: float
    ) -> subprocess.CompletedProcess[bytes]:
        # Sudo reads its password from the terminal. Keep command output, which
        # can include a binary key archive, in a private directory for SFTP.
        directory = _read(self, "umask 077; mktemp -d")
        output = f"{directory}/stdout"
        errors = f"{directory}/stderr"
        remote = f"umask 077; ({command}) > {quote(output)} 2> {quote(errors)}"
        with ssh_launcher(
            [self.argv[0], "-tt", *self.argv[2:], f"LC_ALL=C sh -c {quote(remote)}"],
            self.params["auth_password"],
        ) as argv:
            result = subprocess.run(
                argv, stdout=sys.stderr, check=False, timeout=timeout
            )
        if result.returncode == 255:
            return subprocess.CompletedProcess(
                result.args, 255, b"", b"SSH session disconnected"
            )
        with open_sftp(self.params) as sftp:
            try:
                with (
                    sftp.open(output, "rb") as stdout,
                    sftp.open(errors, "rb") as stderr,
                ):
                    return subprocess.CompletedProcess(
                        result.args, result.returncode, stdout.read(), stderr.read()
                    )
            finally:
                for path in (output, errors):
                    with suppress(FileNotFoundError):
                        sftp.remove(path)
                sftp.rmdir(directory)

    def command(self, command: str, *, privileged: bool = False) -> tuple[int, str]:
        if privileged:
            command = f"{self.sudo} {command}"
        result = self.run(command, tty=privileged)
        output = result.stdout
        if result.returncode:
            output += result.stderr
        return result.returncode, output.decode(errors="replace").strip()


def ssh_sessions(
    client: NetworkaClient,
    request: Preload,
    *,
    sudo_tty: bool = False,
) -> dict[str, SshSession]:
    config = client.config
    if "," in request.target or select_named_target(config, request.target) is None:
        msg = f"Expected a named inventory device or group: {request.target}"
        raise ValueError(msg)
    resolved = resolve_named_targets(config, request.target)
    if (
        resolved.unknown_targets
        or set(resolved.resolved_devices) != request.devices.keys()
    ):
        msg = "Inventory target must match the approved devices exactly"
        raise ValueError(msg)
    if not all(
        intent.cumulus(client.devices[name].device_type) for name in request.devices
    ):
        msg = "Cumulus preload requires the cumulus_linux or linux inventory platform"
        raise ValueError(msg)
    if len({device.serial for device in request.devices.values()}) != len(
        request.devices
    ):
        msg = "Each approved device requires a distinct chassis serial number"
        raise ValueError(msg)
    return {
        name: SshSession(client, name, sudo_tty=sudo_tty) for name in request.devices
    }


def intent_targets(
    client: NetworkaClient,
    items: list[intent.IntentItem],
    selected_devices: Iterable[str],
) -> dict[str, dict[str, Any]]:
    if items:
        require_selected_devices(client.config, selected_devices)
        intent.resolve_intent(client, items)
    targets = {}
    for name in sorted({item.device for item in items}):
        params = client.config.get_device_connection_params(name, ssh_auth="key")
        if params["transport"] == "telnet" or not params["auth_strict_key"]:
            msg = f"{name} requires strict SSH for intent checks in this upgrade"
            raise ValueError(msg)
        targets[name] = {
            "address": params["host"],
            "port": params.get("ssh_port", params["port"]),
            "user": params["auth_username"],
            "transport": params["transport"],
        }
        # The SSH config host, not the address, is what OpenSSH dials for such
        # a device; recorded only when set, so direct records stay comparable.
        if destination := params.get("ssh_destination", ""):
            targets[name]["ssh_config_host"] = destination
    return targets


def _startup(path: Path, name: str, device: PreloadDevice) -> bytes:
    content = path.read_bytes()
    try:
        (row,) = yaml.load(content, Loader=intent._UniqueKeyLoader)  # noqa: S506 - SafeLoader subclass
        system = row["set"]["system"]
        user = system["aaa"]["user"]["cumulus"]
        password_hash = user["hashed-password"]
        expected = [
            {
                "set": {
                    "interface": {
                        "eth0": {
                            "type": "eth",
                            "ip": {
                                "address": {str(device.address): {}},
                                "gateway": {str(device.gateway): {}},
                                "vrf": "mgmt",
                            },
                        },
                    },
                    "system": {
                        "hostname": name,
                        "ssh-server": {"state": "enabled"},
                        "aaa": {"user": {"cumulus": user}},
                    },
                },
            }
        ]
        if (
            [row] == expected
            and user.keys() <= {"full-name", "role", "hashed-password"}
            and user["role"] == "system-admin"
            and ("full-name" not in user or isinstance(user["full-name"], str))
            and isinstance(password_hash, str)
            and re.fullmatch(
                r"\$6\$(?:rounds=\d+\$)?[A-Za-z0-9./]{1,16}\$[A-Za-z0-9./]{86}",
                password_hash,
            )
        ):
            return content
    except (KeyError, IndexError, TypeError, ValueError, yaml.YAMLError):
        pass
    # Report no YAML content. It contains the bootstrap credential hash.
    msg = f"{name} requires a management-only NVUE startup YAML matching the approved address, gateway and cumulus account"
    raise ValueError(msg)


def management(session: SshSession, address: str, gateway: str) -> dict[str, Any]:
    addresses = intent.load_json(_read(session, "ip -j -4 address show dev eth0"))
    routes = intent.load_json(_read(session, "ip -j -4 route show vrf mgmt default"))
    interface = IPv4Interface(address)
    if not (
        len(addresses) == 1
        and addresses[0]["ifname"] == "eth0"
        and any(
            row.get("local") == str(interface.ip)
            and row.get("prefixlen") == interface.network.prefixlen
            for row in addresses[0]["addr_info"]
        )
        and len(routes) == 1
        and routes[0].get("dst") == "default"
        and routes[0].get("dev") == "eth0"
        and routes[0].get("gateway") == gateway
    ):
        msg = "Live eth0 address or management VRF default route differs from the approved startup YAML"
        raise ValueError(msg)
    return {"addresses": addresses, "routes": routes}


def source_identity(
    session: SshSession, name: str, device: PreloadDevice
) -> dict[str, str]:
    identity = _identity(session, "onie")
    if identity["release"] != SOURCE:
        msg = f"{name} runs Cumulus {identity['release']}. SSH ONIE requires {SOURCE}; use the console procedure for 5.6.0."
        raise ValueError(msg)
    if (
        identity["hostname"].partition(".")[0] != name
        or identity["serial"] != device.serial
        or identity["model"] != device.model
    ):
        msg = f"{name} has a different hostname, serial number or chassis model"
        raise ValueError(msg)
    return identity


def private_directory(directory: Path) -> None:
    if directory.is_symlink() or directory.stat().st_mode & 0o077:
        msg = f"Use a private directory (0700) for the upgrade record: {directory}"
        raise ValueError(msg)


def _host_key_digests(session: SshSession) -> dict[str, str]:
    result = session.run(
        f"cd /etc/ssh && {session.sudo} sha256sum -- {HOST_KEY_GLOBS}", tty=True
    )
    if result.returncode:
        msg = f"Cannot hash the SSH host keys: {result.stderr.decode(errors='replace').strip()}"
        raise ValueError(msg)
    rows = result.stdout.decode()
    digests = {}
    for line in rows.splitlines():
        sha, filename = line.split()
        if not HOST_KEY.fullmatch(filename) or not re.fullmatch(r"[0-9a-f]{64}", sha):
            msg = "Unexpected SSH host key in the checksum listing"
            raise ValueError(msg)
        digests[filename] = sha
    private = {name for name in digests if not name.endswith(".pub")}
    if not private or private != {
        name[:-4] for name in digests if name.endswith(".pub")
    }:
        msg = "Expected matching private and public SSH host keys"
        raise ValueError(msg)
    return digests


def _authorized_key_digest(session: SshSession) -> str | None:
    status, reply = session.command(
        'file="$HOME/.ssh/authorized_keys"; '
        'if test ! -e "$file" && test ! -L "$file"; then exit 3; fi; '
        'test -f "$file" && test ! -L "$file" && sha256sum -- "$file"'
    )
    if status == 3:
        return None
    parts = reply.split(maxsplit=1)
    if status or len(parts) != 2 or not re.fullmatch(r"[0-9a-f]{64}", parts[0]):
        msg = "Cannot hash the cumulus user's authorized_keys"
        raise ValueError(msg)
    return parts[0]


def _backup(session: SshSession, directory: Path) -> dict[str, Any]:
    expected = _host_key_digests(session)
    result = session.run(
        f"cd /etc/ssh && {session.sudo} tar -czf - -- {HOST_KEY_GLOBS}", tty=True
    )
    if result.returncode:
        msg = f"Cannot read the SSH host-key archive: {result.stderr.decode(errors='replace').strip()}"
        raise ValueError(msg)
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(result.stdout), mode="r:gz") as archive:
        for item in archive:
            if not item.isfile() or item.name not in expected or item.name in seen:
                msg = "Unexpected SSH host-key archive member"
                raise ValueError(msg)
            stream = archive.extractfile(item)
            assert stream is not None
            with stream:
                if hashlib.sha256(stream.read()).hexdigest() != expected[item.name]:
                    msg = "An archived SSH host key differs from its device checksum"
                    raise ValueError(msg)
            seen.add(item.name)
    if seen != expected.keys():
        msg = "The SSH host-key archive is missing approved members"
        raise ValueError(msg)
    authorized = _authorized_key_digest(session)
    if authorized is not None:
        result_keys = session.run('cat -- "$HOME/.ssh/authorized_keys"')
        if (
            result_keys.returncode
            or hashlib.sha256(result_keys.stdout).hexdigest() != authorized
        ):
            msg = "The downloaded authorized_keys differs from its device checksum"
            raise ValueError(msg)
        _atomic_write(directory / AUTHORIZED_KEYS, result_keys.stdout)
    else:
        (directory / AUTHORIZED_KEYS).unlink(missing_ok=True)
    _atomic_write(directory / HOST_KEYS, result.stdout)
    return {
        "files": {
            HOST_KEYS: hashlib.sha256(result.stdout).hexdigest(),
            AUTHORIZED_KEYS: authorized,
        },
        "host_key_digests": expected,
    }


def check_backups(
    session: SshSession,
    directory: Path,
    backup: dict[str, Any],
) -> None:
    private_directory(directory)
    for name, sha256 in backup["files"].items():
        path = directory / name
        if path.is_symlink() or (
            path.exists()
            if sha256 is None
            else (
                not path.is_file()
                or path.stat().st_mode & 0o077
                or calculate_file_checksum(path) != sha256
            )
        ):
            msg = f"Missing, changed or exposed SSH backup: {path}"
            raise ValueError(msg)
    if (
        _host_key_digests(session) != backup["host_key_digests"]
        or _authorized_key_digest(session) != backup["files"][AUTHORIZED_KEYS]
    ):
        msg = "Live SSH keys changed since the off-switch backups were saved"
        raise ValueError(msg)


def _upload(session: SshSession, source: Path, expected: dict[str, Any]) -> None:
    path = expected["path"]
    if _remote_artifact(session, path) != expected:
        # Create privately before SFTP opens it. Never upload through the final name.
        temporary = _read(
            session, f"umask 077; mktemp -- {quote(path + '.upload.XXXXXXXX')}"
        )
        try:
            with open_sftp(session.params) as sftp:
                sftp.put(str(source), temporary)
            if _remote_artifact(session, temporary) != {**expected, "path": temporary}:
                msg = f"Uploaded file failed SHA-256 verification: {path}"
                raise ValueError(msg)
            status, reply = session.command(
                f"mv -fT -- {quote(temporary)} {quote(path)}"
            )
            if status:
                msg = f"Cannot publish {path}: {reply}"
                raise ValueError(msg)
        finally:
            session.command(f"rm -f -- {quote(temporary)}")
    status, _ = session.command(f'test "$(stat -c %a -- {quote(path)})" = 600')
    if status or _remote_artifact(session, path) != expected:
        msg = f"Final file failed private-mode or SHA-256 verification: {path}"
        raise ValueError(msg)


def _device_payload(
    session: SshSession,
    row: dict[str, Any],
    directory: Path,
    image: Path,
    startup: bytes,
    identifier: str,
    name: str,
    device: PreloadDevice,
) -> None:
    remote = _read(
        session,
        f'dir="$HOME/.networka-cumulus-{identifier}"; umask 077; '
        'mkdir -p -- "$dir" && test ! -L "$dir" && '
        'test "$(stat -c %a -- "$dir")" = 700 && printf "%s\\n" "$dir"',
    )
    if not PurePosixPath(remote).is_absolute() or not re.fullmatch(
        r"/[A-Za-z0-9_./-]+", remote
    ):
        msg = "Expected a private staging directory at an absolute device path"
        raise ValueError(msg)
    startup_sha = hashlib.sha256(startup).hexdigest()
    metadata = {
        "device": name,
        "serial": device.serial,
        "model": device.model,
        "source": SOURCE,
        "release": RELEASE,
        "image_sha256": IMAGE_SHA256,
        "startup_sha256": startup_sha,
    }
    with tempfile.TemporaryDirectory(dir=directory) as work:
        startup_file = Path(work) / "startup.yaml"
        startup_file.write_bytes(startup)
        metadata_file = Path(work) / "target.json"
        metadata_file.write_text(json.dumps(metadata, sort_keys=True) + "\n")
        files = {
            IMAGE: (image, IMAGE_SHA256),
            "startup.yaml": (startup_file, startup_sha),
            "target.json": (metadata_file, calculate_file_checksum(metadata_file)),
        }
        for filename, (source, sha) in files.items():
            artifact = {
                "path": f"{remote}/{filename}",
                "bytes": source.stat().st_size,
                "sha256": sha,
            }
            _upload(session, source, artifact)
            row["payload"][filename] = artifact


def preload(
    client: NetworkaClient,
    report: Report,
    manifest_path: Path,
    request: Preload,
    image: Path,
    intent_file: Path | None,
    *,
    sudo_tty: bool = False,
) -> str:
    private_directory(report.directory)
    if (
        image.name != IMAGE
        or not image.is_file()
        or calculate_file_checksum(image) != IMAGE_SHA256
    ):
        msg = f"Use the approved signed NVIDIA {IMAGE} with SHA-256 {IMAGE_SHA256}"
        raise ValueError(msg)
    request.provenance.check(manifest_path.parent)
    startup = {
        name: _startup(manifest_path.parent / device.startup, name, device)
        for name, device in request.devices.items()
    }
    sessions = ssh_sessions(client, request, sudo_tty=sudo_tty)
    targets = {name: session.destination() for name, session in sessions.items()}
    if len({(row["hostname"], row["port"]) for row in targets.values()}) != len(
        targets
    ):
        msg = "The approved devices must have distinct SSH destinations"
        raise ValueError(msg)
    content = intent_file.read_text(encoding="utf-8") if intent_file else None
    items = []
    if content is not None:
        assert intent_file is not None
        items = intent.load_intent(intent_file, contents=content, validate_inputs=False)
        if not request.devices.keys() <= {item.device for item in items}:
            msg = "The supplied intent file must cover every approved Cumulus device"
            raise ValueError(msg)
    binding = {
        "preload": request.model_dump(mode="json"),
        "image": {"name": IMAGE, "sha256": IMAGE_SHA256},
        "startup": {
            name: hashlib.sha256(value).hexdigest() for name, value in startup.items()
        },
        "targets": targets,
        "intent_targets": intent_targets(client, items, request.devices),
        "intent_sha256": hashlib.sha256(content.encode()).hexdigest()
        if content is not None
        else None,
    }
    data = report.data
    if data:
        if (
            data.get("mode") != MODE
            or data["request"] != binding
            or data.get("approval")
        ):
            msg = "This upgrade record binds a different request or already has an approval"
            raise ValueError(msg)
    else:
        if content is not None:
            _atomic_write(report.directory / "intent.yaml", content)
        data.update(
            mode=MODE, request=binding, created_at=now().isoformat(), devices={}
        )
    data.update(verdict="ERROR", activation="preload_incomplete")
    report.save()
    identifier = digest({"created_at": data["created_at"], "request": binding})[:24]
    for name, session in sessions.items():
        rows = data["devices"].setdefault(name, {"preloads": []})["preloads"]
        previous = next((row for row in reversed(rows) if "backup" in row), None)
        row: dict[str, Any] = {"started_at": now().isoformat(), "payload": {}}
        rows.append(row)
        report.save()
        try:
            device = request.devices[name]
            row["identity"] = source_identity(session, name, device)
            row["management"] = management(
                session, str(device.address), str(device.gateway)
            )
            directory = report.directory / name
            directory.mkdir(mode=0o700, exist_ok=True)
            private_directory(directory)
            if previous:
                if not _same_boot(previous["identity"], row["identity"]):
                    msg = "Device identity or boot changed since the SSH keys were backed up"
                    raise ValueError(msg)
                check_backups(session, directory, previous["backup"])
                row["backup"] = previous["backup"]
            else:
                row["backup"] = _backup(session, directory)
            report.save()
            _device_payload(
                session, row, directory, image, startup[name], identifier, name, device
            )
            if not _same_boot(row["identity"], source_identity(session, name, device)):
                msg = "Device identity or boot changed while preloading"
                raise ValueError(msg)
            row["ready"] = True
        except Exception as error:
            row["error"] = str(error)
        row["finished_at"] = now().isoformat()
        report.save()
    if all(data["devices"][name]["preloads"][-1].get("ready") for name in sessions):
        data.update(verdict="PASS", activation="preloaded")
    report.save()
    return data["verdict"]
