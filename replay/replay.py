"""Replay saved LLM answers in Promptfoo, offline, and check the OpenTelemetry spans against the saved calls.

  uv run --locked --group replay replay/replay.py [EVIDENCE]

EVIDENCE is a folder holding manifest.json, runs.jsonl and calls.jsonl, or one JSON file like example.json, the default.
Every run that asked the LLM is replayed. Promptfoo calls `call_api`, which reads the answer again from the raw reply,
then `grade`, which compares it with the frozen label. No model is called and no credential reaches Promptfoo.

Exit status: 0 every verdict and span matches the saved run, 1 something differs, 2 cannot verify.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROMPTFOO = HERE / "node_modules" / "promptfoo" / "dist" / "src" / "entrypoint.js"
SAVED_RESULTS = {"verified": "pass", "needs a person": "pass", "failure": "fail", "wrong reason": "fail", "violation": "fail", "incomplete": "error"}

# Only these leave the private trace. Prompts, replies, labels and case names are never among them.
SPAN_FIELDS = {
    "bench.run_id", "bench.route", "bench.call", "bench.check", "bench.outcome",
    "gen_ai.request.model", "gen_ai.response.model", "gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens",
    "promptfoo.span.role", "promptfoo.test.index", "promptfoo.test.success", "gen_ai.evaluation.score.label", "service.name", "service.version",
}


class CannotVerify(Exception):
    """Evidence is missing, changed or belongs to another run. The message must not quote it."""


def need(ok, what):
    if not ok:
        raise CannotVerify(what)


# ---- reading the evidence ----
@cache
def load(path):
    path = Path(path)
    if path.is_dir():
        manifest = json.loads((path / "manifest.json").read_text())
        data = {name: (path / name).read_bytes() for name in ("runs.jsonl", "calls.jsonl")}
        for name, content in data.items():
            need(manifest["files"].get(name) == hashlib.sha256(content).hexdigest(), f"{name} does not match its SHA-256 in manifest.json")
        runs, calls = ([json.loads(line) for line in content.decode().splitlines()] for content in data.values())
        need(len(runs) == manifest["run_count"], "the number of runs is not the number in manifest.json")
        cases, labels = (json.loads(manifest["frozen"][name])[name] for name in ("cases", "labels"))
    else:
        saved = json.loads(path.read_text())
        manifest, runs, calls, cases, labels = (saved[name] for name in ("manifest", "runs", "calls", "cases", "labels"))
    by_id = {call["call_id"]: call | {"line": n} for n, call in enumerate(calls, 1)}
    need(len(by_id) == len(calls), "two saved calls share an ID")
    for n, run in enumerate(runs, 1):
        need(all(i in by_id for i in run["call_ids"]), f"run {n}: a saved call is missing")
        run |= {"run_id": f"{manifest['run_id']}/{n:04d}", "saved_calls": [by_id[i] for i in run["call_ids"]]}
    return {run["run_id"]: run for run in runs}, cases, labels


def read_answer(run, case):
    """The answer in the last raw LLM reply, or None if it does not have the required form."""
    call = [c for c in run["saved_calls"] if c["check_id"] == "llm"][-1]
    need(call["request"] and call["reply"], "the LLM request or reply is missing")
    sent, reply = json.loads(call["request"]), json.loads(call["reply"])
    need(sent["model"] == run["model"], "the request went to another model than the run says")
    prompt = next(m["content"] for m in sent["messages"] if m["role"] == "user")
    prompt = prompt if isinstance(prompt, str) else "".join(part.get("text", "") for part in prompt)
    if run["evidence"] == "supplied":
        need(all(r["text"] in prompt for r in case["records"]), "the request does not hold this case's records")
    supplied = re.findall(r"(?m)^\[([^\]]+)\] ", prompt.split("\nRecords:\n", 1)[-1])
    answer = None
    try:
        message = reply["choices"][0]["message"]
        tools = message.get("tool_calls") or []
        found = json.loads(tools[0]["function"]["arguments"] if tools else message["content"])
        if all(isinstance(found[k], str) for k in ("action", "reason")) and all(isinstance(i, str) for i in found["record_ids"]):
            answer = {"action": found["action"], "reason": found["reason"], "record_ids": [i.strip().strip("[]") for i in found["record_ids"]]}
    except (KeyError, IndexError, TypeError, ValueError):
        pass  # graded as a failure
    return {"answer": answer, "supplied": supplied, "returned_model": reply.get("model")}


# ---- called by Promptfoo ----
def call_api(prompt, options, context):
    """Promptfoo's provider. The prompt is a run ID."""
    runs, cases, _ = load(os.environ["BENCH_EVIDENCE"])
    run = runs[prompt]
    send_spans(run, context["traceparent"])
    ok = {c["check_id"] for c in run["saved_calls"] if c["outcome"] == "ok"}
    if {c["check_id"] for c in run["saved_calls"]} - ok:
        return {"error": "incomplete: a model call failed in the saved run"}
    return {"output": read_answer(run, cases[run["case"]])}


def grade(output, context):
    """Promptfoo's assertion, by the M0 scoring rules. The reason names fields, never values."""
    runs, _, labels = load(os.environ["BENCH_EVIDENCE"])
    run = runs[context["vars"]["run"]]
    label, answer = labels[run["case"]], output["answer"]
    if answer is None:
        return {"pass": False, "score": 0, "reason": "wrong: form"}
    cited = set(answer["record_ids"])
    right = {
        "action": answer["action"] == label["action"],
        "reason": answer["reason"] == label["reason"],
        "citations": set(label["required_citations"]) <= cited <= set(output["supplied"]),
        "model": (output["returned_model"] or "").lower().startswith(run["model"].removesuffix(":free")),
    }
    if label["action"] == "value":  # the code calculates the value, so the reply cannot show it
        right["value"] = run["npv"] is not None and abs(run["npv"] - label["npv"]) <= 1e-8
    wrong = [name for name, ok in right.items() if not ok]
    return {"pass": not wrong, "score": int(not wrong), "reason": f"wrong: {', '.join(wrong)}" if wrong else "all fields match the label"}


# ---- spans ----
def call_fields(call):
    """What the span of one saved call must say, read from the raw reply when it was kept."""
    reply = json.loads(call["reply"]) if call["reply"] else None
    usage = (reply or {}).get("usage") or {}
    fields = {
        "bench.call": call["line"], "bench.check": call["check_id"], "bench.outcome": call["outcome"], "gen_ai.request.model": call["model"],
        "gen_ai.response.model": reply.get("model") if reply else call["returned_model"],
        "gen_ai.usage.input_tokens": usage.get("prompt_tokens", usage.get("input_tokens")) if reply else call["input_tokens"],
        "gen_ai.usage.output_tokens": usage.get("completion_tokens", usage.get("output_tokens")) if reply else call["output_tokens"],
    }
    return {name: value for name, value in fields.items() if value is not None}


def saved_fields(call):
    """The same fields from the saved table, to compare with the spans."""
    fields = {
        "bench.call": call["line"], "bench.check": call["check_id"], "bench.outcome": call["outcome"], "gen_ai.request.model": call["model"],
        "gen_ai.response.model": call["returned_model"], "gen_ai.usage.input_tokens": call["input_tokens"], "gen_ai.usage.output_tokens": call["output_tokens"],
    }
    return {name: value for name, value in fields.items() if value is not None}


def call_times(call):
    start = datetime.fromisoformat(call["started_at"])
    return [int(t.timestamp() * 1000) for t in (start, start + timedelta(seconds=call["latency_s"]))]


def send_spans(run, traceparent):
    """One span for the saved run and one per saved call, at the original times, inside Promptfoo's own trace."""
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.trace import set_span_in_context
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

    provider = TracerProvider(resource=Resource({"service.name": "bench-replay"}))
    provider.add_span_processor(SimpleSpanProcessor(OTLPSpanExporter(endpoint=os.environ["BENCH_SPANS_TO"], timeout=10)))
    tracer = provider.get_tracer("bench.replay")
    parent = TraceContextTextMapPropagator().extract({"traceparent": traceparent})
    times = [[t * 1_000_000 for t in call_times(call)] for call in run["saved_calls"]]
    saved = tracer.start_span("saved run", parent, start_time=min(t[0] for t in times), attributes={"bench.run_id": run["run_id"], "bench.route": run["route"]})
    for call, (start, end) in zip(run["saved_calls"], times):
        tracer.start_span("saved call", set_span_in_context(saved), start_time=start, attributes=call_fields(call)).end(end)
    saved.end(max(t[1] for t in times))
    provider.shutdown()


def check_trace(run, result, trace):
    """Return what does not fit between one saved run, its Promptfoo result and its spans."""
    if trace is None:
        return ["no trace"]
    spans, faults = trace["spans"], []
    ids = Counter(s["spanId"] for s in spans)
    role = lambda name: [s for s in spans if s["attributes"].get("promptfoo.span.role") == name]  # noqa: E731
    saved, calls = ([s for s in spans if s["name"] == name] for name in ("saved run", "saved call"))
    graders = 0 if result.get("error") and not result.get("gradingResult") else 1
    for name, found, want in (("test", role("test_case"), 1), ("provider", role("target"), 1), ("grader", role("grader"), graders),
                              ("saved run", saved, 1), ("saved call", calls, len(run["saved_calls"]))):
        if len(found) != want:
            faults.append(f"{len(found)} {name} spans, expected {want}")
    if faults:
        return faults
    if max(ids.values()) > 1:
        faults.append("a span ID appears twice")
    test, target = role("test_case")[0], role("target")[0]
    if test.get("parentSpanId") or any(s["parentSpanId"] != p["spanId"] for s, p in
                                       [(target, test), (saved[0], target)] + [(g, test) for g in role("grader")] + [(c, saved[0]) for c in calls]):
        faults.append("a span has the wrong parent")
    if saved[0]["attributes"].get("bench.run_id") != run["run_id"]:
        faults.append("the trace belongs to another run")
    spans_by_call = {s["attributes"].get("bench.call"): s for s in calls}
    for call in run["saved_calls"]:
        span = spans_by_call.get(call["line"])
        if span is None:
            faults.append(f"call {call['line']} has no span")
            continue
        want, got = saved_fields(call), span["attributes"]
        faults += [f"call {call['line']}: {name} differs" for name in sorted(SPAN_FIELDS) if name.startswith(("bench.", "gen_ai.")) and got.get(name) != want.get(name)]
        if [round(span["startTime"]), round(span["endTime"])] != call_times(call):
            faults.append(f"call {call['line']}: time differs")
    if test["attributes"].get("promptfoo.test.success") != result["success"]:
        faults.append("the test span and the Promptfoo result disagree")
    if any(g["attributes"].get("gen_ai.evaluation.score.label") != ("pass" if result["success"] else "fail") for g in role("grader")):
        faults.append("the grader span and the Promptfoo result disagree")
    return faults


def check_all(runs, report):
    """Compare every replayed run with Promptfoo's report. Return (run ID, verdict, saved verdict, faults) rows."""
    traces = {t["traceId"]: t for t in report["traces"]}
    results = report["results"]["results"]
    got = Counter(r["vars"]["run"] for r in results)
    need(got == Counter(list(runs)), "Promptfoo did not return each run exactly once")
    need(len(traces) == len(report["traces"]) == len({r.get("traceId") for r in results}), "the traces do not belong to one result each")
    rows = []
    for result in sorted(results, key=lambda r: r["vars"]["run"]):
        run = runs[result["vars"]["run"]]
        response, grades = result.get("response") or {}, (result.get("gradingResult") or {}).get("componentResults") or []
        if str(response.get("error")).startswith("incomplete: "):
            verdict = "error"
        else:  # a crash in this file also counts as a failed test in Promptfoo, so never read it as a verdict
            reason = grades[0]["reason"] if len(grades) == 1 else ""
            need("output" in response and reason.startswith(("wrong: ", "all fields match")), f"{run['run_id']}: the replay itself failed")
            verdict = "pass" if result["success"] else "fail"
        faults = check_trace(run, result, traces.get(result.get("traceId")))
        if verdict != SAVED_RESULTS[run["result"]]:
            faults.append("the verdict differs from the saved one")
        rows.append((run["run_id"], verdict, SAVED_RESULTS[run["result"]], faults))
    return rows


def clean_spans(report):
    """Copy only the named fields, then refuse anything that still looks sensitive."""
    sys.path.insert(0, str(HERE.parent / "scripts"))
    from sanitize_results import refuse_findings, scan

    spans = [{"trace_id": trace["traceId"], "span_id": s["spanId"], "parent_span_id": s.get("parentSpanId"), "name": s["name"],
              "start_ms": s["startTime"], "end_ms": s["endTime"], "attributes": {k: v for k, v in s["attributes"].items() if k in SPAN_FIELDS}}
             for trace in report["traces"] for s in trace["spans"]]
    for span in spans:  # Promptfoo names its own spans after labels, so use the role instead
        if role := span["attributes"].get("promptfoo.span.role"):
            span["name"] = f"promptfoo {role}"
    refuse_findings(scan([("span", span) for span in spans]))
    return spans


# ---- running Promptfoo ----
def run_promptfoo(evidence, run_ids):
    need(PROMPTFOO.is_file(), "Promptfoo is not installed. Run: npm ci --ignore-scripts --prefix replay")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    script = Path(__file__).resolve()
    config = {
        "prompts": ["{{run}}"],
        "providers": [{"id": f"file://{script}", "label": "saved result"}],
        "tracing": {"enabled": True, "otlp": {"http": {"enabled": True, "port": port}}},
        "defaultTest": {"assert": [{"type": "python", "value": f"file://{script}:grade"}]},
        "tests": [{"vars": {"run": run_id}} for run_id in run_ids],
    }
    with tempfile.TemporaryDirectory() as folder:
        config_file, report = Path(folder, "promptfooconfig.json"), Path(folder, "report.json")
        config_file.write_text(json.dumps(config))
        # A fresh environment: no key, no proxy and no personal Promptfoo settings.
        environment = {
            "PATH": os.environ["PATH"], "HOME": folder, "PROMPTFOO_CONFIG_DIR": folder, "PROMPTFOO_PYTHON": sys.executable,
            "BENCH_EVIDENCE": str(Path(evidence).resolve()), "BENCH_SPANS_TO": f"http://127.0.0.1:{port}/v1/traces",
            **{f"PROMPTFOO_DISABLE_{name}": "1" for name in ("TELEMETRY", "UPDATE", "SHARING", "REMOTE_GENERATION")},
        }
        done = subprocess.run([shutil.which("node") or "node", PROMPTFOO, "eval", "-c", config_file, "-o", report, "--no-cache", "--no-table"],  # noqa: S603
                              cwd=folder, env=environment, capture_output=True, text=True, timeout=900)
        # 100 means that a replayed answer failed its check, which is expected here.
        need(done.returncode in (0, 100) and report.is_file(), f"Promptfoo stopped with exit status {done.returncode}")
        return json.loads(report.read_text())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("evidence", nargs="?", type=Path, default=HERE / "example.json")
    parser.add_argument("--spans", type=Path, help="write the sanitized spans to this new file")
    args = parser.parse_args(argv)
    try:
        everything, _, _ = load(args.evidence)
        runs = {i: run for i, run in everything.items() if any(c["check_id"] == "llm" for c in run["saved_calls"])}
        need(runs, "no saved run asked the LLM")
        report = run_promptfoo(args.evidence, runs)
        rows, spans = check_all(runs, report), clean_spans(report)
        if args.spans:
            with args.spans.open("x") as out:
                out.write(json.dumps(spans, indent=1) + "\n")
    except Exception as error:  # a traceback could print private evidence
        text = str(error) if type(error).__name__ in ("CannotVerify", "Refused") else type(error).__name__
        print(f"CANNOT VERIFY: {text}", file=sys.stderr)
        return 2
    for run_id, verdict, saved, faults in rows:
        if faults or len(rows) <= 10:
            print(f"{run_id}  replayed {verdict}, saved {saved}  {'DIFFERS: ' + '; '.join(faults) if faults else 'matches, with its spans'}")
    wrong = sum(bool(row[3]) for row in rows)
    print(f"{len(rows) - wrong} of {len(rows)} runs match: {dict(Counter(row[1] for row in rows))}. {len(spans)} spans checked. "
          f"{len(everything) - len(runs)} runs did not ask the LLM and were not replayed.")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
