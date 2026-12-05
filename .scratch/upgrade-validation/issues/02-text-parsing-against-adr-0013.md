# Upgrade engine parses device text

Status: needs-triage

ADR 0013 asks for the device's own JSON. `routeros_upgrade.py` still parses text: `fields()` for `/system/routerboard/print`, `/system/clock/print` and `/system/device-mode/print`, the Scheduler read-back in `register` and `arm`, and `"please reboot"` in `stage_routerboot`. Replace each with `:serialize to=json` of the same menu.

Found by the standards review on 5 December 2026.
