# Record and render a Networka demo

Edit the `narration` lines in [upgrade.toml](upgrade.toml) before rendering. They
are the words the viewer hears and reads in the captions. Read the script aloud
against the clip timings. Edit `pronunciation` for spoken expansions such as
RouterOS and product names. The captions preserve the spelling in the script.
Set `voice.speed` to change the delivery. The pilot uses the local Kokoro
`af_heart` voice at 1.2×.

The current cut is terminal-only. Keep the narration procedural: groups,
staging, preflight, a common scheduled reboot, and recovery. Explain chained
management access in the voiceover: every switch receives and confirms its
schedule beforehand, so it needs no management access to trigger its reboot.
Avoid a product introduction or Explorer tour. Keep the separate port failure
and intent examples brief. The recorded pilot uses two CHR devices, runs
without an intent file and ends with both devices on RouterOS 7.25.2.
The other inventory groups and physical RouterBOOT are rollout guidance.

Use **management path** for the operator’s route to a device and **management
interface** for the device interface. Explain the outcome first. The evidence
can still use SSH when that is what the command actually measured. Use
**preflight** for the checks before scheduling and **port comparison** for the
Ethernet readings before and after reboot. Name the device and port when
the evidence names them.

Tie each claim to the footage. Identify a separate lab run or a separate
Explorer topology in the narration. For RouterOS, show the common target time
and the confirmed schedules. `--lead` is a duration for each reboot. Show
`PASS` with a version reading. Show the exact port difference when demonstrating
a failure. Running intent before a change uses `nw intent run`. Passing an
intent file to `nw firmware apply` adds recovery checks after each reboot.
[RouterOS upgrades](../../docs/routeros-upgrade.md) ·
[Intent](../../docs/intent.md) · [Lab tests](../../docs/lab-tests.md)

## Rebuild from captured media

Install `uv`, FFmpeg, and Python 3.12. On the first run Kokoro downloads its
public model weights, English pronunciation model, and selected voice.
Later renders can reuse those files. Review every scene's `file`, `start`, and
`duration` against the media. The renderer stops if the narration exceeds the
scene's available time.

The checkout contains the finished MP4, poster, captions and capture tapes.
Rebuilding the cut also requires the original capture files named in
`upgrade.toml`. From the Networka checkout, with those files in
`./footage`:

```sh
uv run --python 3.12 --script scripts/demo-video/render.py \
  scripts/demo-video/upgrade.toml --footage ./footage --output ./out/upgrade.mp4
```

The renderer writes the MP4, narration WAV, and matching SRT. To update the
player in the RouterOS upgrade guide, copy the MP4, convert the captions to
WebVTT, and take a poster frame where both schedules are confirmed. In the
current cut that frame is at 39 seconds. Keeping the filenames and the
guide’s `#watch` anchor preserves links shared from the README and elsewhere.

```sh
cp out/upgrade.mp4 docs/assets/video/routeros-upgrade.mp4
ffmpeg -y -i out/upgrade.srt docs/assets/video/routeros-upgrade.vtt
ffmpeg -y -ss 39 -i out/upgrade.mp4 -frames:v 1 docs/assets/video/routeros-upgrade.png
```

## Capture a new run

The capture archive also contains `pilot-lab/`, the exact disposable
containerlab topology, both startup configs, the inventory, and the package
plan. The admin host's network namespace contains the route through the
upstream switch. Enter that namespace to run Networka for the recording.
Place the RouterOS package named in the plan beside it and verify its SHA-256.
Collect the lab devices' SSH host keys from the same namespace before staging.

Use VHS 2 from your footage directory. Set `NETWORKA_DEMO_SHELL` to the command
that enters your prepared disposable lab shell. The shell must start in the
directory with `devices.yml`, `packages.json`, and the target packages, with its
disposable credentials already available. It must print `recording-ready` once
ready. The pilot tape shows groups named `batch_01_pilot`, `batch_02`, and
`remaining`. It stages and approves the reboot of `batch_01_pilot`. Use a fresh
`upgrade.json` for each run.

```sh
vhs /path/to/networka/scripts/demo-video/pilot.tape
vhs /path/to/networka/scripts/demo-video/version.tape
```

In the routed pilot, the admin host reaches the downstream device through the
upstream device. Record the results of a reachability probe from the same host
to `path.log` during the run. The tape displays that log after recovery. Revise
the final `Wait` in the tape if your probe prints different wording.

For the supplementary terminal examples, put the genuine port recovery log at
`port-recovery.log` and a saved lab test report at `lab-test-report.md` in the
footage directory. Then run `vhs /path/to/networka/scripts/demo-video/evidence.tape`.
Use a live recording of `nw intent run` for the intent example. The current
cut uses the [README intent recording](../../docs/assets/gifs/networka-demo.gif).
The port failure came from the `run4` upgrade validation. The lab report is
`reboot-b-primary` from the Two-pair strict lab with RSTP and the
`live-20261206-power-rstp` run in the MikroTik MLAG test suite.

Adjust the TOML timings whenever a new live run changes the timing of a command.
