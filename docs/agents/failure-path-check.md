# Failure checklist

Trace each changed operation from input to saved result. For each applicable
case, identify the expected outcome and the test or evidence that supports it.

- **Bad input.** Can a missing or malformed record silently change the score?
- **Timeout or cancellation.** Does work stop within budget and release resources?
- **Interrupted write.** Can readers mistake partial output for a complete run?
- **Retry.** Could a second attempt repeat a charge or count a result twice?
- **Diagnostics.** Can someone explain a failure without exposing sensitive data?

Prefer local fixtures and simulated failures. Report untested paths in the PR.
