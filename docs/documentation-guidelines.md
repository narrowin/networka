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

- Run every documented command before publishing it, and paste its real
  output, trimmed to essentials. Never write output by hand.
- The docs workflow (`.github/workflows/docs.yml`) regenerates
  `docs/reference/cli.md` and the platform pages and runs
  `mkdocs build --strict`. That fails on a link to a missing page, but it
  only logs a missing anchor and does not check external links.
- Pre-commit fails when `docs/reference/cli.md` differs from the help text
  and when a page uses an avoided word from `GLOSSARY.md`.
- Check external links locally with `task docs:test`, which builds the
  docs, serves them and runs lychee in Docker through
  `task docs:check-links`.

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
