# What others check before and after an OS upgrade

Research checked 5 December 2026.
No device was contacted and nothing was executed against a device; this is
documentation and source reading only.

This note covers WHICH state items established tools and vendors check around
an upgrade and reboot, and HOW each item is judged. The workflow side (save,
save again, compare, check) is already in
[comparison-practices.md](comparison-practices.md),
[network-comparison-research.md](network-comparison-research.md) and
[prior-operational-diff-research.md](prior-operational-diff-research.md) and is
not repeated.

## How to read this note

Judgement terms used in every table:

- **equal**: the value after must equal the value before.
- **threshold**: the value is compared to a number (fixed, configured, or read
  from the device).
- **expected**: the value is compared to a stated expected value or state.
- **shown**: the output is collected or displayed; the source defines no
  pass/fail rule.

How each source was read:

- **Raw text** (source code at a pinned commit, or PDF text): all GitHub
  sources, the Cisco GIR chapter PDF, the Cisco ASR 9000 procedure PDF, the
  Juniper NCE PDF, the Nokia guide PDF and SFF-8472.
- **Through a summarising page reader** (wording not checked against the raw
  page): the Cisco HTML pages (TAC document 222738, Catalyst 9500 command
  reference, Catalyst Center user guide, `genie learn` page), the Juniper EX
  and Apstra pages, and the Arista AVD page. Facts from these are marked
  *(page reader)*.

Pinned commits: ANTA `1287a17` (4 Dec 2026), genielibs `16054ac`, JSNAPy
`6bd53ab`, NAPALM `691d5a7`, SuzieQ `75198b5`, LibreNMS `4199d1e`, Zabbix
`c5b4dd4` (branch `release/7.4`), Arista `dom` `031d3eb`.

## 1. Cisco NX-OS GIR: `snapshot create` and `show snapshots compare`

Source: Cisco Nexus 9000 NX-OS System Management Configuration Guide 10.6(x),
chapter "Configuring Graceful Insertion and Removal" ([PDF][gir]).

| State item | How it is judged | Source |
|---|---|---|
| Predefined set, as listed in the `snapshot create` example: `show interface`, `show ip route summary vrf all`, `show ipv6 route summary vrf all`, `show bgp sessions vrf all`, `show ip eigrp topology summary`, `show ipv6 eigrp topology summary`, `show ip ospf vrf all` | equal; `show snapshots compare A B` shows the differences per feature | [gir] |
| Sections for `vpc`, `ospfv3`, `isis`, `rip` | equal; taken only when the feature is enabled (the example prints "Feature 'vpc' not enabled, skipping"); their commands are not shown | [gir] |
| `show snapshots compare A B summary`: rows `# of interfaces`, `# of vlans`, `# of ipv4 routes`, `# of eth interfaces` with `up` / `down` / `other`, `# of vlan interfaces` with `up` / `down` / `other` | equal; columns are `feature`, first name, second name, `changed`; a changed row carries `*` | [gir] |
| `show snapshots compare A B ipv4routes` (and `ipv6routes`): `# of routes`, `# of adjacencies`, then per prefix the changed attribute (for example "not in" the second one, or a changed adjacency index) | equal, per prefix | [gir] |
| Operator-added sections: `snapshot section add <section> "<show-command>" <row-id> <element-key1> [<element-key2>]`; only show commands are accepted; rows are matched by the named XML key | equal | [gir] |
| Timing: entering maintenance mode takes `before_maintenance`; leaving takes `after_maintenance` after a delay, default 120 seconds, `system mode maintenance snapshot-delay <seconds>` (0 to 65535); syslog `MODE_SNAPSHOT_DONE` when complete | n/a | [gir] |

Not in the predefined set shown: optics, environment, CPU or memory, LLDP or
CDP, STP, MAC or ARP tables, logs, version ([gir]).

## 2. Cisco pyATS / Genie

### 2a. Features learned and the built-in exclude lists

| State item | How it is judged | Source |
|---|---|---|
| `genie learn` examples name the features `ospf`, `interface`, `bgp`, `platform` and `all`; each feature is saved as a JSON structure | shown; judged later by a comparison *(page reader)* | [genie-learn] |
| Default feature list of the harness file `pts_datafile.yaml`: `ospf`, `hsrp`, `vlan`, `platform`, `bgp`, `interface`, `mcast`, `pim`, `prefix_list`, `vrf`, `mld`, `route_policy`, `igmp`, `stp`, `static_routing`, `routing`, `lldp`, `vxlan`, `msdp`, `ntp`, `arp` | equal, minus each feature's exclude list (that this file drives a before/after comparison is from memory: unverified) | [genie-pts] |
| `interface` model keeps, per interface: `oper_status`, `enabled`, `mtu`, `port_speed`, `duplex_mode`, `auto_negotiate`, `port_channel`, `switchport_mode`, `access_vlan`, `trunk_vlans`, `vrf`, `ipv4`, `ipv6`, `description`, `type` | equal | [genie-if] |
| `interface` exclude list: `in_discards`, `in_octets`, `in_pkts`, `last_clear`, `out_octets`, `out_pkts`, `in_rate`, `out_rate`, `in_errors`, `in_crc_errors`, `in_rate_pkts`, `out_rate_pkts`, `in_broadcast_pkts`, `out_broadcast_pkts`, `in_multicast_pkts`, `out_multicast_pkts`, `in_unicast_pkts`, `out_unicast_pkts`, `last_change`, `mac_address`, `phys_address`, `((t\|T)unnel.*)`, `(Null.*)`, `chars_out`, `chars_in`, `pkts_out`, `pkts_in`, `mgmt0` | ignored in the comparison | [genie-if-ex] |
| `platform` exclude list: `rp_uptime`, `disk_free_space`, `uptime`, `switchover_reason`, `disk_used_space`, `total_free_bytes`, `disk_total_space`, `main_mem`, `date`, `index`, `chassis_sn`, `image`, `sn`, `rp_boot_image`, `installed_packages`, `version` | ignored; so version, image, uptime and serial numbers are not compared by default | [genie-plat-ex] |
| `bgp` exclude list includes `up_down`, `up_time`, `last_reset`, `reset_reason`, `msg_rcvd`, `msg_sent`, `keepalives`, `updates`, `table_version`, `prefixes`, `routes`, `state_pfxrcd`, `router_id`, `hold_time`, `connections_dropped`, `connections_established` | ignored | [genie-bgp] |
| `ospf` exclude list includes `age`, `uptime`, `last_change`, `dead_timer`, `hello_timer`, `checksum`, `seq_num`, `statistics`, `lsas`, `last_state_change`, `state`, `dr_router_id`, `bdr_router_id` | ignored; note that `state` itself is on the list | [genie-ospf] |
| Other exclude lists: `lldp` (`frame_in`, `frame_out`, `tlv_discard`, `tlv_unknown`, `frame_discard`); `lag` (`age`, `lacp_in_pkts`, `lacp_out_pkts`); `arp` (ARP packet counters); `routing` (`updated`); `ntp` (`root_delay`, `delay`, `root_dispersion`, `receive_time`); `stp`, `fdb`, `vlan`, `hsrp` have empty lists | ignored / equal for the rest | [genie-lldp], [genie-lag], [genie-arp], [genie-routing], [genie-ntp], [genie-stp] |
| Optics | none: the `interface` model has no transceiver or optical power key | [genie-if] |

### 2b. Reload and ISSU triggers, and the health check

| State item | How it is judged | Source |
|---|---|---|
| IOS XE `TriggerReload`, `TriggerIssu`, `TriggerSwitchover`: `update_verifications` = `Verify_Boot`, `Verify_Dir`, `Verify_Inventory`, `Verify_Platform`, `Verify_Redundancy`, `Verify_Version`; `update_pts_features: ['platform']` | the listed items are tied to the trigger (the key name suggests they are re-taken afterwards; meaning not confirmed) | [genie-trig-xe] |
| NX-OS `TriggerReload`: adds `Verify_Module`, `Verify_InstallActive`, `Verify_RedundancyStatus`, `Verify_SystemRedundancyStatus`, `Verify_VdcCurrent`, `Verify_VdcDetail`, `Verify_VdcMembershipStatus` | as above | [genie-trig-nx] |
| IOS XE harness processors: `check_traffic_loss` with `loss_tolerance: 15`; `compare_traffic_profile` with `loss_tolerance: 1`, `rate_tolerance: 2` | threshold (traffic generator data) | [genie-trig-xe] |
| pyATS health defaults: `cpu`, `memory`, `logging`, `core`, `crashinfo` all enabled | see next rows | [pyats-health] |
| CPU and memory: sum over all processes below `threshold.cpu: 90` and `threshold.memory: 90` | threshold | [pyats-health] |
| Logging: lines matching `traceback`, `Traceback`, `TRACEBACK`; `num_of_logs == 0` | expected (zero) | [pyats-health] |
| Core files (`bootflash:/core/`, `harddisk:/core/` on IOS XE) and crash files: `num_of_cores == 0`, `num_of_crashfiles == 0` | expected (zero) | [pyats-health] |

### 2c. Cisco-published upgrade check lists

| State item | How it is judged | Source |
|---|---|---|
| Catalyst Center readiness prechecks: File transfer check, NTP clock check, Flash check, Config register check, Crypto RSA check, Crypto TLS check, Weak Crypto Check, IP Domain name check, Startup config check, NFVIS Flash check, Service Entitlement check, Image Compatibility Check, Image Version Support, ISSU Compatibility | expected; a failed precheck blocks the upgrade *(page reader)* | [catc] |
| Catalyst Center network prechecks and postchecks around distribution and activation; the guide gives "CPU usage, route summary" as examples and a Differences column between pre and post; the built-in list and its commands are shown only in the GUI | equal (diff shown); list not published in the guide *(page reader)* | [catc] |
| ASR 9000 IOS XR 7.7.2 procedure, "System Stability check": `show platform` (all nodes "IOS XR RUN/OPERATIONAL"), `show platform vm` ("FINAL Band"), `show redundancy` (standby RP present, "NSR-ready"), `show ipv4 interface brief` or `show interface summary` (all necessary interfaces "UP"), `show install active`, `show install committed` (same as active), `cfs check`, `show hw-module fpd` (all "CURRENT") | expected | [xr-mop] |
| Same list, display only: `show pfm location all`, `show alarms`, `admin show environment all`, `admin show led`, `show media`, `show inventory`, `show logging` | shown; `show logging` is captured to look for errors | [xr-mop] |
| After the upgrade: repeat the stability list, `show version`, `show configuration failed startup`, then `install commit` | expected | [xr-mop] |

## 3. Juniper

### 3a. JSNAPy sample test files (Juniper/jsnapy `samples/`)

The fullest sample is `SRX-Non-Cluster-checks.yml` (committed 5 Aug 2017 as
"SRX testing files"). Operators used there:

| State item (command, element) | How it is judged | Source |
|---|---|---|
| `show interfaces terse`, `oper-status` per `name` | equal (`no-diff`) | [js-srx] |
| `show interfaces terse` in `test_interface.yml`: `no-diff: oper-status`, `list-not-less`, `list-not-more: name` | equal; no interface may disappear or appear | [js-if] |
| `show system core-dumps`, `/total-files` | equal (`no-diff`, `ignore-null: true`) | [js-srx] |
| `show chassis alarms`, `show system alarms` | expected (`exists: no-active-alarms`) | [js-srx] |
| `show chassis hardware`, items keyed by `serial-number` | equal presence (`list-not-less`, `list-not-more`) | [js-srx] |
| `show chassis fpc` `state`; `show chassis fpc pic-status` `pic-state`; `show chassis fabric plane` `pfe-link-status` | equal (`no-diff`) | [js-srx] |
| `show chassis fabric summary` `state`; `show chassis power` item `state` | expected (`is-in: ... Online`) | [js-srx] |
| `show chassis fan` `status` | expected (`is-in: //status, OK`) | [js-srx] |
| `show chassis routing-engine` `cpu-idle` | threshold (`in-range: //cpu-idle, 70,99`) | [js-srx] |
| `show version`, keyed by `host-name` | presence only (`list-not-less`); the version string is not compared | [js-srx] |
| `show bgp summary` `peer-state` per `peer-address` | equal (`no-diff`) | [js-srx] |
| `show bgp summary` `active-prefix-count` | equal (`no-diff`); the cluster variant uses `delta: ..., 1%` on `total-prefix-count` and `active-prefix-count` | [js-srx], [js-srx-cl] |
| `show route summary` `active-route-count` per `table-name` | equal (`no-diff`); cluster variant `delta: active-route-count, 1%` | [js-srx], [js-srx-cl] |
| `show ospf neighbor instance all`, keyed by `interface-name` | no neighbour may disappear (`list-not-less`, `ignore-null: true`) | [js-srx] |
| `show bfd session` `session-state` | expected (`is-equal: session-state, Up`) | [js-srx] |
| `show lacp interfaces` `lacp-activity` | equal (`no-diff`) | [js-srx] |
| `show interfaces ae1 statistics` `input-bps`, `output-bps` | threshold on change (`delta: //input-bps, 20%`, `delta: //output-bps, 10%`) | [js-srx] |
| `show interfaces diagnostics optics`: `laser-rx-power-low-alarm` per interface; `laser-rx-optical-power` per interface and `lane-index` | equal (`no-diff`) for the alarm flag; threshold on change (`delta: laser-rx-optical-power, 1%`) for the power | [js-srx-optics] |
| `show chassis fpc` `memory-heap-utilization` in `test_delta.yml` | threshold on change (`delta: memory-heap-utilization, 50%`) | [js-delta] |

The `delta` operator accepts an absolute number or a percentage, optionally
signed. An unsigned percentage passes when the after value lies within plus or
minus that percentage of the before value ([js-op]).

Not in the samples read: LLDP, STP, NTP, MAC or ARP tables, logs, pings.

### 3b. Juniper NCE "IP Fabric Upgrade Minimum Operating Procedure" (11 May 2023)

Juniper recommends the same health check before and after, recorded so the two
can be compared if there is an issue ([nce]).

| State item | How it is judged | Source |
|---|---|---|
| Syslog: `show log messages`, `show log chassisd` | shown; the operator looks for failures and errors | [nce] |
| Alarms and cores: `show chassis alarms`, `show system alarms`, `show system core-dumps` | expected after the upgrade: no process cores, no additional alarms | [nce] |
| Hardware: `show chassis hardware detail`, `show chassis fpc detail`, `show chassis fpc pic-status`, `show chassis environment`, `show chassis routing-engine`; modular: `show chassis fabric summary`, `show chassis fabric fpcs`, `show chassis sibs` | shown | [nce] |
| Interfaces: `show interfaces descriptions` filtered for up and for down, `show interface xe-*` and `et-*` filtered for "physical" and "rate", `show interfaces terse`, `show interfaces ae* terse` | shown | [nce] |
| Routing and forwarding: `show krt queue`, `show route summary`, `show route forwarding-table summary`, `show arp no-resolve expiration-time` | shown; the operator decides whether they are as expected | [nce] |
| Processes and memory: `show system processes extensive`, `show system processes memory detail`, `show system virtual-memory`, `show system memory`, `show task memory detail`, `show pfe statistics traffic` | shown | [nce] |
| Protocols: `show bgp summary`, `show lacp interfaces`, `show lacp statistics interfaces`, `show bfd session` | after the upgrade: every BGP neighbour Established | [nce] |
| Storage before: `df -k /var/tmp`, `request system storage cleanup dry-run` | expected (enough space for the image) | [nce] |
| Configuration: back up all device configurations before | n/a | [nce] |
| Traffic: user traffic flows as expected before and after; ping and traceroute flows running during the upgrade | expected (no loss) | [nce] |
| Dual RE: `request chassis routing-engine master switch check`, `show system switchover` | expected (ready) | [nce] |

Optics, LLDP and NTP do not appear in this procedure (text search of the PDF
for "optic", "diagnostic", "dBm", "lldp" found no check) ([nce]).

## 4. Arista ANTA test catalogue

ANTA describes itself as a framework for "Network Ready For Use" tests on a
preproduction network and for tests on a live network ([anta-home]). Every
test read judges one reading against an expected value or threshold; none of
them compares before with after. Rendered catalogue: [anta-docs].

### System, software, configuration, logging

| Test (command) | How it is judged | Source |
|---|---|---|
| `VerifyUptime` (`show uptime`) | threshold: uptime higher than input `minimum` | [anta-system] |
| `VerifyReloadCause` (`show reload cause`) | expected: cause in `allowed_causes`, default `USER`, `FPGA`; error if unavailable | [anta-system] |
| `VerifyCoredump` (`show system coredump`) | expected: no core files in `/var/core` | [anta-system] |
| `VerifyAgentLogs` (`show agent logs crash`) | expected: no agent crash report | [anta-system] |
| `VerifyCPUUtilization` (`show processes top once`) | threshold: default 75 %; optional load-average `period` 1, 5 or 15 | [anta-system] |
| `VerifyMemoryUtilization` (`show version`) | threshold: default 75 % | [anta-system] |
| `VerifyFileSystemUtilization` (`bash timeout 10 df -h`) | threshold: no partition above 75 % | [anta-system] |
| `VerifyFlashUtilization` | threshold: `max_utilization` default 70 % | [anta-system] |
| `VerifyNTP` (`show ntp status`) | expected: synchronised | [anta-system] |
| `VerifyNTPAssociations` (`show ntp associations`) | expected: preferred server `sys.peer`, others `candidate`, stated stratum | [anta-system] |
| `VerifyMaintenance` (`show maintenance`) | expected: not under or entering maintenance | [anta-system] |
| `VerifyEOSVersion` (`show version`) | expected: version in the allowed list | [anta-software] |
| `VerifyEOSExtensions` (`show extensions`, `show boot-extensions`) | expected: installed extensions enabled for boot | [anta-software] |
| `VerifyRunningConfigDiffs` (`show running-config diffs`) | expected: no difference between running and startup configuration | [anta-config] |
| `VerifyLoggingErrors` (`show logging threshold errors`) | expected: no syslog message of severity errors or higher | [anta-logging] |

### Hardware

| Test (command) | How it is judged | Source |
|---|---|---|
| `VerifyTemperature` (`show system environment temperature`) | expected `temperatureOk`; optional per-sensor check with `failure_margin` default 5 | [anta-hardware] |
| `VerifyTransceiversTemperature` (`show system environment temperature transceiver`) | expected: every transceiver status `ok` | [anta-hardware] |
| `VerifyEnvironmentSystemCooling`, `VerifyEnvironmentCooling` (`show system environment cooling`) | expected `coolingOk`; fan status in input `states`; optional speed limit | [anta-hardware] |
| `VerifyEnvironmentPower` (`show system environment power`) | expected: supplies in input `states`; optional `min_input_voltage`, `min_count` | [anta-hardware] |
| `VerifyTransceiversManufacturers` (`show inventory`) | expected: `mfgName` in the approved list | [anta-hardware] |
| `VerifyInventory` (`show inventory`) | expected: all power supply, fan tray, fabric card, line card and supervisor slots populated, or stated requirements | [anta-hardware] |
| `VerifyModuleStatus` (`show module`, `show module power`) | expected: supervisors active/standby, modules `ok`, stable power | [anta-hardware] |
| `VerifySupervisorRedundancy` (`show redundancy status`) | expected: protocol (default `sso`) operational, switchover ready | [anta-hardware] |
| `VerifyAdverseDrops`, `VerifyPCIeErrors`, `VerifyChassisHealth` | threshold: counters within stated thresholds | [anta-hardware] |

### Interfaces

| Test (command) | How it is judged | Source |
|---|---|---|
| `VerifyInterfacesStatus` (`show interfaces description`) | expected: per-interface `status` and `line_protocol_status` given in the input | [anta-if] |
| `VerifyInterfaceErrDisabled` (`show interfaces status errdisabled`) | expected: none | [anta-if] |
| `VerifyInterfaceErrors` (`show interfaces counters errors`) | expected: all error counters zero | [anta-if] |
| `VerifyInterfaceDiscards` (`show interfaces counters discards`) | expected: all discard counters zero | [anta-if] |
| `VerifyInterfacesCounterDetails` (`show interfaces`) | threshold: `counters_threshold` default 0, `link_status_changes_threshold` default 100 | [anta-if] |
| `VerifyInterfaceUtilization` (`show interfaces counters rates`, `show interfaces status`) | threshold: default 75 %; fails on non-full-duplex | [anta-if] |
| `VerifyInterfacesSpeed` (`show interfaces`) | expected: speed, lanes, auto-negotiation; full duplex | [anta-if] |
| `VerifyL3MTU`, `VerifyL2MTU` (`show interfaces`) | expected: default 1500 and 9214 | [anta-if] |
| `VerifySVI` (`show ip interface brief`) | expected: all SVIs up | [anta-if] |
| `VerifyPortChannels` (`show port-channel`) | expected: no inactive member port | [anta-if] |
| `VerifyLACPInterfacesStatus` (`show lacp interface detailed`) | expected: bundled; actor and partner activity, aggregation, synchronization, collecting, distributing | [anta-if] |
| `VerifyIllegalLACP` (`show lacp counters all-ports`) | expected: no illegal LACP packet | [anta-if] |
| `VerifyInterfacesBER` (`show interfaces phy detail`) | threshold: pre-FEC BER at most `1e-7` by default; zero uncorrected FEC codewords | [anta-if] |
| `VerifyInterfacesOpticsReceivePower` (`show interfaces transceiver dom thresholds`) | threshold read from the module: see the optics section | [anta-optics] |
| `VerifyInterfacesOpticsTemperature` (same command) | threshold: `max_transceiver_temperature` default 68.00 °C | [anta-optics-temp] |

### STP, MLAG, connectivity, routing

| Test (command) | How it is judged | Source |
|---|---|---|
| `VerifySTPMode`, `VerifySTPRootPriority` | expected: mode and root priority from the input | [anta-stp] |
| `VerifySTPBlockedPorts` (`show spanning-tree blockedports`) | expected: none | [anta-stp] |
| `VerifySTPForwardingPorts` (`show spanning-tree topology vlan {vlan} status`) | expected: all forwarding in the stated VLANs | [anta-stp] |
| `VerifySTPCounters` (`show spanning-tree counters`) | expected: no BPDU errors | [anta-stp] |
| `VerifyStpTopologyChanges` (`show spanning-tree topology status detail`) | threshold: total changes below input `threshold` | [anta-stp] |
| `VerifyMlagStatus` (`show mlag`) | expected: state `active`, negotiation `connected`, peer-link and local interface `up`; skipped if MLAG disabled | [anta-mlag] |
| `VerifyMlagInterfaces` (`show mlag`) | expected: no inactive or active-partial port | [anta-mlag] |
| `VerifyMlagConfigSanity` (`show mlag config-sanity`) | expected: no inconsistency | [anta-mlag] |
| `VerifyMlagReloadDelay`, `VerifyMlagDualPrimary`, `VerifyMlagPrimaryPriority` | expected: configured values | [anta-mlag] |
| `VerifyReachability` (`ping vrf {vrf} {destination} ... repeat {repeat}`) | expected: every destination reachable | [anta-conn] |
| `VerifyLLDPNeighbors` (`show lldp neighbors detail`) | expected: stated neighbour device and port per local port; extra neighbours ignored | [anta-conn] |
| `VerifyRoutingTableSize` (`show ip route vrf all summary`) | threshold: route count between `minimum` and `maximum` | [anta-routing] |
| `VerifyRoutingTableEntry`, `VerifyIPv4RoutePresencePerPrefix` | expected: stated routes present | [anta-routing] |
| `VerifyOSPFNeighborState`, `VerifyOSPFNeighborCount` (`show ip ospf neighbor`) | expected: all FULL; stated count | [anta-ospf] |
| `VerifyBGPPeerCount` (`show bgp summary vrf all`) | expected: stated number of Established peers per address family | [anta-bgp] |
| `VerifyBGPPeersHealth`, `VerifyBGPPeerSession` (`show bgp neighbors vrf all`) | expected: `Established`, optional `minimum_established_time`, AFI/SAFI negotiated, empty TCP queues | [anta-bgp] |
| `VerifyBGPNlriAcceptance` | expected: `nlrisReceived` equals `nlrisAccepted` | [anta-bgp] |

No MAC or ARP table test was found in the groups read (`hardware`,
`interfaces`, `system`, `stp`, `mlag`, `connectivity`, `routing`, `software`,
`configuration`, `logging`, `vlan`).

### Arista first-party guidance

Arista AVD role `eos_validate_state` 5.1 validates live state against the
intended configuration with these ANTA tests *(page reader)* ([avd]):
`VerifyEnvironmentPower`, `VerifyEnvironmentCooling`, `VerifyTemperature`,
`VerifyTransceiversManufacturers`, `VerifyNTP`, `VerifyInterfacesStatus`,
`VerifyReachability` (point-to-point links, loopbacks, inband management),
`VerifyLLDPNeighbors`, `VerifyMlagStatus`, `VerifyRoutingTableEntry`,
`VerifyBGPSpecificPeers`, `VerifyRoutingProtocolModel`, and `VerifyReloadCause`
as an optional test. That list has no optical power test ([avd]).
Arista's own EOS upgrade chapter could not be read (see "Not confirmed").

## 5. NAPALM

NAPALM returns the same structure on every platform; it has no built-in
upgrade check. Judgement is whatever the validation file states.

| Getter | Fields returned | Source |
|---|---|---|
| `get_facts` | `uptime`, `vendor`, `model`, `hostname`, `fqdn`, `os_version`, `serial_number`, `interface_list` | [napalm-base] |
| `get_interfaces` | per interface `is_up`, `is_enabled`, `description`, `last_flapped`, `speed` (Mbit), `mtu`, `mac_address` | [napalm-base] |
| `get_interfaces_counters` | `tx_errors`, `rx_errors`, `tx_discards`, `rx_discards`, octets, unicast, multicast and broadcast packets, each tx and rx | [napalm-base] |
| `get_lldp_neighbors` | per local port a list of `hostname`, `port` | [napalm-base] |
| `get_environment` | `fans` `status`; `temperature` `temperature`, `is_alert`, `is_critical`; `power` `status`, `capacity`, `output`; `cpu` `%usage`; `memory` `available_ram`, `used_ram` | [napalm-base] |
| `get_optics` | per interface, per channel `index`: `input_power`, `output_power`, `laser_bias_current`, each with `instant`, `avg`, `min`, `max`; power in dBm; no threshold values | [napalm-optics] |
| `get_bgp_neighbors` | per VRF `router_id`; per peer `local_as`, `remote_as`, `remote_id`, `is_up`, `is_enabled`, `description`, `uptime`; per address family `received_prefixes`, `accepted_prefixes`, `sent_prefixes` | [napalm-base] |
| Also: `get_arp_table`, `get_mac_address_table`, `get_ntp_stats`, `get_route_to`, `get_config`, `ping`, `is_alive` | see source | [napalm-base] |

How `compliance_report` judges ([napalm-validate], [napalm-validate-doc]):

| Rule in the validation file | How it is judged |
|---|---|
| Plain string | regular-expression search against the device value; if no match, string equality |
| Non-string scalar (number, boolean) | equality |
| `'<N'`, `'>N'`, `'<=N'`, `'>=N'`, `'==N'`, `'!=N'` | numeric comparison |
| `'A<->B'` | numeric range, both ends included |
| `'P%N'` | tolerance: within P percent either side of N (the docs give `10%20` as 18 to 22) |
| Dictionary | only the listed keys are checked; missing keys fail; extra keys are allowed |
| `_mode: strict` at a level | extra keys or list items at that level fail |
| `list:` | each listed item must be present; with `_mode: strict` no other item may exist |
| `_kwargs`, `_name` | arguments for getters such as `ping`; the docs example expects `packet_loss: 0` |

Each result reports `complies`, `present`, `missing` and `extra`
([napalm-validate]).

## 6. SuzieQ

| State item | How it is judged | Source |
|---|---|---|
| Tables collected: Arpnd, BGP, Device, EvpnVni, Filesystem (fs), Interfaces, Inventory, LLDP, CDP, Macs, MLAG, Ospf, Routes, sqPoller, VLAN | shown (stored over time) | [sq-tables] |
| `device` fields: `model`, `vendor`, `version`, `serialNumber`, `status`, `bootupTimestamp`, `uptime`, `memory` | shown | [sq-schema] |
| `interfaces` fields: `state`, `adminState`, `speed`, `mtu`, `type`, `master`, `vlan`, `vlanList`, `ipAddressList`, `macaddr`, `numChanges`, `statusChangeTimestamp`, `reason`, `portmode` | shown | [sq-schema] |
| `ifCounters` fields: `rxErrs`, `txErrs`, `rxDrops`, `txDrops`, `rxFrame`, `txCarrier`, `txCollisions`, bytes and packets | shown | [sq-schema] |
| `inventory` fields: `name`, `model`, `status`, `serial`, `partNum`, `vendor`, `type` (described as "linecard, Xcvr etc."), `partType`, `version` | shown; this is the only optics data: no optical power table exists | [sq-schema] |
| `mlag` fields: `state`, `role`, `peerRole`, `peerLinkStatus`, `configSanity`, `backupActive`, `mlagDualPortsCnt`, `mlagSinglePortsCnt`, `mlagErrorPortsCnt`, `portsErrDisabled` | shown | [sq-schema] |
| `interface assert`: admin up but not up ("Interface Down"); between the two ends of a link: MTU, speed, port mode, PVID, VLAN set, IP subnet | expected and peer-consistent; link ends are found through LLDP | [sq-assert], [sq-if-code] |
| `bgp assert`: session not `Established` fails with the reason; ASN on both ends; same AFI/SAFI set | expected and peer-consistent | [sq-assert] |
| `ospf assert`: no duplicate router ID; same subnet, MTU, hello and dead timers, area, stub setting, network type, VRF on both ends | peer-consistent | [sq-assert] |
| `evpnVni assert`: VNI state up; every VTEP with a VNI known to the others; consistent multicast group mapping | expected and peer-consistent | [sq-assert] |

Only Interface, BGP, OSPF and EVPN have predefined asserts, and each checks
consistency across the two ends of a resource, not before against after
([sq-assert]).

## 7. Nokia SR Linux (optional source)

The SR Linux Software Installation Guide 25.10 ISSU procedure recommends a
configuration backup before, and its only verification step after the warm
reboot is `show version` to confirm the new image runs ([nokia]). No state
check list was found in that guide.

## Cross-source matrix

Marks: `=` equal before/after; `T` threshold; `E` expected value or state;
`S` shown or collected only; `–` nothing found in what was read.
For NAPALM, `S` means a getter returns the item and the rule is written by the
operator. Each mark repeats a row of the per-source tables above, which carry
the URLs.

| Check area | NX-OS GIR | Genie / pyATS | Cisco XR procedure | JSNAPy samples | Juniper NCE | ANTA | NAPALM | SuzieQ |
|---|---|---|---|---|---|---|---|---|
| Device reachable / booted | – | – | E | – | E | – | S | S |
| Running version | – | S (excluded) | E | presence only | – | E | S | S |
| Uptime / reload reason | – | S (excluded) | – | – | – | T, E | S | S |
| Crash / core files | – | E (zero) | – | = | E (none) | E (none) | – | – |
| Critical logs | – | E (zero tracebacks) | S | – | S | E (none) | – | – |
| CPU / memory / storage | – | T (90) | S | T, T on change | S, E (space) | T (75, 70) | S | S |
| Environment: PSU / fan / temperature | – | – | S | E, = | S, E (alarms) | E, T | S | – |
| Interface admin / oper state | = | = | E | = | S | E | S | E |
| Speed / duplex | – | = | – | – | – | E | S (speed) | E (both ends) |
| Interface error counters | – | S (excluded) | – | – | S | E (zero), T | S | S |
| Optics presence / type / serial | – | – | S | = (hardware by serial) | S | E (manufacturer) | – | S |
| Optics Rx / Tx power | – | – | – | =, T on change (Rx) | – | T (Rx only) | S | – |
| LAG / LACP | – | = | – | = | S | E | – | – |
| MLAG / vPC | = | – | – | – | – | E | – | S |
| STP | – | = | – | – | – | E, T | – | – |
| LLDP / CDP neighbours | – | = | – | – | – | E | S | S |
| MAC / ARP table size | – | = (ARP) | – | – | S (ARP) | – | S | S |
| Routes / route count | = | = | – | =, T on change | S | T, E | S | S |
| Routing protocol neighbours | = | = | – | =, E | E | E | S | E |
| NTP | – | = | – | – | – | E | S | – |
| Config unchanged | – | – | E (failed startup) | – | S (backup) | E (running vs startup) | S | – |
| Reachability pings | – | T (traffic tolerance) | – | – | E (no loss) | E | S | – |

## Optics: how others judge optical power

### What the module itself stores (SFF-8472 Rev 12.5a, 16 January 2026)

- Each monitored quantity (temperature, supply voltage, laser bias current,
  TX power, RX power) has four stored thresholds: high alarm, low alarm, high
  warning, low warning, at address A2h bytes 0 to 39 (Table 9-5). Optional
  laser temperature and TEC current thresholds follow at bytes 40 to 55
  ([sff8472], section 9.4).
- The thresholds are factory preset values that mark what the transceiver
  manufacturer considers outside normal limits, and are expected to differ
  between technologies and implementations ([sff8472], section 9.4). They are
  therefore per-module values, not a network-wide constant.
- A module that declares digital diagnostic monitoring must implement received
  power, transmitted power, bias current, supply voltage and temperature
  monitoring and must write the thresholds ([sff8472], section 8.8).
- Optional alarm and warning flag bits at A2h bytes 112, 113, 116 and 117 are
  set when a value crosses the matching threshold ([sff8472], section 9.9).
- Measured TX and RX power are 16-bit values in units of 0.1 µW (about -40 to
  +8.2 dBm). Required accuracy for both is better than +/- 3 dB over the
  specified temperature and voltage ([sff8472], section 9.2). This is an
  absolute accuracy figure, not a rule about change.

### How the vendors' own CLI decides an optic is OK

| Vendor | Command and output | How it is judged | Source |
|---|---|---|---|
| Cisco IOS XE | `show interfaces [interface-id] transceiver [detail \| module number \| properties \| supported-list \| threshold-table]`; `detail` prints, for temperature, voltage, Tx power and Rx power, the columns "High Alarm Threshold", "High Warn Threshold", "Low Warn Threshold", "Low Alarm Threshold" | threshold: the reading is flagged `++` high alarm, `+` high warning, `-` low warning, `--` low alarm *(page reader)* | [cisco-cr] |
| Cisco TAC, Catalyst 9000 fibre links | same command | threshold: a value outside the low and high warning thresholds is to be treated as a problem; no rule about a change in dB is given *(page reader)* | [cisco-tac] |
| Juniper Junos (EX) | `show interfaces diagnostics optics`; readings such as `Laser output power`, `Laser rx power`, `Receiver signal average optical power` in mW and dBm; flags `Laser rx power high alarm`, `... low alarm`, `... high warning`, `... low warning` (and the same for output power); thresholds `Laser rx power high alarm threshold` and so on | threshold: alarm and warning flags against thresholds configured by the transceiver manufacturer; an alarm means likely failure and immediate action, a warning does not necessarily cause immediate link failure *(page reader)* | [junos-optics] |
| Juniper Apstra | processor "Optical Xcvr": Rx Power, Tx Power (dBm), Tx Bias (mA), Temperature, Voltage, each with vendor High Alarm, High Warning, Low Warning, Low Alarm and True/False flags | threshold; no comparison with an earlier value is described *(page reader)* | [apstra-optics] |
| Arista EOS | `show interfaces transceiver dom thresholds`; JSON carries per parameter `channels`, `unit` and `threshold` with `lowAlarm`, `lowWarn` and `...Overridden` flags (seen in ANTA's test data) | threshold | [anta-optics-data] |

### How the tools judge it

| Tool | Rule | Source |
|---|---|---|
| ANTA `VerifyInterfacesOpticsReceivePower` | Per channel, fails when Rx power is below the module's `lowAlarm` plus `failure_margin` (default 2 dB). A reading equal to `NO_LIGHT_DBM = -30.0` is skipped. Optics without DOM or without thresholds are skipped unless named explicitly. Option `ignore_shutdown_interfaces`. Skipped on virtual platforms. High side is not tested. | [anta-optics], [anta-const] |
| ANTA, Tx power | No test: `txPower` does not occur in `interfaces.py` or `hardware.py`. | [anta-if], [anta-hardware] |
| JSNAPy sample `SRX-Non-Cluster-checks.yml` | `no-diff: laser-rx-power-low-alarm` (the alarm flag must not change) and `delta: laser-rx-optical-power, 1%` per lane (the after value must lie within 1 % of the before value). | [js-srx-optics], [js-op] |
| JSNAPy sample `SRX-Cluster-checks.yml` | Same two elements, but only `list-not-less` (the entry must still exist); no numeric rule. | [js-srx-cl] |
| Juniper NCE upgrade procedure | Optics are not checked. | [nce] |
| Cisco NX-OS GIR, Genie `interface` model | Optics are not included. | [gir], [genie-if] |
| NAPALM `get_optics` | Returns the dBm readings; any `<`, `>`, range or tolerance rule is operator-written; the getter returns no thresholds. | [napalm-optics], [napalm-validate] |
| SuzieQ | No optical power data. | [sq-schema] |
| LibreNMS | For Junos, Rx and Tx power sensors (class `dbm`) take `low_limit`, `low_warn_limit`, `warn_limit`, `high_limit` from the device's own JUNIPER-DOM-MIB threshold objects. Default alert rules: "Sensor under limit" (`sensor_current` less than `sensor_limit_low`) and "Sensor over limit". When the device reports no limit, LibreNMS guesses limits for some sensor classes but not for `dbm`. | [lnms-junos], [lnms-rules], [lnms-thresholds] |
| Zabbix "Juniper MX by SNMP" and "Juniper MX by NETCONF" | Rx and Tx optical power per lane are stored in dBm with no numeric trigger. Triggers fire on the device's own alarm bits, for example `domLaneRxLaserPowerLowAlarm`, `domLaneRxLaserPowerHighAlarm`, `domLaneTxLaserOutputPowerLowAlarm`. | [zbx-mx-snmp], [zbx-mx-netconf] |
| Zabbix MikroTik CRS326-24G-2S+RM, generic Arista, Huawei and Juniper SNMP templates | No optical power item (the only "dbm" items in the MikroTik template are LTE modem RSRP and RSSI). | [zbx-mikrotik], [zbx-arista] |

### Is there a documented before/after delta rule?

- **One primary source applies a before/after change limit to optical power:**
  the JSNAPy sample above, `delta: laser-rx-optical-power, 1%` ([js-srx-optics]).
  It is a sample test file from 2017, not a Juniper recommendation document,
  and the sibling cluster sample drops the numeric rule ([js-srx-cl]).
  NAPALM's Junos mapping shows the dBm reading is a separate element,
  `laser-rx-optical-power-dbm` ([napalm-junos-views]), so the sample's element
  is the non-dBm reading. If that element is in mW (unit not confirmed from a
  primary source), 1 % corresponds to about 0.04 dB by calculation
  (10 x log10(1.01)); that figure is derived here, not stated by any source.
- **One first-party script watches for change continuously, not around an
  upgrade:** Arista's `dom.py` (2016) polls Tx and Rx power and logs
  `TRANSCEIVER_RX_POWER_CHANGE` or `TRANSCEIVER_TX_POWER_CHANGE` when a
  reading leaves the stored reference value plus or minus a tolerance. The
  tolerance default is 3, the usage example sets 2, and the reference is
  recomputed after 3 consecutive polls that logged ([arista-dom]).
- **No vendor document read states a rule of the form "flag a change larger
  than N dB" for an upgrade.** Cisco's Catalyst 9000 fibre document, Juniper's
  optics command reference and Apstra's processor page describe threshold
  crossing only ([cisco-tac], [junos-optics], [apstra-optics]). The Juniper
  upgrade procedure and Cisco GIR do not look at optics at all ([nce], [gir]).
- **Dominant rule across sources:** compare the reading with the module's own
  alarm and warning thresholds, or read the device's alarm flags. ANTA adds a
  fixed margin above the low alarm threshold ([anta-optics]).

## Common core

Checks that at least three independent organisations (Cisco, Juniper, Arista,
NAPALM, SuzieQ) include. "Judged" means a pass/fail rule exists; "collected"
means the item is only gathered.

- **Interface operational state per interface.** Judged by Cisco (GIR, Genie,
  XR procedure), Juniper (JSNAPy), Arista (ANTA), SuzieQ; collected by NAPALM
  and the Juniper NCE ([gir], [genie-if], [xr-mop], [js-srx], [anta-if],
  [sq-assert], [napalm-base], [nce]).
- **Routing protocol neighbour state.** BGP Established and OSPF adjacency:
  Cisco (GIR, Genie), Juniper (JSNAPy, NCE), Arista, SuzieQ; collected by
  NAPALM ([gir], [genie-bgp], [js-srx], [nce], [anta-bgp], [anta-ospf],
  [sq-assert], [napalm-base]).
- **Route count or route table.** Cisco GIR (equal), JSNAPy (equal or within
  1 %), ANTA (range); collected by the NCE, NAPALM and SuzieQ ([gir],
  [js-srx], [js-srx-cl], [anta-routing], [nce], [napalm-base], [sq-tables]).
- **No new core or crash files.** pyATS health, JSNAPy and NCE, ANTA
  ([pyats-health], [js-srx], [nce], [anta-system]).
- **Logs checked for errors.** pyATS health (tracebacks), ANTA (severity
  errors or higher); shown by the Cisco XR procedure and the NCE
  ([pyats-health], [anta-logging], [xr-mop], [nce]).
- **CPU and memory against a threshold.** pyATS health (90), JSNAPy (CPU idle
  70 to 99), ANTA (75), NAPALM docs example ([pyats-health], [js-srx],
  [anta-system], [napalm-validate-doc]).
- **Hardware health: power supplies, fans, temperature, alarms.** JSNAPy and
  NCE, ANTA; shown by the Cisco XR procedure; collected by NAPALM ([js-srx],
  [nce], [anta-hardware], [xr-mop], [napalm-base]).
- **Hardware inventory and module state.** Cisco XR procedure (`show
  platform`, `show inventory`) and Genie trigger lists, JSNAPy (hardware by
  serial, FPC and PIC state), ANTA; collected by SuzieQ ([xr-mop],
  [genie-trig-xe], [js-srx], [anta-hardware], [sq-schema]).
- **Running software version or packages.** Cisco XR procedure, ANTA, NAPALM
  docs example, Nokia; Genie collects it but excludes it from comparison
  ([xr-mop], [anta-software], [napalm-validate-doc], [nokia],
  [genie-plat-ex]).
- **LAG / LACP membership.** JSNAPy, ANTA, Genie `lag` model; shown by the NCE
  ([js-srx], [anta-if], [genie-lag], [nce]).
- **Speed and duplex.** Genie (equal), ANTA (expected), SuzieQ (both link ends
  agree); NAPALM collects speed ([genie-if], [anta-if], [sq-assert],
  [napalm-base]).
- **LLDP neighbours.** Genie (equal), ANTA (expected); collected by NAPALM and
  SuzieQ ([genie-lldp], [anta-conn], [napalm-base], [sq-tables]).
- **Free storage before the upgrade.** Catalyst Center Flash check, Juniper
  NCE, ANTA ([catc], [nce], [anta-system]).
- **Reachability.** ANTA and NAPALM (`ping`), Juniper NCE (traffic flows
  without loss) ([anta-conn], [napalm-validate-doc], [nce]).
- **Configuration saved or consistent.** Backup before: Cisco XR procedure,
  Juniper NCE, Nokia. Check after: Cisco `show configuration failed startup`,
  ANTA running against startup ([xr-mop], [nce], [nokia], [anta-config]).

Included by fewer than three with a pass/fail rule: uptime and reload cause
(ANTA only), interface error counters (ANTA; Genie excludes them), STP (Genie,
ANTA), MLAG or vPC (GIR, ANTA), MAC or ARP tables (Genie ARP), NTP (Genie,
ANTA), optical power (JSNAPy sample, ANTA).

## Not confirmed

- **Arista EOS manual and upgrade guidance.** `arista.com` pages
  (for example <https://www.arista.com/en/um-eos/eos-transceiver-performance-monitoring>)
  returned a bot challenge and were not read. A search-result summary says
  the `Indicator` column shows WARN or ALARM with inclusive comparison;
  unverified. No Arista upgrade check list was read.
- **Cisco GIR.** The commands behind the `vpc`, `ospfv3`, `isis` and `rip`
  sections, and a complete list of predefined sections, are not in the
  chapter. The non-summary `show snapshots compare` output is not shown.
- **Cisco Catalyst Center.** The names and commands of the built-in network
  prechecks and postchecks are not in the user guide read.
- **Genie.** No Cisco page was found that names which features to learn around
  an upgrade. The harness PTS page returned 404, so the meaning of
  `pts_datafile.yaml` and `update_verifications` is unverified. Only the ops
  models were read; other Genie APIs were not searched for optics checks.
- **JSNAPy.** The unit of the `laser-rx-optical-power` element is not
  confirmed. Whether the `show chassis hardware` check covers transceivers is
  not confirmed. Other sample files (`config_*.yml`) were not read.
- **Juniper.** No general first-party pre/post upgrade page beyond the NCE was
  found. `juniper.net` documentation now redirects to
  `networkingdocs.hpe.com`; the generic optics page URL returned 404 there and
  the EX Series variant was read instead.
- **Cisco IOS XR procedure.** The PDF is a Cisco-titled document served as a
  `community.cisco.com` attachment; a `cisco.com`-hosted CRS procedure
  returned 403. Only the ASR 9000 7.7.2 edition was read.
- **Cisco pages read through the page reader** (TAC 222738, Catalyst 9500
  command reference, Catalyst Center guide): direct download was refused, so
  wording was not checked against the raw pages.
- **Cisco NX-OS and IOS XR optics commands** were not read.
- **SFF-8472 covers SFP and SFP+ only.** QSFP and CMIS specifications were not
  read.
- **LibreNMS** transceiver module (`TransceiverDiscovery`) was not read.
  **Zabbix**: only the templates named above were checked.
- **SuzieQ** `time`, `topcpu`, `topmem` and `fs` table contents were not read.
- **ANTA** groups other than those listed in section 4 were not read.
- **Aruba CX and Fortinet** were not verified. A search-result summary points
  to `show vsx status` and `show vsx brief` checks in the AOS-CX VSX guide;
  unverified.
- **Optical power delta rule.** Apart from the JSNAPy sample and the Arista
  `dom.py` tolerance, no primary source with a before/after change limit in dB
  was found. The absence covers only the sources listed in this note.

[gir]: https://www.cisco.com/c/en/us/td/docs/switches/datacenter/nexus9000/sw/106x/config-guides/sys-mgmt/cisco-nexus-9000-series-nx-os-system-management-configuration-guide-release-106x/m-configuring-gir.pdf
[genie-learn]: https://pubhub.devnetcloud.com/media/genie-docs/docs/cli/genie_learn.html
[genie-pts]: https://github.com/CiscoTestAutomation/genielibs/blob/16054aca7d46b5e5cfd94ae05d1887afea596e7e/pkgs/sdk-pkg/src/genie/libs/sdk/genie_yamls/pts_datafile.yaml
[genie-if]: https://github.com/CiscoTestAutomation/genielibs/blob/16054aca7d46b5e5cfd94ae05d1887afea596e7e/pkgs/ops-pkg/src/genie/libs/ops/interface/interface.py
[genie-if-ex]: https://github.com/CiscoTestAutomation/genielibs/blob/16054aca7d46b5e5cfd94ae05d1887afea596e7e/pkgs/ops-pkg/src/genie/libs/ops/interface/interface.py#L128
[genie-plat-ex]: https://github.com/CiscoTestAutomation/genielibs/blob/16054aca7d46b5e5cfd94ae05d1887afea596e7e/pkgs/ops-pkg/src/genie/libs/ops/platform/platform.py#L100
[genie-bgp]: https://github.com/CiscoTestAutomation/genielibs/blob/16054aca7d46b5e5cfd94ae05d1887afea596e7e/pkgs/ops-pkg/src/genie/libs/ops/bgp/bgp.py#L6
[genie-ospf]: https://github.com/CiscoTestAutomation/genielibs/blob/16054aca7d46b5e5cfd94ae05d1887afea596e7e/pkgs/ops-pkg/src/genie/libs/ops/ospf/ospf.py#L6
[genie-lldp]: https://github.com/CiscoTestAutomation/genielibs/blob/16054aca7d46b5e5cfd94ae05d1887afea596e7e/pkgs/ops-pkg/src/genie/libs/ops/lldp/lldp.py#L6
[genie-lag]: https://github.com/CiscoTestAutomation/genielibs/blob/16054aca7d46b5e5cfd94ae05d1887afea596e7e/pkgs/ops-pkg/src/genie/libs/ops/lag/lag.py#L6
[genie-arp]: https://github.com/CiscoTestAutomation/genielibs/blob/16054aca7d46b5e5cfd94ae05d1887afea596e7e/pkgs/ops-pkg/src/genie/libs/ops/arp/arp.py#L6
[genie-routing]: https://github.com/CiscoTestAutomation/genielibs/blob/16054aca7d46b5e5cfd94ae05d1887afea596e7e/pkgs/ops-pkg/src/genie/libs/ops/routing/routing.py#L6
[genie-ntp]: https://github.com/CiscoTestAutomation/genielibs/blob/16054aca7d46b5e5cfd94ae05d1887afea596e7e/pkgs/ops-pkg/src/genie/libs/ops/ntp/ntp.py#L6
[genie-stp]: https://github.com/CiscoTestAutomation/genielibs/blob/16054aca7d46b5e5cfd94ae05d1887afea596e7e/pkgs/ops-pkg/src/genie/libs/ops/stp/stp.py#L6
[genie-trig-xe]: https://github.com/CiscoTestAutomation/genielibs/blob/16054aca7d46b5e5cfd94ae05d1887afea596e7e/pkgs/sdk-pkg/src/genie/libs/sdk/genie_yamls/iosxe/trigger_datafile_iosxe.yaml
[genie-trig-nx]: https://github.com/CiscoTestAutomation/genielibs/blob/16054aca7d46b5e5cfd94ae05d1887afea596e7e/pkgs/sdk-pkg/src/genie/libs/sdk/genie_yamls/nxos/trigger_datafile_nxos.yaml
[pyats-health]: https://github.com/CiscoTestAutomation/genielibs/blob/16054aca7d46b5e5cfd94ae05d1887afea596e7e/pkgs/health-pkg/src/genie/libs/health/health_yamls/pyats_health.yaml
[catc]: https://www.cisco.com/c/en/us/td/docs/cloud-systems-management/network-automation-and-management/catalyst-center/2-3-7/user_guide/b_cisco_catalyst_center_user_guide_237/b_cisco_dna_center_ug_2_3_7_chapter_0100.html
[xr-mop]: https://community.cisco.com/kxiwq67737/attachments/kxiwq67737/5996-discussions-xr-os-and-platforms/13680/2/upgrade-downgrade-guide-ASR9K-eXR-xr772.pdf
[js-srx]: https://github.com/Juniper/jsnapy/blob/6bd53abc96b1d58feb68a6f921ae2430f41864cb/samples/SRX-Non-Cluster-checks.yml
[js-srx-optics]: https://github.com/Juniper/jsnapy/blob/6bd53abc96b1d58feb68a6f921ae2430f41864cb/samples/SRX-Non-Cluster-checks.yml#L146-L164
[js-srx-cl]: https://github.com/Juniper/jsnapy/blob/6bd53abc96b1d58feb68a6f921ae2430f41864cb/samples/SRX-Cluster-checks.yml
[js-if]: https://github.com/Juniper/jsnapy/blob/6bd53abc96b1d58feb68a6f921ae2430f41864cb/samples/test_interface.yml
[js-delta]: https://github.com/Juniper/jsnapy/blob/6bd53abc96b1d58feb68a6f921ae2430f41864cb/samples/test_delta.yml
[js-op]: https://github.com/Juniper/jsnapy/blob/6bd53abc96b1d58feb68a6f921ae2430f41864cb/lib/jnpr/jsnapy/operator.py#L3547-L3605
[nce]: https://www.juniper.net/documentation/us/en/software/nce/nce-503-ip-fabric-upgrade/nce-503-ip-fabric-upgrade-minimum-operating-procedure.pdf
[anta-home]: https://anta.arista.com/stable/
[anta-docs]: https://anta.arista.com/stable/api/tests/
[anta-system]: https://github.com/aristanetworks/anta/blob/1287a17858bd301f2096f012cd2051d514438f35/anta/tests/system.py
[anta-software]: https://github.com/aristanetworks/anta/blob/1287a17858bd301f2096f012cd2051d514438f35/anta/tests/software.py
[anta-config]: https://github.com/aristanetworks/anta/blob/1287a17858bd301f2096f012cd2051d514438f35/anta/tests/configuration.py#L54
[anta-logging]: https://github.com/aristanetworks/anta/blob/1287a17858bd301f2096f012cd2051d514438f35/anta/tests/logging.py#L411
[anta-hardware]: https://github.com/aristanetworks/anta/blob/1287a17858bd301f2096f012cd2051d514438f35/anta/tests/hardware.py
[anta-if]: https://github.com/aristanetworks/anta/blob/1287a17858bd301f2096f012cd2051d514438f35/anta/tests/interfaces.py
[anta-optics]: https://github.com/aristanetworks/anta/blob/1287a17858bd301f2096f012cd2051d514438f35/anta/tests/interfaces.py#L1511-L1639
[anta-optics-temp]: https://github.com/aristanetworks/anta/blob/1287a17858bd301f2096f012cd2051d514438f35/anta/tests/interfaces.py#L1760
[anta-optics-data]: https://github.com/aristanetworks/anta/blob/1287a17858bd301f2096f012cd2051d514438f35/tests/units/anta_tests/test_interfaces.py#L5135-L5143
[anta-const]: https://github.com/aristanetworks/anta/blob/1287a17858bd301f2096f012cd2051d514438f35/anta/constants.py#L30
[anta-stp]: https://github.com/aristanetworks/anta/blob/1287a17858bd301f2096f012cd2051d514438f35/anta/tests/stp.py
[anta-mlag]: https://github.com/aristanetworks/anta/blob/1287a17858bd301f2096f012cd2051d514438f35/anta/tests/mlag.py
[anta-conn]: https://github.com/aristanetworks/anta/blob/1287a17858bd301f2096f012cd2051d514438f35/anta/tests/connectivity.py
[anta-routing]: https://github.com/aristanetworks/anta/blob/1287a17858bd301f2096f012cd2051d514438f35/anta/tests/routing/generic.py
[anta-ospf]: https://github.com/aristanetworks/anta/blob/1287a17858bd301f2096f012cd2051d514438f35/anta/tests/routing/ospf.py
[anta-bgp]: https://github.com/aristanetworks/anta/blob/1287a17858bd301f2096f012cd2051d514438f35/anta/tests/routing/bgp.py
[avd]: https://avd.arista.com/5.1/roles/eos_validate_state/
[arista-dom]: https://github.com/aristanetworks/dom/blob/031d3eb28ea408a8b1f17f6c430aced4e68a0baa/dom.py
[napalm-base]: https://github.com/napalm-automation/napalm/blob/691d5a7b7d976db666e73002397e8710b30e4cc1/napalm/base/base.py
[napalm-optics]: https://github.com/napalm-automation/napalm/blob/691d5a7b7d976db666e73002397e8710b30e4cc1/napalm/base/base.py#L1504
[napalm-validate]: https://github.com/napalm-automation/napalm/blob/691d5a7b7d976db666e73002397e8710b30e4cc1/napalm/base/validate.py#L138-L229
[napalm-validate-doc]: https://napalm.readthedocs.io/en/latest/validate/index.html
[napalm-junos-views]: https://github.com/napalm-automation/napalm/blob/691d5a7b7d976db666e73002397e8710b30e4cc1/napalm/junos/utils/junos_views.yml#L779-L806
[sq-tables]: https://github.com/netenglabs/suzieq/blob/75198b5585ebef91f0659b6b1ec3c964cc2cd1ad/docs/tables.md
[sq-schema]: https://github.com/netenglabs/suzieq/tree/75198b5585ebef91f0659b6b1ec3c964cc2cd1ad/suzieq/config/schema
[sq-assert]: https://github.com/netenglabs/suzieq/blob/75198b5585ebef91f0659b6b1ec3c964cc2cd1ad/docs/analyzer.md
[sq-if-code]: https://github.com/netenglabs/suzieq/blob/75198b5585ebef91f0659b6b1ec3c964cc2cd1ad/suzieq/engines/pandas/interfaces.py#L495-L578
[nokia]: https://documentation.nokia.com/srlinux/25-10/books/pdf/Software_Installation_Guide_25.10.pdf
[sff8472]: https://members.snia.org/document/dl/25916
[cisco-cr]: https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9500/software/release/17-17/command_reference/b_1717_9500_cr/interface_and_hardware_commands.html
[cisco-tac]: https://www.cisco.com/c/en/us/support/docs/switches/catalyst-9200-switch-stack/222738-troubleshoot-fiber-links-on-catalyst-900.html
[junos-optics]: https://networkingdocs.hpe.com/documentation/us/en/software/junos/cli-reference/topics/ref/command/show-interfaces-diagnostics-optics-ex-series.html
[apstra-optics]: https://networkingdocs.hpe.com/documentation/us/en/software/apstra5.0/apstra-user-guide/topics/ref/processor-optical-xcvr.html
[lnms-junos]: https://github.com/librenms/librenms/blob/4199d1e50e06bdf33891d9d35921adbd3aec508c/resources/definitions/os_discovery/junos.yaml#L85-L116
[lnms-rules]: https://github.com/librenms/librenms/blob/4199d1e50e06bdf33891d9d35921adbd3aec508c/resources/definitions/alert_rules.json
[lnms-thresholds]: https://github.com/librenms/librenms/blob/4199d1e50e06bdf33891d9d35921adbd3aec508c/app/Models/Traits/HasThresholds.php
[zbx-mx-snmp]: https://github.com/zabbix/zabbix/blob/c5b4dd4e90468eda4a4b47d22c4e166b0e40104c/templates/net/juniper_mx_snmp/template_net_juniper_mx_snmp.yaml#L917-L1094
[zbx-mx-netconf]: https://github.com/zabbix/zabbix/blob/c5b4dd4e90468eda4a4b47d22c4e166b0e40104c/templates/net/juniper_mx_netconf/template_net_juniper_mx_netconf.yaml
[zbx-mikrotik]: https://github.com/zabbix/zabbix/blob/c5b4dd4e90468eda4a4b47d22c4e166b0e40104c/templates/net/mikrotik/mikrotik_CRS326-24G-2S%2BRM_snmp/template_net_mikrotik_CRS326-24G-2S%2BRM_snmp.yaml
[zbx-arista]: https://github.com/zabbix/zabbix/blob/c5b4dd4e90468eda4a4b47d22c4e166b0e40104c/templates/net/arista_snmp/template_net_arista_snmp.yaml
