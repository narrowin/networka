# Discover and validate Networka checks from the installed CLI

Status: shipped in Networka 0.9.0 (2026-12-15), in commits `a0f1a78`,
`0966ef6`, `43f7e30`, `2cac63b`, `79a3005`, `7e8ee02` and `0753e76`. The
verification records are in [2026-12-14/](2026-12-14/). The final
independent review was stopped by the operator on 14 December 2026 and was
not completed; `2026-12-14/tofarev-7e8ee02.txt` records where it stood.

The text below is the spec as written before implementation on 14 December 2026. Its launch settings and its Handoff section are kept as the record of how the work was started; they are not instructions for new work.

**Execution after approval.** The parent session coordinates only. Launch each Codex implementer, verifier and reviewer with `model="gpt-6.2-sol"`, `reasoning_effort="high"` (ceiling) and `fork_turns="none"`. Use up to three workers at once. Check the available models at launch and record the actual settings. Report an unavailable setting before substituting anything. Claude runs separately through ToFaRev for the final independent review. See the handoff below for the launch request, file ownership, live loop and release criteria.

Each platform owns the exact intent items it accepts. The installed CLI uses those definitions to answer three questions. Which checks can I use? What can I write under `params` and `expected`? Will Networka accept this file for my inventory?

## Operator decisions

- Deliver the change together. Older files, commands, SDK calls and saved runs carry no backward compatibility requirement. Avoid aliases, migration code and version branches for older inputs. A run saved with the new implementation must replay byte for byte with that implementation.
- Use SDCio's model selection and Arista AVD's approach to deriving validation and documentation from the same inputs. Share only parts with identical meaning. Each platform declares its own capabilities.
- Coordinate implementation through subagents working from this spec after the design is agreed.

## Problem statement

An engineer wants to verify that `switch1` has carrier on `ether2` and that LACP lets it send and receive traffic. Today the engineer needs to know two check names, two ways to name the same port and two shapes for `expected`. A separate reference can disagree with the installed CLI.

## Solution

Let the engineer or an LLM ask that installation which checks it provides, inspect one, then validate the file before a run. Give editors the same rules as JSON Schema. A contributor who adds a field should describe it once, implement the reading and demonstrate it on a named platform and release. The CLI, file validation and reference should pick up that change together.

## User stories

1. As an engineer with an empty directory, I want to list platforms so I can start with a fresh installation.
2. As an engineer with inventory, I want to look up `switch1` so I can use the platform that validation selects.
3. As an engineer who knows RouterOS, I want to explore checks before creating an inventory so I can plan a lab.
4. As an engineer checking `ether2`, I want to distinguish carrier from LACP so I can verify both.
5. As an author, I want to inspect required and optional inputs, ranges and conflicts so I can write a valid item.
6. As an author, I want to see the allowed fields and types of `expected` so I can state exactly what matters.
7. As an engineer, I want to see when a field depends on live state so I can interpret an error correctly.
8. As an engineer using an LLM, I want a small, machine-readable answer about one check so the model can use my installed version.
9. As an editor user, I want a schema that works on my laptop without a network so I can complete YAML as I type.
10. As an author of a mixed lab, I want RouterOS and Linux items in one file so each device can contribute its own state.
11. As a lab operator, I want the same diagnosis for an item in an intent file, the lab file or a step so I can correct it at its source.
12. As a lab author, I want to see the choices for a step and its action so I can write tests without studying the loader.
13. As a maintainer, I want each supported field defined once so a change reaches the CLI, validation and documentation together.
14. As an operator, I want to replay the evidence of a new run with the same installation so I can reproduce the verdict without device access.

## What works in the inspected checkout

Checked Networka `375f411` with the local documentation edits present. The checkout's CLI reports 0.8.2. The [editor schema generator](../../src/network_toolkit/config.py) covers network, device and group configuration. [Intent](../../src/network_toolkit/intent.py) already has most of an input schema in Python. `Check` names required and optional parameters and the shape of `expected`. Parameter functions, allowed words, platform checks, readers, normalizers and platform rules complete the picture.

Both [intent validation](../../src/network_toolkit/commands/intent.py) and [lab test validation](../../src/network_toolkit/commands/test.py) call `intent_problems`. A [lab file and test file](../../src/network_toolkit/labtest.py) add rules for streams, steps, actions, limits and references between files.

### Results from the existing CLI

I ran the installed commands through `uv run --locked --no-sync` with the Small lab inventory in `tests/small-bonded-peer-link/lab/devices.yml`. These results cover file validation only.

| Input | Observed result | Design consequence |
| --- | --- | --- |
| The two items below | Exit 0, two valid items | Use these as the first authoring example. |
| RouterOS `bridge_port`, bridge `bridge`, port `ether2`, `expected: {loop_guard: false}` | Exit 0. The [RouterOS normalizer](../../src/network_toolkit/platforms/mikrotik_routeros/intent.py) omits this field. The [existing evaluation example](../../tests/test_platforms_mikrotik.py) shows the error. | Describe field support for each platform. A missing field cannot establish `false`. |
| RouterOS `ping`, `dest: 192.0.2.1`, `count: 3` | `expected: {sent: 3}` exits 1. `{received: 3, reachable: true}` exits 0. The local draft reference lists all three. | Derive allowed inputs from validation. A normalizer can return more fields than an item can request. |
| Small lab test `peer-bond-member-loss-and-primary-reboot` | Missing `CHR_VERSION` exits 1 at lab file line 12. With the campaign version `7.26beta7`, `nw test check` exits 0. | File validation must still expand variables, read the referenced lab file and resolve each device. |

## What to reuse

Define Networka's own input model in Python. Use standard [JSON Schema Draft 2020-12](https://json-schema.org/draft/2020-12) as the exchange format. Keep the YAML item keys `device`, `check`, `params`, `expected` and optional labels `name` and `source`. Engineers can keep writing the same two items shown below.

Use the existing [configuration schema generator](../../src/network_toolkit/config.py) as a precedent. Prefer strict Pydantic input models or type adapters for author-supplied structures. Derive validation schemas from those types. Give each platform explicit control of the inputs it accepts. Keep Networka's reader, normalizer and evaluation logic responsible for replies and verdicts. [Pydantic validation schemas](https://docs.pydantic.dev/latest/concepts/json_schema/) · [Strict mode](https://docs.pydantic.dev/latest/concepts/strict_mode/) · [ADR 0031](../../docs/adr/0031-a-platform-without-structured-output-is-read-through-textfsm-templates-picked-by-file-name.md)

### Why the device models cannot answer an intent question

Arista AVD's EOS configuration field `spanning_tree_guard` selects `loop`, `root` or `disabled`. Networka's IOS XE item `expected: {loop_guard: false}` asks a narrower question. Both an interface with root guard enabled and one with both guards off satisfy that expectation. Replacing it with `disabled` would reject the first state. RouterOS exposes neither of these guard fields through its Networka normalizer. [AVD Ethernet interface schema](https://github.com/aristanetworks/avd/blob/devel/python-avd/pyavd/_eos_cli_config_gen/schema/schema_fragments/ethernet_interfaces.schema.yml#L1028-L1030) · [IOS XE normalizer](../../src/network_toolkit/platforms/cisco_iosxe/intent.py)

Use external device models as references for meanings, value ranges and naming when adding a platform. Verify the specific reader and normalizer can supply the value before declaring it. Networka needs no format converter, imported schema files or custom schema language for this design.

### Practices to carry over

| Project | Practice to adopt |
| --- | --- |
| SDCio | SDCio selects a schema by provider and version and defines separate schemas for platforms with different capabilities. YANG lets a model explicitly include a reusable group of fields. Networka can use the platform from inventory and the installed package version. Record evidence for specific OS releases separately. [Schemas](https://docs.sdcio.dev/user-guide/configuration/schemas/) · [sdc-lite](https://docs.sdcio.dev/cli-tools/sdc-lite/) · [YANG groupings](https://www.rfc-editor.org/rfc/rfc7950.html#section-7.12) |
| Arista AVD | AVD Design and EOS Config have distinct schemas. Contributors describe EOS features in fragments that build into the EOS Config schema. Use small, composable definitions to drive validation and the reference. AVD's own schema dialect and type conversion would require extra handling for Networka's exact types and nullable values. [PyAVD](https://avd.arista.com/stable/docs/pyavd/pyavd.html) · [AVD input validation](https://avd.arista.com/6.2/docs/contribution/input-variable-validation.html) |
| Arista ANTA | ANTA associates a particular check with its expected input structure. Apply that pattern at the level of a Networka check on a particular platform. The inventory device and exact expected state belong to the Networka item. [ANTA catalog](https://anta.arista.com/stable/usage-inventory-catalog/) |
| Kubernetes and Ansible | Let a user list names, then request a short explanation or example for one name. This also bounds how much an LLM needs to read. [kubectl explain](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_explain/) · [ansible-doc](https://docs.ansible.com/projects/ansible/latest/cli/ansible-doc.html) |
| Terraform | Give automation versioned JSON with explicit required and optional inputs. Distinguish the output format version from the installed software version. [Provider schemas](https://developer.hashicorp.com/terraform/cli/commands/providers/schema) |

Networka already has a local source of platform behavior. Keep exact YAML values, inventory selection and reading device state as specified in [ADR 0002](../../docs/adr/0002-a-test-is-a-yaml-file-of-exact-values-and-running-it-needs-no-ai.md), [ADR 0003](../../docs/adr/0003-a-lab-test-pushes-no-configuration-and-state-checks-prove-the-lab-state.md) and [ADR 0017](../../docs/adr/0017-networka-uses-scrapli-2-and-takes-the-platform-from-the-inventory-without-autodetection.md). That makes local discovery possible without running a schema service or importing OS configuration trees.

## Authoring workflow

Start from the inventory device or a platform name. Both examples show excerpts of proposed output. In a lab repository, use its pinned installation.

```console
$ uv run --locked nw intent checks --device switch1 --config devices.yml
switch1 → mikrotik_routeros (inventory)
interface_up   Carrier on an interface
lacp_member    LACP flags on the local and partner sides of a bond member

$ uv run --locked nw intent checks lacp_member --platform mikrotik_routeros
Required params   bond (string), member (string)
Optional params   none
Expected          one or more booleans, compared on both sides
Fields            activity, timeout, aggregation, synchronization,
                  collecting, distributing, defaulted, expired
Example params    {bond: peer-bond, member: ether2}
```

The detail view includes a copyable item. Label example values as examples. The engineer supplies actual names and the state the design requires.

```yaml
- device: switch1
  check: interface_up
  params: {interface: ether2}
  expected: true
- device: switch1
  check: lacp_member
  params: {bond: peer-bond, member: ether2}
  expected: {synchronization: true, collecting: true, distributing: true}
```

Save these items as `intent.yaml` next to `devices.yml`. The existing command is `uv run --locked nw intent check intent.yaml --config devices.yml`.

### First acceptance example

Choose `bridge_port` on `switch1` in the Small lab inventory. Its `device_type` is `mikrotik_routeros`. The following item illustrates a mistake the installed CLI must catch before reading the device.

```yaml
- device: switch1
  check: bridge_port
  params: {bridge: bridge, port: ether1}
  expected: {loop_guard: false}
```

The intended result of `nw intent check` is exit 1 with a diagnostic like this on stderr.

```text
intent.yaml item 1: switch1 (mikrotik_routeros), bridge_port
Unknown field expected.loop_guard. Allowed fields: forwarding, role, edge, bpdu_guard.
```

Changing the expectation to `{forwarding: true}` passes input validation. That result says the question can be asked. The reading determines whether the port forwards. For an IOS XE inventory device, use `{bridge: vlan10, port: Ethernet0/1}`. The original `{loop_guard: false}` is a valid expectation there.

### Discovery and output

- With no arguments, `nw intent checks` lists the installed intent platforms and shows how to continue. With one selector it lists sorted check names and descriptions. Adding a check name shows its complete input rules, meaning, example and conditions that require a device reading.
- `--device` uses the same inventory configuration, additional inventories, name resolution and ambiguity handling as intent validation. `--platform` works with an empty working directory and skips inventory loading. Reject conflicting selectors, a check name without a selector, a group, an unknown name or a device missing `device_type`. Name the problem and an applicable next command.
- Add `--json` to either list or detail for an LLM. Emit `format_version` (initially `"1.0"`), `networka_version`, `commit` when known, and the selected `platform` and `device` when applicable. Use `platforms` for sorted platform names, `checks` for sorted pairs of `name` and `description`, or `check` for one object with `name`, `description`, `schema`, `example` and `conditions`. The schema and example each describe one item. Conditions are a list of strings. Keep access details private. Success prints JSON alone on stdout and exits 0. Failures write diagnostics to stderr and exit nonzero.
- Proposed `nw intent schema --platform mikrotik_routeros` prints a self-contained JSON Schema for a whole intent file restricted to that platform. For a mixed file, bare `nw intent schema` accepts an item if it matches at least one complete platform definition. Inventory validation selects the actual platform for each named device. Use the scoped detail query for an individual device.
- Proposed `nw test schema lab` and `nw test schema test` print the respective file schemas. All schema commands emit plain JSON suitable for redirection. Keep the installed package as the source, following [CLI decision D16](../cli-streamline/spec.md). Use explicit file associations in a lab repository to avoid applying one schema to every YAML file.

### What “supported” means

| What can be known | Example | Behavior |
| --- | --- | --- |
| Installed platform implementation | The RouterOS normalizer supplies `bpdu_guard`. IOS XE also supplies `root_guard` and `loop_guard`. | List the fields declared by the selected platform. Use that same definition to validate the item. |
| Restrictions on inputs | Linux `ping` accepts either `interface` or `vrf` or neither. IOS XE `bridge_port` requires a bridge such as `vlan10`. | Show the rule beside its parameters and apply it during validation. [Linux](../../src/network_toolkit/platforms/linux/intent.py) · [IOS XE](../../src/network_toolkit/platforms/cisco_iosxe/intent.py) |
| Conditional state | Linux can report the LACP partner MAC for a member in the active aggregator. The normalizer never supplies partner priority. | Allow `mac` and explain the condition. Exclude `priority` on Linux and Cumulus Linux. |
| Device and release evidence | Whether `ether2` belongs to `peer-bond`, or whether a particular OS release returns usable replies | Require a reading. Cite a named model, OS release, check and saved run for any verification claim. Keep missing evidence as ERROR under [ADR 0014](../../docs/adr/0014-a-check-has-three-verdicts-and-missing-evidence-never-passes.md). |

## Implementation decisions

### 1. Resolve the platform first

Each platform declares its own complete set of checks. A shared check name tells an engineer what state is being compared. The selected platform determines which inputs it accepts.

| Platform | Check | Allowed fields of `expected` |
| --- | --- | --- |
| RouterOS | `bridge_port` | `forwarding`, `role`, `edge`, `bpdu_guard` |
| IOS XE | `bridge_port` | `forwarding`, `role`, `edge`, `bpdu_guard`, `root_guard`, `loop_guard` |

The two definitions can reuse the Boolean type for `forwarding` and the code that compares requested fields. IOS XE owns the two additional fields. Adding a field on one platform changes only that platform. Reuse a complete definition only when all its rules coincide and each platform explicitly selects it.

Start with `interface_up`, `lacp_member`, `bridge_port` and `ping`. Together they exercise a scalar, a selection of fields, platform differences and optional parameters. Carry them through discovery and validation before migrating the remaining checks. Publish the list only after every installed check is covered.

1. Associate each platform's check with a short explanation, example, declared input types, ordered reader arguments, reader, normalizer where applicable and evaluation function. Carry over the existing allowed words as constraints on the corresponding fields. Distinguish enforced choices from examples of what a device might return.
2. Define ranges, choices and patterns once on the input types. Reuse them in validation and export. Keep special checks such as address parsing in Python. Pair a rule that needs code with a description for the CLI and a schema constraint where expressible.
3. Resolve the platform first, then look up the check in that platform's declarations. Check each declaration against its reader and normalizer. Use the Linux implementation for `cumulus_linux`. Replace the current requirement in `claim()` that every occurrence of a name have an identical shape. A field shared across platforms keeps its meaning and type.
4. Keep platform-specific parameters, allowed values and conditions beside the platform implementation. Resolve each item as a complete unit. Combining fields from different platforms into one permissive list would let an item pass even if no platform could evaluate it. A missing declaration means the platform offers no such check, even when similarly named functions exist.

### 2. Apply the rules before device work

Load YAML strictly and check the common item keys. When inventory is available, resolve the device before validating platform inputs. Validate against the selected definition and report the item location, device, platform, offending field and valid choices. Use this path for intent validation, runs, SDK and upgrade callers. A standalone load without inventory can check the possible complete definitions. Defer the device-specific decision to inventory resolution.

Use one traversal for lab `state[].checks[]` and step `check_state[].checks[]`. Use it in `nw test check` and when validating the files supplied to `nw test run` before starting the first action. A late invalid item therefore stops the whole invocation. Preserve the existing meaning of `LabTest.items()` for the state checks that run before and after a test.

**Replay.** Use the platform saved with each reading's device. Judge new runs from their own saved evidence without consulting today's inventory or environment. Compare the results and reports byte for byte. [ADR 0006](../../docs/adr/0006-replay-judges-saved-evidence-again-and-must-give-a-byte-identical-result.md)

### 3. Expose discovery and JSON Schema

Build a structured result in Networka and keep Typer and Rich presentation in `commands/intent.py`. Generate JSON Schema Draft 2020-12 from the resolved inputs. Reuse local `$defs` and `$ref`. For a mixed file, group variants by check name and allow overlapping platform variants with `anyOf`. Use a constant check name, closed mappings, required keys, optional keys, nonempty field selections, arrays, nullable values and allowed words as applicable. A check with zero required parameters may omit `params`. [Schema composition](https://json-schema.org/understanding-json-schema/structuring)

Keep strict YAML loading and final CLI validation. An editor can lose duplicate keys before validation, and JSON Schema treats `1.0` as an integer where Networka requires an integer value in YAML. Document those limits in each schema description. [JSON Schema numeric types](https://json-schema.org/understanding-json-schema/reference/numeric)

### 4. Extend the same approach to lab and test files

Start from `LAB_FIELDS`, `TEST_FIELDS`, `STEP_FIELDS`, `STATE_CHECK_FIELDS` and the action choices in `labtest.py`. Add structural types beside those definitions. Reuse the item schema in both locations. Describe streams, limits, log rules, watches and the alternatives for cable changes and actions. Include nested rules owned by the existing lab modules before advertising full file coverage.

The schemas describe expanded YAML. Keep environment expansion, matching stream names across files, action ordering and inventory validation in `nw test check`. Deployment determines actual nodes, cables and reboot targets. Replay reads the saved expanded files under [ADR 0026](../../docs/adr/0026-test-and-lab-files-take-environment-variables-and-a-run-saves-them-expanded.md).

### 5. Make the result easy to maintain

Keep the worked carrier and LACP example in the guide. Lead the intent page with the lookup commands. Generate platform tables from the same definitions through the existing documentation workflow. Keep explanations and device evidence in the relevant guides. Reconcile the local drafts with their author. Regenerate CLI help and review the generated diff. Document the change to accepted fields and the correction for affected files in the changelog under [ADR 0030](../../docs/adr/0030-the-operator-decides-when-to-release-and-the-changelog-decides-the-version.md).

For a new check, declare its inputs and example on the platform, implement the reader and normalizer, then validate, run and replay on a named release. Regenerate the reference. Reuse existing fields or comparisons where the meanings match.

## Testing decisions

Use the installed CLI as the primary way to check behavior. Check inputs, exit status, output and saved results. Exercise the existing SDK entry points where they bypass the CLI. Use the existing intent checks for RouterOS and IOS XE run and replay, platform checks for reply handling, and lab checks for mixed state and steps. Validate exports independently with a Draft 2020-12 validator. Use existing checks and real files for this change.

Before implementation, 222 existing checks passed across intent, RouterOS, IOS XE and lab behavior with Python 3.15.2. One lab check needs a local loopback socket. The CLI accepted the single `loop_guard: false` item on `switch1` with `ether1` too. The existing RouterOS check for that port confirms that evaluation cannot supply the field.

## Acceptance criteria and verification

| Verify through the normal entry points | Required result |
| --- | --- |
| From a clean installation, list platforms, look up `switch1` and look up `mikrotik_routeros` | Same checks and input rules. Platform lookup works without inventory. Discovery opens no device session. Unknown choices give actionable errors. |
| Ask for `interface_up`, `lacp_member` and `ping` in text and JSON | Boolean carrier, all eight boolean LACP flags, required and optional parameters, bounds and examples agree. The two sample items pass. `ping` takes `dest` and integer `count` (1–100). Its allowed expectations are `received` (integer) and `reachable` (Boolean). |
| Compare platform differences | The first acceptance example works in both directions. Linux and Cumulus exclude partner priority, reject simultaneous ping interface and VRF, and reject `/` in bond names and ping interface or VRF names. Preserve IOS XE names such as `Ethernet0/1`. |
| Check the same item standalone, in lab state and in a late step | The three locations agree on acceptance, give precise locations on error and reject invalid inputs before device work. A mixed inventory resolves each item independently. |
| Inspect the exports with a Draft 2020-12 validator and a YAML editor | Each schema resolves locally. Valid examples complete and validate. Unknown fields, empty field selections and wrong types fail. Confirm nullable, list and scalar alternatives and the documented YAML limits. |
| Run existing project checks and replay intent and lab evidence produced with this implementation | Existing checks pass, new runs replay byte for byte, and a second documentation regeneration yields an empty diff. Verify the packaged CLI outside the checkout. |

Use the [development checks](../../docs/development.md), existing intent, platform and lab checks, and the Small lab files above. Record results beside this spec so the requirements stay fixed during review. No new device behavior is claimed by this plan.

## Work packages

Each package has one owner. Read the matching implementation decision and acceptance row first. Record results against the installed CLI at integration. Ship together.

| Package | Prerequisite | Complete when |
| --- | --- | --- |
| P1 · Resolve one check | Implementation authorized | The same lookup selects the two distinct `bridge_port` definitions. Demonstrate the first acceptance example before extending the pattern. |
| P2 · Describe all checks | P1 | Every platform has accurate required and optional inputs, allowed values, examples and limits. |
| P3 · Validate by platform | P1 | Standalone, embedded and SDK items resolve before device work. Diagnostics identify the offending field. |
| P4 · Discover checks | P1, P5 | Platform, inventory and JSON views agree. Detail includes a copyable item. |
| P5 · Export intent | P1 | Mixed and platform-specific file schemas validate the examples using local references. |
| P6 · Maintain the reference | P2, P4 | Regeneration reproduces field lists and types, and the guide links to CLI discovery. |
| P7 · Describe lab files | P3, P5 | Lab state reuses the same item definition as intent. |
| P8 · Describe test files | P7 | Every action and step uses the correct structure and reuses intent for state checks. |
| P9 · Verify the installation | P2–P8 | CLI, exported schemas, existing checks, replays, reference and package checks agree. |

## Out of scope

Live OS discovery, a remote service, importing device configuration models, automatic changes to devices, new comparison operators, previous-version adapters and changes to other repositories.

## Handoff (completed, kept as a record)

Open a fresh session in this Networka checkout. The spec is local. The following launch request takes effect only when the operator sends it.

```text
Implement .scratch/intent-check-discovery/spec.md, including the breaking schema change.
Coordinate only. Delegate to fresh gpt-6.2-sol workers at high effort, maximum high.
Follow the waves, run the isolated Small lab loop, then run Networka review and
ToFaRev with Claude against this spec. Preserve local edits. No push or publication.
```

### Parallel work and ownership

Read the checkout instructions, fetch and compare with upstream. Record the starting commit as `BASE`, the spec checksum and initial Git status. Preserve a record of pre-existing edits, especially the untracked intent guides. Give each worker the repository path, spec, package, allowed files, dependencies and required observable results. Keep a single writer per file in the shared checkout. Return conflicts to the coordinator for sequencing.

| Wave | Owners and boundaries | Evidence before proceeding |
| --- | --- | --- |
| 1 | One P1 worker owns selection in `src/network_toolkit/intent.py` and both platform examples. | Show the same item rejected on RouterOS and accepted on IOS XE. Agree on the lookup, item definition and example that the next three workers will consume. |
| 2 | In parallel, P2 owns `platforms/`, P3 owns intent execution, SDK, `labtest.py` and `commands/test.py`, P5 owns the schema exporter. Paths below `src/network_toolkit/` are relative to it. | Resolve the two P1 examples through all three paths. Check a scalar and a multi-field expectation. Hand over the exporter and lab files. |
| 3 | P4 owns `commands/intent.py`. In parallel a single worker owns P7 then P8, including `commands/test.py` and lab definitions. | Exercise each public command. The same bad item fails standalone, in lab state and in a late step. |
| 4 | P6 owns the guides, reference generator and generated pages after P4. It can overlap P8 once P4 is stable. | Regenerate twice and compare. Verify the reference against installed CLI output. |
| 5 | One P9 integration worker reconciles shared files, dependencies, changelog and docs. Then independent workers verify the package, offline behavior and live lab on one frozen revision. | Record the final commit as `HEAD_SHA`. Account for every acceptance row and complete both reviews below. |

Workers return changed paths, commands, results and gaps. Serialize commits through the integration worker after the relevant checks. Include only feature changes and follow the repository's commit rules. If a local edit is needed for the result, identify the dependency and resolve ownership before counting it as part of the candidate. Verify that a clean installation from the committed candidate stands alone.

**Simplicity check at P1 and P9.** Trace `loop_guard` from the IOS XE definition to the validator, detail query, schema and reference. Count places a maintainer must edit to change its allowed type. Require one declaration. Show that RouterOS needs no exclusion list and that no CLI command reconstructs the rules. Remove duplicate lists, unused abstractions and extra conversion steps. Repeat the example after simplification.

### Verification loop

Use [Networka verification](../../.agents/skills/networka-verify/SKILL.md) and the acceptance table. Use existing checks and manual examples. Do not add automated suites, fixtures, harnesses or fault scripts. For each row record the revision, input, expected and actual result, exit status, evidence path and pass, fail or unverified in a dated local record beside this spec. Keep credentials and raw device replies out of that record.

1. **Offline.** Use the normal CLI, SDK and independent JSON Schema validator. Compare device and platform lookups and editor completion. Try the invalid item in all three locations before deploying a lab. Verify that the field diagnostic precedes any device access or action using the existing execution checks. A connection error cannot demonstrate rejection. Use existing IOS XE evidence for that platform and label it as recorded.
2. **Package.** Run the development checks below. Regenerate CLI, platform and intent references twice. Check for changes between generations. Repeat discovery, validation and export outside the checkout using the built wheel in a clean environment. Record the wheel hash and version.
3. **Live.** One worker runs the following procedure on the same candidate. Record the lab revision, image, actual OS release, device, test, saved directories and replay results. Limit live claims to those observations.
4. **Repeat.** For a discrepancy, keep the evidence, isolate the cause and send it to the owning worker. Require the smallest correction and a repeat of the failing example. Freeze the corrected revision and repeat P9 before final sign-off. Record blocked checks as unverified.

```sh
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy src/
uv run --locked pytest
uv run --locked python scripts/generate_cli_docs.py
uv run --locked python scripts/generate_platform_docs.py
uv run --locked --extra docs mkdocs build --strict
bash scripts/test-local-install.sh
git diff --check
```

### Live Small lab on the candidate

Use the development VM `mlag-external` from the sibling `mikrotik-mlag-testsuite` root. Read its instructions, `docs/tests/README.md` and `tests/small-bonded-peer-link/README.md` first. Run `pgrep -af "nw test"` and `sudo containerlab inspect --all`. Check the lab name, management network and subnet. Leave other deployments alone. Stop on a conflict. Use a private run directory and the lab guide's Linux environment and root settings.

The lab repository pins Networka independently. For this local loop adapt its documented `lab_nw` function in the VM shell as shown below. Confirm the paths in the VM before running it. Verify Git SHA, clean feature paths, imported package path and CLI version before deploying. Discard results from a different build. Leave the lab pin untouched. A hosted calibration verifies this change only when it selects the same candidate.

```sh
export PATH=/var/tmp/pt1-tools:$PATH
NETWORKA=/Users/md/git/narrowin/networka
VENV=$(sudo mktemp -d /var/tmp/networka-intent.XXXXXX)
git -C "$NETWORKA" rev-parse HEAD
git -C "$NETWORKA" status --short
sudo env "PATH=/usr/sbin:/sbin:$PATH" "UV_PROJECT_ENVIRONMENT=$VENV" \
  uv run --locked --project "$NETWORKA" python -c 'import network_toolkit as n; print(n.__file__)'
lab_nw() {
  sudo env -u SSH_AUTH_SOCK "PATH=/usr/sbin:/sbin:$PATH" "UV_PROJECT_ENVIRONMENT=$VENV" \
    "CHR_VERSION=$(tests/shared/chr-version)" uv run --locked --project "$NETWORKA" nw "$@"
}
lab_nw --version
```

```sh
LAB=tests/small-bonded-peer-link
NAME=small-bonded-peer-link
CONFIG="$LAB/lab/devices.yml"
TEST=peer-bond-member-loss-and-primary-reboot
mkdir -p test-results
RUN=$(mktemp -d test-results/run.XXXXXX)
lab_nw test check "$LAB/tests/$TEST.yaml" --config "$CONFIG"
sudo tests/shared/start.sh "$LAB"
```

Wait for the bonds and MLAG to form within the lab's startup deadline. Confirm the management address of the deployed `switch1` in `$LAB/lab/clab-$NAME/topology-data.json`. For standalone intent use a private inventory copy with that host and set `LIVE_CONFIG` to its path. Save the two authoring items in `$RUN/intent.yaml`. Save a second copy as `$RUN/opposite.yaml` with only the carrier expectation changed to `false`.

```sh
lab_nw intent check "$RUN/intent.yaml" --config "$LIVE_CONFIG"
lab_nw intent run "$RUN/intent.yaml" --config "$LIVE_CONFIG" --save "$RUN/before"
lab_nw intent replay "$RUN/before"
lab_nw intent check "$RUN/opposite.yaml" --config "$LIVE_CONFIG"
lab_nw intent run "$RUN/opposite.yaml" --config "$LIVE_CONFIG" --save "$RUN/opposite"
lab_nw intent replay "$RUN/opposite"
```

Check each exit separately. Both files validate. Require PASS for the first run and replay. Confirm the live carrier is up. Require FAIL (exit 1) for the opposite expectation and its replay, with the same actual reading. An ERROR or different evidence fails this check. Inspect the saved LACP flags on both sides. Continue only after explaining any discrepancy.

```sh
lab_nw test run "$LAB/tests/$TEST.yaml" --lab "$LAB/lab/clab-$NAME" --config "$CONFIG" --save "$RUN"
lab_nw test replay "$RUN/$TEST"
lab_nw intent run "$RUN/intent.yaml" --config "$LIVE_CONFIG" --save "$RUN/after"
lab_nw intent replay "$RUN/after"
```

Require a passing test, restored state and passing final intent. Verify byte-for-byte replay of `results.json` for intent and `result.json` and `report.md` for the lab test. On success or failure, destroy only the deployment this worker started with `sudo containerlab destroy -t "$LAB/lab/topology.clab.yml" --cleanup`. Inspect all deployments again and record cleanup.

### Independent review and completion

1. Freeze the candidate. List commits and changed paths for `git diff "$BASE...$HEAD_SHA"`. Reconcile with the starting status. Exclude unrelated work and disclose exclusions. Recheck the agreed spec checksum.
2. Run [Networka review](../../.agents/skills/networka-review/SKILL.md) with Matt Pocock's code-review skill. Use three fresh independent reviewers for Standards, Spec and Correctness, each with the same fixed scope. Keep their findings separate. Include the simplicity check and every acceptance row.
3. Give Claude the same revisions and spec through ToFaRev. Prepare locally first from the Networka root. Add each applicable ADR and other required standards with another `--standard`. Provide the sanitized verification record with `--context`. Check captured paths, criteria and omissions before sending. Exclude secrets, raw evidence and unrelated edits.

```sh
tofarev --backend claude --effort high --repo "$PWD" --base "$BASE" --head "$HEAD_SHA" \
  --spec .scratch/intent-check-discovery/spec.md --standard CLAUDE.md \
  --standard CONTRIBUTING.md --standard GLOSSARY.md --context "$VERIFICATION" --prepare-only
```

4. Repeat the inspected command without `--prepare-only`. Require independent coverage of the committed implementation against the spec. Map each acceptance row to code, observed evidence and any missing, partial, incorrect or unrequested behavior. Record the report location and any coverage gaps. A prepared handoff alone cannot satisfy this step.
5. Reconcile findings against the code and evidence. Return confirmed defects to the owner, then repeat verification and reviews at the corrected SHA. Report the final SHA, evidence by row, cleanup, review outcomes and residual risks. Keep completion open for any unresolved requirement, absent review or unverified acceptance row. Do not push or publish.
