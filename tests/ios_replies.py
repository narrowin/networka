"""Recorded Cisco IOS XE replies shared by the IOS intent tests.

The replies are from IOL-L2 17.18.2 (X86_64BI_LINUX_L2-ADVENTERPRISEK9-M) in
the iol-probe lab, read through `intent.read` on 2026-12-11 and trimmed:
sw1 is the spanning-tree root of VLAN 10, Port-channel1 bundles the LACP
bond of a Linux host on Et0/1 and Et0/2, and Port-channel2 is the trunk to
sw2 on Et0/3 and Et1/0. Replies marked "iol-rare" are from the same image
in the iol-rare lab, whose startup configuration sets states the iol-probe
lab did not have: r1 and r2 join two unbundled trunks that allow VLANs 30 (not
created) and 40 (suspended), r3 runs no spanning tree in VLAN 10 and has a
voice VLAN and a static MAC entry in VLAN 20, r4 runs MST, and r5 runs
PVST. STP_ALTERNATE is from the campus lab, now lab/networka/tests/campus
of the cisco-ios-intent collection, in its committed intent evidence (lab
commit 81059b5). Replies marked CVD are from the same image in its cvd lab
(lab/networka/tests/cvd), read the same way
on 2026-12-11: core1 is the routed core, dist1 and dist2 the HSRP and OSPF
distribution pair, and acc1 and acc2 the access switches.
"""

from network_toolkit.platforms.cisco_iosxe.intent import (
    ETHERCHANNEL,
    LACP_INTERNAL,
    LACP_NEIGHBOR,
    OSPF_NEIGHBOR,
    OSPF_PROCESS,
    STP_SUMMARY,
    TRUNK,
    VERSION,
    interface_show,
    mac_show,
    ping_command,
    standby_show,
    stp_detail,
    switchport_show,
    vlan_show,
)

VERSION_TEXT = """\
Cisco IOS Software [IOSXE], Linux Software (X86_64BI_LINUX_L2-ADVENTERPRISEK9-M), Version 17.18.2, RELEASE SOFTWARE (fc3)
Technical Support: http://www.cisco.com/techsupport
Copyright (c) 1986-2025 by Cisco Systems, Inc.
Compiled Fri 19-Dec-25 03:28 by mcpre

ROM: Bootstrap program is Linux

sw1 uptime is 2 minutes
System image file is "unix:/iol/iol.bin"

Linux Unix (i686) processor with 530216K bytes of memory.
8 Ethernet interfaces
1024K bytes of NVRAM.

Configuration register is 0x0"""

INTERFACE_UP = """\
Ethernet0/1 is up, line protocol is up (connected)
  Hardware is Ethernet, address is aabb.cc00.0310 (bia aabb.cc00.0310)
  MTU 1500 bytes, BW 10000 Kbit/sec, DLY 1000 usec,
     reliability 255/255, txload 1/255, rxload 1/255"""
INTERFACE_ET02 = """\
Ethernet0/2 is up, line protocol is up (connected)
  Hardware is Ethernet, address is aabb.cc00.0320 (bia aabb.cc00.0320)
  MTU 1500 bytes, BW 10000 Kbit/sec, DLY 1000 usec,
     reliability 255/255, txload 1/255, rxload 1/255"""
# The host set its end of the cable down: IOL keeps the port up.
INTERFACE_NO_CARRIER = """\
Ethernet0/1 is up, line protocol is down (notconnect)
  Hardware is Ethernet, address is aabb.cc00.0310 (bia aabb.cc00.0310)"""
INTERFACE_SHUTDOWN = """\
Ethernet0/1 is administratively down, line protocol is down (disabled)
  Hardware is Ethernet, address is aabb.cc00.0310 (bia aabb.cc00.0310)"""
# An SVI from the cvd lab (dist1, Vlan10, HSRP active): no carrier line,
# its line protocol follows autostate.
INTERFACE_SVI = """\
Vlan10 is up, line protocol is up , Autostate Enabled
  Hardware is Ethernet SVI, address is aabb.cc80.0400 (bia aabb.cc80.0400)
  Description: USERS-GATEWAY
  Internet address is 10.77.10.2/24"""
# Edited from INTERFACE_SVI: the VLAN has no forwarding port.
INTERFACE_SVI_DOWN = INTERFACE_SVI.replace(
    "line protocol is up ,", "line protocol is down ,"
)
# LACP suspended the member; it keeps its carrier.
INTERFACE_SUSPENDED = """\
Ethernet0/1 is up, line protocol is down (suspended)
  Hardware is Ethernet, address is aabb.cc00.0310 (bia aabb.cc00.0310)"""

PING_VRF = """\
Type escape sequence to abort.
Sending 3, 100-byte ICMP Echos to 172.30.160.1, timeout is 2 seconds:
!!!
Success rate is 100 percent (3/3), round-trip min/avg/max = 1/1/1 ms"""
PING_PARTIAL = """\
Type escape sequence to abort.
Sending 3, 100-byte ICMP Echos to 10.0.10.1, timeout is 2 seconds:
.!!
Success rate is 66 percent (2/3), round-trip min/avg/max = 1/1/1 ms"""
PING_SOURCE = """\
Type escape sequence to abort.
Sending 3, 100-byte ICMP Echos to 10.0.10.1, timeout is 2 seconds:
Packet sent with a source address of 10.0.10.11
!!!
Success rate is 100 percent (3/3), round-trip min/avg/max = 1/1/1 ms"""

ETHERCHANNEL_TEXT = """\
Flags:  D - down        P - bundled in port-channel
        I - stand-alone s - suspended
        H - Hot-standby (LACP only)
        R - Layer3      S - Layer2
        U - in use      f - failed to allocate aggregator

        M - not in use, minimum links not met
        u - unsuitable for bundling
        w - waiting to be aggregated
        d - default port

        A - formed by Auto LAG


Number of channel-groups in use: 2
Number of aggregators:           2

Group  Port-channel  Protocol    Ports
------+-------------+-----------+-----------------------------------------------
1      Po1(SU)         LACP        Et0/1(w)        Et0/2(P)
2      Po2(SU)         LACP        Et0/3(P)        Et1/0(P)"""

LACP_HEADER = """\
Flags:  S - Device is requesting Slow LACPDUs
        F - Device is requesting Fast LACPDUs
        A - Device is in Active mode       P - Device is in Passive mode
"""
# The host set Et0/1's cable down: the actor waits and the partner is the zero row.
LACP_INTERNAL_TEXT = (
    LACP_HEADER
    + """
Channel group 1
                                LACP port    Admin     Oper    Port        Port
Port          Flags   State     Priority     Key       Key     Number      State
Et0/1         FA        -       32768        0x1       0x1     0x2         0x4F
Et0/2         FA      bndl      32768        0x1       0x1     0x3         0x3F"""
)
LACP_NEIGHBOR_TEXT = (
    LACP_HEADER
    + """
Channel group 1 neighbors

                     LACP port                      Admin  Oper   Port    Port
Port          Flags  Priority  Dev ID          Age  key    Key    Number  State
Et0/1         SP     0         0000.0000.0000  10s  0x0    0x0    0x0     0x0
Et0/2         FA     255       0200.0000.0001   1s  0x0    0xF    0x2     0x3F"""
)

# sw1 shut Et0/1: the actor is down, and the neighbor table keeps the
# partner's last row.
LACP_INTERNAL_SHUT = LACP_INTERNAL_TEXT.replace(
    "Et0/1         FA        -       32768        0x1       0x1     0x2         0x4F",
    "Et0/1         FA      down      32768        0x1       0x1     0x2         0xF",
)
LACP_NEIGHBOR_SHUT = LACP_NEIGHBOR_TEXT.replace(
    "Et0/1         SP     0         0000.0000.0000  10s  0x0    0x0    0x0     0x0",
    "Et0/1         FP     255       0200.0000.0001  10s  0x0    0xF    0x1     0x36",
)

SWITCHPORT_TAIL = """\
Administrative Native VLAN tagging: disabled
Voice VLAN: none
Administrative private-vlan host-association: none
Operational private-vlan: none
Trunking VLANs Enabled: ALL
Pruning VLANs Enabled: 2-1001

Protected: false
Appliance trust: none"""
SWITCHPORT_ACCESS = f"""\
Name: Po1
Switchport: Enabled
Administrative Mode: static access
Operational Mode: static access
Access Mode VLAN: 10 (VLAN0010)
Trunking Native Mode VLAN: 1 (default)
{SWITCHPORT_TAIL}"""
SWITCHPORT_TRUNK = f"""\
Name: Po2
Switchport: Enabled
Administrative Mode: trunk
Operational Mode: trunk
Administrative Trunking Encapsulation: dot1q
Operational Trunking Encapsulation: dot1q
Negotiation of Trunking: On
Access Mode VLAN: 1 (default)
Trunking Native Mode VLAN: 1 (default)
{SWITCHPORT_TAIL}"""
SWITCHPORT_MEMBER = f"""\
Name: Et0/1
Switchport: Enabled
Administrative Mode: static access
Operational Mode: down (suspended member of bundle Po1)
Access Mode VLAN: 10 (VLAN0010)
Trunking Native Mode VLAN: 1 (default)
{SWITCHPORT_TAIL}"""
TRUNK_TEXT = """\
Port           Mode             Encapsulation  Status        Native vlan
Po2            on               802.1q         trunking      1

Port           Vlans allowed on trunk
Po2            1-4094

Port           Vlans allowed and active in management domain
Po2            1,10

Port           Vlans in spanning tree forwarding state and not pruned
Po2            1,10"""

# iol-rare r1 and r2 give the same reply for Et0/2, a trunk to the other.
SWITCHPORT_TRUNK_ET = """\
Name: Et0/2
Switchport: Enabled
Administrative Mode: trunk
Operational Mode: trunk
Administrative Trunking Encapsulation: dot1q
Operational Trunking Encapsulation: dot1q
Negotiation of Trunking: On
Access Mode VLAN: 1 (default)
Trunking Native Mode VLAN: 1 (default)
Administrative Native VLAN tagging: disabled
Voice VLAN: none
Administrative private-vlan host-association: none
Operational private-vlan: none
Trunking VLANs Enabled: 1,10,30,40
Pruning VLANs Enabled: 2-1001

Protected: false
Appliance trust: none"""
# iol-rare r1: VLAN 30 is allowed but not created, VLAN 40 is suspended.
TRUNK_NOT_ACTIVE = """\
Port           Mode             Encapsulation  Status        Native vlan
Et0/1          on               802.1q         trunking      1
Et0/2          on               802.1q         trunking      1

Port           Vlans allowed on trunk
Et0/1          1,10,30,40
Et0/2          1,10,30,40

Port           Vlans allowed and active in management domain
Et0/1          1,10
Et0/2          1,10

Port           Vlans in spanning tree forwarding state and not pruned
Et0/1          1,10
Et0/2          1,10"""
# iol-rare r2: spanning tree blocks Et0/2, its alternate port to r1.
TRUNK_BLOCKED = """\
Port           Mode             Encapsulation  Status        Native vlan
Et0/1          on               802.1q         trunking      1
Et0/2          on               802.1q         trunking      1

Port           Vlans allowed on trunk
Et0/1          1,10,30,40
Et0/2          1,10,30,40

Port           Vlans allowed and active in management domain
Et0/1          1,10
Et0/2          1,10

Port           Vlans in spanning tree forwarding state and not pruned
Et0/1          1,10
Et0/2          none"""
# iol-rare r3: an access port in VLAN 10 with voice VLAN 20.
SWITCHPORT_VOICE = """\
Name: Et0/3
Switchport: Enabled
Administrative Mode: static access
Operational Mode: static access
Administrative Trunking Encapsulation: negotiate
Operational Trunking Encapsulation: native
Negotiation of Trunking: Off
Access Mode VLAN: 10 (VLAN0010)
Trunking Native Mode VLAN: 1 (default)
Administrative Native VLAN tagging: disabled
Voice VLAN: 20 (VLAN0020)
Administrative private-vlan host-association: none
Operational private-vlan: none
Trunking VLANs Enabled: ALL
Pruning VLANs Enabled: 2-1001

Protected: false
Appliance trust: none"""

STP_SUMMARY_TEXT = """\
Switch is in rapid-pvst mode
Root bridge for: VLAN0001, VLAN0010
EtherChannel misconfig guard            is enabled
Extended system ID                      is enabled
Configured Pathcost method used is short

Name                   Blocking Listening Learning Forwarding STP Active
---------------------- -------- --------- -------- ---------- ----------
VLAN0001                     0         0        0          4          4
VLAN0010                     0         0        0          2          2
---------------------- -------- --------- -------- ---------- ----------
2 vlans                      0         0        0          6          6"""
# iol-rare r3: `no spanning-tree vlan 10`; VLAN 10 has active ports.
STP_SUMMARY_NO_VLAN10 = """\
Switch is in rapid-pvst mode
Root bridge for: VLAN0020
EtherChannel misconfig guard            is enabled
Extended system ID                      is enabled
Portfast Default                        is disabled
PortFast BPDU Guard Default            is disabled
Portfast BPDU Filter Default           is disabled
Loopguard Default                      is disabled
UplinkFast                              is disabled
BackboneFast                            is disabled
Configured Pathcost method used is short

Name                   Blocking Listening Learning Forwarding STP Active
---------------------- -------- --------- -------- ---------- ----------
VLAN0020                     0         0        0          2          2
---------------------- -------- --------- -------- ---------- ----------
1 vlan                       0         0        0          2          2"""
VLAN_10_NO_STP = """\
VLAN Name                             Status    Ports
---- -------------------------------- --------- -------------------------------
10   VLAN0010                         active    Et0/1, Et0/3

VLAN Type  SAID       MTU   Parent RingNo BridgeNo Stp  BrdgMode Trans1 Trans2
---- ----- ---------- ----- ------ ------ -------- ---- -------- ------ ------
10   enet  100010     1500  -      -      -        -    -        0      0

Remote SPAN VLAN
----------------
Disabled

Primary Secondary Type              Ports
------- --------- ----------------- ------------------------------------------"""
# iol-rare r4: `spanning-tree mode mst`.
STP_SUMMARY_MST = """\
Switch is in mst mode (IEEE Standard)
Root bridge for: MST0
EtherChannel misconfig guard            is enabled
Extended system ID                      is enabled
Portfast Default                        is disabled
PortFast BPDU Guard Default            is disabled
Portfast BPDU Filter Default           is disabled
Loopguard Default                      is disabled
UplinkFast                              is disabled
BackboneFast                            is disabled
Configured Pathcost method used is short (Operational value is long)

Name                   Blocking Listening Learning Forwarding STP Active
---------------------- -------- --------- -------- ---------- ----------
MST0                         0         0        0          3          3
---------------------- -------- --------- -------- ---------- ----------
1 mst                        0         0        0          3          3"""
VLAN_10 = """\
VLAN Name                             Status    Ports
---- -------------------------------- --------- -------------------------------
10   VLAN0010                         active    Po1, Po2

VLAN Type  SAID       MTU   Parent RingNo BridgeNo Stp  BrdgMode Trans1 Trans2
---- ----- ---------- ----- ------ ------ -------- ---- -------- ------ ------
10   enet  100010     1500  -      -      -        -    -        0      0

Remote SPAN VLAN
----------------
Disabled

Primary Secondary Type              Ports
------- --------- ----------------- ------------------------------------------"""
VLAN_99 = "VLAN id 99 not found in current VLAN database"

STP_PORT = """
 Port 66 (Port-channel2) of VLAN0010 is {role} forwarding
   Port path cost 56, Port priority 128, Port Identifier 128.66.
   Designated root has priority 32778, address aabb.cc00.0300
   Designated bridge has priority 32778, address aabb.cc00.0300
   Designated port id is 128.66, designated path cost 0
   Timers: message age 0, forward delay 0, hold 0
   Number of transitions to forwarding state: 1
   Link type is point-to-point by default
   BPDU: sent 1348, received 4"""
STP_ROOT = """\
 VLAN0010 is executing the rstp compatible Spanning Tree protocol
  Bridge Identifier has priority 32768, sysid 10, address aabb.cc00.0300
  Configured hello time 2, max age 20, forward delay 15, transmit hold-count 6
  We are the root of the spanning tree
  Topology change flag not set, detected flag not set
  Number of topology changes 2 last change occurred 00:44:54 ago
          from Port-channel2
  Times:  hold 1, topology change 35, notification 2
          hello 2, max age 20, forward delay 15
  Timers: hello 0, topology change 0, notification 0, aging 300

 Port 65 (Port-channel1) of VLAN0010 is designated forwarding
   Port path cost 56, Port priority 128, Port Identifier 128.65.
   Designated root has priority 32778, address aabb.cc00.0300
   Designated bridge has priority 32778, address aabb.cc00.0300
   Designated port id is 128.65, designated path cost 0
   Timers: message age 0, forward delay 0, hold 0
   Number of transitions to forwarding state: 1
   The port is in the portfast mode
   Link type is point-to-point by default
   BPDU: sent 1348, received 0
""" + STP_PORT.format(role="designated")
# sw2 of the same lab.
STP_NOT_ROOT = """\
 VLAN0010 is executing the rstp compatible Spanning Tree protocol
  Bridge Identifier has priority 32768, sysid 10, address aabb.cc00.0400
  Configured hello time 2, max age 20, forward delay 15, transmit hold-count 6
  Current root has priority 32778, address aabb.cc00.0300
  Root port is 66 (Port-channel2), cost of root path is 56
  Topology change flag not set, detected flag not set
  Number of topology changes 1 last change occurred 00:02:45 ago
          from Port-channel2
  Times:  hold 1, topology change 35, notification 2
          hello 2, max age 20, forward delay 15
  Timers: hello 0, topology change 0, notification 0, aging 300
""" + STP_PORT.format(role="root")

# iol-rare r5: `spanning-tree mode pvst`, whose detail has no transmit hold-count.
STP_PVST = """\
 VLAN0010 is executing the ieee compatible Spanning Tree protocol
  Bridge Identifier has priority 32768, sysid 10, address aabb.cc00.0500
  Configured hello time 2, max age 20, forward delay 15
  We are the root of the spanning tree
  Topology change flag not set, detected flag not set
  Number of topology changes 1 last change occurred 00:04:54 ago
          from Ethernet0/1
  Times:  hold 1, topology change 35, notification 2
          hello 2, max age 20, forward delay 15
  Timers: hello 0, topology change 0, notification 0, aging 300

 Port 2 (Ethernet0/1) of VLAN0010 is designated forwarding
   Port path cost 100, Port priority 128, Port Identifier 128.2.
   Designated root has priority 32778, address aabb.cc00.0500
   Designated bridge has priority 32778, address aabb.cc00.0500
   Designated port id is 128.2, designated path cost 0
   Timers: message age 0, forward delay 0, hold 0
   Number of transitions to forwarding state: 1
   Link type is point-to-point by default
   BPDU: sent 161, received 0"""
# iol-rare r5: VLAN 20 exists but runs no spanning tree.
STP_NO_INSTANCE = "Spanning tree instance(s) for vlan 20 does not exist."
# iol-rare r4: in MST mode IOS answers with the MST0 instance.
STP_MST = """\
 MST0 is executing the mstp compatible Spanning Tree protocol
  Bridge Identifier has priority 32768, sysid 0, address aabb.cc00.0400
  Configured hello time 2, max age 20, forward delay 15, transmit hold-count 6
  We are the root of the spanning tree
  Topology change flag not set, detected flag not set
  Number of topology changes 3 last change occurred 00:04:49 ago
          from Ethernet0/1
  Times:  hold 1, topology change 35, notification 2
          hello 2, max age 20, forward delay 15
  Timers: hello 0, topology change 0, notification 0

 Port 2 (Ethernet0/1) of MST0 is designated forwarding
   Port path cost 2000000, Port priority 128, Port Identifier 128.2.
   Designated root has priority 32768, address aabb.cc00.0400
   Designated bridge has priority 32768, address aabb.cc00.0400
   Designated port id is 128.2, designated path cost 0
   Timers: message age 0, forward delay 0, hold 0
   Number of transitions to forwarding state: 1
   Link type is point-to-point by default, Internal
   BPDU: sent 163, received 0"""
# Campus lab acc1, Networka intent evidence: Et0/2 is the alternate uplink.
STP_ALTERNATE = """\
 VLAN0010 is executing the rstp compatible Spanning Tree protocol
  Bridge Identifier has priority 32768, sysid 10, address aabb.cc00.0100
  Configured hello time 2, max age 20, forward delay 15, transmit hold-count 6
  Current root has priority 4106, address aabb.cc00.0300
  Root port is 2 (Ethernet0/1), cost of root path is 100
  Topology change flag not set, detected flag not set
  Number of topology changes 9 last change occurred 00:03:14 ago
          from Ethernet0/1
  Times:  hold 1, topology change 35, notification 2
          hello 2, max age 20, forward delay 15
  Timers: hello 0, topology change 0, notification 0, aging 300

 Port 2 (Ethernet0/1) of VLAN0010 is root forwarding
   Port path cost 100, Port priority 128, Port Identifier 128.2.
   Designated root has priority 4106, address aabb.cc00.0300
   Designated bridge has priority 4106, address aabb.cc00.0300
   Designated port id is 128.4, designated path cost 0
   Timers: message age 16, forward delay 0, hold 0
   Number of transitions to forwarding state: 4
   Link type is point-to-point by default
   BPDU: sent 30, received 464

 Port 3 (Ethernet0/2) of VLAN0010 is alternate blocking
   Port path cost 100, Port priority 128, Port Identifier 128.3.
   Designated root has priority 4106, address aabb.cc00.0300
   Designated bridge has priority 8202, address aabb.cc00.0400
   Designated port id is 128.4, designated path cost 56
   Timers: message age 15, forward delay 0, hold 0
   Number of transitions to forwarding state: 5
   Link type is point-to-point by default
   BPDU: sent 18, received 500

 Port 65 (Port-channel1) of VLAN0010 is designated forwarding
   Port path cost 56, Port priority 128, Port Identifier 128.65.
   Designated root has priority 4106, address aabb.cc00.0300
   Designated bridge has priority 32778, address aabb.cc00.0100
   Designated port id is 128.65, designated path cost 100
   Timers: message age 0, forward delay 0, hold 0
   Number of transitions to forwarding state: 1
   The port is in the portfast mode
   Link type is point-to-point by default
   BPDU: sent 490, received 0"""

MAC_HEADER = """\
          Mac Address Table
-------------------------------------------

Vlan    Mac Address       Type        Ports
----    -----------       --------    -----"""
MAC_FOUND = f"""{MAC_HEADER}
  10    0200.0000.0001    DYNAMIC     Po1
Total Mac Addresses for this criterion: 1"""

# iol-rare r3: `mac address-table static 0200.0000.0001 vlan 20 interface Ethernet0/2`.
MAC_IN_VLAN_20 = f"""{MAC_HEADER}
  20    0200.0000.0001    STATIC      Et0/2
Total Mac Addresses for this criterion: 1"""

# CVD acc1, settled: Et1/1 is the PortFast host port with BPDU guard, and
# Po1 and Po2 are the uplinks to dist1 and dist2 with loop guard.
STP_GUARDS = """\
 VLAN0010 is executing the rstp compatible Spanning Tree protocol
  Bridge Identifier has priority 61440, sysid 10, address aabb.cc00.0100
  Configured hello time 2, max age 20, forward delay 15, transmit hold-count 6
  Current root has priority 4106, address aabb.cc00.0400
  Root port is 65 (Port-channel1), cost of root path is 56
  Topology change flag not set, detected flag not set
  Number of topology changes 2 last change occurred 00:00:53 ago
          from Port-channel2
  Times:  hold 1, topology change 35, notification 2
          hello 2, max age 20, forward delay 15
  Timers: hello 0, topology change 0, notification 0, aging 300

 Port 6 (Ethernet1/1) of VLAN0010 is designated forwarding
   Port path cost 100, Port priority 128, Port Identifier 128.6.
   Designated root has priority 4106, address aabb.cc00.0400
   Designated bridge has priority 61450, address aabb.cc00.0100
   Designated port id is 128.6, designated path cost 56
   Timers: message age 0, forward delay 0, hold 0
   Number of transitions to forwarding state: 1
   The port is in the portfast mode
   Link type is point-to-point by default
   Bpdu guard is enabled
   BPDU: sent 30, received 0

 Port 65 (Port-channel1) of VLAN0010 is root forwarding
   Port path cost 56, Port priority 128, Port Identifier 128.65.
   Designated root has priority 4106, address aabb.cc00.0400
   Designated bridge has priority 4106, address aabb.cc00.0400
   Designated port id is 128.65, designated path cost 0
   Timers: message age 15, forward delay 0, hold 0
   Number of transitions to forwarding state: 1
   Link type is point-to-point by default
   Loop guard is enabled on the port
   BPDU: sent 6, received 29

 Port 66 (Port-channel2) of VLAN0010 is designated forwarding
   Port path cost 56, Port priority 128, Port Identifier 128.66.
   Designated root has priority 4106, address aabb.cc00.0400
   Designated bridge has priority 61450, address aabb.cc00.0100
   Designated port id is 128.66, designated path cost 56
   Timers: message age 0, forward delay 0, hold 0
   Number of transitions to forwarding state: 1
   Link type is point-to-point by default
   Loop guard is enabled on the port
   BPDU: sent 31, received 3"""
# CVD dist1, root guard on the downlink Po1 to acc1.
STP_ROOT_GUARD = """\
 VLAN0010 is executing the rstp compatible Spanning Tree protocol
  Bridge Identifier has priority 4096, sysid 10, address aabb.cc00.0400
  Configured hello time 2, max age 20, forward delay 15, transmit hold-count 6
  We are the root of the spanning tree
  Topology change flag not set, detected flag not set
  Number of topology changes 2 last change occurred 00:01:40 ago
          from Port-channel1
  Times:  hold 1, topology change 35, notification 2
          hello 2, max age 20, forward delay 15
  Timers: hello 0, topology change 0, notification 0, aging 300

 Port 65 (Port-channel1) of VLAN0010 is designated forwarding
   Port path cost 56, Port priority 128, Port Identifier 128.65.
   Designated root has priority 4106, address aabb.cc00.0400
   Designated bridge has priority 4106, address aabb.cc00.0400
   Designated port id is 128.65, designated path cost 0
   Timers: message age 0, forward delay 0, hold 0
   Number of transitions to forwarding state: 1
   Link type is point-to-point by default
   Root guard is enabled on the port
   BPDU: sent 52, received 7"""
# CVD dist1, settled: HSRP active for VLAN 10 and standby for VLAN 20.
STANDBY_ACTIVE = """\
Vlan10 - Group 10 (version 2)
  State is Active
    2 state changes, last state change 00:00:30
  Virtual IP address is 10.77.10.1
  Active virtual MAC address is 0000.0c9f.f00a (MAC In Use)
    Local virtual MAC address is 0000.0c9f.f00a (v2 default)
  Hello time 250 msec, hold time 800 msec
    Next hello sent in 0.160 secs
  Preemption enabled, delay min 60 secs
  Active router is local
  Standby router is 10.77.10.3, priority 100 (expires in 0.640 sec)
  Priority 150 (configured 150)
  Group name is "hsrp-Vl10-10" (default)
  FLAGS: 0/1"""
STANDBY_STANDBY = """\
Vlan20 - Group 20 (version 2)
  State is Standby
    1 state change, last state change 00:00:28
  Virtual IP address is 10.77.20.1
  Active virtual MAC address is 0000.0c9f.f014 (MAC Not In Use)
    Local virtual MAC address is 0000.0c9f.f014 (v2 default)
  Hello time 250 msec, hold time 800 msec
    Next hello sent in 0.192 secs
  Preemption enabled, delay min 60 secs
  Active router is 10.77.20.3, priority 150 (expires in 0.672 sec)
    MAC address is aabb.cc80.0500
  Standby router is local
  Priority 100 (default 100)
  Group name is "hsrp-Vl20-20" (default)
  FLAGS: 0/1"""
# CVD dist1 right after boot, with its SVI still down.
STANDBY_INIT = """\
Vlan10 - Group 10 (version 2)
  State is Init (interface down)
  Virtual IP address is 10.77.10.1
  Active virtual MAC address is unknown (MAC Not In Use)
    Local virtual MAC address is 0000.0c9f.f00a (v2 default)
  Hello time 250 msec, hold time 800 msec
  Preemption enabled, delay min 60 secs
  Active router is unknown
  Standby router is unknown
  Priority 150 (configured 150)
  Group name is "hsrp-Vl10-10" (default)
  FLAGS: 0/1"""
# CVD dist1, settled: the OSPF process line and the neighbour table. A switch
# without OSPF, such as acc1, answers both commands with an empty reply.
OSPF_PROCESS_TEXT = """\
 Routing Process "ospf 1" with ID 10.77.254.2"""
OSPF_NEIGHBOR_TEXT = """\
Neighbor ID     Pri   State           Dead Time   Address         Interface
10.77.254.3       0   FULL/  -        00:00:02    10.77.255.5     Ethernet1/2
10.77.254.1       0   FULL/  -        00:00:02    10.77.255.0     Ethernet1/1"""

HOST = "02:00:00:00:00:01"
REPLIES = {
    VERSION: VERSION_TEXT,
    interface_show("Ethernet0/1"): INTERFACE_UP,
    ping_command("172.30.160.1", 3, vrf="clab-mgmt"): PING_VRF,
    ping_command("10.0.10.1", 3): PING_PARTIAL,
    ping_command("10.0.10.1", 3, "Vlan10"): PING_SOURCE,
    ETHERCHANNEL: ETHERCHANNEL_TEXT,
    LACP_INTERNAL: LACP_INTERNAL_TEXT,
    LACP_NEIGHBOR: LACP_NEIGHBOR_TEXT,
    switchport_show("Port-channel1"): SWITCHPORT_ACCESS,
    switchport_show("Port-channel2"): SWITCHPORT_TRUNK,
    switchport_show("Ethernet0/1"): SWITCHPORT_MEMBER,
    TRUNK: TRUNK_TEXT,
    STP_SUMMARY: STP_SUMMARY_TEXT,
    vlan_show(10): VLAN_10,
    vlan_show(99): VLAN_99,
    stp_detail("vlan10"): STP_ROOT,
    mac_show(HOST): MAC_FOUND,
    mac_show("02:00:00:00:00:ff"): MAC_HEADER,
    standby_show("Vlan10", 10): STANDBY_ACTIVE,
    standby_show("Vlan20", 20): STANDBY_STANDBY,
    OSPF_PROCESS: OSPF_PROCESS_TEXT,
    OSPF_NEIGHBOR: OSPF_NEIGHBOR_TEXT,
}
