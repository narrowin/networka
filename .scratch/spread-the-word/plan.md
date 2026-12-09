# Spread the word: plan and post texts

Written 2026-12-09. The repository has 9 stars, 0 forks, no open issues and
one topic (`hacktoberfest`). The published release is 0.7.0.

The order matters: a visitor who arrives from a post must be able to install
and run the first command without an error. Do part 1 before any post in
part 3.

## 1. Before the first post

| # | Step | Why | How |
|---|---|---|---|
| 1 | Release the unreleased work | The README and the docs describe `main`. On 0.7.0 `nw info system_info --platform mikrotik_routeros` fails, because 0.7.0 still takes `--vendor`. | Ask for a release; the `networka-release` skill does it. |
| 2 | Push the new README and docs pages | The old README had no install line for the release, and its first command sat at line 115. | Commit `README.md`, `docs/index.md`, `docs/getting-started.md`, `docs/running-commands.md`, `docs/overrides/home.html`. |
| 3 | Record a new demo GIF | The old one shows `networka==0.1.10` with Textual, runs 67 seconds and weighs 5 MB. The README and the docs no longer show it. | See 1.1. |
| 4 | Set the GitHub topics and description | Topics are how the repository shows up in GitHub topic pages and search. | See 1.2. |
| 5 | Upload a social preview image | Every link posted to Slack, LinkedIn, Reddit or Hacker News shows this image. Without it GitHub shows a generic card. | Repository Settings → General → Social preview. 1280×640 px, under 1 MB: the pig logo, "networka" and "Run commands, check device state and upgrade network devices". |
| 6 | Open four or five issues labelled `good first issue` | The repository has none. A contributor who follows a post finds nothing to pick up. | See 1.3. |
| 7 | Decide on the "Production ready" card of the docs home | The card says "battle-tested in real network environments", while the package classifier says Beta. | Either name the evidence on the card or reword it in `docs/overrides/home.html`. |

### 1.1 Demo GIF

Record 15 to 20 seconds against a lab device: inspect a sequence, run it,
compare with saved output. Keep the tape file in the repository, so the GIF
can be rendered again after a release changes the output.
[VHS](https://github.com/charmbracelet/vhs) renders a GIF from a tape file;
install it with `brew install vhs`. This tape is a starting point and has not
been run:

```text
Output docs/assets/gifs/networka-demo.gif
Set FontSize 18
Set Width 1200
Set Height 640
Set TypingSpeed 40ms

Type "nw info system_info --platform mikrotik_routeros" Enter
Sleep 3s
Type "nw run router1 system_info" Enter
Sleep 5s
Type "nw diff router1 '/system/identity/print' --saved-output ./saved/router1-identity.txt" Enter
Sleep 4s
```

Run it from a directory whose inventory has `router1` and whose environment
holds the credentials, so no prompt and no password appears in the recording.
Then put the GIF back under the introduction of the README.

### 1.2 GitHub topics and description

```bash
gh repo edit narrowin/networka --description "Run commands, check device state and upgrade network devices from one CLI. Python, multi-vendor, with saved evidence."
```

```bash
gh repo edit narrowin/networka --add-topic network-automation --add-topic networking --add-topic network-engineering --add-topic mikrotik --add-topic routeros --add-topic cisco --add-topic ssh --add-topic cli --add-topic python --add-topic containerlab
```

### 1.3 Issues to open as `good first issue`

Each of these is real today:

1. `nw run <address> <command> --platform <platform>` with `NW_USER_DEFAULT`
   and `NW_PASSWORD_DEFAULT` set and no configuration directory stops with
   `Configuration directory not found`. It works only with
   `--interactive-auth`. Found on 2026-12-09 on `main`.
2. Config backup for `arista_eos`, which has the status Sequences only.
3. Config backup for `juniper_junos`, which has the status Sequences only.
4. `nw diff TARGET config` for `cisco_iosxe`; today it is refused for every
   platform other than `mikrotik_routeros`.
5. A demo tape file and GIF as in 1.1.
6. Readers and normalizers for one more platform, such as `arista_eos`, so
   that the neutral checks (`mlag`, `lacp_member`, `interface_up`) run on
   it. `platforms/linux/intent.py` is the smallest complete example.

## 2. The reply in the Slack thread

For the thread where someone asks which open-source network automation
project needs contributors. It leads with what is being built now: checks
around a change, and upgrades that are checked before and after the reboot.

> If Python is more your thing, have a look at Networka:
> https://github.com/narrowin/networka
>
> It started as "run this command on 30 switches". The part we're building
> right now is the interesting one: checks you can trust around a change.
>
> • *Intent checks.* A YAML file says what state the network should be in:
> MLAG connected, LACP members in use, STP root, VLANs. `nw intent run` reads
> the devices as JSON, gives pass / fail / error per item and saves what
> every device returned, so you can replay the verdict later without the
> devices. "Could not read it" is an error, never a pass.
> • *Upgrades with checks before and after.* `nw firmware apply` reboots a
> whole group at the same instant, then compares every port with its state
> before the reboot and runs your intent file. A port that came back at
> another speed, or an MLAG peer that did not reconnect, fails the upgrade
> by name.
> • *Lab tests.* Against containerlab it takes cables down and reboots
> switches, and measures the outage with pings every 100 ms. We use it to
> measure MikroTik MLAG failover on each RouterOS release:
> https://github.com/narrowin/mikrotik-mlag-testsuite
>
> Today the checks exist for RouterOS and Linux/Cumulus. Adding them for
> EOS, NX-OS, Junos or SR Linux is the obvious place to help: one small
> Python module per platform that turns the device's JSON into the fields
> the checks compare. Happy to walk you through it.

## 3. Where to post, in this order

Spread the posts over three weeks. One post per place, written for that
place; the same text pasted everywhere reads as advertising. The texts are
drafts in your voice: change any statement about narrowin that I could not
know.

| When | Where | Link | What |
|---|---|---|---|
| Week 1 | awesome-network-automation | https://github.com/networktocode/awesome-network-automation | Pull request, text 3.1 |
| Week 1 | Network to Code Slack | https://slack.networktocode.com/ | The thread reply of part 2, then text 3.2 in the channel that fits; I did not verify the channel names |
| Week 1 | containerlab community | https://containerlab.dev/ (the Discord invite is a badge in their README) | Text 3.3; `nw test` is a test engine for containerlab labs |
| Week 2 | MikroTik forum | https://forum.mikrotik.com/ | Text 3.4; RouterOS is the platform Networka covers fully. Pick the category for tools or scripting; I did not verify the category list |
| Week 2 | r/mikrotik | https://www.reddit.com/r/mikrotik/ | Text 3.4, shortened |
| Week 2 | r/networkautomation | https://www.reddit.com/r/networkautomation/ | Text 3.5 |
| Week 3 | Hacker News | https://news.ycombinator.com/submit (rules: https://news.ycombinator.com/showhn.html) | Text 3.6, Tuesday to Thursday between 12:00 and 17:00 UTC |
| Week 3 | LinkedIn, narrowin page and your own profile | https://www.linkedin.com/ | Text 3.7 |
| Later | SwiNOG, DENOG | https://www.swinog.ch/ and https://www.denog.de/ | A lightning talk: a staged RouterOS upgrade of a group, live |
| Later | Network Automation Forum (AutoCon, Slack) | https://networkautomation.forum/ | Join the Slack, propose a talk |
| Later | Packet Pushers | https://packetpushers.net/ | Pitch an episode once there are users to name |

r/networking (https://www.reddit.com/r/networking/) is the largest of these
audiences. Read its rules on self-promotion before posting there; I could not
load them.

### 3.1 awesome-network-automation

Add one line to the `## Tools` section, after NetTowel; the list is
alphabetical.

```markdown
- [Networka](https://github.com/narrowin/networka) - CLI and Python library to run commands and named sequences across multi-vendor network devices over SSH, save the output and diff it later.
```

Pull request title: `Add Networka to Tools`.

### 3.2 Network to Code Slack

> We've open-sourced Networka, a small Python CLI for the work around a
> change: check the network before, do the change, check it after, and keep
> the evidence.
>
> `nw intent run intent.yaml --save saved` compares device state (MLAG, LACP,
> STP, VLANs, ports) with the exact values you wrote down, as pass / fail /
> error, and saves every reply so the verdict can be replayed without the
> devices. `nw firmware apply` reboots a group of RouterOS devices at one
> instant and fails the upgrade if a port or an MLAG peer did not come back
> as it was. And `nw run access_switches "show version"` is there for the
> everyday command on twenty switches.
>
> It reads a Nornir SimpleInventory or your SSH config. The checks exist for
> RouterOS and Linux/Cumulus today; other platforms run commands and
> sequences. Apache 2.0, built on Scrapli.
> https://github.com/narrowin/networka
>
> I'd like to hear which checks you would need on your platform.

### 3.3 containerlab community

> For people who test failover in containerlab: Networka's `nw test` runs a
> YAML test against a lab. It pulls cables, reboots or stops nodes, measures
> the outage with numbered pings every 100 ms and saves the evidence, so a
> result can be judged again later without the lab. It reads the
> `nornir-simple-inventory.yml` containerlab writes.
> Docs: https://narrowin.github.io/networka/lab-tests/
> A runnable example with MikroTik MLAG: https://github.com/narrowin/mikrotik-mlag-testsuite

### 3.4 MikroTik forum and r/mikrotik

Title: `Networka: open-source CLI to run commands, back up and upgrade a group of RouterOS devices`

> We work on RouterOS networks and wrote a CLI for the daily work on them.
> It is open source (Apache 2.0) and free.
>
> - `nw run office_switches "/system/resource/print"` runs a command on every
>   device of a group over SSH.
> - `nw backup config office_switches` backs up the group.
> - `nw diff` compares a device with its saved output or with another device.
> - `nw firmware stage` uploads and verifies the RouterOS packages for a
>   group, and `nw firmware apply` reboots the group at the same instant and
>   checks that every device came back with the planned release and the same
>   port state. The plan states whether RouterBOOT is upgraded or kept.
>
> Install: `uv tool install --python 3.15 networka`
> Docs: https://narrowin.github.io/networka/
> Code: https://github.com/narrowin/networka
>
> It needs RouterOS 7 for the staged upgrade. Tell me what is missing for
> your network.

### 3.5 r/networkautomation

Title: `Networka: a CLI for ad-hoc commands across devices, between "SSH loop in bash" and Ansible/Nornir`

> I kept needing one command on thirty devices right now, without writing a
> playbook or a Python file. Networka is the tool we built for that and have
> now open-sourced.
>
> `nw run access_switches "show version"` runs on a group, `--store-results`
> saves the output, `nw diff` compares a device with the saved output later.
> Named sequences are chosen by the device's platform, so `system_info` runs
> the right commands on RouterOS and on IOS-XE. The inventory can come from a
> Nornir SimpleInventory or from your SSH config.
>
> What it is not: no configuration management and no templating. Ansible and
> Nornir do that better.
>
> State: beta. RouterOS and Cisco IOS/IOS-XE are implemented; Arista EOS,
> NX-OS and Junos run command sequences only. Python 3.15, Scrapli 2.
> https://github.com/narrowin/networka
>
> I'm interested in what you'd need before you'd try it on your network.

### 3.6 Hacker News

Title: `Show HN: Networka – a CLI to run commands across network devices over SSH`

URL: `https://github.com/narrowin/networka`

First comment, posted by you right after submitting:

> I'm a network engineer at narrowin. Most automation tools ask you to write
> something first: a playbook, a Python file, an inventory in their format.
> Much of the daily work is smaller than that: run one command on thirty
> switches, keep the output, look at what changed after the maintenance
> window.
>
> Networka does that from the shell. `nw run <group> "<command>"` runs over
> SSH, `--store-results` saves the output, `nw diff` compares a device with
> it later. It reads your SSH config or a Nornir SimpleInventory. On RouterOS
> it also stages firmware for a group and reboots the group at one instant,
> then checks each device.
>
> It is beta, Apache 2.0, Python on Scrapli 2. RouterOS and Cisco IOS/IOS-XE
> are implemented, other platforms run command sequences only. I'd like to
> know where it falls short for your network.

### 3.7 LinkedIn

> We've open-sourced Networka, the CLI we built for daily work on networks.
>
> One command on a whole group of devices, the output saved, and a diff after
> the maintenance window, without writing a playbook first. On MikroTik
> RouterOS it also stages firmware for a group and checks every device after
> the reboot.
>
> Apache 2.0, free, no paid tier.
> https://github.com/narrowin/networka
>
> If you run MikroTik or Cisco IOS-XE, try it and tell us what is missing.

## 4. What the research says about stars

- None of 21 READMEs of projects with traction (uv, ruff, lazygit, bat,
  netbox, containerlab and others) asks for a star in its text. Typer asks
  on a "Help Typer" docs page; NetBox shows a stars badge.
- The new README has a stars badge and one line in its Community section.
  Leave it at that.
- Never offer anything for a star, and print no star line from `nw`. GitHub's
  acceptable use policies forbid inauthentic activity, and a project that
  gated support on stars drew strong criticism on Hacker News.
- A survey of 791 developers found that three in four look at the star count
  before they use or contribute to a project
  (https://arxiv.org/abs/1811.07643). A study of the top 100 repositories
  found that a third of them do no promotion at all
  (https://arxiv.org/abs/1908.04219).

## 5. What to watch

- Referrers and clones: https://github.com/narrowin/networka/graphs/traffic.
  GitHub keeps 14 days, so look after each post.
- Installs: the PyPI download count on https://pepy.tech/.
- Answer every comment and issue within a day in the week of a post. A
  visitor's first issue that gets a reply is worth more than the post.
