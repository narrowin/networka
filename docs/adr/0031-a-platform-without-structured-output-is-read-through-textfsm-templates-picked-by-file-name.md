# A platform without structured output is read through TextFSM templates picked by file name

This amends [ADR 0013](0013-device-state-is-read-as-the-device-s-own-json-not-parsed-from-text.md) for platforms that return no JSON, XML or other structured form of their state.
Networka reads such a platform's replies through one TextFSM template per reader command, picked by the reader by file name and never looked up from an index.
The template comes from ntc-templates where ntc's template is good, and from Networka where ntc has none or one that measurably reads wrong values.
Networka's own templates end every state in `^. -> Error`, so a line the template does not know is an error, not a skipped line.
The ntc templates do not all do so; for each, the normalizer applies a reply rule to each value it reads, so a reply that a template reads loosely gives `error`, not another value.
A normalizer raises `ValueError`, and the check gives `error`, for an empty reply, `%` error text, a line the template does not know, no row, a row that does not name the requested object, or a reply that disagrees with itself, such as a count it gives of its own rows.
An absence, such as no MAC table entry, needs a second read that proves the object exists.
Networka's templates ship in the platform's package, Networka depends on `textfsm` and on `ntc-templates`, each pinned to one version, and the clean-install script checks that the installed wheel loads both kinds of template.
The first such platform is Cisco IOS XE (`cisco_iosxe`).

## Why

Cisco IOL, the IOS XE image containerlab runs, gives CLI text only.
Measured on IOL-L2 17.18.2 on 2026-12-11: `| json` and `| xml` are rejected, `| format` covers only `show ip interface brief`, and NETCONF and RESTCONF are absent.
Intent for these switches therefore has to read text, and replay has to turn saved text into the same verdict on every Networka version that reads it.

The operator decided on 2026-12-11 that ntc-templates is used wherever its template is good, as templates written for one lab read fewer real replies than templates maintained against many devices.
Each of the 12 reader commands was measured with ntc's and Networka's template on the real IOL replies recorded through `intent.read`, and on cuts, inserted unknown lines, another command's reply and `% Invalid input`.
ntc-templates 9.4.1 is used for `show version`, `show interfaces <interface>`, `show interfaces <port> switchport` and `show vlan id <N>`, each with a reply rule:

- `show version`: version, hostname and configuration register must all be read, or a reply that lost its first lines reads as version `''`.
- `show interfaces`: the link and line protocol status must be one Networka knows, as ntc reads `is reset` as a status.
- `show interfaces switchport`: ntc does not read native VLAN tagging, so the normalizer reads the one administrative line and an operational line that disagrees with it is an error.
- `show vlan id`: ntc reads the not-found reply as no row, so the normalizer reads that line before the template.

Networka keeps its own template for the other 8: ntc has none for `show interfaces trunk`, `show lacp internal`, `show lacp neighbor` and either spanning-tree command, and ntc's ping, MAC table and EtherChannel templates read wrong values on measured replies.
ntc's ping template does not read the total of `(x/n)`, so a success line of a ping cut short reads as a wrong count; its MAC table template reads the real empty table as no row and a cut entry as port `P`; and its EtherChannel template drops members around an unknown line unless three reply rules re-implement Networka's template.
Networka's templates use ntc's value names where ntc has a template for the command.

## Considered options

- **ntc-templates through its index (`parse_output`, `clitable`).** Rejected: the index matches command prefixes, and on recorded IOL replies it sent `show interfaces trunk`, `show spanning-tree summary` and `show spanning-tree vlan 10 detail` to the wrong template, which returned no rows and no error. The ntc files are read by file name instead.
- **ntc-templates without an exact pin.** Rejected: a newer ntc template could change a replayed verdict, so an ntc upgrade is a deliberate change, rerun against saved evidence.
- **Only Networka's own templates.** Rejected by the operator: ntc reads more real IOS XE forms for the four commands it is used for, such as the Catalyst 3850 version line and Catalyst switchport lines.
- **Genie parsers.** Rejected: Genie needs pyATS, about 517 MB installed, and has no wheel for Python 3.15, which Networka supports.
- **TTP templates.** Rejected: nearly every template would be new, and TTP has no default that turns an unknown line into an error.
- **Regular expressions in each normalizer.** Rejected: a template lists the accepted lines of a reply in one file per command and refuses any other line. The normalizer decides from the template's rows, and reads the reply text itself only for a line the template leaves out, such as the administrative native VLAN tagging line (amended 2026-12-11).

## Consequences

Adding a platform without structured output means picking, per command, an ntc template with its reply rules or a template of its own beside its readers and normalizers, with recorded replies as test inputs and an `error` case for an empty reply, `% Invalid input`, a reply cut short and another command's reply.
Networka's own template accepts only the lines its author has seen or written down, so a new IOS release or image can give `error` until it accepts the new lines.
An ntc template accepts lines it does not know; the reply rules, not the template, keep a new image from giving a pass from text Networka does not know for the values the normalizers read.
Upgrading ntc-templates means rerunning the saved evidence and the tests of every command read through an ntc template.
ADR 0013 still governs every platform that returns structured state.

## Amendment of 2026-12-11

The `gateway_group` and `routing_neighbour` checks add three reader commands, so ntc-templates is now used for six commands and Networka's own template for nine.

- `show standby <interface> <group>` uses ntc's `cisco_ios_show_standby.textfsm`. Its reply rules require one row, for the interface and group asked for, with the `Group name` line, a known state, a virtual IP and a priority.
- `show ip ospf neighbor` uses ntc's `cisco_ios_show_ip_ospf_neighbor.textfsm`. Its reply rules require the column header first, one row per remaining line, and an interface that looks like a whole name.
- `show ip ospf | include Routing Process` uses Networka's own template, as ntc has none.

## Amendment of 2026-12-11: templates capture, normalizers decide

The operator decided on 2026-12-11: "We want to keep the templates really simple and do the logic in Python."
Networka's own template only names the lines of a reply and captures their values: `Value` lines, `Filldown` or `List` only as the plain capture of a section's fields or a line's values, one rule per kind of line, `-> Record` on the line that ends a row, states only to walk a fixed header or trailer, such as the MAC table's title, underline, column names and column rule, and the blank lines after its total, and `^. -> Error` for a line it does not know.
It uses no `Continue` rules, no `Clear` or `Clearall`, no `EOF` state, no `Required` and no row that exists only for a check.
The normalizer joins a wrapped line to its row, splits tokens such as `Et0/1(P)`, decides whether a row and the reply are whole, cross-checks the counts IOS prints, and gives every error with its reason.

The `show spanning-tree vlan <n> detail` template records a port's edge and guard lines as rows of their own, although none of these lines ends a row, so that a value never carries over to the next port; the normalizer joins them to their port.
With `-> Record` only on the `BPDU: sent` line and no `Clear`, a port block that lost its `BPDU: sent` line would lend its edge and guard values to the next port, and the normalizer could not see that.
The operator agreed on 2026-12-11 to keep the spanning-tree reply read this way (the amendment below, point 3).

- `show etherchannel summary`: each group line and each wrapped member line is a row with the `port(flags)` text; the normalizer joins and splits them instead of sixteen positional `Continue` rules.
- `show spanning-tree vlan <n> detail`: the bridge row ends on its `aging` line, and each port line, edge line, guard line and `BPDU: sent` line is a row (as above); the normalizer joins a port's rows and rejects a block without its `BPDU: sent` line, naming the port, instead of `Clear`, `Clearall` and an empty `EOF` state.
- `show lacp neighbor` and `show lacp internal`: no row for the group header alone and no `Required`; the normalizer reads the member rows of the group.
- `show interfaces trunk`: each port line and wrapped list line is a row; the normalizer joins a wrapped list and rejects a line that does not fit its section, instead of `Continue.Record`.
- `show mac address-table address`: no `Filldown,Required` column rule; the template still walks the header, captures the column rule as a plain value and accepts only blank lines after the total; the normalizer requires the total as the last row and equal to the entry count, and the column rule for a reply without an entry.
- `ping` and `show spanning-tree summary`: no `Required` and no done state; the normalizer requires the success line, or the mode and total lines.

On the recorded replies cut at every character, without their first lines, without or with a doubled line, with an unknown line, or replaced by another command's reply, every reply that gave `error` before still does, and every other reply gives the same value.
A few damaged replies that passed before now give `error`: a doubled `BPDU: sent` line, or an edge, guard or `BPDU: sent` line outside a port's block, a port block without its `BPDU: sent` line, as when a port line is doubled or the reply is cut inside a port block, which now also stops the reply answering for its bridge and its other ports, and a doubled EtherChannel count line.

## Amendment of 2026-12-11: typed rows, reply rules and value readers

The operator was asked four points as yes or no on 2026-12-11 and answered: "yes to all four, go implement".

1. Every template has a row type, a `TypedDict` that names the values its normalizer reads, and a normalizer reads rows only through it, so mypy refuses a misspelled value and a text compared with a number. Pydantic stays out of the path from a reply to a field; it stays for the configuration and inventory files people write.
2. A condition a normalizer places on a reply is a **reply rule**. "Guard" names only the spanning-tree protection of a port.
3. A reply damaged inside one spanning-tree port block gives `error` for the bridge and for every port, as built on 2026-12-11.
4. A normalizer reads every number it takes from a reply through one reader and every address through another, and each gives Networka's reason. The number reader accepts ASCII digits without a leading zero, at most ten, within a range given where it is called. A count IOS prints is compared as text with Networka's own count of the rows.

### Why

Five ways to carry the Python layer were built on the same commands and measured on the recorded replies, on 57,879 changed values in 103 real replies and on up to 3.8 million damaged copies.
No Pydantic design refused a reply that the plain normalizers accept, as its constraints repeated the rules the normalizers already apply; each added 118 to 205 code lines for three to five commands, where row types added 53 for three, and each had one fault of its own, such as a crash on a damaged reply or a coding mistake that reads as an `error` verdict.
Pydantic's own number reading changed outcome in 2.7.0 and again in 2.7.1, its messages carry a URL with its minor version, and its version policy promises only the `type` of an error, so a verdict or reason resting on it could change with a Pydantic release, against [ADR 0006](0006-replay-judges-saved-evidence-again-and-must-give-a-byte-identical-result.md).
Row types cost 114 code lines for the fifteen templates and nothing at run time; mypy caught four of four planted mistakes that it missed on plain dict rows, and all 57,982 outcomes stayed the same.

Before the readers, three calls let text Networka did not write into a reason: `ipaddress` for an OSPF neighbour ID and for a ping destination, and `int()` on a number of more than 4300 digits, where the same reply gave a value under `-X int_max_str_digits=0`.
With the readers, on the same 57,879 changed values: 150 wrong values now give `error`, 129 damaged replies that still gave the real value now give `error`, 127 reasons changed from Python's text to Networka's and 32 to the reader's sentence, and none of the 103 real replies changed.
627 wrong values are still returned. Most come from a doubled line whose last value wins, a line of another object merged in, an ntc regex without an end anchor, or a number changed into another one in range, which no rule on a single value can see.

### Considered options

- **Pydantic records that validate each row** (strict mode, own validators, reasons in a table or in `Annotated` metadata). Rejected: no extra refusal, more code, and the two advocates asked to build the strongest version would not adopt their own design.
- **Plain dict rows.** Rejected: mypy checks nothing a normalizer reads from a row.
- **Known-word and pattern rules for the version, the hostname and interface names.** Left out: the operator agreed to the readers only. In the measurement a set with these rules refused 232 wrong values where the readers refuse 150.
