# Spread the word: plan and post texts

Written 2026-12-09. The repository has 9 stars, 0 forks, no open issues and
one topic (`hacktoberfest`). The published release was 0.7.0; 0.8.0 followed
the same day.

The order matters: a visitor who arrives from a post must be able to install
and run the first command without an error. Do part 1 before any post in
part 3.

## 1. Before the first post

State on 2026-12-09, evening:

| # | Step | State |
|---|---|---|
| 1 | Release the unreleased work as 0.8.0 | Done: [v0.8.0](https://github.com/narrowin/networka/releases/tag/v0.8.0) is on PyPI since 2026-12-09. From a clean install, `uvx --python 3.15 --from networka==0.8.0 nw info system_info --platform mikrotik_routeros` prints the sequence and exits 0. |
| 2 | Push the new README and docs pages | Done. |
| 3 | Record a new demo GIF | Done: `docs/assets/gifs/networka-demo.gif`, from the tape beside it, on the lab's MLAG pair. |
| 4 | Set the GitHub topics and description | Done. |
| 5 | Upload a social preview image | Yours: upload `docs/assets/images/social-preview.png` under Repository Settings → General → Social preview. GitHub offers no command for it. |
| 6 | Open issues labelled `good first issue` | Dropped 2026-12-11: #59 fixed in 741bf60; #60 to #63 closed as not planned, because no user asked for them. |
| 7 | The "Production ready" card of the docs home | Done: it now says what is checked. |

### 1.1 What the done steps left behind

- **Demo.** `PATH="$PWD/.venv/bin:$PATH" vhs docs/assets/gifs/networka-demo.tape`
  records it again; `.scratch/demo-recording/README.md` says what it needs.
- **GitHub.** The description is "Network automation CLI: run commands,
  check intent, test changes in a lab and upgrade with checks. Python,
  multi-vendor, with saved evidence." The topics are network-automation, networking,
  network-engineering, mikrotik, routeros, cisco, ssh, cli, python,
  containerlab and hacktoberfest.
- **Issues.**
  - narrowin/networka#59: `nw run` on an address needs `--interactive-auth`
    when no configuration directory exists (bug).
  - narrowin/networka#60: config backup for Arista EOS.
  - narrowin/networka#61: config backup for Juniper Junos.
  - narrowin/networka#62: `nw diff TARGET config` for Cisco IOS-XE.
  - narrowin/networka#63: state checks for one more platform, readers and
    normalizers for Arista EOS.

## 2. The reply in the Slack thread

For the thread where someone asks which open-source network automation
project needs contributors. Short: who it is for, what it does, what we aim
for, and how we use it with containerlab.

> If you like Python and CLI tools, Networka might be interesting for you:
> https://github.com/narrowin/networka
>
> It's a CLI for network engineers: run commands across devices, check
> device state against what you planned, and upgrade a group of devices with
> checks before and after the reboot. What we aim for is that every result
> comes with saved evidence you can judge again later.
>
> We use it a lot with containerlab for fully automated tests. The MikroTik
> MLAG test suite is the example: it takes cables down and reboots switches
> in a lab that runs real RouterOS and measures how long traffic stops.
> That's how we track down bugs and get to configurations that work.
> https://github.com/narrowin/mikrotik-mlag-testsuite
>
> The checks exist for RouterOS and Linux so far. More platforms, docs and
> tests are where help is welcome.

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

Title: `Networka: open-source CLI to upgrade a group of RouterOS devices and check every port afterwards`

> We work on RouterOS networks and wrote a CLI for the part of a change
> that worries us most: did everything come back? It is open source
> (Apache 2.0) and free.
>
> - `nw firmware stage` uploads the packages for a whole group and verifies
>   each file against its SHA-256. `nw firmware apply` reboots the group at
>   the same instant, then checks that every device runs the planned release
>   and that every Ethernet port is as it was before: status, rate, duplex,
>   SFP module. A difference fails the upgrade and names the port. The plan
>   states whether RouterBOOT is upgraded or kept.
> - `nw intent run` checks device state against a YAML file of exact values:
>   MLAG peer, LACP members, bridge ports, VLANs, spanning tree. It reads
>   RouterOS's own JSON (`:serialize to=json`), not screen output, and saves
>   every reply, so a result can be judged again later.
> - We use it with containerlab and the CHR image to test MLAG
>   automatically: cables down, switch reboots, and the outage measured with
>   pings every 100 ms. The results per RouterOS release are here:
>   https://github.com/narrowin/mikrotik-mlag-testsuite
> - And the everyday part: `nw run office_switches "/system/resource/print"`,
>   `nw backup config office_switches`, `nw diff`.
>
> Install: `uv tool install networka`
> Docs: https://narrowin.github.io/networka/
> Code: https://github.com/narrowin/networka
>
> The staged upgrade needs RouterOS 7. Tell me what is missing for your
> network.

### 3.5 r/networkautomation

Title: `Networka: state checks with saved evidence, and upgrades checked before and after the reboot (Python CLI)`

> We've open-sourced the CLI we built for the work around a change.
>
> `nw intent run intent.yaml --save saved` compares device state with a YAML
> file of exact values: MLAG, LACP, bonds, bridge ports, VLANs, spanning
> tree, ping. Each item is pass, fail or error, and "could not read it" is an
> error, never a pass. It reads the device's own JSON, not CLI text, and
> saves every reply, so `nw intent replay saved` gives the verdict again
> without the devices. If you know ANTA or JSNAPy: the same idea, with checks
> that are not tied to one platform.
>
> `nw firmware apply` reboots a group at one instant and fails the upgrade if
> a port, or one of your own checks, is not as it was before the reboot.
>
> `nw test` drives a containerlab lab: cables down, reboots, and the outage
> measured with pings every 100 ms. We test MikroTik MLAG with it:
> https://github.com/narrowin/mikrotik-mlag-testsuite
>
> State: beta. The checks exist for RouterOS and Linux/Cumulus; Cisco
> IOS/IOS-XE, Arista EOS, NX-OS and Junos run commands and sequences. Python
> 3.15, Scrapli 2, Apache 2.0.
> https://github.com/narrowin/networka
>
> Which checks would you need first on your platform?

### 3.6 Hacker News

Title: `Show HN: Networka – network automation CLI with intent checks, lab tests and checked upgrades`

URL: `https://github.com/narrowin/networka`

First comment, posted by you right after submitting:

> I'm a network engineer at narrowin. After an upgrade or a change the
> question is always the same: is everything as it was? Usually that is
> answered by looking at a few commands and hoping.
>
> Networka makes it a check. You write the state you expect as exact values
> in YAML (MLAG peer connected, this LACP member in use, this port
> forwarding). It reads the device's own JSON, gives pass, fail or error per
> item, and saves what every device returned, so the verdict can be replayed
> later without the devices. A check that could not read the state is an
> error, never a pass.
>
> For RouterOS it also does the upgrade itself: it reboots a whole group at
> one instant and fails the upgrade if any port differs from before, by
> name. And against containerlab it runs fault tests, cables down and
> reboots, and measures the outage with pings every 100 ms; we test MikroTik
> MLAG that way.
>
> It is beta, Apache 2.0, Python on Scrapli 2. The checks exist for RouterOS
> and Linux so far. I'd like to know which checks you would need first.

### 3.7 LinkedIn

> We've open-sourced Networka, the CLI we built for the question after
> every change: did the network come back the way it was?
>
> It checks device state against the values you planned and keeps what every
> device returned as evidence. On MikroTik RouterOS it upgrades a whole group
> and fails the upgrade if a single port differs after the reboot. With
> containerlab it runs fully automated fault tests; our MikroTik MLAG test
> suite is built on it.
>
> Apache 2.0, free, no paid tier.
> https://github.com/narrowin/networka
>
> If you run MikroTik, Cumulus or Linux switches, try it and tell us which
> checks are missing.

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
