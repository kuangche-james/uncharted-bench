# GitHub Issues

Use [UNCHARTED-Bench Issues](https://github.com/kuangche-james/uncharted-bench/issues).
Search open and closed issues before drafting new work. Read the relevant
bodies, comments, linked evidence, blockers and previous decisions. With
GitHub CLI, use `gh issue list -R kuangche-james/uncharted-bench --state all --search "terms"`
and `gh issue view NUMBER -R kuangche-james/uncharted-bench --comments`,
or use the GitHub connector.

Work read-only until the owner authorizes writes. Show drafts in the session
when access or approval is missing. Get approval for tracker changes, research
runs and branch publication within the requested scope. A proposed answer or
a research finding alone cannot settle an architectural decision.

## Wayfinding operations

- **Map.** Use one `wayfinder:map` issue with the sections in
  [Wayfinder](../../.agents/skills/wayfinder/SKILL.md). Keep unresolved
  questions under **Not yet specified** until they can become tickets.
- **Tickets.** Link each question as a sub-issue with one label from
  `wayfinder:research`, `wayfinder:grilling`, `wayfinder:prototype` or
  `wayfinder:task`. If sub-issues are unavailable, use a map checklist and
  a `Part of #N` backlink. Wire dependencies after obtaining real issue numbers.
- **Research.** Propose a focused question, the evidence needed and the
  decision it informs. Make it block a grilling ticket for human discussion.
  Link cited findings and limitations from the ticket. For Wayfinder research,
  use an approved temporary `research/<name>` branch without a PR or merge.
- **Frontier.** Take the first open, unassigned child in map order with no
  open blocker. Check GitHub issue dependencies or a `Blocked by: #N` line
  when dependencies are unavailable. Recheck state and assign the driver
  before starting. If none qualify, review outstanding questions with the owner.
- **Resolution.** Record the answer, rationale, evidence and any human approval
  in a comment. Close the resolved ticket and link the comment with a one-line
  summary under **Decisions so far**. Keep unanswered follow-ups visible.
