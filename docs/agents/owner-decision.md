# Owner Decision examples

Fictional examples for [SDLC step 7](sdlc.md#owner-decision).

**Finding.** “Do you agree this was a P1 defect? The verifier counted timeouts
as correct answers. A fixed example reproduced the inflated score. The fix now
reports timeouts separately, so earlier scores may need recalculation.”

**Owner asks for more evidence.** Compare the same saved inputs before and
after the fix. Show which verdicts changed and ask again. Leave the finding
open until the owner answers.

**Merge readiness.** After showing the current PR and squash preview, ask
“Are you ready to merge this PR?” If the owner selects **Hold**, pause even
if they agreed with the finding.
