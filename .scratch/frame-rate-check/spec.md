# Frame-rate check: a limit on the frames of one EtherType at a point

Status: ready-for-agent

Written 2026-12-26 on the operator's word "Write the plan". Part 1 is built on
the local branch `frame-rate-check` (operator: "Yes, start stage 1, no push");
parts 2 to 5 wait for his next yes.
The research behind every number is in the MLAG lab repository checkout
`mlag-rc4-forum-cases`, under `.scratch/production-lab/research/`
(`supervision-storm-base-lab.md`, `one-mac-two-bonds.md`). Its own spec for the
lab files and tests is `.scratch/peer-link-supervision/spec.md` there.

**Version rule (operator, 2026-12-26):** every lab run from now on uses the
latest RouterOS release, 7.26rc4 or newer. Before each run, look up whether a
release newer than 7.26rc4 exists and use the newest. 7.25.3 and 7.26beta7 are
not run again unless the operator asks. Judging saved runs again is not a lab
run.

## Goal

A test fails when the two switches of an MLAG pair exchange far more host-table
sync frames than a healthy pair does. Today no check counts frames: on
2026-12-26 a run of the Large lab passed with no lost ping and no log line
while 7,900 sync frames per second crossed one peer link.

## Shape

A frame-rate check is an optional `frame_rate` list in the lab file, beside
`switch_log`, so every test of the lab gets it without a change to a test file.

```yaml
frame_rate:
  - name: mlag-sync
    ethertype: 0x88B5
    points: [switch1:eth1, switch2:eth1]
    max_frames: 300
    window_s: 10
```

| Key | Meaning |
| --- | --- |
| `name` | The entry's name in the report and `result.json`, unique in the lab file. |
| `ethertype` | The outer EtherType to count, 0x0600 to 0xFFFF. A frame with a VLAN tag is not counted under the EtherType inside it. |
| `points` | One or more points that see the same cable, normally its two ends. |
| `max_frames` | The most frames of that EtherType in any `window_s` seconds. |
| `window_s` | The length of the window, a positive number. |

Networka stays free of MikroTik names: the lab file gives the EtherType and the
limit, and the comment beside them gives the reason.

### Where 300 in 10 s comes from

Counted on 2026-12-26 from captures at peer links, RouterOS CHR with 1 vCPU:

| Captures | Most sync frames in any 10 s |
| --- | --- |
| 220 healthy captures of saved runs, 24 November to 15 December: Small, Medium, two-pair and RSTP root-pair labs, with cable, reboot and power-loss tests | median 60, highest 128 |
| 32 healthy captures of the Large lab, 7.26beta7 | 42 to 52 |
| 5 runs with one MAC on two MLAG bonds, Small lab, 7.25.3, 7.26beta7 and 7.26rc4 | 10,376 to 27,071 |
| The Large lab loop of 6 and 7 December, from its counts per 3 s | 7,430 to 45,020 |

300 is 2.3 times the highest healthy window and 25 times below the lowest
window of a real storm. One window length is enough: at the lowest storm rate
seen, 743 frames per second, a window passes 300 within half a second.

## Run

- Networka captures at every listed point from the start of the captures to
  their stop, quiet window and closing window included.
- A point on a switch that the test stops with a power-loss action is not
  captured in that test, because a capture there ends with the switch. Today
  such a point stops the run with "Power actions need capture points outside
  the switches they stop". The entry is then judged from its other points.
- The check starts no traffic and changes nothing in the lab.

## Verdict

Judged after the run from the saved captures, so replay judges it again.

- For each usable point, Networka counts the frames of the EtherType in every
  window of `window_s` seconds over the whole capture.
- `fail`: any window at any usable point holds more than `max_frames`.
- `error`, never `pass`, when the evidence cannot decide:
  - no listed point has a capture that ran to the end;
  - a capture reports frames dropped by the kernel, and no window is above the
    limit. A capture that dropped frames can only undercount, so a window above
    the limit still fails;
  - no usable point saw one frame of the EtherType in the whole test. The point
    is then not on the cable the lab file means, or the pair is not running.
- An entry whose every point is on a switch the test stops gets no verdict:
  the report and `result.json` list it as not captured, with the reason, and
  it does not count in the test verdict (operator, 2026-12-26).
- One point with a sound capture decides an entry, because all its points see
  the same cable. A second point that is missing or in doubt is listed in its
  row and does not lower a `pass`.
- The entry's verdict is a part of the test verdict like a path check.
- A `fail` stands however the run ended. A storm also loses pings in the quiet
  window, which today leaves the test untried and gives `error`; the failed
  frame-rate check must give `fail`, as a failed transport stream does.

## Report and result

- `result.json` gets `frame_rate`: per entry the name, EtherType, limit, window
  and verdict with its reason, and per point the frames counted, the highest
  window with its start time and the step it falls in, the highest count in one
  second, and the frames per source MAC.
- `report.md` gets a "Frame-rate check" section with one row per entry and
  point. A failed entry also appears in the reasons at the top.
- A saved run whose lab file has no `frame_rate` replays to the same bytes as
  before, so the evidence format number stays.

## Where the code changes

Checked against `main` at `1757536` on 2026-12-26. `main` is now at `8e46f2d`; since `1757536` only `platforms/registry.py` changed under `src`, so the table holds.

| File | Function or name | Change |
| --- | --- | --- |
| `lab_frames.py` (new, beside `lab_mtu.py`) | `parse`, `points`, `decode`, `proof` | Read the list, decode a capture with `traffic.tshark` (`frame.time_epoch`, `eth.type`, `eth.src`), judge the windows |
| `labtest.py` | `LAB_FIELDS`, `LabTest`, `load_test` | Accept and keep `frame_rate` from the lab file |
| `labtest.py` | `_run_steps` | Add the points to `capture_points`, without those on `stopped_nodes` |
| `labtest.py` | `evaluate`, beside `_path_checks` and `_mtu_checks` | Judge each entry; a point is unusable as `_decode_points` decides today (`early_exits`, `traffic.check_capture`) |
| `labtest.py` | `_test_verdict` | A failed frame-rate check keeps an untried run `fail` |
| `labtest.py` | `report`, beside `_report_mtu` | The report section |
| `lab_schema.py` | `lab_file_schema` | The new key, so `nw test schema` and `nw test check` know it |
| `docs/lab-tests.md`, `GLOSSARY.md`, `CHANGELOG.md` | | Guide section, the term, an Added entry |

Size, inferred from the path check (202 lines, 4 files) and the MTU check
(1,274 lines, 11 files): 500 to 700 lines in 8 files.

## Verification

Networka proves a check by replaying saved runs in its own tests
(`tests/test_lab_replay.py`, the `cable-delay` run; ADR 0006). This check gets
a pair of saved runs under `tests/fixtures/lab-runs/`, both from the Small lab
of the MLAG lab repository on the latest RouterOS release, 7.26rc4 or newer:

- **shared MAC**: a second host also sends from host1's MAC through its own MLAG
  bond. The frame-rate check must give `fail` and the run FAIL.
- **healthy**: the Small baseline. The check must give `pass` and the run PASS.

Both must replay to the saved `result.json` and `report.md` byte for byte.
Their lab file lists one end of the peer link, to keep the captures small: a
shared-MAC capture grows by about 60 KB per second, so a 20 s run is about
1.2 MB, against 364 KB for all fixtures today.

Further cases use `lab_frames.proof` directly on short hand-made frame lists,
as `tests/test_lab_mtu.py` does for the MTU check: a window exactly at the
limit passes, one frame more fails, kernel drops give `error` below the limit
and `fail` above it, no frame gives `error`, no usable point gives `error`.

## Order of work

Each part delivers one thing and has one check that shows it works.

1. **The check in Networka.** Delivers: `frame_rate` parsed, captured, judged,
   reported. Shows it works: the hand-made cases above pass, the existing
   `cable-delay` replay is unchanged, and judging copies of today's kept Large
   runs again, with the points added to their lab file, gives `fail` for the
   run with the replayed frames and `pass` for deploy 1.
2. **Two live runs on the Small lab** with the local Networka, in the OrbStack
   VM. Delivers: the shared-MAC run and the healthy run. Shows it works: FAIL
   with the frame-rate reason, and PASS.
   Every lab deployed for this is the session's own (operator's rule,
   2026-12-26; other agents run labs on the same VMs): the shared-MAC lab as
   `plsup-shared-mac` on `172.30.207.0/24` and the healthy lab as
   `plsup-healthy` on `172.30.208.0/24`, in the VM `mlag-external`. The Small
   lab's topology file fixes the name `small-mlag` and `172.30.100.0/24` and
   has no variable for them, and a lab of that name runs in `debian-clab`, so
   the healthy run uses a copy of the Small lab files with the name and subnet
   changed, not `tests/shared/start.sh tests/small`. Before each deploy:
   `containerlab inspect --all` and `docker network ls` show the name and the
   subnet are free, and free memory and load leave room for the running labs.
   Only these two labs are destroyed, by name. In the Networka checkout only
   this feature's files are touched.
3. **The fixture pair.** Delivers: both runs under `tests/fixtures/lab-runs/`
   and their replay test. Shows it works: `uv run --locked pytest`.
4. **Guide, glossary term, changelog entry, schema.** Shows it works: the
   strict MkDocs build and `nw test check` on a lab file with the key.
5. Commit, then push on the operator's yes. The MLAG lab repository can pin
   the commit only after the push (ADR 0025).

## Not known yet

| Open point | Does it stop a part? |
| --- | --- |
| The storm is measured only on CHR with 1 vCPU, the size every lab uses | No. With more vCPUs it is unmeasured, and no lab uses them |
| The shared-MAC storm is measured only with spanning tree off | No. The fixture lab has it off |
| Healthy sync rate under RSTP rests on 12 saved captures (highest 128) | No for Networka. The lab repository's run of every lab settles it |
| How long a storm lasts | No. The check fails in the first second of one |
| Whether the shared-MAC run reaches the captures every time: a storm can make the MLAG state check before the test flap | Part 2 shows it. If it does not, the test needs an action that starts the second sender after the quiet window, which is a new action and needs the operator's approval |
| Whether a real storm makes the kernel drop captured frames | No: a window above the limit fails with drops too. The run with replayed frames at 7,900 per second passed its validity checks |

## Not in scope

- A point no ping may cross (`absent` in the path check). It belongs to the
  base lab, which comes later.
- Limits on CPU, counters or log lines. Log rules exist.
- An action that sends frames. The replayed sync frame of the research stays a
  research tool.
- A lowest rate ("the pair still talks"). The MLAG state check covers it.

## Decisions

Taken by the operator on 2026-12-26:

1. A peer link whose two switches both lose power in a test is listed as not
   captured, with no verdict.
2. The check is called "frame-rate check" and its key is `frame_rate`.

Open:

3. **Fixture size**: about 1.3 MB for the pair. Recommended: accept it; a
   shorter hold makes it smaller.

## Results of part 1 (2026-12-26)

Built on branch `frame-rate-check`, based on `main` at `8e46f2d`. No lab was
deployed.

- **Hand-made cases:** `tests/test_lab_frames.py`, 21 cases, all pass.
- **Existing replay unchanged:** `tests/test_lab_replay.py` passes; the
  `cable-delay` run replays byte for byte. The whole test run: 1314 passed.
- **The kept Large runs judged again** (copies, with three `frame_rate` entries
  added to their saved lab file; RouterOS 7.26beta7, saved earlier that day):
  - the run with the replayed frames: saved PASS, now FAIL. 78,865 frames in
    10 s at `dc1-core1:eth1` and 78,863 at `dc1-core2:eth1`, limit 300; the
    other two peer links pass with 48 and 50;
  - deploy 1: saved PASS, still PASS; 48 in the highest 10 s.
  - Every other part of both `result.json` files equals the saved one.
- **Checks:** `ruff check .`, `ruff format --check .` and `mypy src/` pass.
- **Differs from the text above:**
  - a run records which points it left out in a new event,
    `frame_rate_points`, so replay knows them without the topology;
  - `max_frames` must be 1 or more;
  - a highest window that starts before the quiet window is labelled "before
    the quiet window";
  - the counts are a few frames above the research script's (78,825), which
    counted whole clock seconds; the check slides the window frame by frame.
- **Not shown yet:** the live half, adding the points to a run's captures and
  leaving out stopped switches. Part 2 shows it on a lab.

## Results of stage 2 (26 December 2026)

Local runs in the VM `mlag-external`, RouterOS 7.26rc4 (`mikrotik/chr@sha256:22a9e62ca5c48de917b4a04aea64877d5c46ad245ecd692c5dc3aebcf34b1436`, the newest release on Docker Hub that day), Networka branch `frame-rate-check` at `a7dacc1`. Evidence: `mlag-rc4-forum-cases/test-results/plsup/runs/`. Suite commit `2a81c245` on the local branch `peer-link-supervision`; nothing pushed.

- Shared MAC, lab `plsup-shared-mac` on 172.30.207.0/24: 3 of 3 runs FAIL. Sync frames at switch1:eth1 and switch2:eth1: 5,628 / 5,629, 2,225 / 2,224, 2,625 / 2,625, limit 300.
- Healthy Small copy, lab `plsup-healthy` on 172.30.208.0/24, with a baseline test made for this run: 3 of 3 PASS, highest 10 s window 48, 48, 50 frames at both peer ports, 0 pings lost.
- All 6 replays byte-identical. All 30 captures ended with 0 frames dropped by the kernel. Both labs destroyed, no container or network left.
- The storm starts with the lab, before the test. The start state check passes, but pings are lost in the quiet window, so every shared-MAC run stops there and the step is never tried. The captures cover about 5 s. The verdict is FAIL and not ERROR only because a failed frame-rate check keeps FAIL on an untried run (stage 1). The stream rows of the report show error, unmeasured.
- No `heartbeat timeout` in the switch log within these short runs.

Open points:

- A run in which the storm starts inside a step needs an action that adds the second MAC holder during the run. Networka has none; building one needs the operator's yes.
- The Small lab has no baseline test; the healthy run used a copy under `test-results/plsup/healthy/`. A later stage adds it.
- Saved runs of the bonded peer link labs captured only one peer bond member (`eth5`). If the other member carries no sync frames, a `frame_rate` entry per member gives ERROR on every test. Decide the points for bonded peer links in the stage that adds `frame_rate` to every lab file.
- `small-shared-mac` is not in `tests/releases/results.template.yaml` and has no findings page; a release run fails on a lab missing from the template.

## Results of part 3, the fixture pair (26 December 2026)

- `tests/fixtures/lab-runs/shared-mac/` is `shared-run2` and replays to FAIL with 2,225 and 2,224 frames; `healthy-peer-link/` is `healthy-run1` and replays to PASS with 48 and 48. Both give the saved `result.json` and `report.md` byte for byte.
- Only captures were changed. The two peer port captures of `shared-mac` keep the first 64 bytes of each frame: at 512 KB each they are above the 500 KB limit of the pre-commit hook. The five captures of `healthy-peer-link` leave out the 92 MNDP, CDP and LLDP frames, because MNDP carries the software ID of each CHR.
- The test names suite commit `2a81c245` as the source of the lab files. That commit is local: push the suite branch without rewriting it, or correct the comment.
- Correction to stage 2: the first check of its replays compared file hashes, but `nw test replay` writes no file. All six runs were replayed again and none differs from its saved files.

## Results of part 4, the documentation (26 December 2026)

- Guide section "Frame-rate check" in `docs/lab-tests.md`, with the example entry and report lines of the two saved runs; the verdict and quiet window text there names the exception for a failed check.
- Glossary term **Frame-rate check**, an Added entry under Unreleased in `CHANGELOG.md`, and `lab_frames.py` in `docs/development/lab-tests-design.md`.
- `nw test check` accepts the guide's example in a lab file, `nw test schema lab` lists `frame_rate`, and `mkdocs build --strict` passes. The committed config schemas, CLI reference and platform tables do not change.
- Part 5, the push, waits for the operator's yes.
