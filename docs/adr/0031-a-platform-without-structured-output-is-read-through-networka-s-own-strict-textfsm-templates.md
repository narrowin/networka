# A platform without structured output is read through Networka's own strict TextFSM templates

This amends [ADR 0013](0013-device-state-is-read-as-the-device-s-own-json-not-parsed-from-text.md) for platforms that return no JSON, XML or other structured form of their state.
Networka reads such a platform's replies through its own TextFSM template for each reader command, picked by the reader and never looked up from an index.
Every state of a template ends in `^. -> Error`, so a line the template does not know is an error, not a skipped line.
A normalizer raises `ValueError`, and the check gives `error`, for an empty reply, `%` error text, a line the template does not know, no row, or a row that does not name the requested object.
An absence, such as no MAC table entry, needs a second read that proves the object exists.
The templates ship in the platform's package, Networka depends on `textfsm` pinned to one version, and the clean-install script checks that the installed wheel loads them.
The first such platform is Cisco IOS XE (`cisco_iosxe`).

## Why

Cisco IOL, the IOS XE image containerlab runs, gives CLI text only.
Measured on IOL-L2 17.18.2 on 2026-12-11: `| json` and `| xml` are rejected, `| format` covers only `show ip interface brief`, and NETCONF and RESTCONF are absent.
Intent for these switches therefore has to read text, and replay has to turn saved text into the same verdict on every Networka version that reads it.
The templates were checked against IOL replies recorded through `intent.read`, including a suspended member, a lost carrier and a shut port.

## Considered options

- **ntc-templates as a dependency, looked up through its index.** Rejected: the index matches command prefixes, and on recorded IOL replies it sent `show interfaces trunk`, `show spanning-tree summary` and `show spanning-tree vlan 10 detail` to the wrong template, which returned no rows and no error. A template upgrade could also change a replayed verdict. ntc-templates has no template for `show lacp internal` or `show lacp neighbor`.
- **Genie parsers.** Rejected: Genie needs pyATS, about 517 MB installed, and has no wheel for Python 3.15, which Networka supports.
- **TTP templates.** Rejected: nearly every template would be new, and TTP has no default that turns an unknown line into an error.
- **Regular expressions in each normalizer.** Rejected: TextFSM states make the accepted lines of a reply explicit in one file per command, and `^. -> Error` refuses the rest.

## Consequences

Adding a platform without structured output means adding its templates beside its readers and normalizers, with recorded replies as test inputs and an `error` case for an empty reply, `% Invalid input`, a reply cut short and another command's reply.
A template accepts only the lines its author has seen or written down, so a new IOS release or image can give `error` until its template accepts the new lines; it never gives a pass from text it does not know.
ADR 0013 still governs every platform that returns structured state.
