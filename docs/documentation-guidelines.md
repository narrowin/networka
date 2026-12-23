# Documentation Guidelines

We design every page around one goal: help a new user succeed quickly. If a step slows users down, we simplify it or remove it. Defaults should “just work,” commands must be copy‑pasteable, and examples should use real‑world tasks.

## Maxims

- Onboarding first: lead with the shortest happy path
- One screen to success: first run should fit without scrolling
- Copy‑paste fidelity: commands and snippets run as‑is
- Tell then show: explanation follows working example
- Progressive disclosure: link to depth, keep pages focused
- Error‑first empathy: anticipate common failures and inline fixes

## Page structure

For a task guide or overview, walk the reader through one task at a time.

1. Open with the problem the reader faces and the result they want.
2. State any prerequisites, then give the shortest numbered steps for one real example.
3. Show the command or input and the result the reader should see.
4. After that result, link to feature details, other examples and troubleshooting.

For a README, use this sequence where it teaches a task. Reference pages,
release notes and generated reports follow their own formats.

## Style

- Use task‑based headings (Install, Run, Validate)
- Prefer concrete examples over abstract concepts
- Show OS‑specific notes only when needed
- Avoid decorative prose and jokes in docs
- Keep code blocks small and purposeful
- Add a small Mermaid diagram when the reader needs to see a topology, path,
  or sequence. Place it beside the question it answers. Label the devices,
  ports, and changed state using the names in the example.

## Verification

- Check diagram labels against the topology or procedure. Render the exact
  Markdown diagram with `mkdocs build --strict` and check the built page for
  readable labels and distinct paths at normal width.
- Run new or changed examples that can be exercised locally, including
  development commands, and use their real output, trimmed to essentials.
  For device procedures, identify who ran the procedure, on which device
  and release, and which steps the available evidence covers.
- The docs workflow (`.github/workflows/docs.yml`) regenerates
  `docs/reference/cli.md` and the platform pages and runs
  `mkdocs build --strict`. Missing Markdown page and heading targets fail the
  build. To check the committed CLI reference, platform tables or config
  schemas, [regenerate and compare them](development.md#documentation).
- When a README link or recording changes, follow the link from the rendered
  README. For a link to the docs, open its destination under the site's
  `/networka/` path. For a recording, check the poster, playback and captions
  against the recorded device and version. Identify examples from separate
  runs.
- The local pre-commit hooks regenerate the CLI reference for matching source
  changes and the platform tables for registry changes. A separate hook
  checks selected avoided words from `GLOSSARY.md`.
- Run the [offline and HTTP link checks](development.md#link-checks) for
  the rendered site and README. The existing `task docs:test` scans Markdown
  source with a configuration that skips the project's Pages URLs and accepts
  rate-limited requests. Use the rendered checks for release verification.

## Templates

- Getting started pages include a 60‑second quickstart
- Feature pages use the smallest example that demonstrates the feature
- Reference pages link back to guides with examples

## Review checklist

- Read only the proposed Markdown. Does the opening name the reader’s problem and goal? Can the reader follow the steps of one real example, recognize success, then follow a working link in the draft to the feature details?
- Can a user follow the page without prior context?
- Are errors anticipated with immediate remedies?
- Are copy‑paste commands safe and minimal?
- Is there a clear, opinionated next step?
