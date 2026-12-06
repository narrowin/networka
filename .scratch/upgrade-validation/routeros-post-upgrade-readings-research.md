# RouterOS 7 readings for a post-upgrade check: what the device can report

Research checked 5 December 2026.

No device was contacted and nothing was executed; every property name below comes from documentation, changelogs, the MIB or a specification, not from a hardware reading.

## Reading notes

- MikroTik froze `help.mikrotik.com/docs` and names `manual.mikrotik.com` as the current documentation site ([frozen-root]). Pages on the current site are marked "Version: 7.26" ([cli-intro]). This file cites the current site first and the frozen site only where it differs or adds history.
- The current site has a CLI Reference with one page per command and a type for every argument: `num` (unsigned integer), `numericon` (numeric value displayed with a unit suffix), `meter` (signal level, typically dBm), `bool`, `enum`, `multi`, `composite`, `alt`, `string` ([cli-intro]). It describes release 7.26, so an older release can lack a listed property.
- Column "stable across a reboot?" uses `same` (expected to read identically after a reboot when hardware, cabling and configuration are unchanged), `resets` (starts again at boot) and `varies` (live measurement or event-dependent). The documentation rarely states this. A cell is this note's own classification from the documented meaning unless it says "documented".
- "unverified" marks forum posts by users, other secondary material, and anything from memory. "derived" marks a calculation made for this note from published bytes; it is not a MikroTik statement.
- Source labels in square brackets are links; their URLs are listed under "Source URLs" at the end of this file.

## 1. `/interface/ethernet/monitor`

The command prints "the current link rate and other Ethernet-related properties" and "detailed diagnostic information for transceivers"; the output "can differ for different interface types (e.g. Ethernet over twisted pair or SFP interface) or for different transceivers (e.g. SFP and QSFP)" ([man-ethernet]).
Since 7.3 the console hides monitor values that are empty ([cl-7.3]).
The property list below is the complete read-only argument list of the 7.26 CLI Reference, which gives a type but no description for each argument ([cli-eth-monitor]); meanings and units come from the Ethernet page ([man-ethernet]).
Where only [cli-eth-monitor] is cited, the meaning is not described anywhere and the cell says so.

| property | meaning | unit/format | stable across a reboot? | source URL |
| --- | --- | --- | --- | --- |
| `name` | Interface name | string | same | [cli-eth-monitor] |
| `status` | Current link status | enum: `unknown`, `link-ok`, `no-link`, `initializing`, `auto-init-failed` | same | [cli-eth-monitor], [man-ethernet] |
| `auto-negotiation` | Current auto-negotiation status | enum: `incomplete`, `done`, `no-negotiation`, `failed`, `restarted`, `disabled`, `not-supported` | same | [cli-eth-monitor] |
| `rate` | Actual data rate of the connection | enum: `unknown`, `10Mbps`, `100Mbps`, `1Gbps`, `2.5Gbps`, `5Gbps`, `10Gbps`, `25Gbps`, `40Gbps`, `50Gbps`, `100Gbps`, `200Gbps`, `400Gbps` | same | [cli-eth-monitor], [man-ethernet] |
| `full-duplex` | Whether data flows in both directions at once | bool (`yes`/`no` in the console) | same | [cli-eth-monitor], [man-ethernet] |
| `tx-flow-control`, `rx-flow-control` | Whether TX / RX flow control is used | bool | same | [cli-eth-monitor], [man-ethernet] |
| `fec` | Current FEC mode | enum: `off`, `fec74`, `fec91` | same | [cli-eth-monitor], [man-ethernet] |
| `supported` | Link modes the port supports | multi; comma-separated link modes such as `1G-baseT-full` | same | [cli-eth-monitor], [man-ethernet] |
| `sfp-supported` | Link modes the inserted module supports | multi; for example `1G-baseX` | same | [cli-eth-monitor], [man-ethernet] |
| `advertising` | Link modes the interface advertises (only with auto-negotiation) | multi | same | [cli-eth-monitor], [man-ethernet] |
| `link-partner-advertising` | Link modes the link partner advertises (only with auto-negotiation) | multi; printed empty in the documented SFP example | same | [cli-eth-monitor], [man-ethernet] |
| `default-cable-setting` | Default cable length setting (only NS DP83815/6 cards) | enum: `short`, `standard` | same | [cli-eth-monitor], [man-ethernet] |
| `combo-state` | Which side of a combo port is in use | enum: `copper`, `sfp` | same | [cli-eth-monitor], [man-ethernet] |
| `sfp-module-present` | Whether a transceiver is in the cage | bool | same | [cli-eth-monitor], [man-ethernet] |
| `sfp-rx-loss` | Whether the receiver signal is lost | bool | same (changes when light is lost) | [cli-eth-monitor], [man-ethernet] |
| `sfp-tx-fault` | Whether the transmitter is in fault state | bool | same | [cli-eth-monitor], [man-ethernet] |
| `sfp-type` | Used transceiver type | enum: `unknown`, `SFP/SFP+/SFP28/SFP56`, `DWDM-SFP/SFP+`, `QSFP`, `QSFP+`, `QSFP28/QSFP56`, `QSFPDD`, `QSFP-CMIS` | same | [cli-eth-monitor], [man-ethernet] |
| `sfp-cmis-revision` | Transceiver CMIS revision | composite `{major, minor}` | same | [cli-eth-monitor], [man-ethernet] |
| `sfp-cmis-module-state` | Not described; exposed to monitor in 7.21 | enum: `low-power`, `power-up`, `ready`, `power-down`, `fault` | same | [cli-eth-monitor], [cl-7.21] |
| `sfp-connector-type` | Transceiver connector type | enum: `unknown`, `SC`, `LC`, `optical-pigtail`, `multifiber-parallel-optic-1x12`, `multifiber-parallel-optic-1x16`, `copper-pigtail`, `no-separable-connector`, `RJ45` | same | [cli-eth-monitor], [man-ethernet] |
| `sfp-encoding` | Encoding read from the module EEPROM | enum: `unspecified`, `8B/10B`, `4B/5B`, `nrz`, `manchester`, `sonet`, `64B/66B`, `256B/257B`, `pam4` | same | [cli-eth-monitor], [cl-7.19] |
| `sfp-link-length-sm` | Supported link length, single-mode fibre | num; km | same | [cli-eth-monitor], [man-ethernet] |
| `sfp-link-length-om1`, `-om2`, `-om3`, `-om4`, `-om5` | Supported link length per multi-mode fibre class | num; m; printed as `500m` | same | [cli-eth-monitor], [man-ethernet] |
| `sfp-link-length-cable-assembly`, `sfp-link-length-copper-active-om4` | Not described | num; unit not stated | same | [cli-eth-monitor] |
| `sfp-vendor-name`, `sfp-vendor-part-number`, `sfp-vendor-revision`, `sfp-vendor-serial` | Module manufacturer, part number, revision, serial number | string | same | [cli-eth-monitor], [man-ethernet] |
| `sfp-manufacturing-date` | Module manufacturing date | string; printed as `13-04-24` | same | [cli-eth-monitor], [man-ethernet] |
| `sfp-power-class` | Transceiver power class | num (the Ethernet page says string) | same | [cli-eth-monitor], [man-ethernet] |
| `sfp-max-power` | Transceiver maximum power consumption | num; W | same | [cli-eth-monitor], [man-ethernet] |
| `sfp-wavelength` | Transmitter optical wavelength | num; nm; printed as `850nm` | same | [cli-eth-monitor], [man-ethernet] |
| `sfp-dwdm-channel-spacing` | Not described | num; unit not stated | same | [cli-eth-monitor] |
| `sfp-temperature` | Transceiver temperature | num; C; printed as `33C` | varies | [cli-eth-monitor], [man-ethernet] |
| `sfp-supply-voltage` | Transceiver supply voltage | num; V; printed as `3.237V` | varies | [cli-eth-monitor], [man-ethernet] |
| `sfp-tx-bias-current` | Transmitter laser bias current | num; mA; printed as `2mA` | varies | [cli-eth-monitor], [man-ethernet] |
| `sfp-tx-power` | Transmitted optical power | num; dBm; printed as `-5.792dBm` | varies | [cli-eth-monitor], [man-ethernet] |
| `sfp-rx-power` | Received optical power | num; dBm; printed as `-5.22dBm` | varies | [cli-eth-monitor], [man-ethernet] |
| `sfp-mac` | Not described | macAddr | same | [cli-eth-monitor] |
| `phy-regs` | Not described | multi | not documented | [cli-eth-monitor] |
| `eeprom-checksum` | Whether the EEPROM checksum is correct | enum: `bad`, `good` | same | [cli-eth-monitor], [man-ethernet] |
| `eeprom` | Raw EEPROM of the transceiver | string; hex dump with offsets, 16 bytes per line, a repeated line shown as `*` | varies (contains the live DDM bytes) | [cli-eth-monitor], [man-ethernet] |

Facts about this command:

- The list has no property for an alarm threshold, a warning threshold or an alarm flag; the DDM values are live values only ([cli-eth-monitor]).
- `sfp-rx-power` and `sfp-tx-power` are typed as scalar `num`, not `multi`, and no per-lane property exists in the list ([cli-eth-monitor]).
- "Modules with bad EEPROM checksum do not output any EEPROM information to the Ethernet monitor, which will also mean that the SFP DDM monitor does not work for such modules" ([man-ethernet]).
- The documented example prints dBm with up to three decimals and prints temperature and bias current as integers ([man-ethernet]).
- Each QSFP+, QSFP28 or QSFP56 port is split into four sub-interfaces (eight for QSFP56-DD), named like `qsfp28-1-1`, and "configuration and monitoring for these sub-interfaces may vary" by transceiver type ([man-wired-compat]).
- The S+RJ10 copper module in revision "/r2" has "DDM monitoring (Supply Voltage, Module temperature)", so it has no optical power values ([man-wired-compat]).

Release history found in the changelogs:

| release | change | source URL |
| --- | --- | --- |
| 7.3 | "sfp - hide empty monitor values in console" | [cl-7.3] |
| 7.10 | "sfp - report EEPROM data even if "auto-init-failed" has occurred" | [cl-7.10] |
| 7.11 | "sfp - fixed incorrect optical SFP temperature readings (introduced in v7.10)" | [cl-7.11] |
| 7.12 | "ethernet - added "supported" and "sfp-supported" values for "monitor" command" | [cl-7.12] |
| 7.12 | "sfp - fixed missing "rx-power" monitor with certain modules (introduced in v7.10)" | [cl-7.12] |
| 7.12 | "qsfp - fixed incorrect QSFP temperature readings in negative temperature" | [cl-7.12] |
| 7.12 | "ethernet - changed "advertise" and "speed" arguments, and removed "half-duplex" setting"; "sfp - convert configuration to support new link modes" | [cl-7.12] |
| 7.15 | "sfp - improved "sfp-tx-power" value monitoring in certain cases"; "sfp - added "sfp-ignore-rx-los" setting"; "sfp - ignore SFP RX LOS signal for modules with bad EEPROM" | [cl-7.15] |
| 7.19 | "sfp - added sfp-encoding data output from EEPROM" | [cl-7.19] |
| 7.21 | "sfp - expose sfp-cmis-module-state to monitor"; "sfp - fixed "sfp-tx-fault" state indication for CRS520-4XS-16XQ" | [cl-7.21] |
| 7.24 | "snmp - added missing SFP OIDs to MIKROTIK-MIB" | [cl-7.24] |
| 7.25 | "winbox - fix SFP optical power values of 0.0 dBm not being shown" | [cl-7.25] |

These entries show that a release can change how a DDM reading is computed or whether it appears (7.10 to 7.12 and 7.15) ([cl-7.11], [cl-7.12], [cl-7.15]).

Pages that disagree with each other:

- The Ethernet page lists `default-cable-settings`, `sfp-link-length-9um` and `sfp-link-length-copper`, and only three `status` values; the CLI Reference lists `default-cable-setting`, `sfp-link-length-sm`, `sfp-link-length-cable-assembly`, `sfp-link-length-copper-active-om4` and five `status` values ([man-ethernet], [cli-eth-monitor]).
- The frozen Ethernet page spells the property `sfp-rx-lose` in its table while its own example prints `sfp-rx-loss` ([frozen-ethernet]).

## 2. `/system/health`

On non-x86 boards the menu is a list of rows, one per sensor, with the columns `NAME`, `VALUE`, `TYPE` ([man-health], [cli-health]).
"Devices without hardware sensors show no readings. On x86 and CHR installations the menu has only the state and state-after-reboot settings, and boards without sensors, for example the hAP ax², print nothing" ([man-health]).
"All readings are approximate. Their purpose is to inform users about possible or upcoming failures" ([man-health]).

Row fields:

| property | meaning | unit/format | stable across a reboot? | source URL |
| --- | --- | --- | --- | --- |
| `name` | Name of the reading | string | same | [cli-health] |
| `value` | The reading | number, or a state from `ok`, `fail`, `not-present`, `idle`, `no-input`, or a string | varies | [cli-health] |
| `type` | Unit of the reading | enum: `C`, `RPM`, `V`, `A`, `W`, or empty | same | [cli-health], [man-health] |

Reading names the documentation lists (which ones exist depends on the board):

| property | meaning | unit/format | stable across a reboot? | source URL |
| --- | --- | --- | --- | --- |
| `voltage`, `psuN-voltage`, `psuN-input-voltage`, `jack-voltage`, `2pin-voltage`, `poe-in-voltage`, `poe-outN-voltage` | Supply voltages per input or output | V | varies | [man-health] |
| `psuN-current` | Power supply N current | A | varies | [man-health] |
| `power-consumption`, `poe-out-consumption`, `psuN-power` | Power drawn by the device, by PoE-out, by PSU N | W | varies | [man-health] |
| `temperature`, `cpu-temperature`, `board-temperatureN`, `phy-temperature`, `switch-temperature`, `pcie-switch-temperature`, `psuN-temperature` | Temperature per sensor | C | varies | [man-health] |
| `sfp-temperature` | SFP module temperature; "shows only when an SFP module is installed" | C | varies | [man-health] |
| `fan-state` | Fan state | `ok` or `fail` | same | [man-health] |
| `fanN-speed`, `psuN-fan-speed` | Fan speed | RPM | varies | [man-health] |
| `psuN-state` | Power supply N state | `ok`, `fail`, `not-present`, `idle`, `no-input`; "A value of fail or no-input indicates a problem" | same | [man-health] |

Facts about this menu:

- "Scripts see the same values as the CLI shows", for example `54` for 54 C; SNMP uses deci-units for temperature, voltage and power ([man-health]).
- The frozen Health page said scripts and the API see deci-volts and temperature times ten, which the current page contradicts ([frozen-health], [man-health]).
- "A fan speed reading of 0 RPM when the device has a high temperature can mean the fan has stopped or failed" ([man-health]).
- The same readings are available as JSON at `/rest/system/health` ([man-health]).
- The x86 form of the menu has `state`, `state-after-reboot` and fixed names such as `cpu-temp` and `board-temp` instead of rows ([cli-health]).
- Reading names changed between releases: 7.5 renamed `cpu-temperature` to `switch-temperature` on several CRS3xx/CRS5xx models ([cl-7.5]); 7.12 removed the `temperature` entry on boards where it equalled `sfp-temperature` ([cl-7.12]); 7.13 adds and removes invalid sensors such as `sfp-temperature` dynamically ([cl-7.13]); 7.17 changed the PSU state `no-ac` to `no-input` ([cl-7.17]).
- 7.15 added a log entry for fan state changes on CRS3xx, CRS5xx, CCR2xxx, CCR1016r2 and CCR1036r2 ([cl-7.15]).
- Unverified, forum user on 7.1rc6: `print as-value` returned rows like `.id=*1c22;name=psu2-voltage;type=V;value=52.3` and `name=psu1-state;type=;value=ok`, and a CHR returned `state=disabled;state-after-reboot=enabled` ([forum-153394]).

## 3. `/system/resource/print` and `/system/routerboard/print`

`/system/resource`:

| property | meaning | unit/format | stable across a reboot? | source URL |
| --- | --- | --- | --- | --- |
| `uptime` | "Time interval passed since boot-up" | time | resets (documented) | [cli-resource] |
| `version` | Installed RouterOS version | string; example `7.26beta1` | same until an upgrade changes it | [cli-resource], [man-resource] |
| `build-time` | Build time of the installed version | string; example `2026-10-01 13:29:47` | same until an upgrade changes it | [cli-resource], [man-resource] |
| `minimum-version` | Lowest RouterOS version the board allows downgrading to; named `factory-software` before 7.24 | string; example `7.0.9` | same | [cli-resource], [cl-7.24], [man-downgrade] |
| `free-memory`, `total-memory` | Unused and installed RAM | num; printed as `678.7MiB` | varies / same | [cli-resource], [man-resource] |
| `cpu`, `cpu-count`, `architecture-name`, `board-name`, `platform` | CPU model, CPU count, architecture, board model name, platform | string / num | same | [cli-resource] |
| `cpu-frequency` | Current CPU frequency | num; printed as `864MHz` | varies | [cli-resource], [man-resource] |
| `cpu-load` | Percentage of used CPU, all CPUs combined | num; percent | varies | [cli-resource] |
| `free-hdd-space`, `total-hdd-space` | Free and total space on disk or NAND | num | varies / same | [cli-resource] |
| `write-sect-since-reboot` | Sector writes "since the router was last rebooted" | num | resets (documented) | [cli-resource] |
| `write-sect-total` | Sector writes in total | num | grows | [cli-resource] |
| `bad-blocks` | "Percentage of bad blocks on the NAND" | num; printed as `0%` | same | [cli-resource], [man-resource] |

`/system/routerboard` (not present on x86; "RouterBOOT is not used on x86 computers and Cloud Hosted Router") ([cli-routerboard], [man-routerboot]):

| property | meaning | unit/format | stable across a reboot? | source URL |
| --- | --- | --- | --- | --- |
| `routerboard` | Whether the device is a RouterBOARD | bool | same | [cli-routerboard] |
| `board-name`, `model`, `revision`, `serial-number` | Product name, model number, revision, serial number | string | same | [cli-routerboard] |
| `firmware-type` | Type of bootloader firmware | string | same | [cli-routerboard] |
| `minimum-firmware` | "The firmware version installed at the factory"; named `factory-firmware` before 7.24 | string | same | [cli-routerboard], [cl-7.24] |
| `current-firmware` | RouterBOOT version in use; "should not be confused with the RouterOS operating system version" | string | same until `/system/routerboard/upgrade` plus a reboot | [cli-routerboard], [man-routerboard] |
| `upgrade-firmware` | Newest RouterBOOT file found on the device; "RouterOS upgrades may include a new RouterBOOT version file, but it must be applied manually" | string | changes when a RouterOS upgrade ships a newer RouterBOOT | [cli-routerboard] |

"If upgrade-firmware shows a higher version than current-firmware, a newer version is ready to be applied", and after the bootloader upgrade and reboot MikroTik says to "verify that current-firmware matches upgrade-firmware" ([man-routerboard]).
The frozen page describes the `auto-upgrade` setting as applying the latest firmware "after an additional reboot" ([frozen-routerboard]).

## 4. `/system/check-installation`, `/system/package/print`, `/system/device-mode/print`

`/system/check-installation` exists in RouterOS 7: it "ensures the integrity of the RouterOS system by verifying the readability and correct placement of files. Its primary purpose is to confirm the health and status of your NAND/Flash storage" ([cli-check-installation]).

| property | meaning | unit/format | stable across a reboot? | source URL |
| --- | --- | --- | --- | --- |
| `status` (check-installation) | Result of the check; the page gives no description and no value list | string | same | [cli-check-installation] |
| `name` (package) | Package name | string | same | [cli-package] |
| `version` (package) | Package version | string | same until an upgrade changes it | [cli-package] |
| `build-time` (package) | When the package was built | date | same until an upgrade changes it | [cli-package] |
| `scheduled` (package) | Action scheduled for the next reboot | enum: empty, `scheduled for uninstall`, `scheduled for disable`, `scheduled for enable`, ``Use `apply-changes` to proceed with install`` | resets (the action runs at reboot) | [cli-package] |
| `bundle` (package) | Bundle the package belongs to | enum | same | [cli-package] |
| `size` (package) | Package size | num; bytes | same until an upgrade changes it | [cli-package] |
| flags `X`, `A` (package) | `X` disabled or not installed yet; `A` available on the download server but not installed | flags | same | [cli-package] |
| `mode` (device-mode) | Current device mode | enum: `advanced`, `basic`, `home`, `rose` | same | [cli-device-mode] |
| `allowed-versions` (device-mode) | Versions considered secure; "An upgrade to a release that ships a newer list updates it; a downgrade does not" | string; example `7.13+,6.49.8+` | can change across an upgrade (documented) | [cli-device-mode] |
| `flagged` (device-mode) | Startup configuration analysis found signs of unauthorized access and disabled the suspicious configuration | bool | can change at boot (documented: the analysis runs at startup) | [cli-device-mode], [man-device-mode] |
| `flagging-enabled` (device-mode) | Whether that analysis runs at startup | bool | same | [cli-device-mode] |
| `scheduler`, `socks`, `fetch`, `pptp`, `l2tp`, `bandwidth-test`, `traffic-gen`, `sniffer`, `ipsec`, `romon`, `proxy`, `hotspot`, `smb`, `email`, `zerotier`, `container`, `install-any-version`, `partitions`, `routerboard` (device-mode) | Whether the named feature is allowed | bool | same, except across the 7.17 change below | [cli-device-mode] |
| `attempt-count` (device-mode) | Unsuccessful device-mode update attempts since the last reset | num | not documented | [cli-device-mode] |

Facts:

- The 7.17 upgrade renames mode `enterprise` to `advanced` and disables `traffic-gen`, `partition`, `routerboard` and `install-any-version` ([cl-7.17]).
- The value strings of `status` are not documented. Unverified forum posts show `status: installation is ok` ([forum-272851-97]) and `damaged system package: bad file /flash/boot/kernel` ([forum-85339]).
- Unverified: a forum user's script calls `/sys check-installation as-value` ([forum-117288-127]).

## 5. `/interface/ethernet/print stats`

"The list of statistics can differ between RouterBoard devices due to different Ethernet drivers", and the manual lists "all available counters across all RouterBoard devices" ([man-ethernet]).
The CLI Reference types every counter as `multi { counter: num }` ([cli-ethernet]).
The console prints one column per interface with digits grouped by spaces, for example `182 334 805 898` ([man-ethernet]).

Error and quality counters:

| property | meaning | unit/format | stable across a reboot? | source URL |
| --- | --- | --- | --- | --- |
| `rx-fcs-error` | Received frames with incorrect checksum | count | not documented | [man-ethernet], [cli-ethernet] |
| `rx-align-error` | Received align error events (bits not aligned on octet boundaries) | count | not documented | [man-ethernet] |
| `rx-fragment` | Received fragmented frames (not IP fragmentation) | count | not documented | [man-ethernet] |
| `rx-too-short`, `rx-too-long` | Received frames shorter than 64 bytes / larger than the supported maximum | count | not documented | [man-ethernet] |
| `rx-jabber` | Received packets transmitted longer than the maximum packet length | count | not documented | [man-ethernet] |
| `rx-length-error`, `rx-code-error`, `rx-carrier-error` | Received frames with length, code or carrier sense error | count | not documented | [man-ethernet] |
| `rx-overflow` | Received frames lost because device resources were insufficient | count | not documented | [man-ethernet] |
| `rx-error-events` | Received frames with the active error event | count | not documented | [man-ethernet] |
| `rx-unknown-op` | Received frames with unknown Ethernet protocol | count | not documented | [man-ethernet] |
| `rx-ip-header-checksum-error`, `rx-tcp-checksum-error`, `rx-udp-checksum-error` | Received frames with IP header, TCP or UDP checksum error | count | not documented | [man-ethernet] |
| `rx-drop` | Not described (name only in the CLI Reference) | count | not documented | [cli-ethernet] |
| `rx-pause`, `tx-pause`, `tx-pause-honored` | Pause frames received, transmitted, honoured | count | not documented | [man-ethernet], [cli-ethernet] |
| `tx-fcs-error` | Transmitted frames with incorrect checksum | count | not documented | [man-ethernet] |
| `tx-drop` | Transmitted frames dropped because the output queue was full | count | not documented | [man-ethernet] |
| `tx-underrun` | Underrun frames (device resources insufficient to transmit) | count | not documented | [man-ethernet] |
| `tx-collision`, `tx-excessive-collision`, `tx-multiple-collision`, `tx-single-collision`, `tx-late-collision`, `tx-total-collision`, `tx-deferred`, `tx-excessive-deferred`, `tx-carrier-sense-error` | Collision and deferral counters | count | not documented | [man-ethernet], [cli-ethernet] |
| `tx-too-short`, `tx-too-long`, `tx-fragment` | Transmitted frames shorter than 64 bytes, larger than the maximum packet size, fragmented | count | not documented | [man-ethernet] |
| `tx-jabber` | Not described (name only in the CLI Reference) | count | not documented | [cli-ethernet] |
| `rs-fec-codewords`, `rs-fec-corrected`, `rs-fec-uncorrected`, `rs-fec-symbol-error` | RS-FEC codeword counters; apply only with `fec91` | count | not documented | [man-ethernet], [cli-ethernet] |
| `fc-fec-rx-block`, `fc-fec-block-corrected`, `fc-fec-block-uncorrected` | FC-FEC block counters; apply only with `fec74` | count | not documented | [man-ethernet], [cli-ethernet] |
| `tx-drop-packet`, `tx-drop-byte`, `tx-drop-queue0..7-packet`, `tx-drop-queue0..7-byte`, `tx-queue-custom0/1-drop-packet`, `tx-queue-custom0/1-drop-byte`, `policy-drop-packet`, `custom-drop-packet` | Switch-chip drop counters | count | not documented | [cli-ethernet], [cl-7.20] |

Traffic counters in the same list: `driver-rx-byte`, `driver-rx-packet`, `driver-tx-byte`, `driver-tx-packet` (bytes and packets on the device CPU), `rx-bytes`, `rx-packet`, `tx-bytes`, `tx-packet`, `rx-broadcast`, `rx-multicast`, `rx-unicast`, `tx-broadcast`, `tx-multicast`, `tx-unicast`, `rx-control`, `tx-control`, size buckets `rx-64` to `rx-1519-max`, `tx-64` to `tx-1519-max` and `tx-rx-64` to `tx-rx-1519-max`, `tx-queue0..7-packet`, `tx-queue0..7-byte`, `current-learned`, `not-learned` ([cli-ethernet], [man-ethernet]).

Generic `/interface` properties that complement them:

| property | meaning | unit/format | stable across a reboot? | source URL |
| --- | --- | --- | --- | --- |
| `link-downs` | "How many times the link has gone down"; "counts only the physical link drops" | num | not documented | [cli-interface], [man-if-stats] |
| `last-link-down-time`, `last-link-up-time` | Time the link last went down / came up | date; example `2026-10-09 12:41:25` | not documented | [cli-interface], [man-if-stats] |
| `rx-error`, `tx-error`, `rx-drop`, `tx-drop` | "count the problems seen by the driver" | num | not documented | [cli-interface], [man-if-stats] |
| `tx-queue-drop` | Packets dropped by the interface queue | num | not documented | [cli-interface], [man-if-stats] |

Facts:

- No page read states whether these counters restart at zero after a reboot ([man-ethernet], [cli-ethernet], [man-if-stats]).
- Counters can be cleared by hand with `/interface/ethernet/reset-counters` and `/interface/reset-counters` ([cli-eth-reset], [cli-interface-reset]).
- The counter set changed between releases: 7.20 reworked the counters for 98DXxxxx, 98PX1012 and CRS1xx/2xx switches and added the `tx-drop-*` and `tx-queueX-byte` counters ([cl-7.20]); 7.16 fixed a 32-bit counter overflow on CRS354 ([cl-7.16]); 7.26beta3 lists "system - fix interface statistics for third-party monitoring tools" ([cl-7.26beta3]).
- "Most of the Ethernet statistics can be remotely monitored using SNMP and MIKROTIK-MIB" ([man-ethernet]).

## 6. `/interface/ethernet/poe/monitor`

The command exists only on boards with PoE (`Syscap: poe or poe-in`) ([cli-poe-monitor]).
"All ports can be monitored with /interface/ethernet/poe/monitor [find]" ([man-poe-out]).

| property | meaning | unit/format | stable across a reboot? | source URL |
| --- | --- | --- | --- | --- |
| `name` | Interface name | string | same | [cli-poe-monitor] |
| `port-type` | Port PoE role | enum: `poe-out`, `poe-in`, `poe-in/poe-out` | same | [cli-poe-monitor] |
| `poe-out` | Configured PoE-out mode | enum: `off`, `auto-on`, `forced-on`, `forced-on-a`, `forced-on-bt` | same | [cli-poe-monitor] |
| `poe-voltage` | PoE-out voltage selection | enum: `auto`, `low`, `high` | same | [cli-poe-monitor] |
| `poe-out-status` | Current PoE-out status on the port | enum: `disabled`, `waiting-for-load`, `powered-on`, `overload`, `short-circuit`, `voltage-too-low`, `current-too-low`, `power-cycle`, `voltage-too-high`, `controller-error`, `controller-upgrade`, `voltage-on-poe-in`, `no-valid-PSU`, `controller-init`, `low-voltage-too-low`, `lldp-power-off`, `low-voltage-pd-detected` | same | [cli-poe-monitor], [man-poe-out] |
| `poe-out-voltage` | Output voltage | num; printed as `54.2V` | varies | [cli-poe-monitor], [man-poe-out] |
| `poe-out-current` | Output current | num; printed as `449mA` | varies | [cli-poe-monitor], [man-poe-out] |
| `poe-out-power` | Output power | num; printed as `24.3W` | varies | [cli-poe-monitor], [man-poe-out] |
| `poe-out-power-pair` | Pairs on which power is delivered: `a` 1,2 and 3,6; `b` 4,5 and 7,8; `bt` all four pairs | enum: `b`, `a`, `bt` | same | [cli-poe-monitor], [man-poe-out] |
| `power-cycle-host-alive` | Whether the monitored host is reachable (only with power-cycle-ping enabled) | bool | varies | [cli-poe-monitor], [man-poe-out] |
| `power-cycle-after` | Time after which the port will be power-cycled (only with power-cycle-ping enabled) | time | varies | [cli-poe-monitor], [man-poe-out] |

The PoE-out page writes one status as `power_reset` where the CLI Reference enum says `power-cycle` ([man-poe-out], [cli-poe-monitor]).
SNMP carries the same values at `1.3.6.1.4.1.14988.1.1.15.1.1`: `.3` status, `.4` voltage in dV, `.5` current in mA, `.6` power in dW ([man-poe-out]).

## 7. Hardware offload: bridge ports and L3

Bridge ports (`/interface/bridge/port`):

| property | meaning | unit/format | stable across a reboot? | source URL |
| --- | --- | --- | --- | --- |
| `hw` | Setting that allows hardware offloading on the port; default `yes`; "Some bridge and port settings disable offloading automatically, see the H flag in print" | bool (configuration) | same | [cli-bridge-port] |
| `hw-offload` | "Whether the port is currently offloaded to the switch chip" | bool (read-only) | same | [cli-bridge-port] |
| flag `H` | `hw-offload`; "The H flag indicates that hardware offloading is active" | flag in `print` | same | [cli-bridge-port], [man-bridging] |
| `hw-offload-group` | "Switch chip that offloads the port, for example switch1" | enum | same | [cli-bridge-port], [cli-bridge-port-monitor] |
| `status` | Current port state | enum: `inactive`, `in-bridge`, `disabled` | same | [cli-bridge-port] |
| `role` | Port role assigned by (R/M)STP | enum: `disabled-port`, `root-port`, `designated-port`, `alternate-port`, `backup-port` | same once STP has converged | [cli-bridge-port] |
| `forwarding`, `learning` | Whether the port forwards / can learn MAC addresses | bool | same once STP has converged | [cli-bridge-port] |
| flags `X`, `I`, `D`, `Y` | disabled, inactive, dynamic, managed | flags | same | [cli-bridge-port] |

The manual says to "Verify that hardware offloading is active by checking the H flag in the bridge port table" ([man-bridging]).
CRS1xx/2xx switches support several hardware-offloaded bridges per switch chip; all other devices support only one ([man-bridging]).

L3 hardware offloading (the `l3-hw-offloading` setting has `syscap=crs_prestera`; the L3HW page lists CRS3xx, CRS5xx, CCR2xxx and CRS8xx switch chips) ([cli-switch], [man-l3hw]):

| property | meaning | unit/format | stable across a reboot? | source URL |
| --- | --- | --- | --- | --- |
| `l3-hw-offloading` on `/interface/ethernet/switch` | Layer 3 hardware offloading for the switch chip | bool (configuration) | same, but see `autorestart` below | [cli-switch], [man-l3hw] |
| `l3-hw-offloading` on `/interface/ethernet/switch/port` | Hardware routing via this port | bool (configuration) | same | [cli-switch-port], [man-l3hw] |
| `l3-hw-offloading` on `/interface/vlan` | Per-VLAN offloading; an offloaded VLAN interface "receives the H flag" | bool (configuration) plus flag | same | [man-l3hw] |
| `state` in `/interface/ethernet/switch/l3hw-settings/monitor` | "Current state of the L3HW driver" | enum: `ok`, `stopping`, `starting`, `fib-failure`, `net-failure`, `switch-failure`, `fasttrack-failure`, `out-of-memory` | same (`ok`) | [cli-l3hw-monitor] |
| `ipv4-routes-total`, `ipv4-routes-hw`, `ipv4-routes-cpu` | IPv4 routes handled by the switch driver, offloaded, redirected to the CPU | num | varies with the routing table | [cli-l3hw-monitor] |
| `ipv4-shortest-hw-prefix` | Shortest offloaded prefix when the table does not fit (partial offloading) | num | varies | [cli-l3hw-monitor] |
| `ipv4-hosts` | Offloaded IPv4 hosts (/32 routes) | num | varies | [cli-l3hw-monitor] |
| `ipv6-routes-total`, `ipv6-routes-hw`, `ipv6-routes-cpu`, `ipv6-shortest-hw-prefix`, `ipv6-hosts` | IPv6 equivalents; hw and cpu counts shown only with `ipv6-hw=yes` | num | varies | [cli-l3hw-monitor] |
| `route-queue-size` | Routes waiting for the switch driver; "Under normal working conditions, this field is 0" | num | varies | [cli-l3hw-monitor] |
| `nexthop-cap`, `nexthop-usage` | Hardware nexthop entries available / in use | num | same / varies | [cli-l3hw-monitor] |
| `fasttrack-ipv4-conns`, `fasttrack-hw-min-speed` | Offloaded FastTrack connections; minimum speed of an offloaded connection | num | varies | [cli-l3hw-monitor] |
| `vxlan-mtu-packet-drop` | VXLAN packets dropped for exceeding the MTU | num | not documented | [cli-l3hw-monitor] |
| `hw-supports-fasttrack` in `l3hw-settings` | Whether the switch chip supports FastTrack offloading | bool | same | [cli-l3hw-settings] |

Facts:

- With `autorestart` off, a driver failure disables `l3-hw-offloading` "and the error code is displayed in the monitor" ([cli-l3hw-settings]).
- On `/ip/route` the "H-flag does not indicate that the route is actually HW offloaded; it indicates only that the route can be selected to be HW offloaded" ([man-l3hw]).
- The frozen page dates `l3hw-settings` to 7.6, its `monitor` to 7.10 and per-VLAN `l3-hw-offloading` to 7.21 ([frozen-l3hw]).
- A second command, `/interface/ethernet/switch/l3hw-settings/advanced/monitor`, appears in the L3HW page examples ([man-l3hw]); its reference page was fetched but not read ([cli-l3hw-advanced-monitor]).

## 8. `/ip/neighbor/print detail`

| property | meaning | unit/format | stable across a reboot? | source URL |
| --- | --- | --- | --- | --- |
| `interface` | Local interface the neighbour is seen on; "Shows both the master interface and the actual slave interface" | multi (interface names) | same | [cli-neighbor] |
| `address`, `address4`, `address6` | Highest IP address, IPv4 address, IPv6 address of the neighbour | IP address | same | [cli-neighbor] |
| `mac-address` | MAC address of the remote device | macAddr | same | [cli-neighbor] |
| `identity` | System identity of the neighbour | string | same | [cli-neighbor] |
| `platform` | Platform name, for example `MikroTik`, `cisco` | string | same | [cli-neighbor] |
| `version` | Software version on the neighbour | string | same unless the neighbour is upgraded | [cli-neighbor] |
| `board` | RouterBoard model (RouterOS neighbours only) | string | same | [cli-neighbor] |
| `software-id` | RouterOS software ID (RouterOS neighbours only) | string | same | [cli-neighbor] |
| `interface-name` | Interface name on the neighbour | string | same | [cli-neighbor] |
| `system-description` | LLDP system description | string | same | [cli-neighbor] |
| `system-caps`, `system-caps-enabled` | LLDP capabilities and enabled capabilities | set of: `other`, `repeater`, `bridge`, `wlan-ap`, `router`, `telephone`, `docsis-cable-device`, `station-only` | same | [cli-neighbor] |
| `discovered-by` | Protocols that found the neighbour; "listed only while the neighbor still announces itself over it" | set of: `cdp`, `lldp`, `mndp` | same once all announcements have arrived | [cli-neighbor] |
| `ipv6` | Whether the neighbour has IPv6 enabled | bool | same | [cli-neighbor] |
| `unpack` | IP packing setting the neighbour announces | enum: `none`, `simple`, `uncompress-headers`, `uncompress-all` | same | [cli-neighbor] |
| `running` | Features running on the neighbour, from the MNDP announcement | multi | same | [cli-neighbor] |
| `age` | "Time interval since the last discovery packet was received" | time | varies | [cli-neighbor] |
| `uptime` | Uptime of the remote device (RouterOS neighbours only) | time | varies | [cli-neighbor] |

Facts:

- The list is rebuilt from announcements: "A device announces its presence every 30 seconds (the default discover-interval); when announcements stop, the entry is dropped after it ages out" ([man-neighbor]).
- CDP and LLDP announcements carry a TTL of `(discover-interval * 4) + 1` ([man-neighbor]).
- `dying-gasp` sends a discovery packet with TTL 0 "before a graceful reboot, shutdown or upgrade so neighbors remove the entry immediately" ([man-neighbor]).
- A read-only `/ip/neighbor/lldp` menu shows only LLDP-discovered entries with LLDP-named fields ([man-neighbor]).

## 9. `/log/print`

| property | meaning | unit/format | stable across a reboot? | source URL |
| --- | --- | --- | --- | --- |
| `time` | Date and time the entry was added | date | resets with the memory buffer (documented) | [cli-log], [man-log] |
| `topics` | Topics of the entry, for example `system,info,account` | multi | resets with the memory buffer (documented) | [cli-log] |
| `message` | Text of the entry | string | resets with the memory buffer (documented) | [cli-log] |
| `buffer` | Buffer the entry belongs to: `memory`, or the name of another memory or disk action | enum | same | [cli-log] |
| `extra-info` | Extra key=value fields some messages carry | string | resets with the memory buffer (documented) | [cli-log] |

Whether the log survives a reboot:

- "The default configuration has four rules": `info`, `error` and `warning` go to the `memory` action and `critical` goes to `echo` ([man-log]).
- "The memory action keeps the newest 1000 entries, and they are lost when the router reboots. Debug messages are not logged by default. To keep the log across reboots, log to a disk or to a syslog server" ([man-log]).
- The page's troubleshooting table says "The log is empty after a reboot" because "Memory actions do not survive a reboot" ([man-log]).
- A disk action writes `log.0.txt` and `log.1.txt` with 1000 lines per file by default, and "After a reboot, the entries of the current file show again under buffer=disk" ([man-log]).

Topics relevant after a boot, with the manual's description:

| property | meaning | unit/format | stable across a reboot? | source URL |
| --- | --- | --- | --- | --- |
| topic `critical` | "Events that need attention, such as login failures, reboots by the watchdog and clock corrections" | topic | n/a | [man-log] |
| topic `error` | "Errors." | topic | n/a | [man-log] |
| topic `warning` | "Warnings." | topic | n/a | [man-log] |
| topic `info` | "Informational entries, such as logins, configuration changes and link state changes" | topic | n/a | [man-log] |
| topic `system` | "System messages, for example reboots and configuration changes"; install results are logged as `system,info installed system-7.25.1` | topic | n/a | [man-log], [man-upgrade] |
| topic `interface` | "Interfaces, for example link up and link down"; example `interface,info ether1 link down` | topic | n/a | [man-log] |
| topic `health` | "Health monitoring (voltage, temperature, fans)" | topic | n/a | [man-log] |
| topic `watchdog` | "The watchdog." | topic | n/a | [man-log] |
| topic `poe-out` | "PoE output." | topic | n/a | [man-log] |
| topic `update` | "Package updates." | topic | n/a | [man-log] |
| topics `bridge`, `stp`, `route`, `disk` | Bridges, spanning tree, routing, disks | topic | n/a | [man-log] |

The full topic list the router accepts is on the logging reference page ([cli-logging]).

## 10. `:serialize to=json` and `json.no-string-conversion`

| property | meaning | unit/format | stable across a reboot? | source URL |
| --- | --- | --- | --- | --- |
| `:serialize`, `:deserialize` | Added in 7.13 (2023-Dec-14): "console - added ":serialize" and ":deserialize" commands for converting values to/from JSON" | console commands | n/a | [cl-7.13] |
| `options=json.no-string-conversion` | Added in 7.17 (2025-Jan-16): "console - added json.no-string-conversion to :serialize" | option | n/a | [cl-7.17] |
| `json.no-string-conversion` | "prevents implicit conversions from console string type to json number type"; the manual's example gives `{"number":1234,"string":1234.000000}` without the option and `{"number":1234,"string":"1234"}` with it | option | n/a | [man-scripting] |
| `json.pretty` | "makes the JSON output more visually appealing"; no changelog entry was found for it | option | n/a | [man-scripting] |
| `as-value` on `print` | "Print output as an array of parameters and its values" | print parameter | n/a | [man-scripting], [cli-intro] |
| `as-value` console output | 7.10: "console - disable output when using "as-value" parameter" | behaviour | n/a | [cl-7.10] |
| DSV support, `dsv.remap`, `file-name` | 7.16 added DSV; 7.18 added `dsv.remap` "to unpack array of maps from print as-value" and a `file-name` parameter | options | n/a | [cl-7.16], [cl-7.18] |

`monitor ... once as-value` with several items:

- Not documented: no page read describes `as-value` on `monitor`, nor the shape of a reply for several items.
- The scripting tips page states the opposite for `monitor`: "there is no as-value and no get, but there is do", with the example `monitor-traffic ether1 once do={…}` ([man-script-tips]). This repository's saved CHR reply shows `once as-value` returning keys, so that sentence does not match observed behaviour on CHR (local observation, not a web source).
- The nearest documented statements are for the REST API: "monitor commands take once and return a single sample", with a request for `"interface":"ether1,ether2"` returning a list of two objects, and "A command that returns records (print, ping, monitor-traffic) returns a list of objects, one per record" ([man-rest]).
- In REST replies "every value inside it is a string, also numbers and booleans", unless the request sets `.json` ([man-rest]).

## 11. MikroTik guidance on what to verify after an upgrade

| property | meaning | unit/format | stable across a reboot? | source URL |
| --- | --- | --- | --- | --- |
| `/system/package/print` | "After the reboot, check the installed packages and the log" | package list | n/a | [man-upgrade] |
| `/log/print where message~"install"` | The log shows what was installed, for example `system,info installed system-7.25.1`, and why a package was not, for example `omitting package system-<version>: newer package … is already installed` | log lines | n/a | [man-upgrade], [man-packages] |
| `/log/print where topics~"error\|critical"` | "Check that every package you need is installed, and read the log for errors" (v6 to v7 page) | log lines | n/a | [man-v7] |
| `/system/resource/print` `version` | "After the reboot, check the installed version" | string | n/a | [man-upgrade], [man-downgrade] |
| `/system/routerboard/upgrade` then reboot | "On RouterBOARD devices, it is strongly recommended to upgrade the bootloader after RouterOS update" | action, then compare `current-firmware` with `upgrade-firmware` | n/a | [man-upgrade], [man-routerboard] |
| `/routing/bgp/session/print`, `/routing/ospf/neighbor/print`, `/mpls/ldp/neighbor/print` | "On a router that runs routing protocols, check the sessions, the filter rules and the routes": established BGP has the `E` flag, a full OSPF neighbour shows `state="Full"`, a working LDP session has the `O` flag | flags and `state` | n/a | [man-v7] |
| `/routing/filter/rule/print where disabled`, `/routing/route/print where filtered` | Disabled filter rules and routes a filter rejected | lists | n/a | [man-v7] |
| Backup before the upgrade | "Make a backup before an upgrade." | action | n/a | [man-upgrade] |

Facts:

- "The uploaded files are removed after the reboot" ([man-upgrade]).
- A missing extra package is logged as a missing package and the installed version is kept; the `routeros` package appears as `system` in the log ([man-packages]).
- Release-specific configuration conversions are announced as "!)" changelog entries, for example 7.12 (Ethernet `advertise`/`speed` and SFP link modes) and 7.17 (device-mode) ([cl-7.12], [cl-7.17]).
- 7.13 states that an upgrade from 7.12 or older to 7.13 or later must go through 7.12 because of the wireless package split ([cl-7.13]).
- No MikroTik page read gives a post-upgrade check for optics, health sensors, PoE or hardware offload.

## 12. Corroboration: MIKROTIK-MIB, Zabbix, LibreNMS

`mtxrOpticalTable` ("SFP and GPON information") is `1.3.6.1.4.1.14988.1.1.19.1`; the columns below are `1.3.6.1.4.1.14988.1.1.19.1.1.<n>` in the 7.25.2 MIB ([mib-7.25.2]):

| property | meaning | unit/format | stable across a reboot? | source URL |
| --- | --- | --- | --- | --- |
| `mtxrOpticalName` (.2) | Interface name | string | same | [mib-7.25.2] |
| `mtxrOpticalRxLoss` (.3), `mtxrOpticalTxFault` (.4) | Rx loss, Tx fault | BoolValue | same | [mib-7.25.2] |
| `mtxrOpticalWavelength` (.5) | Wavelength | integer divided by 100; nm | same | [mib-7.25.2] |
| `mtxrOpticalTemperature` (.6) | Module temperature | Gauge32; C | varies | [mib-7.25.2] |
| `mtxrOpticalSupplyVoltage` (.7) | Supply voltage | integer divided by 1000; V | varies | [mib-7.25.2] |
| `mtxrOpticalTxBiasCurrent` (.8) | Tx bias current | Gauge32; mA | varies | [mib-7.25.2] |
| `mtxrOpticalTxPower` (.9) | Tx optical power | Integer32 divided by 1000 (`IDiv1000`, display hint `d-3`); dBm | varies | [mib-7.25.2] |
| `mtxrOpticalRxPower` (.10) | Rx optical power | Integer32 divided by 1000; dBm | varies | [mib-7.25.2] |
| `mtxrOpticalVendorName` (.11), `mtxrOpticalVendorSerial` (.12) | Vendor name, serial | string | same | [mib-7.25.2] |
| `mtxrOpticalModulePresent` (.13), `mtxrOpticalVendorPartNumber` (.14), `mtxrOpticalType` (.15), `mtxrOpticalConnectorType` (.16), `mtxrOpticalLinkLengthCopperOM4` (.17), `mtxrOpticalSupportedRates` (.18) | Added in the 7.24 MIB; absent from the 7.17 and 7.23 MIB files | various | same | [mib-7.24], [mib-7.23], [mib-7.17], [cl-7.24] |

Facts:

- The MIB has no optical threshold, alarm or warning object, and one scalar per table row with no per-lane column ([mib-7.25.2]).
- Health over SNMP uses the dynamic gauge table at `1.3.6.1.4.1.14988.1.1.3.100` with `mtxrGaugeName`, `mtxrGaugeValue` and `mtxrGaugeUnit` (`celsius(1)`, `rpm(2)`, `dV(3)`, `dA(4)`, `dW(5)`, `status(6)`) ([man-health], [mib-7.25.2]).
- The MIB also defines `mtxrFirmwareVersion` (`.7.4`), `mtxrFirmwareUpgradeVersion` (`.7.7`), `mtxrLicVersion` (`.4.4`), the PoE table (`.15`) and per-interface statistics (`.14`) including `RxFCSError`, `RxAlignError`, `RxFragment` and `LinkDowns` ([mib-7.25.2]).
- "RouterOS prints the OID of every parameter of a page directly in the console" with `print oid` ([man-snmp]).

How monitoring tools treat MikroTik optics:

- Zabbix: the 55 official MikroTik SNMP templates on branch `release/8.0` read only the MIB subtrees `.1`, `.3`, `.4`, `.7`, `.14` and `.16`; none reads the optical subtree `.19`, so they contain no SFP Rx/Tx power item or trigger ([zabbix-mikrotik]).
- Zabbix triggers that relate to an upgrade or reboot: "Firmware has changed" (on `mtxrFirmwareVersion`), "Operating system description has changed", "Host has been restarted", "Device has been replaced" (serial number), temperature limits from the macros `{$TEMP_WARN}=50` and `{$TEMP_CRIT}=60`, and per-interface "Link down", "High error rate" and "Ethernet has changed to lower speed than it was before" ([zabbix-mikrotik]).
- The Zabbix template README lists RouterOS 7.0 as the tested version ([zabbix-mikrotik]).
- LibreNMS: creates `dbm` sensors from `mtxrOpticalTxPower` and `mtxrOpticalRxPower` with divisor 1000 and no limit keys, and state sensors for `mtxrOpticalRxLoss` and `mtxrOpticalTxFault` ([librenms-routeros]).
- LibreNMS skips rows with an empty `mtxrOpticalVendorSerial`, with the comment "RouterOS >= 7.24 lists empty SFP cages too" ([librenms-routeros]).
- LibreNMS `guessLimits()` has no rule for the sensor class `dbm`, so no Rx/Tx power limit exists unless a user sets one ([librenms-thresholds]).

## SFP optics on RouterOS

Which values exist:

- Live DDM values as named properties of `/interface/ethernet/monitor`: `sfp-rx-power` and `sfp-tx-power` in dBm, `sfp-temperature` in C, `sfp-supply-voltage` in V, `sfp-tx-bias-current` in mA, plus the booleans `sfp-rx-loss` and `sfp-tx-fault` ([cli-eth-monitor], [man-ethernet]).
- The same live values over SNMP in `mtxrOpticalTable`, with power as an integer in thousandths of a dBm ([mib-7.25.2]).
- Module identity for detecting a swapped module: `sfp-vendor-name`, `sfp-vendor-part-number`, `sfp-vendor-revision`, `sfp-vendor-serial`, `sfp-manufacturing-date`, `sfp-type`, `sfp-wavelength` ([cli-eth-monitor]).
- The raw module memory as the `eeprom` hex dump, with `eeprom-checksum` ([cli-eth-monitor], [man-ethernet]).

Units and format:

- The console prints `sfp-tx-power: -5.792dBm` and `sfp-rx-power: -5.22dBm`, so up to three decimals with trailing zeros dropped ([man-ethernet]).
- The CLI Reference types both as `num` ([cli-eth-monitor]).
- Derived: decoding bytes 0x80 to 0xFF of the documented example dump as the SFF-8472 A2h page gives 33.48 C, 3.237 V, 2.638 mA, -5.792 dBm Tx and -5.220 dBm Rx, which equals the printed properties with temperature and bias current cut to integers ([man-ethernet], [sff-8472]).

Thresholds:

- RouterOS exposes only live values as named properties: neither the CLI Reference list nor the MIB contains an alarm or warning threshold or flag ([cli-eth-monitor], [mib-7.25.2]).
- SFF-8472 stores the module's own thresholds at A2h bytes 0 to 39 (temperature, voltage, bias, Tx power, Rx power; each as high alarm, low alarm, high warning, low warning) and alarm and warning flag bits at A2h bytes 112, 113, 116 and 117 ([sff-8472]).
- Derived: the documented example dump contains those bytes. They decode to Tx power -1.0 / -11.0 / -2.0 / -10.0 dBm and Rx power +1.0 / -27.2 / 0.0 / -24.1 dBm (high alarm, low alarm, high warning, low warning), temperature 100 / -45 / 90 / -40 C, voltage 3.6 / 3.0 / 3.5 / 3.1 V, bias 60 / 0.5 / 50 / 1.0 mA, with all flag bytes zero ([man-ethernet], [sff-8472]).
- So for an SFP module the thresholds are reachable only by decoding the `eeprom` string; MikroTik does not document this use, and it rests on one documented example (derived).
- For QSFP modules SFF-8636 places thresholds on upper page 03h (bytes 128 to 223), and no source read says whether the RouterOS dump includes that page ([sff-8636]).

Multi-lane modules (QSFP+, QSFP28, QSFP-DD):

- The documentation does not describe per-lane reporting; the property type is scalar and the MIB has one value per row ([cli-eth-monitor], [mib-7.25.2]).
- SFF-8636 defines four values per quantity: Rx power for lanes 1 to 4 at page 00h bytes 34 to 41, Tx bias at 42 to 49, Tx power at 50 to 57 ([sff-8636]).
- Unverified, two forum users' outputs: a QSFP28 100G LR4 on a CRS518 and an SR4 module on RouterOS 7.11 each print a single `sfp-tx-power` and a single `sfp-rx-power` ([forum-176204-3], [forum-168851-117]).
- Derived and unverified: decoding the EEPROM bytes in those two posts gives four different lane values, and the printed value equals lane 1 only (Rx lanes 0.769, 0.666, 0.418, 0.414 dBm against a printed 0.768 dBm; Tx lanes 0.615, 1.452, 0.863, 1.119 dBm against a printed 0.614 dBm) ([forum-176204-3], [sff-8636]).
- Unverified: the CRS518 output in that post has no `sfp-rx-loss` and no `sfp-tx-fault` line ([forum-176204-3]).

What a missing DDM looks like:

- Documented: a module with a bad EEPROM checksum gives no EEPROM information and no DDM values ([man-ethernet]).
- Documented: the console hides empty monitor values since 7.3, so a missing value is expected to be an absent line, not an empty or zero one ([cl-7.3]).
- Documented: the S+RJ10 r2 copper module reports only supply voltage and temperature ([man-wired-compat]).
- Unverified, forum user: a 25G DAC (`sfp-connector-type: copper-pigtail`) prints none of `sfp-temperature`, `sfp-supply-voltage`, `sfp-tx-bias-current`, `sfp-tx-power`, `sfp-rx-power`, `sfp-wavelength` ([forum-176204-3]).
- Specification: SFF-8472 A0h byte 92 bit 6 says whether the module implements DDM at all; when set, all five monitors and the thresholds must be implemented ([sff-8472]).
- SNMP: from 7.24 the optical table also lists empty cages, per a LibreNMS code comment (secondary, unverified) ([librenms-routeros]).
- How an absent value appears in `as-value` or JSON output (missing key, empty string or zero) is not documented.

What can be judged from RouterOS alone:

- Whether a module is present, which module it is, and whether it reports loss of signal or a transmitter fault ([cli-eth-monitor]).
- The current Rx and Tx power, temperature, voltage and bias of an SFP, SFP+ or SFP28 module that implements DDM ([cli-eth-monitor], [man-ethernet]).

What cannot be judged from RouterOS alone:

- Whether a power value is inside the module's limits, without decoding the `eeprom` string, because no threshold or alarm property exists ([cli-eth-monitor], [mib-7.25.2]).
- The fibre attenuation of a link, because RouterOS reports the power at this module only; the loss is the far end's Tx power minus this end's Rx power (reasoning, no source).
- The absolute power to better than the module allows: SFF-8472 requires Tx and Rx power accuracy only "better than +/- 3 dB", temperature within 3 C, voltage within 3 %, bias within 10 % ([sff-8472]).
- Whether Rx power is average power or OMA; SFF-8472 A0h byte 92 bit 3 holds this and RouterOS has no property for it ([sff-8472], [cli-eth-monitor]).
- Tx power while the transmitter is disabled: "Data is not valid when the transmitter is disabled" ([sff-8472]).
- Lanes 2 to 4 of a QSFP module, as far as the two unverified outputs show ([forum-176204-3], [forum-168851-117]).
- A reading across a release that changed DDM handling (7.10 to 7.12, 7.15) can differ because of the release and not the fibre ([cl-7.11], [cl-7.12], [cl-7.15]).

## What needs a physical switch to confirm

- The JSON shape of `/interface/ethernet/monitor <port> once as-value` on a port with an optical module: which keys appear and in which form.
- Whether `sfp-rx-power`, `sfp-tx-power`, `sfp-temperature`, `sfp-supply-voltage` and `sfp-tx-bias-current` serialise as numbers (`-5.22`) or as strings with a unit (`"-5.22dBm"`), with and without `json.no-string-conversion`.
- Whether the `eeprom` key is present in `as-value` output, how its hex dump serialises (offset prefixes, the `*` line for repeated rows), and how many bytes and which pages it covers for SFP, QSFP28 and QSFP-DD modules.
- Whether the A2h threshold bytes decode correctly on modules other than the one documented example.
- The reply shape of `monitor` for several items (`[find]` or a comma-separated list) with `once as-value`: an array of maps, or one map with joined values.
- QSFP lanes: whether the single printed power value is lane 1, and whether the sub-interfaces `qsfpN-1-2` to `-1-4` return their own lane.
- Whether `sfp-rx-loss` and `sfp-tx-fault` appear for QSFP and CMIS modules.
- What a module without DDM, a DAC, a copper SFP and an empty cage return in `as-value` output: missing keys, empty strings or zeros.
- The `sfp-rx-power` value with no light on the receiver (from memory, unverified: a floor value near -40 dBm).
- Which `/system/health` rows the board has, their exact names, and whether `value` serialises as a number or a string.
- Whether Ethernet counters, `link-downs`, `last-link-up-time` and `last-link-down-time` start empty after a reboot, and whether the boot itself adds a link-down event.
- Which counters the board's driver prints, and the shape of `print stats` with `as-value`.
- The exact `status` strings of `/system/check-installation`, how long it runs, and whether it returns a value with `as-value`.
- Whether `hw-offload` appears as a key in `/interface/bridge/port/print detail as-value` or only as the `H` flag.
- The `l3hw-settings/monitor` reply on real hardware, its `state` after boot, and how long `starting` lasts.
- The PoE monitor reply in JSON: units as strings or numbers, and the reply for several ports.
- `upgrade-firmware` against `current-firmware` right after a RouterOS upgrade and before a bootloader upgrade.
- `/log/print as-value` in JSON: the `time` format and whether `topics` is an array or a comma-joined string.
- How long after boot the neighbour table is complete.

## Not confirmed

- No MikroTik staff statement was found on DDM thresholds, on per-lane QSFP values or on DDM accuracy; the threshold and lane findings rest on the property list, the MIB, the SFF specifications, one documented example and two user posts.
- Whether any counter resets at reboot is not documented on any page read.
- The value strings of `/system/check-installation` `status` come only from forum posts.
- `monitor ... once as-value` for one or several items is not documented, and the scripting tips page says `monitor` has no `as-value`.
- The release that introduced each `sfp-*` property is unknown apart from the changelog entries listed in section 1; `sfp-rx-power` and `sfp-tx-power` have no introduction entry in the 7.x changelogs read.
- No changelog entry was found for `json.pretty`.
- Which spelling a device prints where the pages disagree: `default-cable-setting` or `default-cable-settings`, `sfp-link-length-sm` / `-cable-assembly` / `-copper-active-om4` or `sfp-link-length-9um` / `-copper`, `power-cycle` or `power_reset`.
- The units of `sfp-dwdm-channel-spacing`, `sfp-link-length-cable-assembly` and `sfp-link-length-copper-active-om4` are not stated; one user post prints `13Ghz` and `1m` (unverified) ([forum-176204-3]).
- The legacy `wiki.mikrotik.com` pages could not be read; their URLs redirect to the frozen `help.mikrotik.com/docs` site.
- The CMIS specification for QSFP-DD was not read, so nothing here covers `QSFP-CMIS` modules beyond the two `sfp-cmis-*` property names.
- The SFF specifications were read as text extracted from the PDF downloads, not in a rendered view ([sff-8472], [sff-8636]).
- Zabbix was checked on one commit of branch `release/8.0` only, and LibreNMS on one commit of `master` only.
- The LibreNMS statement that RouterOS 7.24 and later list empty cages in the optical table is a code comment, not a MikroTik statement.
- Pages fetched but not read in full: [cli-l3hw-advanced-monitor], [cli-switch-stats], [cli-logging-action], [cli-routerboard-settings], [man-console-inspect]; and only parts of [man-l3hw], [man-bridging], [man-snmp], [man-device-mode], [man-neighbor], [man-v7] and [man-wired-compat] were read.

## Source URLs

Current manual (pages marked "Version: 7.26"):

[cli-intro]: https://manual.mikrotik.com/docs/cli-reference/
[cli-eth-monitor]: https://manual.mikrotik.com/docs/cli-reference/interface/ethernet/monitor/
[cli-ethernet]: https://manual.mikrotik.com/docs/cli-reference/interface/ethernet/
[cli-eth-reset]: https://manual.mikrotik.com/docs/cli-reference/interface/ethernet/reset-counters/
[cli-interface]: https://manual.mikrotik.com/docs/cli-reference/interface/
[cli-interface-reset]: https://manual.mikrotik.com/docs/cli-reference/interface/reset-counters/
[cli-poe-monitor]: https://manual.mikrotik.com/docs/cli-reference/interface/ethernet/poe/monitor/
[cli-bridge-port]: https://manual.mikrotik.com/docs/cli-reference/interface/bridge/port/
[cli-bridge-port-monitor]: https://manual.mikrotik.com/docs/cli-reference/interface/bridge/port/monitor/
[cli-switch]: https://manual.mikrotik.com/docs/cli-reference/interface/ethernet/switch/
[cli-switch-port]: https://manual.mikrotik.com/docs/cli-reference/interface/ethernet/switch/port/
[cli-switch-stats]: https://manual.mikrotik.com/docs/cli-reference/interface/ethernet/switch/stats/
[cli-l3hw-settings]: https://manual.mikrotik.com/docs/cli-reference/interface/ethernet/switch/l3hw-settings/
[cli-l3hw-monitor]: https://manual.mikrotik.com/docs/cli-reference/interface/ethernet/switch/l3hw-settings/monitor/
[cli-l3hw-advanced-monitor]: https://manual.mikrotik.com/docs/cli-reference/interface/ethernet/switch/l3hw-settings/advanced/monitor/
[cli-neighbor]: https://manual.mikrotik.com/docs/cli-reference/ip/neighbor/
[cli-log]: https://manual.mikrotik.com/docs/cli-reference/log/
[cli-logging]: https://manual.mikrotik.com/docs/cli-reference/system/logging/
[cli-logging-action]: https://manual.mikrotik.com/docs/cli-reference/system/logging/action/
[cli-health]: https://manual.mikrotik.com/docs/cli-reference/system/health/
[cli-resource]: https://manual.mikrotik.com/docs/cli-reference/system/resource/
[cli-routerboard]: https://manual.mikrotik.com/docs/cli-reference/system/routerboard/
[cli-routerboard-settings]: https://manual.mikrotik.com/docs/cli-reference/system/routerboard/settings/
[cli-check-installation]: https://manual.mikrotik.com/docs/cli-reference/system/check-installation/
[cli-package]: https://manual.mikrotik.com/docs/cli-reference/system/package/
[cli-device-mode]: https://manual.mikrotik.com/docs/cli-reference/system/device-mode/
[man-ethernet]: https://manual.mikrotik.com/docs/wired-connections/ethernet/
[man-wired-compat]: https://manual.mikrotik.com/docs/wired-connections/mikrotik-wired-interface-compatibility/
[man-health]: https://manual.mikrotik.com/docs/diagnostics-monitoring-and-troubleshooting/health/
[man-resource]: https://manual.mikrotik.com/docs/diagnostics-monitoring-and-troubleshooting/resource/
[man-if-stats]: https://manual.mikrotik.com/docs/diagnostics-monitoring-and-troubleshooting/interface-stats-and-monitor-traffic/
[man-log]: https://manual.mikrotik.com/docs/diagnostics-monitoring-and-troubleshooting/log/
[man-snmp]: https://manual.mikrotik.com/docs/diagnostics-monitoring-and-troubleshooting/snmp/
[man-downgrade]: https://manual.mikrotik.com/docs/diagnostics-monitoring-and-troubleshooting/downgrading-routeros/
[man-routerboard]: https://manual.mikrotik.com/docs/hardware/routerboard/
[man-poe-out]: https://manual.mikrotik.com/docs/hardware/poe-out/
[man-routerboot]: https://manual.mikrotik.com/docs/getting-started/installation-and-upgrade/routerboot/
[man-upgrade]: https://manual.mikrotik.com/docs/getting-started/installation-and-upgrade/upgrade/
[man-packages]: https://manual.mikrotik.com/docs/getting-started/installation-and-upgrade/packages/
[man-v7]: https://manual.mikrotik.com/docs/getting-started/upgrading-to-v7/
[man-bridging]: https://manual.mikrotik.com/docs/bridging-and-switching/
[man-l3hw]: https://manual.mikrotik.com/docs/bridging-and-switching/l3-hardware-offloading/
[man-neighbor]: https://manual.mikrotik.com/docs/system-information-and-utilities/neighbor-discovery/
[man-device-mode]: https://manual.mikrotik.com/docs/system-information-and-utilities/device-mode/
[man-scripting]: https://manual.mikrotik.com/docs/developer-guides/scripting/
[man-script-tips]: https://manual.mikrotik.com/docs/developer-guides/scripting/scripting-tips-and-tricks/
[man-console-inspect]: https://manual.mikrotik.com/docs/developer-guides/scripting/console-inspect/
[man-rest]: https://manual.mikrotik.com/docs/developer-guides/rest-api/

Frozen documentation site:

[frozen-root]: https://help.mikrotik.com/docs/spaces/ROS/pages/328059/RouterOS
[frozen-ethernet]: https://help.mikrotik.com/docs/spaces/ROS/pages/8323191/Ethernet
[frozen-health]: https://help.mikrotik.com/docs/spaces/ROS/pages/25690117/Health
[frozen-l3hw]: https://help.mikrotik.com/docs/spaces/ROS/pages/62390319/L3+Hardware+Offloading
[frozen-routerboard]: https://help.mikrotik.com/docs/spaces/ROS/pages/40992878/RouterBOARD

Changelogs and MIB files:

[cl-7.3]: https://download.mikrotik.com/routeros/7.3/CHANGELOG
[cl-7.5]: https://download.mikrotik.com/routeros/7.5/CHANGELOG
[cl-7.10]: https://download.mikrotik.com/routeros/7.10/CHANGELOG
[cl-7.11]: https://download.mikrotik.com/routeros/7.11/CHANGELOG
[cl-7.12]: https://download.mikrotik.com/routeros/7.12/CHANGELOG
[cl-7.13]: https://download.mikrotik.com/routeros/7.13/CHANGELOG
[cl-7.15]: https://download.mikrotik.com/routeros/7.15/CHANGELOG
[cl-7.16]: https://download.mikrotik.com/routeros/7.16/CHANGELOG
[cl-7.17]: https://download.mikrotik.com/routeros/7.17/CHANGELOG
[cl-7.18]: https://download.mikrotik.com/routeros/7.18/CHANGELOG
[cl-7.19]: https://download.mikrotik.com/routeros/7.19/CHANGELOG
[cl-7.20]: https://download.mikrotik.com/routeros/7.20/CHANGELOG
[cl-7.21]: https://download.mikrotik.com/routeros/7.21/CHANGELOG
[cl-7.24]: https://download.mikrotik.com/routeros/7.24/CHANGELOG
[cl-7.25]: https://download.mikrotik.com/routeros/7.25/CHANGELOG
[cl-7.26beta3]: https://download.mikrotik.com/routeros/7.26beta3/CHANGELOG
[mib-7.17]: https://download.mikrotik.com/routeros/7.17/mikrotik.mib
[mib-7.23]: https://download.mikrotik.com/routeros/7.23/mikrotik.mib
[mib-7.24]: https://download.mikrotik.com/routeros/7.24/mikrotik.mib
[mib-7.25.2]: https://download.mikrotik.com/routeros/7.25.2/mikrotik.mib

Specifications (SNIA SFF; index at https://www.snia.org/sff/specifications):

[sff-8472]: https://members.snia.org/document/dl/25916
[sff-8636]: https://members.snia.org/document/dl/26418

Monitoring tools (their own repositories, pinned commits):

[zabbix-mikrotik]: https://github.com/zabbix/zabbix/tree/385b22c5e1265ddc0fc927270f6166f9e1d8ba3e/templates/net/mikrotik
[librenms-routeros]: https://github.com/librenms/librenms/blob/4199d1e50e06bdf33891d9d35921adbd3aec508c/resources/definitions/os_discovery/routeros.yaml
[librenms-thresholds]: https://github.com/librenms/librenms/blob/4199d1e50e06bdf33891d9d35921adbd3aec508c/app/Models/Traits/HasThresholds.php

Forum posts by users (secondary, unverified):

[forum-176204-3]: https://forum.mikrotik.com/t/176204/3
[forum-168851-117]: https://forum.mikrotik.com/t/168851/117
[forum-153394]: https://forum.mikrotik.com/t/health-readings-with-v7/153394
[forum-272851-97]: https://forum.mikrotik.com/t/272851/97
[forum-85339]: https://forum.mikrotik.com/t/system-check-installation-result-has-bad-file/85339
[forum-117288-127]: https://forum.mikrotik.com/t/built-in-function-library/117288/127
