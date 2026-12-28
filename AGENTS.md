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

Use the shared `.agents/skills/<name>/SKILL.md` tree from the repository root.
Codex and Antigravity can discover this layout. In Claude Code or any client
without discovery, read this guide and the named files directly, including
supporting guides relative to each skill. Resolve Skill tool calls the same way.

- Start `$wayfinder` only on explicit request. Read the
  [GitHub Issues guide](docs/agents/issue-tracker.md) first.
- Use `research` for primary evidence, `grilling` with `domain-modeling` to
  challenge assumptions and clarify terms, and `prototype` only for an
  approved experiment. Humans own scope, architecture and technology choices.
- The next planning session pairs Wayfinder and Research for M0-A (Google
  Colab Research Experiments). All seven decisions remain open. Keep M0-B
  (Engineering Foundation) separate. Planning alone authorizes no execution.

## Evidence and collaboration

- Cite primary sources and distinguish observations, hypotheses and decisions.
  Record input versions, environment, commands, seeds where relevant, and
  results so others can reproduce them. Prefer deterministic offline checks
  against fixed examples where possible. Report uncertainty and failed runs.
- Estimate cost and cap usage before runs. Obtain approval before paid calls,
  provisioning or sending data externally. Use sanitized inputs and a secret
  store or environment variables. Keep credentials and sensitive financial
  data out of commits, prompts, logs, issues and PRs.
- Keep PRs focused. Link relevant Bench issues, summarize evidence, checks
  and limitations, and leave approval and merge to the owner.

## Provenance

The five directories match [UNCHARTED-XO at
`5e8a93730a71098e9b81e58c4b484377b580834a`](https://github.com/kuangche-james/uncharted-xo/tree/5e8a93730a71098e9b81e58c4b484377b580834a/.agents/skills).
Each includes Matt Pocock's MIT license and a `SOURCE` link to its pinned
revision in [mattpocock/skills](https://github.com/mattpocock/skills).
