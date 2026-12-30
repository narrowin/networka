# RouterOS checks with Scrapli 2.0.5

[Networka commit 5c2eec7](https://github.com/narrowin/networka/commit/5c2eec7eb704e27d21e322a22bcc83aa749bafd4) upgrades Scrapli from 2.0.4 to 2.0.5 and its bundled libscrapli from 0.0.8 to 0.0.10. Networka 0.10.3 on PyPI still installs Scrapli 2.0.4. The checks below cover the development build on 30 December 2026.

## What changed

- **Session setup.** The upgrade includes a [fix for freeing memory twice](https://github.com/scrapli/libscrapli/pull/51) when the native library cannot allocate file descriptors. The lab did not reproduce that allocation error.
- **Restart confirmation.** [Scrapli now reports the end of a session with a typed exception](https://github.com/carlmontanari/scrapli/pull/443). Networka can recognize it without parsing the error message. In a disposable arm64 CHR lab on RouterOS 7.25.1, both OpenSSH and `ssh2` sent the confirmation, detected the disconnect and allowed a fresh session with lower uptime.
- **Refused sessions.** On macOS arm64, Networka freed the native handle and closed its file descriptor after a refused session on both transports. Bare Scrapli 2.0.5 needed an explicit close. Testing the change in [Scrapli #450](https://github.com/carlmontanari/scrapli/pull/450) also showed cleanup in bare Scrapli. Keep Networka’s cleanup with 2.0.5.

## RouterOS limitations

These checks follow [Amm0’s quickchr investigation](https://github.com/tikoci/quickchr/blob/5d872429c9ad5da97b886e501fb1276369f976ac/test/lab/networka/REPORT.md). The Networka checks used disposable arm64 CHR instances on RouterOS 7.25.1 and 7.26rc4.

| Check | Result | What to do |
| --- | --- | --- |
| Command status on both versions | `nw run` returned success for a missing import file and division by zero. It treated the valid output of `:put "no such item in stock"` as an error. | Check the device state after an import before continuing a rollout. Plain SSH also returned success for the missing file on 7.25.1. |
| Command echo on both versions | A space at the end of a command or at column 511 caused a timeout. Disabling Scrapli’s trailing whitespace normalization fixed both examples but added newlines to replies. | Remove trailing spaces and split long commands at command boundaries. Check the device before retrying. |
| Prompt recognition on 7.26rc4 | A session to `R1 (core)` timed out. A reply containing `[ops@nms1] >` lost the rest of the line and the next line. | The prompt expression from quickchr fixed both examples in a temporary definition. It has not been applied to the bundled definitions. |

A non-interactive SSH reboot on 7.25.1 proceeded without a question. Uptime fell from 40 to 19 seconds after the router came back. A disconnect alone cannot establish that the device restarted.

## Report compatibility

With this build, `nw test summary` regenerated the [MLAG suite’s main summary](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/a2ad94fc49dce561c158a41a2285744ada3c13fe/tests/results.yaml) and five RouterOS release summaries from saved results. All six Markdown files and six SVG charts matched byte for byte. This check preserved the versions recorded by the original runs.

Replay judges the evidence again. With Scrapli 2.0.5 in both builds, the [Medium RSTP cable-cut run](https://github.com/narrowin/networka/tree/5c2eec7eb704e27d21e322a22bcc83aa749bafd4/tests/fixtures/lab-runs/cable-cut) gave a passing test verdict in both. The development build reproduced the saved report and result. The 0.10.3 code with only the Scrapli upgrade returned exit 2 because both files differed. The [change to deliberate interruptions](https://github.com/narrowin/networka/commit/f3c44db51decd7d4fee4a9f1031212c2d32d04cc) gives the interrupted stream a null verdict and names the step that judges recovery. Use the Networka version that recorded a run for [replay](../lab-tests.md#run-and-replay).
