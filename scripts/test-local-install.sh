#!/usr/bin/env bash
# Build the working tree and verify both artifacts in separate, clean environments.
set -euo pipefail

unset CDPATH PYTHONPATH
repo_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$repo_dir"
python_request=${UV_PYTHON:-$(cat .python-version)}

temp_root=$(cd -- "${TMPDIR:-/tmp}" && pwd -P)
if [[ "$temp_root" == "$repo_dir" || "$temp_root" == "$repo_dir/"* ]]; then
    printf 'Set TMPDIR to a directory outside the checkout.\n' >&2
    exit 1
fi
temp_dir=$(mktemp -d "$temp_root/networka-install.XXXXXX")
trap 'rm -rf -- "$temp_dir"' EXIT
build_dir="$temp_dir/dist"
uv build --no-sources --python "$python_request" --out-dir "$build_dir"

shopt -s nullglob
wheels=("$build_dir"/*.whl)
sdists=("$build_dir"/*.tar.gz)
if [[ ${#wheels[@]} != 1 || ${#sdists[@]} != 1 ]]; then
    printf 'Expected one wheel and one source archive in %s\n' "$build_dir" >&2
    exit 1
fi

# Use the new environment for each archive, even when the caller has one active.
verify_install() (
    artifact=$1
    export VIRTUAL_ENV="$temp_dir/$2"
    uv venv --python "$python_request" "$VIRTUAL_ENV"
    uv pip install --python "$VIRTUAL_ENV/bin/python" "$artifact"
    uv pip check --python "$VIRTUAL_ENV/bin/python"

    export NO_COLOR=1
    version=$(uv run --no-project --active --python "$VIRTUAL_ENV/bin/python" "$VIRTUAL_ENV/bin/nw" --version)
    help=$(uv run --no-project --active --python "$VIRTUAL_ENV/bin/python" "$VIRTUAL_ENV/bin/nw" --help)
    if [[ "$help" != *"Usage:"* || "$help" != *"--version"* ]]; then
        printf 'Expected CLI usage and the version option:\n%s\n' "$help" >&2
        exit 1
    fi
    uv run --no-project --active --python "$VIRTUAL_ENV/bin/python" python -I - "$artifact" "$version" <<'PY'
import hashlib
import io
import os
import sys
from importlib.metadata import version
from importlib.resources import files
from pathlib import Path

import textfsm
import yaml
from scrapli import Cli

import network_toolkit
from network_toolkit import NetworkaClient

artifact = Path(sys.argv[1])
environment = Path(os.environ["VIRTUAL_ENV"]).resolve()
assert Path(sys.prefix).resolve() == environment
assert Path(network_toolkit.__file__).resolve().is_relative_to(environment)
assert sys.argv[2] == f"Networka (nw) version {version('networka')}", sys.argv[2]

package = files("network_toolkit")
assert package.joinpath("py.typed").is_file(), "Missing py.typed"
platforms = ("arista_eos", "cisco_iosxe", "cisco_nxos", "juniper_junos", "mikrotik_routeros")
for platform in platforms:
    resource = package.joinpath("builtin_sequences", platform, "common.yml")
    assert yaml.safe_load(resource.read_text(encoding="utf-8"))["sequences"], platform

from network_toolkit.platforms.cisco_iosxe import intent as ios

# Every packaged Cisco template and every ntc-templates file the readers
# use compiles from the installed packages, and each kind reads a reply.
import ntc_templates

assert version("ntc-templates") == "9.4.1", version("ntc-templates")
assert Path(ntc_templates.__file__).resolve().is_relative_to(environment)
templates = package.joinpath("platforms", "cisco_iosxe", "templates")
names = [t.name.removesuffix(".textfsm") for t in templates.iterdir()]
assert "ping" in names and "show_spanning-tree_vlan_detail" in names, names
for name in names + list(ios.NTC_TEMPLATES):
    textfsm.TextFSM(io.StringIO(ios.template(name)))
shown = ios.template_rows("cisco_ios_show_version", "Cisco IOS Software [IOSXE], Linux Software "
    "(X86_64BI_LINUX_L2-ADVENTERPRISEK9-M), Version 17.18.2, RELEASE SOFTWARE (fc3)\n"
    "sw1 uptime is 2 minutes\nConfiguration register is 0x0\n")
assert shown[0]["VERSION"] == "17.18.2", shown
ping = ios.template_rows("ping", "Type escape sequence to abort.\n"
    "Sending 3, 100-byte ICMP Echos to 10.0.10.1, timeout is 2 seconds:\n!!!\n"
    "Success rate is 100 percent (3/3), round-trip min/avg/max = 1/1/1 ms\n")
assert ping[0]["TOTAL"] == "3", ping

print(f"{artifact.name} sha256={hashlib.sha256(artifact.read_bytes()).hexdigest()}")
print(f"Python {sys.version.split()[0]}: {sys.argv[2]}")
print(
    f"CLI help, {NetworkaClient.__name__} and Scrapli {Cli.__name__} imports, "
    "py.typed, built-in YAML, the Cisco TextFSM templates and the "
    "ntc-templates files passed."
)
PY
)

cd "$temp_dir"
verify_install "${wheels[0]}" wheel
verify_install "${sdists[0]}" sdist
