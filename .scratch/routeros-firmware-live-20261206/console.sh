#!/bin/bash
# Run RouterOS commands on the fwcheck CHR serial console (inside debian-clab).
# Usage: console.sh <label> <command>...; writes <label>.log here.
set -u
here="$(cd "$(dirname "$0")" && pwd)"
label="$1"; shift
pid=$(docker inspect -f '{{.State.Pid}}' clab-fwcheck-chr1)
sudo nsenter -t "$pid" -n python3 -I "$here/serial.py" "$@" > "$here/$label.raw" 2>&1
tr -d '\r' < "$here/$label.raw" | sed 's/\x1b\[[0-9;?]*[A-Za-z]//g; s/\x1bc//g' > "$here/$label.log"
rm -f "$here/$label.raw"
