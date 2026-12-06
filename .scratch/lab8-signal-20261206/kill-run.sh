#!/bin/bash
# Signal `nw test run` during the cable-delay hold on the Small MLAG lab and
# record what is left on the lab.
# Usage: kill-run.sh NAME SIG1 [SIG2 DELAY_S] ; NOHUP=1 starts nw with SIGHUP ignored;
# GROUP=1 sends SIG1 to the whole process group, as a hangup or systemd stop does.
set -u
set -m  # job control: a background job keeps SIGINT, so Ctrl-C can be sent
NAME=$1
SIG1=$2
SIG2=${3:-}
DELAY=${4:-0.3}
NW=${NW:-/Users/md/git/narrowin/networka}
SUITE=/Users/md/git/narrowin/mikrotik-mlag-testsuite
SAVE=/var/tmp/lab8/$NAME
EV=$SAVE/cable-delay/events.jsonl
host1=$(docker inspect -f '{{.State.Pid}}' clab-small-mlag-host1)
qdisc() { sudo nsenter -t "$host1" -n tc qdisc show dev eth2; }
prefix=()
[ -n "${NOHUP:-}" ] && prefix=(nohup)

cd "$SUITE" || exit 1
sudo rm -rf "$SAVE"
sudo mkdir -p "$SAVE"
sudo env -u SSH_AUTH_SOCK "PATH=/usr/sbin:/sbin:$PATH" UV_PROJECT_ENVIRONMENT=/var/tmp/nw-lab8-venv \
  "${prefix[@]}" /home/md/.local/bin/uvx --from "uv>=0.13.10,<0.14" uv run --locked --project "$NW" \
  nw test run tests/small/tests/cable-delay.yaml --lab tests/small/lab/clab-small-mlag \
  --config tests/small/lab/devices.yml --save "$SAVE" > "/tmp/lab8-$NAME.out" 2>&1 &
runner=$!

for _ in $(seq 360); do
  sudo grep -q '"name": "step_start"' "$EV" 2>/dev/null && break
  sleep 0.5
done
sleep 2
echo "--- qdisc on host1:eth2 before the signal"
qdisc
pid=$(pgrep -f '/bin/nw test run' | head -1)
if [ -n "${GROUP:-}" ]; then
  pgid=$(ps -o pgid= -p "$pid" | tr -d ' ')
  echo "--- SIG$SIG1 to process group $pgid of $pid"
  sudo kill -"$SIG1" -- -"$pgid"
else
  echo "--- SIG$SIG1 to $pid"
  sudo kill -"$SIG1" "$pid"
fi
if [ -n "$SIG2" ]; then
  sleep "$DELAY"
  echo "--- SIG$SIG2 after ${DELAY}s"
  sudo kill -"$SIG2" "$pid"
fi
wait "$runner"
echo "--- nw exit status: $?"
grep -E '^error|Test verdict' "/tmp/lab8-$NAME.out"
echo "--- qdisc on host1:eth2 after the run"
qdisc
echo "--- leftover capture or ping processes"
pgrep -af 'tcpdump|ping -n' || echo none
echo "--- events from the fault on (seconds after fault_installed)"
sudo python3 -I "$(dirname "$0")/events.py" "$EV"
echo "--- result files"
sudo ls "$SAVE/cable-delay" | grep -E 'result.json|report.md' || echo "no result files"
