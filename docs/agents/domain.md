# Domain docs

Networka has one context: one glossary and one set of decision records.

```text
/
├── GLOSSARY.md     the one word for each thing in Networka
└── docs/adr/       why Networka is shaped as it is, one record per decision
```

[Words and decisions](https://github.com/narrowin/networka/blob/main/CLAUDE.md#words-and-decisions) in `CLAUDE.md`
holds the rules for reading and following both.

- A skill that resolves a term adds it to `GLOSSARY.md` once the operator has
  agreed to the word.
- A skill that records a decision adds the next numbered file to `docs/adr/`,
  titled with the decision as a sentence, and lists it in
  [docs/adr/index.md](../adr/index.md) and in the `mkdocs.yml` navigation.
- An output that contradicts a decision record names the record and the new
  evidence.
