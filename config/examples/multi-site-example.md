# Real-World Example: Multi-Site Network Configuration

This example shows the configuration of a company with three sites: devices in YAML and CSV, groups by tag, and sequences for RouterOS. Copy the parts you need into your configuration directory and check them with `nw config validate`. The [configuration guide](../../docs/configuration.md) describes each file.

## Scenario

**Company**: TechCorp with 3 sites

- **Headquarters**: Main office with core infrastructure
- **Branch Office**: Smaller office with access switches
- **Lab Environment**: Testing and development equipment

## Directory Structure

```
config/
├── config.yml
├── devices/                 # All device definitions
│   ├── core-infrastructure.yml     # Shared core infrastructure
│   ├── headquarters.yml            # HQ-specific devices
│   ├── branch-office.csv           # Branch office bulk import
│   └── lab-equipment.csv           # Lab devices from inventory
├── groups/                  # All group definitions
│   ├── core-groups.yml             # Infrastructure groups
│   ├── site-groups.yml             # Site-based groups
│   └── operational.csv             # Operational groups
└── sequences/               # All sequence definitions
    └── mikrotik_routeros/          # Sequences for RouterOS devices
        ├── common.yml              # Replace the packaged sequences of the same name
        ├── monitoring.yml          # Monitoring sequences
        └── maintenance.yml         # Maintenance tasks
```

## Configuration Files

### Main Configuration (config.yml)

```yaml
general:
  timeout: 30
  results_dir: "./results"
  backup_dir: "./backups"
  output_mode: "dark"

  # Default connection settings
  transport: "system"
  port: 22
  connection_retries: 3
  retry_delay: 5
```

### Core Infrastructure (devices/core-infrastructure.yml)

```yaml
devices:
  # Core infrastructure shared across all sites
  fw-main:
    host: "10.0.0.1"
    device_type: "mikrotik_routeros"
    description: "Main Firewall - HQ"
    model: "CCR2004-16G-2S+"
    location: "HQ Data Center"
    tags:
      - "firewall"
      - "critical"
      - "headquarters"
      - "edge"

  sw-core-01:
    host: "10.0.1.1"
    device_type: "mikrotik_routeros"
    description: "Core Switch 1 - HQ"
    model: "CRS354-48G-4S+2Q+"
    location: "HQ Data Center Rack A"
    tags:
      - "switch"
      - "core"
      - "critical"
      - "headquarters"
```

### Headquarters Equipment (devices/headquarters.yml)

```yaml
devices:
  sw-hq-floor1:
    host: "10.0.1.10"
    device_type: "mikrotik_routeros"
    description: "HQ Floor 1 Access Switch"
    model: "CRS326-24G-2S+"
    location: "HQ Floor 1 IDF"
    tags:
      - "switch"
      - "access"
      - "headquarters"
      - "floor1"

  sw-hq-floor2:
    host: "10.0.1.11"
    device_type: "mikrotik_routeros"
    description: "HQ Floor 2 Access Switch"
    model: "CRS326-24G-2S+"
    location: "HQ Floor 2 IDF"
    tags:
      - "switch"
      - "access"
      - "headquarters"
      - "floor2"

  ap-hq-lobby:
    host: "10.0.2.10"
    device_type: "mikrotik_routeros"
    description: "HQ Lobby Wireless AP"
    model: "cAP ac"
    location: "HQ Lobby"
    tags:
      - "wireless"
      - "access"
      - "headquarters"
      - "public"
```

### Branch Office Devices (devices/branch-office.csv)

```csv
name,host,device_type,description,platform,model,location,tags
sw-branch-main,10.1.0.1,mikrotik_routeros,Branch Office Main Switch,mipsbe,CRS326-24G-2S+,Branch Office IDF,switch;access;branch;critical
ap-branch-office,10.1.2.1,mikrotik_routeros,Branch Office Wireless AP,arm,cAP ac,Branch Office Ceiling,wireless;access;branch
sw-branch-conference,10.1.0.2,mikrotik_routeros,Branch Conference Room Switch,mipsbe,CRS309-1G-8S+,Branch Conference Room,switch;access;branch;conference
rtr-branch-edge,10.1.0.254,mikrotik_routeros,Branch Office Edge Router,arm,RB4011iGS+,Branch Office IDF,router;edge;branch;critical
```

### Lab Equipment (devices/lab-equipment.csv)

```csv
name,host,device_type,description,platform,model,location,tags
sw-lab-01,192.168.100.1,mikrotik_routeros,Lab Test Switch 1,mipsbe,CRS326-24G-2S+,Lab Rack 1,switch;access;lab;test
sw-lab-02,192.168.100.2,mikrotik_routeros,Lab Test Switch 2,mipsbe,CRS326-24G-2S+,Lab Rack 1,switch;access;lab;test
rtr-lab-edge,192.168.100.254,mikrotik_routeros,Lab Edge Router,arm,RB4011iGS+,Lab Rack 2,router;edge;lab;test
fw-lab-test,192.168.100.253,mikrotik_routeros,Lab Test Firewall,x86,CCR1009-7G-1C-1S+,Lab Rack 2,firewall;lab;test
ap-lab-wireless,192.168.100.10,mikrotik_routeros,Lab Wireless Test AP,arm,cAP ac,Lab Ceiling,wireless;lab;test
```

### Core Groups (groups/core-groups.yml)

```yaml
groups:
  all_firewalls:
    description: "All firewall devices across all sites"
    match_tags:
      - "firewall"

  critical_infrastructure:
    description: "Mission-critical devices requiring priority support"
    match_tags:
      - "critical"

  wireless_infrastructure:
    description: "All wireless access points"
    match_tags:
      - "wireless"
```

### Site-Based Groups (groups/site-groups.yml)

```yaml
groups:
  headquarters_all:
    description: "All headquarters equipment"
    match_tags:
      - "headquarters"

  branch_office_all:
    description: "All branch office equipment"
    match_tags:
      - "branch"

  lab_environment:
    description: "Lab and testing equipment"
    match_tags:
      - "lab"

  headquarters_access:
    description: "HQ access layer switches"
    match_tags:
      - "headquarters"
      - "switch"
      - "access"

  branch_critical:
    description: "Critical branch office infrastructure"
    match_tags:
      - "branch"
      - "critical"
```

### Operational Groups (groups/operational.csv)

```csv
name,description,members,match_tags
backup_priority_high,High priority backup devices,,critical
backup_priority_normal,Normal priority backup devices,,switch
monitoring_24x7,24/7 monitored devices,,critical;core
maintenance_weekend,Weekend maintenance window devices,,access;lab
edge_devices,All edge devices (routers and firewalls),,edge
access_switches,All access layer switches,,switch;access
```

A device must have every tag in `match_tags` to match a group.

### Common Sequences (sequences/mikrotik_routeros/common.yml)

Networka ships its own `health_check` and `security_audit` for RouterOS. These definitions replace them because they are in the folder of the platform.

```yaml
sequences:
  health_check:
    description: "Comprehensive device health check"
    commands:
      - "/system/resource/print"
      - "/system/health/print"
      - "/interface/print stats"
      - "/ip/route/print count-only"

  security_audit:
    description: "Security configuration review"
    commands:
      - "/user/print"
      - "/ip/service/print"
      - "/ip/firewall/filter/print"
      - "/system/logging/print where topics~firewall"
```

### Monitoring Sequences (sequences/mikrotik_routeros/monitoring.yml)

```yaml
sequences:
  interface_monitoring:
    description: "Detailed interface monitoring and statistics"
    commands:
      - "/interface/print detail"
      - "/interface/ethernet/print stats"
      - "/interface/monitor-traffic interface=ether1 count=5"
      - "/queue/simple/print stats"

  wireless_monitoring:
    description: "Wireless-specific monitoring commands"
    commands:
      - "/interface/wireless/print"
      - "/interface/wireless/registration-table/print"
      - "/interface/wireless/monitor 0 once"

  routing_analysis:
    description: "Routing table and protocol analysis"
    commands:
      - "/ip/route/print detail"
      - "/routing/ospf/neighbor/print"
      - "/routing/ospf/lsa/print"
      - "/routing/bgp/peer/print status"
```

### Maintenance Tasks (sequences/mikrotik_routeros/maintenance.yml)

```yaml
sequences:
  update_time:
    description: "Turn on the NTP client and show the system time"
    commands:
      - "/system/ntp/client/set enabled=yes"
      - "/system/clock/print"

  interface_reset:
    description: "Reset interface statistics"
    commands:
      - "/interface/reset-counters-all"
```

## Usage Examples

### Site-Specific Operations

```bash
# Check health of all headquarters equipment
nw run headquarters_all health_check

# Monitor all branch office devices
nw run branch_office_all interface_monitoring

# Back up all critical devices
nw backup config critical_infrastructure
```

### Device Type Operations

```bash
# Security audit on all firewalls
nw run all_firewalls security_audit

# Monitor all wireless access points
nw run wireless_infrastructure wireless_monitoring

# Check routing on edge devices
nw run edge_devices routing_analysis
```

### Maintenance Operations

```bash
# Reset the interface counters of the lab switches
nw run maintenance_weekend interface_reset

# Turn on the NTP client on the critical devices
nw run backup_priority_high update_time

# Health check on lab equipment before testing
nw run lab_environment health_check
```

### Individual Device Operations

```bash
# Check specific device
nw info sw-hq-floor1

# Check device group details
nw info headquarters_all

# Check sequence information
nw info health_check

# Run command on specific device
nw run fw-main "/ip/firewall/connection/print count-only"

# Upload firmware to lab device
nw upload sw-lab-01 firmware/routeros-7.x.npk
```

## Adapt it to your network

1. Define the core devices in YAML.
2. Add one devices file per site, in CSV when the list comes from a spreadsheet or an asset management system.
3. Use the same tags at every site, so that a group such as `all_firewalls` finds the devices of a new site.
4. Run `nw config validate` and `nw list groups` after each change.
