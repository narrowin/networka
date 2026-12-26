## Supported Vendors

### Arista

- **Arista EOS** [S]
  - Device Type: `arista_eos`
  - Status: sequences_only
  - Data center switches - sequences available, operations coming soon
  - [Documentation](arista/index.md)

### Cisco

- **Cisco IOS** [I]
  - Device Type: `cisco_ios`
  - Status: implemented
  - Legacy Cisco switches and routers
  - [Documentation](cisco/index.md)

- **Cisco IOS-XE** [I]
  - Device Type: `cisco_iosxe`
  - Status: implemented
  - Modern Cisco switches and routers
  - [Documentation](cisco/index.md)

- **Cisco IOS-XR** [P]
  - Device Type: `cisco_iosxr`
  - Status: planned
  - Service provider routers

- **Cisco NX-OS** [S]
  - Device Type: `cisco_nxos`
  - Status: sequences_only
  - Data center switches - sequences available, operations coming soon
  - [Documentation](cisco/index.md)

### Generic

- **Generic Device** [P]
  - Device Type: `generic`
  - Status: planned
  - Fallback for unsupported devices

### Juniper

- **Juniper JunOS** [S]
  - Device Type: `juniper_junos`
  - Status: sequences_only
  - Enterprise switches and routers - sequences available, operations coming soon
  - [Documentation](juniper/index.md)

### Linux

- **Generic Linux** [E]
  - Device Type: `linux`
  - Status: experimental
  - Linux hosts and Cumulus Linux switches: state checks such as bond members and ping, and Cumulus staged firmware

### MikroTik

- **MikroTik RouterOS** [I]
  - Device Type: `mikrotik_routeros`
  - Status: implemented
  - Primary focus, fully featured
  - [Documentation](mikrotik/index.md)

### NVIDIA

- **Cumulus Linux** [E]
  - Device Type: `cumulus_linux`
  - Status: experimental
  - Cumulus Linux switches: intent checks with the Linux readers, and staged firmware with nw firmware stage and apply
  - [Documentation](nvidia/index.md)

### Nokia

- **Nokia SR Linux** [P]
  - Device Type: `nokia_srlinux`
  - Status: planned
  - Modern data center network OS
  - [Documentation](nokia/index.md)
