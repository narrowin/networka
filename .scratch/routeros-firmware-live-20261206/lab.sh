#!/bin/bash
# Deploy or destroy the fwcheck lab with the VM's installed containerlab.
# Usage (inside debian-clab): lab.sh deploy|destroy
set -u
here="$(cd "$(dirname "$0")" && pwd)"
cd "$here"
clab=/usr/local/bin/containerlab
case "$1" in
  deploy)
    sudo "$clab" version > clab-version.log 2>&1
    sudo "$clab" deploy -t topology.clab.yml > deploy.log 2>&1
    echo "$?" > deploy.exit
    echo "deploy exit=$(cat deploy.exit)"
    for _ in $(seq 1 60); do
      s=$(docker inspect -f '{{.State.Health.Status}}' clab-fwcheck-chr1 2>/dev/null)
      [ "$s" = healthy ] && break
      sleep 5
    done
    echo "health=$s"
    ;;
  destroy)
    sudo "$clab" destroy -t topology.clab.yml --cleanup > destroy.log 2>&1
    echo "$?" > destroy.exit
    echo "destroy exit=$(cat destroy.exit)"
    docker ps -a --format '{{.Names}}' | grep fwcheck > remaining.log
    echo "remaining containers: $(wc -l < remaining.log)"
    ;;
esac
