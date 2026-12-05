# RouterBOOT round has never run

Status: needs-triage

`stage_routerboot` waits for "please reboot" in `/system/routerboard/print`. No saved reply shows that text and CHR has no RouterBOOT, so the second round of `nw firmware apply` is unexercised. Run it once on a physical switch whose `upgrade-firmware` differs from `current-firmware`, read-only up to the approval prompt, and confirm the text.

Found by the correctness review on 5 December 2026.
