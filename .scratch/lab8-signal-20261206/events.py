"""Print the events from fault_installed on, in seconds after it."""

import json
import sys

events = [json.loads(line) for line in open(sys.argv[1])]
start = next(e["epoch_ns"] for e in events if e["name"] == "fault_installed")
for event in events:
    if event["epoch_ns"] >= start:
        reason = f" ({event['reason']})" if "reason" in event else ""
        print(f"{(event['epoch_ns'] - start) / 1e9:6.2f} {event['name']}{reason}")
