"""Read the SSH login devices of a Narrowin Explorer and turn them into inventory.

`nw sync explorer` is the only caller. Networka never contacts Explorer while it
loads its config; see ADR 0021.
"""

from __future__ import annotations

import http.client
import json
import ssl
import string
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from network_toolkit.exceptions import ConfigurationError, NetworkToolkitError

LOGIN_PATH = "/api/system/auth/jwt/login"
NETWORKS_PATH = "/api/system/explorer_networks"
LOGIN_DEVICES_PATH = "/api/system/login_devices"

_GERMAN_LETTERS = str.maketrans(
    {"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"}
)
_NAME_CHARS = frozenset(string.ascii_letters + string.digits + "_-")


class ExplorerSettings(BaseModel):
    """The `inventory.explorer` section of `config.yml`."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    url: str
    networks: list[str | int] = Field(default_factory=list)
    platform_map: dict[str, str] = Field(default_factory=dict)
    ca_file: Path | None = None
    verify_tls: bool = True

    @field_validator("url")
    @classmethod
    def _https_only(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value.startswith("https://"):
            msg = "inventory.explorer.url must start with https://"
            raise ValueError(msg)
        return value


def safe_name(text: str) -> str:
    """Return `text` as an ASCII name made of `A-Za-z0-9_-`."""
    value = text.strip().translate(_GERMAN_LETTERS)
    value = "".join(
        ch
        for ch in unicodedata.normalize("NFKD", value)
        if not unicodedata.combining(ch)
    )
    return "".join(ch if ch in _NAME_CHARS else "_" for ch in value)


@dataclass(frozen=True, slots=True)
class ExplorerInventory:
    devices: dict[str, dict[str, Any]]
    groups: dict[str, dict[str, Any]]
    per_network: dict[str, int]
    skipped: dict[str, int]
    renamed: int


def _select_networks(
    networks: list[dict[str, Any]], selected: list[str | int]
) -> list[dict[str, Any]]:
    if not selected:
        return list(networks)
    chosen: list[dict[str, Any]] = []
    for entry in selected:
        wanted = str(entry)
        matches = [
            net
            for net in networks
            if wanted in (str(net.get("name")), str(net.get("id")))
        ]
        if not matches:
            visible = ", ".join(
                f"{net.get('name')} ({net.get('id')})" for net in networks
            )
            msg = (
                f"Network '{entry}' not found in Explorer. Visible networks: {visible}."
            )
            raise ConfigurationError(msg)
        chosen.extend(net for net in matches if net not in chosen)
    return chosen


def compile_explorer_inventory(
    networks: list[dict[str, Any]],
    login_devices: list[dict[str, Any]],
    *,
    selected: list[str | int],
    platform_map: dict[str, str],
) -> ExplorerInventory:
    """Turn Explorer networks and login devices into device and group entries.

    Pure: reads no files, no environment and no network.
    """
    chosen = _select_networks(networks, selected)

    base_labels = {net["id"]: safe_name(str(net["name"])) for net in chosen}
    label_counts = Counter(base_labels.values())
    labels = {
        net_id: f"{label}_{net_id}" if label_counts[label] > 1 else label
        for net_id, label in base_labels.items()
    }
    duplicate_labels = sorted(
        label for label, n in Counter(labels.values()).items() if n > 1
    )
    if duplicate_labels:
        msg = (
            "Network names are still not unique after renaming: "
            f"{', '.join(duplicate_labels)}."
        )
        raise ConfigurationError(msg)
    by_id = {net["id"]: net for net in chosen}

    kept: list[dict[str, Any]] = []
    skipped: Counter[str] = Counter()
    for row in login_devices:
        if row.get("explorer_network_id") not in by_id:
            continue
        if row.get("protocol") != "ssh":
            skipped[f"protocol {row.get('protocol')}"] += 1
            continue
        platform = row.get("platform")
        if not isinstance(platform, str) or not platform:
            skipped["platform missing"] += 1
            continue
        if platform == "autodetect":
            skipped["platform autodetect"] += 1
            continue
        kept.append(row)

    base_names = [
        safe_name(str(row.get("name") or "")) or safe_name(str(row.get("host") or ""))
        for row in kept
    ]
    name_counts = Counter(base_names)
    names = [
        f"{name}_{row['id']}" if name_counts[name] > 1 else name
        for name, row in zip(base_names, kept, strict=True)
    ]
    still_duplicate = sorted(name for name, n in Counter(names).items() if n > 1)
    if still_duplicate:
        msg = (
            "Device names are still not unique after renaming: "
            f"{', '.join(still_duplicate)}."
        )
        raise ConfigurationError(msg)

    devices: dict[str, dict[str, Any]] = {}
    members: dict[Any, list[str]] = {}
    renamed = 0
    for name, row in sorted(zip(names, kept, strict=True), key=lambda pair: pair[0]):
        entry: dict[str, Any] = {
            "host": str(row.get("host") or ""),
            "device_type": platform_map.get(row["platform"], row["platform"]),
        }
        if row.get("port") is not None:
            entry["port"] = row["port"]
        entry["description"] = str(row.get("name") or "")
        devices[name] = entry
        members.setdefault(row["explorer_network_id"], []).append(name)
        if name != row.get("name"):
            renamed += 1

    groups = {
        f"explorer_{labels[net_id]}": {
            "description": f"Explorer network {by_id[net_id]['name']}",
            "members": sorted(names_in_net),
            # Without this key Networka does not look up NW_USER_<GROUP> and
            # NW_PASSWORD_<GROUP>; see NetworkConfig.get_group_credentials.
            "credentials": {},
        }
        for net_id, names_in_net in members.items()
    }
    per_network = {
        str(net["name"]): len(members[net["id"]])
        for net in chosen
        if net["id"] in members
    }
    return ExplorerInventory(
        devices=devices,
        groups=dict(sorted(groups.items())),
        per_network=per_network,
        skipped=dict(skipped),
        renamed=renamed,
    )


@dataclass(frozen=True, slots=True)
class ExplorerData:
    networks: list[dict[str, Any]]
    login_devices: list[dict[str, Any]]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects so the bearer token never leaves the configured server."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


def _opener(settings: ExplorerSettings) -> urllib.request.OpenerDirector:
    cafile = str(settings.ca_file) if settings.ca_file else None
    try:
        context = ssl.create_default_context(cafile=cafile)
    except OSError as exc:
        msg = f"Cannot read inventory.explorer.ca_file {cafile}: {exc}."
        raise NetworkToolkitError(msg) from exc
    if not settings.verify_tls:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=context), _NoRedirect()
    )


def _http_error(code: int, path: str) -> NetworkToolkitError:
    if code == 400 and path == LOGIN_PATH:
        return NetworkToolkitError(
            "Explorer rejected the login. "
            "Check NW_EXPLORER_USER and NW_EXPLORER_PASSWORD."
        )
    if code in (401, 403):
        return NetworkToolkitError(f"Explorer denied access to {path} (HTTP {code}).")
    return NetworkToolkitError(f"Explorer returned HTTP {code} for {path}.")


def _url_error(base_url: str, reason: object) -> NetworkToolkitError:
    if isinstance(reason, ssl.SSLCertVerificationError):
        return NetworkToolkitError(
            f"TLS verification failed for {base_url}: {reason}. "
            "Set inventory.explorer.ca_file to the Explorer certificate."
        )
    return NetworkToolkitError(f"Cannot reach Explorer at {base_url}: {reason}.")


def _call(
    opener: urllib.request.OpenerDirector,
    base_url: str,
    path: str,
    *,
    form: dict[str, str] | None = None,
    token: str | None = None,
) -> dict[str, Any]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = urllib.parse.urlencode(form).encode() if form else None
    try:
        request = urllib.request.Request(  # noqa: S310
            base_url + path, data=data, headers=headers
        )
        with opener.open(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise _http_error(exc.code, path) from exc
    except urllib.error.URLError as exc:
        raise _url_error(base_url, exc.reason) from exc
    except (OSError, http.client.HTTPException, ValueError) as exc:
        # OSError: timeouts and connections that break while the answer is read.
        # HTTPException: a malformed URL or a truncated answer.
        # ValueError: an answer that is not UTF-8 JSON.
        msg = f"Cannot reach Explorer at {base_url}: {exc}."
        raise NetworkToolkitError(msg) from exc
    if not isinstance(payload, dict):
        msg = f"Explorer returned an unexpected answer for {path}."
        raise NetworkToolkitError(msg)
    return payload


def _rows(payload: dict[str, Any], path: str) -> list[dict[str, Any]]:
    data = payload.get("data")
    if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
        msg = f"Explorer returned an unexpected answer for {path}."
        raise NetworkToolkitError(msg)
    return data


def read_explorer(
    settings: ExplorerSettings, *, user: str, password: str
) -> ExplorerData:
    """Log in to Explorer and read its networks and login devices."""
    opener = _opener(settings)
    login = _call(
        opener,
        settings.url,
        LOGIN_PATH,
        form={"username": user, "password": password},
    )
    token = login.get("access_token")
    if not isinstance(token, str) or not token:
        msg = "Explorer returned no access token."
        raise NetworkToolkitError(msg)
    networks = _call(opener, settings.url, NETWORKS_PATH, token=token)
    devices = _call(opener, settings.url, LOGIN_DEVICES_PATH, token=token)
    return ExplorerData(
        networks=_rows(networks, NETWORKS_PATH),
        login_devices=_rows(devices, LOGIN_DEVICES_PATH),
    )
