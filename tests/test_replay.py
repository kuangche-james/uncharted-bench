"""The replay must repeat a saved pass and a saved failure, and reject altered evidence and spans."""

import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

FOLDER = Path(__file__).parent.parent / "replay"
spec = importlib.util.spec_from_file_location("replay", FOLDER / "replay.py")
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)
EXAMPLE = json.loads((FOLDER / "example.json").read_text())


def changed(tmp_path, change):
    evidence = copy.deepcopy(EXAMPLE)
    change(evidence)
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(evidence))
    return path


def test_pass_and_failure_replay_without_credentials(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "not-a-key")
    environments, start = [], replay.subprocess.run
    monkeypatch.setattr(replay.subprocess, "run", lambda *a, **k: environments.append(k.get("env")) or start(*a, **k))
    assert replay.main(["--spans", str(tmp_path / "spans.json")]) == 0
    printed, spans = capsys.readouterr().out, (tmp_path / "spans.json").read_text()
    assert "example/0001  replayed pass, saved pass" in printed and "example/0002  replayed fail, saved fail" in printed
    assert "OPENROUTER_API_KEY" not in environments[0]
    private = ["X1", "coupon", "holder", "late_notice", "address_changed", "N-1", str(tmp_path), str(FOLDER)]
    assert len(json.loads(spans)) == 10 and not [text for text in private if text in spans]


def test_wrong_answer_saved_as_a_pass_is_reported(tmp_path, capsys):
    assert replay.main([str(changed(tmp_path, lambda e: e["runs"][1].update(result="verified")))]) == 1
    assert "example/0002  replayed fail, saved pass  DIFFERS" in capsys.readouterr().out


def test_failed_model_call_is_neither_pass_nor_failure(tmp_path, capsys):
    def fail(evidence):
        evidence["calls"][0].update(outcome="http_502", reply='{"error": {"code": 502}}', returned_model=None, input_tokens=None, output_tokens=None)
        evidence["runs"][0]["result"] = "incomplete"
    assert replay.main([str(changed(tmp_path, fail))]) == 0
    assert "example/0001  replayed error, saved error" in capsys.readouterr().out


@pytest.mark.parametrize("change, message", [
    (lambda e: e["calls"].pop(0), "a saved call is missing"),
    (lambda e: e["calls"][0].update(reply=None), "the replay itself failed"),
    (lambda e: e["cases"]["X1"]["records"][0].update(text="Another case."), "the replay itself failed"),
    (lambda e: e["labels"]["X1"].pop("reason"), "the replay itself failed"),  # the grader stops, on a saved failure too
])
def test_missing_evidence_cannot_be_verified(tmp_path, capsys, change, message):
    assert replay.main([str(changed(tmp_path, change))]) == 2
    assert message in capsys.readouterr().err


def test_changed_folder_cannot_be_verified(tmp_path, capsys):
    rows = {f"{name}.jsonl": "".join(json.dumps(row) + "\n" for row in EXAMPLE[name]) for name in ("runs", "calls")}
    files = {name: hashlib.sha256(text.encode()).hexdigest() for name, text in rows.items()}
    frozen = {name: json.dumps({name: EXAMPLE[name]}) for name in ("cases", "labels")}
    (tmp_path / "manifest.json").write_text(json.dumps({"run_id": "example", "run_count": 2, "files": files, "frozen": frozen}))
    for name, text in rows.items():
        (tmp_path / name).write_text(text)
    assert len(replay.load(tmp_path)[0]) == 2
    replay.load.cache_clear()
    (tmp_path / "runs.jsonl").write_text(rows["runs.jsonl"].replace("wrong reason", "verified"))
    assert replay.main([str(tmp_path)]) == 2
    assert "runs.jsonl does not match its SHA-256" in capsys.readouterr().err


@pytest.fixture(scope="module")
def saved_report():
    runs, _, _ = replay.load(FOLDER / "example.json")
    return runs, replay.run_promptfoo(FOLDER / "example.json", runs)


def span(report, name):
    return next(s for s in report["traces"][0]["spans"] if s["name"] == name)


def swap_traces(report):
    first, second = report["traces"]
    first["traceId"], second["traceId"] = second["traceId"], first["traceId"]


@pytest.mark.parametrize("change, message", [
    (lambda r: r["traces"][0]["spans"].remove(span(r, "saved call")), "0 saved call spans, expected 1"),
    (lambda r: r["traces"][0]["spans"].append(span(r, "saved call")), "2 saved call spans, expected 1"),
    (lambda r: span(r, "saved call")["attributes"].update({"gen_ai.usage.output_tokens": 41}), "gen_ai.usage.output_tokens differs"),
    (lambda r: span(r, "saved call")["attributes"].pop("gen_ai.response.model"), "gen_ai.response.model differs"),
    (lambda r: span(r, "saved call").update(endTime=0), "time differs"),
    (lambda r: span(r, "saved call").update(parentSpanId="0" * 16), "wrong parent"),
    (lambda r: span(r, "promptfoo.test_case")["attributes"].update({"promptfoo.test.success": False}), "test span and the Promptfoo result disagree"),
    (swap_traces, "the trace belongs to another run"),
])
def test_altered_span_is_reported(saved_report, change, message):
    runs, report = saved_report
    assert not any(row[3] for row in replay.check_all(runs, report))
    report = copy.deepcopy(report)
    change(report)
    assert message in "; ".join(fault for row in replay.check_all(runs, report) for fault in row[3])


def test_lost_result_cannot_be_verified(saved_report):
    runs, report = saved_report
    report = copy.deepcopy(report)
    report["results"]["results"].pop()
    with pytest.raises(replay.CannotVerify, match="exactly once"):
        replay.check_all(runs, report)


def test_sensitive_text_in_a_span_is_refused(saved_report):
    report = copy.deepcopy(saved_report[1])
    span(report, "saved call")["attributes"]["gen_ai.response.model"] = "someone" + "@" + "example.com"
    with pytest.raises(Exception, match="email-address") as refusal:
        replay.clean_spans(report)
    assert "someone" not in str(refusal.value)


def test_unnamed_field_is_dropped(saved_report):
    report = copy.deepcopy(saved_report[1])
    span(report, "saved call")["attributes"]["prompt"] = "a private note"
    assert "a private note" not in json.dumps(replay.clean_spans(report))
