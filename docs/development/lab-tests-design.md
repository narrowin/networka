# Lab test engine

The lab repository defines a containerlab topology, device configuration, and
YAML tests. Networka runs the tests and judges their saved evidence. The
[lab test guide](../lab-tests.md) describes the YAML, supported actions, output,
and command usage.

- `lab.py` loads the deployed topology, verifies that the lab owns each node and
  that it runs, and starts traffic and capture processes on the lab machine in node
  namespaces. Cable actions resolve the peer from the topology and use QEMU
  monitor commands for guest-backed interfaces.
- `labtest.py` validates the two YAML files and binds inventory names to lab
  addresses. A live run writes timed events, device replies, and switch
  logs. It records the sender cutoff for closing-window judgment and collects
  switch log markers after cable cleanup.
- `lab_reboot.py` validates the named target against the live node and
  calls the RouterOS intent adapter over the pooled SSH session. Replay
  checks the command record, verifies native uptime against dispatch time, and
  judges the state check try that passed again from its saved intent evidence.
- `lab_power.py` stops and starts the named switches with containerlab, holds
  the cables of named Linux nodes down and sets the facing RouterOS guest NICs
  through QEMU. It proves recovery with the container states, carrier reads,
  a fresh uptime of each switch and the same full state check after recovery
  as a reboot.
- `lab_faults.py` owns impairment queues and the typed ping and LACP filters. It
  checks command reads and counters and uses stream captures to verify a
  `cut_ping` outage or a configured round-trip delay check.
- `lab_mobile.py` moves or silences an active-backup Linux bond. Replay checks
  the selected member and available forwarding evidence from the captures on TAP interfaces
  and hosts.
- `lab_flood.py` runs the flood check: it watches broadcast and unknown-unicast
  frames for repeat sightings across the sender's physical bond members.
- `lab_watch.py` samples devices during timed steps. It rechecks the RouterOS
  bridge host entries against the confirmed cable and step boundaries, and
  lists the changes of the diagnostic MLAG-state and host-bond watches.
- `lab_distribution.py` runs the distribution check: it sends numbered UDP
  flows between Linux hosts during an `observe` step, then counts each
  flow's packets in the source, destination and member captures to judge
  delivery, flow placement and member shares.
- `lab_paths.py` runs the path check: it finds in the captures which points
  the pings of a stream cross.
- `lab_mtu.py` runs the MTU check: it sends packets of a path's MTU and one
  byte larger, then judges from the captures at both ends how the path treats
  them.
- `lab_frame_counts.py` counts frames matching a source MAC or outer EtherType in each observe step that names the point. It checks inclusive bounds and records the last match before the step ended.
- `lab_frames.py` runs the frame-rate check: it counts the frames of one
  EtherType in the captures of a cable and compares the fullest window with
  the number the lab file allows.
- `traffic.py` matches each ping across both captures by identifier, sequence
  and echoed payload. The send timestamp in the payload distinguishes retries
  that reuse a sequence. Measured send times bound each outage. Its `judge`
  compares an outage with a limit, for pings and for transport streams.
- `lab_transport.py` starts the transport workers and turns their saved
  records into outages of late TCP records and lost UDP datagrams.
- `lab_summary.py` reads saved results and their `lab.yaml` stream
  directions and renders the results table and worst-outage chart for a lab
  repository README.
- `commands/test.py` exposes [run, check, replay and summary](../reference/cli.md#nw-test).
  Run and replay call the same judge and report renderer. The judge
  reads the copied YAML, events, captures, device replies and switch log from
  the run directory. Check loads each test file and its lab file as run does
  and checks every check of every state check against the inventory with
  `intent.intent_problems`, without the lab.
