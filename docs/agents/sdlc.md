# From request to merge

Adapted from [UNCHARTED-XO’s SDLC](https://github.com/kuangche-james/uncharted-xo/blob/5e8a93730a71098e9b81e58c4b484377b580834a/docs/agents/sdlc.md).
Use the checks relevant to the change. A documentation edit needs no experiment.

The approval rules in [AGENTS.md](../../AGENTS.md) apply throughout this
workflow. Perform only actions within the owner's authorized scope, including
repository writes, branch pushes, issue updates and PR creation. Existing
authorization remains valid within that scope.

1. **Scope.** Read the request, [issue and prior decisions](issue-tracker.md).
   Confirm the expected outcome and what the owner authorized. Keep planning,
   experiment execution and implementation separate.
2. **Work.** Start a focused branch from the intended base. Follow the
   [coding standards](../../CODING_STANDARDS.md). Cite primary sources for
   research claims. Use the domain-modeling skill’s formats for agreed terms
   in `GLOSSARY.md` and significant decisions in `docs/adr/` as they arise.
3. **Verify.** Check the diff and links. For behavior changes, test a known
   success and failure. For experiments, verify a saved result independently
   and record how to reproduce it. Report skipped checks and why.
4. **Self-review.** Compare the diff with the request. Look for sensitive data,
   unsupported conclusions and unintended cost. For executable changes, use
   the [failure checklist](failure-path-check.md). Recheck fixes.
5. **Open the PR.** Keep each PR focused on one coherent change. Link relevant
   Bench issues and summarize evidence, verification results and limitations.
   Use a concise conventional title and the
   [PR template](../../.github/PULL_REQUEST_TEMPLATE.md). Identify a stacked
   base if applicable and distinguish agent checks from human verification.
6. **Reconcile reviews.** Only the owner starts optional external reviews.
   Prefer a reviewer other than the primary author. For example, ask Claude
   to review Codex’s work, Codex to review Claude’s, and either to review
   Antigravity’s. The owner can choose any reviewer.

   - **Claude.** The repository owner can trigger the
     [review workflow](../../.github/workflows/claude.yml) by posting a new
     top-level comment containing exactly `@claude review` or
     `@claude review this PR` on an open PR from the same repository.
     GitHub must identify the commenter as `OWNER`. Organization membership
     alone is insufficient.
   - **Codex.** Comment `@codex review` when GitHub code review is enabled
     for the repository, or use a fresh Codex session.
   - **Antigravity.** Use a fresh Antigravity review session.

   Review the current revision independently. Record the reviewer, commit SHA,
   findings and limitations. Group duplicates and retain their references.
   Explain each finding’s impact and evidence, then propose a fix, rejection
   or risk acceptance. Verify fixes and flag stale reviews when the head changes.
7. **Owner Decision.** Follow the [questions below](#owner-decision) before
   handing off for merge.
8. **After merge.** Verify the merged revision and linked issue status. Flag
   unresolved work and update records within the owner's authorization.

## Owner Decision

Use **P0** for critical failures such as exposed credentials, **P1** for other
major defects such as invalid benchmark results, **P2** for non-blocking bugs
or test gaps, and **P3** for minor polish.

Ask about every P0/P1, even if fixed or disputed, plus security concerns,
proposed risk acceptances and disputed findings at any severity. Ask one
question at a time by native card or chat. Include the recommendation, evidence,
impact, trade-offs and current resolution.

Offer **Agree**, **Disagree**, **Discuss**, **Request more evidence**,
**Request changes** or **Defer**. Agree accepts the stated recommendation.
Wait for an explicit answer. Revisit discussion and evidence requests, leave
deferred items open, and verify requested changes before returning. Keep
private discussion out of PRs and Git history.

Even without findings, show the live PR, reviewed SHA, checks, reviews,
remaining risks and proposed squash title and body. Refresh after edits.
Ask separately, “Are you ready to merge this PR?” Offer **Ready for me to
merge**, **Request changes**, **Hold** or **Discuss**. Hold pauses work.
Only the owner performs the merge.

See [example decisions](owner-decision.md).
