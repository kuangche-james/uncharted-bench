# UNCHARTED-Bench

UNCHARTED-Bench is an independent research project for testing how applications and AI agents use tools, recover from failures, and report what happened. Each experiment pairs a small workload with a verifier that can check the result offline.

## First experiment

Can an agent complete a read-only lookup and leave enough evidence for someone else to verify the answer without calling the model again?

The first milestone will use a fixed dataset and a Pydantic AI agent. The verifier must accept a reference answer, reject a plausible wrong answer, and reproduce its verdict from a saved trial without credentials. The agent's own verdict cannot override the verifier.

## Evaluation method

1. **Freeze the workload.** Record the fixture checksum, tool contract, prompt, software versions, and configuration before comparing runs.
2. **Check the answer independently.** Keep reference values and server records outside the agent's writable workspace. Verify both the output and the required sequence of tool calls.
3. **Preserve evidence.** Correlate the output, tool attempts, timing, and observed usage with a run ID. Retain failed attempts and mark missing measurements explicitly.
4. **Regrade offline.** Use Harbor's separate verifier mode and built-in regrading to repeat the checks on saved artifacts. Include a deliberately incorrect result to demonstrate that the verifier detects the error.
5. **Compare like runs.** Change one component at a time where possible. Report correctness alongside latency, usage, and retries.

This repository currently contains the research outline. The workload and verifier are planned work.

## Run the checks

You need [uv](https://docs.astral.sh/uv/), Git, curl, PostgreSQL and Node.js 22.22.2 or later with npm. No key or account is needed, and no model is called.

```sh
npm ci --ignore-scripts --prefix replay # Promptfoo
uv run --locked --all-groups pytest   # notebooks in simulation mode, and tests of the security checks
scripts/security-checks               # Ruff, pip-audit, npm audit, gitleaks and zizmor
```

CI runs both on every pull request, and adds CodeQL. The first run downloads the pinned tools, and pip-audit and npm audit read public vulnerability data.

## Replay a saved result

Promptfoo reads saved LLM answers again and grades them, without a model call or a key. After the first run, which downloads gitleaks, it needs no internet access. The script then checks that Promptfoo's trace holds one OpenTelemetry span for each saved call, with the same model, tokens and time. The example is invented: one right answer and one plausible error.

```sh
npm ci --ignore-scripts --prefix replay
uv run --locked --group replay replay/replay.py
```

To replay a real run, name its folder in `private/raw/`. Add `--spans FILE` to save the sanitized spans. They hold no prompts, replies, labels or case names, but keep those of unpublished cases private.

## Rebuild on Rocky Linux

With Docker, this reruns a notebook on Rocky Linux 10 with Python 3.14, compares it with the outputs saved in it, and writes and reads vectors in PostgreSQL with pgvector. The checks run without internet access. Notebook 01 is not public yet, so put your own copy in `private/`, which Git ignores.

```sh
export NOTEBOOK=private/notebook-01.ipynb
docker compose -f rocky/compose.yaml run --build --rm check
docker compose -f rocky/compose.yaml down
```
