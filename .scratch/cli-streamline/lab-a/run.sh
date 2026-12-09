# Runs inside the OrbStack VM debian-clab: orb -m debian-clab bash run.sh
set -u
WT=/Users/md/git/narrowin/networka/.claude/worktrees/cli-streamline-a-boot-firmware-995e58
LAB=$WT/.scratch/cli-streamline/lab-a
cd $LAB/run
export NW_USER_DEFAULT=admin NW_PASSWORD_DEFAULT=admin
ENV=/var/tmp/nw-laba-env; NW=$ENV/bin/nw
# Install nw from this worktree's files.
rm -rf /var/tmp/nw-laba-src $ENV; mkdir /var/tmp/nw-laba-src
(cd $WT && tar -c --exclude=.venv --exclude=.scratch --exclude=.git src pyproject.toml README.md LICENSE* uv.lock 2>/dev/null) | tar -x -C /var/tmp/nw-laba-src
(cd /var/tmp && uv venv nw-laba-env --python 3.15 -q && uv pip install -q --python $ENV/bin/python /var/tmp/nw-laba-src) || { echo install failed; exit 1; }
echo "installed: $($NW --version)"
ros(){ $NW run $1 "$2" --config devices.yml -o raw 2>&1 | tail -1; }
console(){ docker exec clab-nw-laba-20261209-$1 sh -c "(printf 'admin+ct\r\n'; sleep 2; printf 'admin\r\n'; sleep 5; printf '/ip/service/set ssh vrf=main\r\n'; sleep 2; printf '/quit\r\n'; sleep 1) | nc 127.0.0.1 5000" >/dev/null 2>&1; }
fixer(){ # fixer RECORD DEVICE IP: after the reboot, bind ssh to VRF main on the console (lab quirk)
  local end=$((SECONDS+900))
  until python3 -c "import json,sys,time;t=json.load(open('$1')).get('reboots',{}).get('os',{}).get('target');sys.exit(0 if t and time.time()>t+20 else 1)" 2>/dev/null; do [ $SECONDS -ge $end ] && return; sleep 2; done
  for i in $(seq 1 30); do
    timeout 2 bash -c "</dev/tcp/$3/22" 2>/dev/null && break
    console $2; echo "console fix $2 $(date -u +%T)"; sleep 5
  done
}
sudo -n containerlab destroy -t ../topology.clab.yml --cleanup >/dev/null 2>&1
sudo -n containerlab deploy -t ../topology.clab.yml >/dev/null 2>&1 && echo "deployed $(date -u +%T)"
for i in $(seq 1 60); do ssh-keyscan -T 3 -t ed25519,rsa 172.30.143.2 172.30.143.3 2>/dev/null | grep -v '^#' > known_hosts; grep -q '^172.30.143.2 ' known_hosts && grep -q '^172.30.143.3 ' known_hosts && break; sleep 5; done
sleep 15
echo "versions: switch1 $(ros switch1 ':put [/system/resource/get version]') / switch2 $(ros switch2 ':put [/system/resource/get version]')"
rm -f missing.json* upgrade.json* keep.json*

echo '$ nw firmware stage upgrade_group plan-missing.json missing.json --config devices.yml'
$NW firmware stage upgrade_group plan-missing.json missing.json --config devices.yml; echo "exit $?"
echo "missing.json exists: $([ -e missing.json ] && echo yes || echo no)"

for g in upgrade keep; do
  echo "\$ nw firmware stage ${g}_group plan-$g.json $g.json --config devices.yml"
  $NW firmware stage ${g}_group plan-$g.json $g.json --config devices.yml; echo "exit $?"
  python3 -c "import json;print('record boot_firmware:', json.load(open('$g.json')).get('boot_firmware'))"
done

fixer upgrade.json switch1 172.30.143.2 > upgrade-console.log 2>&1 &
fixer keep.json switch2 172.30.143.3 > keep-console.log 2>&1 &
for g in upgrade keep; do
  echo "\$ echo y | nw firmware apply $g.json --config devices.yml --lead 60 --max-clock-skew 5 --recovery-deadline 300"
  (echo y | timeout 900 $NW firmware apply $g.json --config devices.yml --lead 60 --max-clock-skew 5 --recovery-deadline 300 2>$g-apply.err; echo "exit $?") &
done
wait
for g in upgrade keep; do
  echo "== $g stderr"; cat $g-apply.err
  python3 - $g.json <<'PY'
import json,sys
r=json.load(open(sys.argv[1]))
print(sys.argv[1], 'verdict', r['verdict'], '| applied', r.get('applied'), '| boot_firmware', r.get('boot_firmware'))
print('  routerboot', json.dumps(r.get('routerboot')))
PY
done
echo "versions: switch1 $(ros switch1 ':put [/system/resource/get version]') / switch2 $(ros switch2 ':put [/system/resource/get version]')"
