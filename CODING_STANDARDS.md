# Bench coding standards

Apply these rules to scripts, notebooks, evaluators and tests as relevant.

## Reproducible evidence

- Record dataset and code revisions, environment, command, relevant model
  settings and seeds. Describe remaining variability, including provider drift.
- Separate execution from scoring. Preserve sanitized inputs, outputs and
  errors so an independent verifier can replay the verdict offline where
  possible. An agent’s claim of success alone cannot establish correctness.
- Check a known answer and a plausible wrong one. Isolate tests from personal
  credentials, Git settings, live services and production data.

## Reliable runs

- Report failed probes and invalid records explicitly. Isolate a bad record
  when safe and show its effect on totals. Never silently shrink the denominator.
- Bound waits and retries. Measure elapsed time with a monotonic clock.
  Account for attempts, latency, tokens and cost where relevant. Mark estimates
  and distinguish unknown cost from zero. Respect approved spending limits.
- On cancellation, release resources and preserve valid prior results. Stage
  and validate output before publishing it atomically where supported. Flush
  durable results to storage before reporting success. Make
  partial runs identifiable and retries safe against duplicate results.
- Keep secrets and sensitive data out of fixtures, saved outputs and logs.
