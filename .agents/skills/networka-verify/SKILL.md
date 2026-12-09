---
name: networka-verify
description: Verify changed Networka code, CLI or configuration behavior, or packages with existing tests, the offline nw walkthrough, and clean artifact installs.
---

# Verify Networka changes

Read [CLAUDE.md](../../../CLAUDE.md) and the relevant checks in the
[development guide](../../../docs/development.md). Identify the changed
behavior and files from the request or the diff.

- Select existing tests that assert the changed behavior. For documentation
  edits, build MkDocs with strict checking. Regenerate CLI reference when
  command declarations or help change.
- For CLI and configuration changes, run the offline walkthrough and check the
  actual status, output, and source paths that relate to the change. For
  packaging changes, run the clean install check and record the wheel and
  source archive hashes.
- For device behaviour, run against the
  [local test targets](../../local-test-targets.md) and inspect identity, OS
  version, and the relevant command output. Any other device needs a request
  that covers the exact target and operations; without one, report the live
  verification still needed.
- Review the diff and run `git diff --check`. Report the commands and observed
  results for each check, including Python version, failed or skipped cases,
  and layers left untested. Claims about device behavior require a result
  from a local test target or an authorized device.
