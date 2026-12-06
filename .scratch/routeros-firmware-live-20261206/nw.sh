#!/bin/bash
# Run nw from this worktree inside the debian-clab VM against the fwcheck lab.
# Usage: nw.sh <label> <nw args...>; writes <label>.log and <label>.exit here.
set -u
here="$(cd "$(dirname "$0")" && pwd)"
label="$1"; shift
cd "$here/../.."
date -u +%FT%TZ > "$here/$label.started"
env -u SSH_AUTH_SOCK UV_PROJECT_ENVIRONMENT="$HOME/tmp/nw-fw-venv" \
  NW_USER_DEFAULT=admin NW_PASSWORD_DEFAULT=admin \
  uvx --from "uv>=0.13.10,<0.14" uv run --locked nw "$@" -c "$here/devices.yml" > "$here/$label.log" 2>&1
rc=$?
echo "$rc" > "$here/$label.exit"
date -u +%FT%TZ > "$here/$label.finished"
echo "exit=$rc"
