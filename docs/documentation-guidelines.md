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

1. Outcome statement: what you’ll achieve in minutes
2. Prerequisites (brief, verified)
3. Minimal working example (MWE)
4. Validate results (what success looks like)
5. Next steps (2–3 clear paths)
6. Troubleshooting (top 3 issues)

## Style

- Use task‑based headings (Install, Run, Validate)
- Prefer concrete examples over abstract concepts
- Show OS‑specific notes only when needed
- Avoid decorative prose and jokes in docs
- Keep code blocks small and purposeful

## Verification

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
- Feature pages start with a one‑liner MWE
- Reference pages link back to guides with examples

## Review checklist

- Does the first code block produce visible success?
- Can a user follow the page without prior context?
- Are errors anticipated with immediate remedies?
- Are copy‑paste commands safe and minimal?
- Is there a clear, opinionated next step?
