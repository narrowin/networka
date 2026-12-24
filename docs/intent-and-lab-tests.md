# Intent and lab tests in Networka

A network can answer pings in the wrong state, and it can lose traffic during a change that ends in the right state. Networka checks the two separately. This page helps you choose between an intent file and a lab test, and shows both on one bond.

## What does each one tell you?

| | Question | What you write | What Networka does |
| --- | --- | --- | --- |
| **Intent** | Is the network in the state I expect? | Name a device, a check, and the value you expect. | Reads the device, saves its replies and compares the state with that value. |
| **Lab test** | Does traffic survive a change, and for how long is it interrupted? | Define the change, the traffic to measure, and the maximum outage you allow. | Sends traffic through the change and compares the measured outage with your limit. |

## Why check intent before a failover test?

In the Small lab with a bonded peer link of the [MikroTik MLAG lab repository](https://github.com/narrowin/mikrotik-mlag-testsuite), two switches share an LACP bond called `peer-bond`. One working cable is enough for pings to pass. The design calls for two.

1. **Before the cut**, use intent checks on both switches to confirm that LACP has enabled `ether2` and `ether6` to send and receive. If `ether6` is already out of service, cutting it cannot demonstrate failover.
2. **During the cut**, the test takes `ether6` down while pings run. It measures the longest outage on each stream. The limit for this step is one second.
3. **After the cable returns**, the test uses the LACP checks again. Pings may already be passing over `ether2` while `ether6` is still rejoining the bond.

```mermaid
flowchart LR
    accTitle: Two cables in the peer bond
    accDescr: The test takes down the cable between the ether6 ports. The cable between the ether2 ports stays up.
    subgraph left["switch1"]
        A["ether2"]
        B["ether6"]
    end
    subgraph right["switch2"]
        C["ether2"]
        D["ether6"]
    end
    A ---|stays up| C
    B -.-|taken down| D
```

## Check carrier and LACP on the same port

Start with `interface_up` to check whether `switch1` sees carrier on `ether2`.
Add `lacp_member` when the design also requires that port to carry traffic for
`peer-bond`. The walkthrough uses the inventory at
`tests/small-bonded-peer-link/lab/devices.yml` in that repository.
[Discover, validate and run both items](intent.md#check-carrier-and-lacp-on-the-same-port) · [Lab startup](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/c0c909ccd5c7df70abeec62daa216736e91c90cd/tests/small-bonded-peer-link/README.md#run-the-test)

## Measure failover with a lab test

**How long do pings stop when one working cable goes down?** A ping before and after the cut can miss the outage. Networka sends pings throughout the test and compares the longest outage on each stream with its limit.

1. Check the starting state. The lab uses intent items like the one above to check LACP on `ether2` at both switches. The test checks `ether6` at both switches before cutting it. This establishes that the test removes a working member.
2. Read the cable-down step in the test file. These fields take down `switch1:eth5` (RouterOS `ether6`), measure for 16 seconds, and allow at most 1 second of outage on each stream.

    ```yaml
    cable: switch1:eth5
    state: down
    hold_s: 16
    max_outage_s:
      host1-to-mac-move-host: 1
      mac-move-host-to-host1: 1
      host1-to-host2: 1
    ```

3. Run the existing test using the [lab repository’s GitHub Actions instructions](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/c0c909ccd5c7df70abeec62daa216736e91c90cd/docs/tests/README.md). Starting it needs write access to that repository. On your own lab machine, follow [Run the test](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/c0c909ccd5c7df70abeec62daa216736e91c90cd/tests/small-bonded-peer-link/README.md#run-the-test) instead. In the workflow, set `lab` to `small-bonded-peer-link` and `tests` to `peer-bond-member-loss-and-primary-reboot`. The full test also reboots `switch1` before restoring the cable. In the resulting `lab-small-bonded-peer-link` artifact, open the test’s `report.md` and find **Peer bond member eth5 down**.

**Expected result for the cut.** Both switches report that `ether6` lost carrier. LACP still permits traffic on `ether2`, and every stream stays within its 1-second limit. In run `live-20261206-networka-main` on RouterOS 7.26beta7, all three streams recorded **0 lost pings and 0 seconds of outage** during the cut. The packet captures also show host1’s ping requests to the MAC-move host crossing `ether6` before the cut and `ether2` afterwards. [Saved report](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/c0c909ccd5c7df70abeec62daa216736e91c90cd/tests/small-bonded-peer-link/runs/live-20261206-networka-main/peer-bond-member-loss-and-primary-reboot/report.md) · [Packet capture findings](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/c0c909ccd5c7df70abeec62daa216736e91c90cd/tests/small-bonded-peer-link/runs/live-20261206-networka-main/peer-bond-member-loss-and-primary-reboot/path-proof.txt)

To write your own test, define the streams and shared state checks in the lab file. Give each test step an action, a hold, and an outage limit for each stream. [Lab file](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/c0c909ccd5c7df70abeec62daa216736e91c90cd/tests/small-bonded-peer-link/lab/lab.yaml) · [Complete test](https://github.com/narrowin/mikrotik-mlag-testsuite/blob/c0c909ccd5c7df70abeec62daa216736e91c90cd/tests/small-bonded-peer-link/tests/peer-bond-member-loss-and-primary-reboot.yaml) · [Run and replay](lab-tests.md#run-and-replay)

For a Cisco example, see how intent caught an access port in the wrong VLAN, or how a lab test caught an LACP member that failed to rejoin even though traffic met its outage limits. Both links require repository access. [VLAN drift and recovery](https://github.com/narrowin/ansible-collection-cisco-ios-intent/blob/df01b94b84f0dbed762cb7097d7d50a7b412361e/lab/networka/tests/ios-cvd/README.md#the-intent-loop) · [Cisco failover report](https://github.com/narrowin/ansible-collection-cisco-ios-intent/blob/df01b94b84f0dbed762cb7097d7d50a7b412361e/lab/networka/tests/cvd/runs/live-7/access-uplink-loss/report.md)

## What does a RouterOS upgrade check?

A port can come back with carrier and answer pings at a different speed. An upgrade raises three separate questions.

| Question | How to answer it |
| --- | --- |
| Did the port recover with the same link state and rate as before reboot? | `nw firmware apply` records the Ethernet port state before the first reboot and compares it after each reboot. Even a higher negotiated rate is a change. A difference that persists through the recovery deadline fails the device. |
| Did the network recover as designed? | Run your intent before the upgrade to check the starting state. Supply it to `apply` with `--intent` to check recovery. For example, require the expected bond members and a reply from the gateway. |
| How long was traffic interrupted? | Send traffic throughout the reboot in a lab test and measure the outage. A successful ping after reboot tells you the destination is reachable again. |

The upgrade record keeps the port readings and verdict. [RouterOS upgrade and port comparison](routeros-upgrade.md#port-state)
