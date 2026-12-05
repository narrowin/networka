# Minor findings in the RouterOS upgrade engine

Status: needs-triage

From the reviews of 5 December 2026, not fixed:

- Declining the approval exits 1, the same code as FAIL.
- `local_start` uses the current `gmt-offset`; a daylight-saving change before the target shifts the reboot by an hour.
- The fresh-boot check allows 5 s of early dispatch and ignores `--max-clock-skew`, so a large permitted skew can give a false ERROR.
- A device-mode reply without `scheduler` or `flagged` passes the preflight; the later Scheduler read-back covers it.
- `save()` does not fsync before the rename.
- With more than about eight devices, one slow device can delay recovery reads of the others, because each device retries in its own worker until the deadline.
- Names: `timeout` means the recovery deadline, `decision` means the verdict, and the CLI prints with `typer.echo` instead of the shared output handling.
