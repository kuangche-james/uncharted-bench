# UNCHARTED-Bench agent guide

## Research context

Edition 01, **Financial Production Investigation & L0–L4 Decision Architecture
Benchmark**, investigates which decision mechanism fits a given financial
production investigation workload. Candidates include deterministic rules and
calculations, lightweight System 1 models such as Jev, retrieval grounded in
evidence, LLM-assisted reasoning, and agentic investigation and escalation.
The research plan and human decisions will define the levels and boundaries.

Python, QuantLib, Google Colab, OpenRouter, Jev, Pydantic AI, PostgreSQL with
pgvector, Promptfoo, OpenTelemetry, HolmesGPT, React, Vite, Playwright and
Rocky Linux are candidates only. Their inclusion authorizes no installation.

## Agent skills

Bench’s approval rules take precedence over skill instructions. Draft changes
in the session until the owner authorizes the relevant writes, including
branch pushes and issue updates.

Codex and Antigravity can discover skills in `.agents/skills/`. In Claude Code
or any client without discovery, or when a skill requests an unavailable
Skill tool, read `.agents/skills/<name>/SKILL.md` from the repository root
and follow its instructions. Resolve supporting files relative to that skill.

- Start `$wayfinder` only on explicit request. Read the
  [GitHub Issues guide](docs/agents/issue-tracker.md) first. GitHub Issues
  is already configured for Bench. No additional tracker setup is required.
- Use `research` for primary evidence, `grilling` with `domain-modeling` to
  challenge assumptions and clarify terms, and `prototype` only for an
  approved experiment. Humans own scope, architecture and technology choices.
- The next planning session pairs Wayfinder and Research for M0-A (Google
  Colab Research Experiments). All seven decisions remain open. Keep M0-B
  (Engineering Foundation) separate. Planning alone authorizes no execution.

## Domain glossary and architectural decisions

Agents may propose terms and draft architecture decision records (ADRs).
Terms and decisions become authoritative only after owner approval.
Keep agreed terms in `GLOSSARY.md` and approved ADRs in `docs/adr/`.
Create files only as needed using the `domain-modeling` templates.

## Evidence and collaboration

- Cite primary sources and distinguish observations, hypotheses and decisions.
  Record input versions, environment, commands, seeds where relevant, and
  results so others can reproduce them. Prefer deterministic offline checks
  against fixed examples where possible. Report uncertainty and failed runs.
- Exploratory prototypes may omit automated tests. When a prototype informs
  a research or architectural decision, record its inputs, environment,
  procedure, results and limitations. Apply deterministic validation where
  applicable. Keep throwaway prototype code outside the main branch.
- Estimate cost and cap usage before runs. Obtain approval before paid calls,
  provisioning or sending data externally. Use sanitized inputs and a secret
  store or environment variables. Keep credentials and sensitive financial
  data out of commits, prompts, logs, issues and PRs.

## Publishing results

This repository is public, and deleting a file does not remove it from Git
history. Commit only what `scripts/sanitize_results.py` wrote.

Once per clone, turn on the commit hook: `git config core.hooksPath scripts/hooks`.
It checks the staged files. CI runs the same checks again.

1. Put `manifest.json`, `runs.jsonl` and `calls.jsonl` in `private/raw/RUN_ID/`.
   Git ignores `private/`.
2. Optionally list names and usernames to block in `private/blocked-terms.txt`,
   one per line. No pattern can recognize them.
3. Run `uv run --locked --only-group dev scripts/sanitize_results.py sanitize RUN_ID`.
   It writes runs to `results/`, model calls to `raw/`, and billed cost,
   calculated values, expected answers and withheld cases to `private/`.
   `results/` and `private/` hold the same rows as JSONL, to review and scan, and
   as Parquet, to analyze. If any check fails, it writes nothing.
4. Read the unknown fields it names. Add a field to the models only when it is
   safe to publish.

A case is withheld unless `published-cases.json` lists it under its case set.
Only the owner decides to list a case, and sealed holdouts are never listed.

**If something leaks:**

1. Revoke the credential first. Do not wait for the history cleanup.
2. Tell the owner. Remove the file, and rewrite history if the owner agrees.
3. If a holdout leaked, retire it and write a new one.
4. Add the missed pattern and a test for it. Never paste the leaked value
   into an issue, commit or PR.

## Review and Owner Decision

Follow the [SDLC](docs/agents/sdlc.md) from intake through handoff.
Keep PRs focused, link relevant Bench issues, and summarize evidence,
verification results and limitations as described in SDLC Step 5.
Apply
[Bench coding standards](CODING_STANDARDS.md) when implementing and reviewing
changes. Check reproducibility, independent verification and failure handling.
Ask the owner [one decision at a time](docs/agents/sdlc.md#owner-decision).
Only the owner merges.

## Provenance

All five skills come directly from [mattpocock/skills at
`a4351dd7ce7ab86cc94a183efb05abaccbae2470`](https://github.com/mattpocock/skills/tree/a4351dd7ce7ab86cc94a183efb05abaccbae2470/skills),
including the supporting guides and `agents/openai.yaml` files. Each directory
also includes a copy of the upstream MIT license and a `SOURCE` link to its
pinned path. When updating, verify the files against upstream and refresh
the revision here and in all five links.
