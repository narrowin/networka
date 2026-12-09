# Specs: local Markdown

Each feature has one directory, `.scratch/<feature-slug>/`, and one spec in it,
`.scratch/<feature-slug>/spec.md`. The spec holds the requirements, the
operator's decisions with their reasons, and the verification results.

- When a skill says "publish to the issue tracker", add to the feature's spec.
  Write one spec per feature and no ticket files.
- When a skill says "fetch the relevant ticket", read the feature's spec.
- A triage skill sets the `Status:` line under the spec's title to a role
  from [triage-labels.md](triage-labels.md).
- Evidence from a run goes in a dated directory beside the spec.
