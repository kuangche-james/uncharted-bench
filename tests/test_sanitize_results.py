"""The sanitizer must publish a clean run unchanged and refuse every planted leak.

All values are invented. Fake secrets are joined at run time, so this file itself stays clean.
"""

import hashlib
import json
import shutil
import subprocess
import sys
from collections import Counter

import pyarrow.parquet as pq
import pytest

from test_security_checks import SCRIPT, SECRETS, git

sys.path.insert(0, str(SCRIPT.parent))
import sanitize_results as sanitizer  # noqa: E402

BATCH = "2026-01-02T030405Z-abc123"
MODEL = "example/model"
TEXTS = {"X1": "The desk confirmed the move.", "X2": "A sealed note about the holdout."}


def make_run(case, call_id, result):
    return {"case": case, "asked_model": MODEL, "mode": "live", "input_sha256": "0" * 64, "route": "P3", "repeat": 1,
            "evidence": "supplied", "action": "withhold", "reason": "unusual_move", "layer": "L3", "stop": "the LLM decided",
            "steps": [{"L0": "pass"}], "outages": [], "record_ids": ["N-1"], "supplied": ["N-1"], "explanation": ["The rate moved."],
            "claim_log": [0.9], "model": MODEL, "returned_model": MODEL, "not_applicable": False, "npv": 12.5,
            "gate": "nothing to release", "call_ids": [call_id], "calls": {MODEL: 1}, "counted_usd": 0.0375, "latency_s": 1.5,
            "result": result, "problems": ["reason unusual_move, expected stale_quote"], "unsafe": []}


def make_call(call_id, case):
    request = {"model": MODEL, "max_tokens": 100, "stream": False, "messages": [{"role": "user", "content": TEXTS[case]}]}
    arguments = json.dumps({"action": "withhold"})
    reply = {"id": "reply-1", "model": MODEL, "usage": {"is_byok": False, "cost": 0.0375},
             "choices": [{"index": 0, "finish_reason": "stop", "message": {
                 "role": "assistant", "content": "Withhold it.", "reasoning": "The note explains the move.",
                 "reasoning_details": [{"type": "encrypted", "data": "Zm9v" * 80}],
                 "tool_calls": [{"id": "1", "type": "function", "function": {"name": "answer", "arguments": arguments}}]}}]}
    return {"call_id": call_id, "check_id": "llm", "purpose": "llm", "mode": "live", "endpoint": "chat/completions", "model": MODEL,
            "outcome": "ok", "returned_model": MODEL, "provider": "Example", "latency_s": 1.2, "input_tokens": 1000, "output_tokens": 500,
            "reported_cost_usd": 0.0375, "reserved_usd": 0.05, "counted_usd": 0.0375, "started_at": "2026-01-02T03:04:05+00:00",
            "request": request, "reply": reply}


@pytest.fixture
def home(tmp_path):
    (tmp_path / "published-cases.json").write_text(json.dumps({"TEST-v1": ["X1"]}))
    return tmp_path


def save(home, change=lambda runs, calls, manifest: None):
    """Write a raw run with two published runs and one withheld run, after `change` has edited it."""
    runs = [make_run("X1", "a", "verified"), make_run("X1", "b", "failure"), make_run("X2", "c", "violation")]
    calls = [make_call("a", "X1"), make_call("b", "X1"), make_call("c", "X2")]
    cases = {name: {"records": [{"id": "N-1", "text": text}]} for name, text in TEXTS.items()}
    manifest = {"notebook": "99", "run_id": BATCH, "mode": "live", "set_id": "TEST-v1", "run_count": 3, "counted_usd": 0.1125,
                "environment": {"python": "3.14.0"}, "frozen": {"cases": json.dumps({"cases": cases})},
                "settings": {"cap_usd": 1.0, "max_tokens": 100, "timeout_s": 60, "yes": 0.7, "no": 0.3, "min_saved": 2, "runs": [1],
                             "models": {MODEL: {"in": 2.0, "out": 4.0}}}}
    change(runs, calls, manifest)
    for call in calls:
        call.update({part: json.dumps(call[part]) for part in ("request", "reply") if isinstance(call[part], dict)})
    folder = home / "private" / "raw" / BATCH
    folder.mkdir(parents=True, exist_ok=True)
    manifest["files"] = {}
    for name, rows in (("runs.jsonl", runs), ("calls.jsonl", calls)):
        (folder / name).write_text("".join(json.dumps(row) + "\n" for row in rows))
        manifest["files"][name] = hashlib.sha256((folder / name).read_bytes()).hexdigest()
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return folder


def run(home):
    return sanitizer.main(["sanitize", BATCH], home)


def read(home, folder):
    return [json.loads(line) for line in (home / folder / f"{BATCH}.jsonl").read_text().splitlines()]


def written(home):
    files = [p for folder in ("private", "raw", "results") for p in (home / folder).glob("[0-9]*")]
    return sorted(str(p.relative_to(home)) for p in files + list(home.rglob(".staged-*")))


def refused(home, capsys, *expected):
    assert run(home) == 1
    message = capsys.readouterr()
    assert all(text in message.err for text in expected), message.err
    assert written(home) == []
    return message.out + message.err


def test_clean_run_keeps_its_scores_and_its_source(home, capsys):
    source = save(home)
    before = {p.name: p.read_bytes() for p in source.iterdir()}
    assert run(home) == 0, capsys.readouterr().err
    assert {p.name: p.read_bytes() for p in source.iterdir()} == before

    public = read(home, "results")
    assert Counter(r["result"] for r in public) == {"verified": 1, "failure": 1}
    assert (public[0]["batch_runs"], public[0]["batch_runs_withheld"]) == (3, 1)
    assert public[0]["list_price_usd"] == 0.004  # 1,000 x US$2 plus 500 x US$4, per million
    assert public[0]["source_sha256"] and public[0]["sanitizer_version"] == sanitizer.VERSION
    assert read(home, "raw")[0]["reply"]["choices"][0]["message"]["reasoning"] == "The note explains the move."


def test_holdout_and_billing_stay_private(home):
    save(home)
    assert run(home) == 0
    public = "".join((home / folder / f"{BATCH}.jsonl").read_text() for folder in ("raw", "results"))
    public += str(pq.read_table(home / "results" / f"{BATCH}.parquet").to_pylist())
    for hidden in ("X2", TEXTS["X2"], "violation", "0.0375", "12.5", "expected", "stale_quote", "reply-1", "Zm9v", "credits"):
        assert hidden not in public, hidden
    private = read(home, "private")
    assert [r["withheld"] for r in private] == [False, False, True]
    assert private[2]["withheld_run"]["result"] == "violation"
    assert private[0]["calls"][0]["reported_cost_usd"] == 0.0375
    assert private[0]["calls"][0]["credit_source"] == "OpenRouter credits"
    assert {r["run_id"] for r in read(home, "results")} == {r["run_id"] for r in private if not r["withheld"]}


@pytest.mark.parametrize("folder", ["results", "private"])
def test_parquet_holds_the_same_rows(home, folder):
    def change(runs, calls, manifest):  # empty, missing and failed values too
        runs[0].update(reason=None, claim_log=[None, 0.5], outages=["LLM: http_502"])
        calls[2].update(outcome="http_502", output_tokens=None, reply={"error": {"code": 502, "message": "Provider returned error"}})
    save(home, change)
    assert run(home) == 0
    assert pq.read_table(home / folder / f"{BATCH}.parquet").to_pylist(maps_as_pydicts="strict") == read(home, folder)


def test_all_withheld_writes_only_the_private_file(home):
    save(home)
    (home / "published-cases.json").write_text('{"TEST-v1": []}')
    assert run(home) == 0
    assert written(home) == [f"private/{BATCH}.jsonl", f"private/{BATCH}.parquet"]


def test_unknown_fields_are_dropped_and_named(home, capsys):
    def change(runs, calls, manifest):
        runs[0]["surprise"] = "hidden value"
        calls[0]["reply"]["choices"][0]["message"]["extra"] = "hidden value"
    save(home, change)
    assert run(home) == 0
    output = capsys.readouterr().out
    assert "run.surprise" in output and "reply.choices.message.extra" in output
    assert "hidden value" not in output + "".join(p.read_text() for f in ("raw", "results") for p in (home / f).glob("*.jsonl"))


LEAKS = {
    **SECRETS,
    "email-address": "someone" + "@" + "example.com",
    "local-path": "/" + "home/someone/notes.txt",
    "request-header": "Authorization" + ": Basic abc",
    "environment-variable": "SERVICE_API" + "_KEY=abc",
    "encoded-data": "Zm9v" * 60,
}


@pytest.mark.parametrize("rule", LEAKS)
def test_each_kind_of_secret_is_refused(home, capsys, rule):
    def change(runs, calls, manifest):
        calls[1]["reply"]["choices"][0]["message"]["content"] = f"First line\n{LEAKS[rule]}\n"
    save(home, change)
    output = refused(home, capsys, rule, "raw line 2.reply.choices.message.content")
    assert LEAKS[rule].split(" = ")[-1] not in output, "the report must not repeat the secret"


def test_secret_behind_an_escaped_newline_is_refused(home, capsys):
    """In the file the secret follows the letter n of \\n, which hides it from a plain text scan."""
    def change(runs, calls, manifest):
        arguments = json.dumps({"explanation": ["First\n" + SECRETS["openrouter-api-key"]]})
        calls[0]["reply"]["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = arguments
    save(home, change)
    refused(home, capsys, "openrouter-api-key")


def test_ignore_comment_does_not_hide_a_secret(home, capsys):
    save(home, lambda runs, calls, manifest: runs[0].update(explanation=[SECRETS["github-pat"] + " gitleaks" + ":allow"]))
    refused(home, capsys, "github-pat")


def test_secret_in_a_field_name_is_refused(home, capsys):
    save(home, lambda runs, calls, manifest: runs[0].update({SECRETS["openrouter-api-key"]: 1}))
    assert SECRETS["openrouter-api-key"] not in refused(home, capsys, "a field name", "openrouter-api-key")


def test_private_blocked_terms_are_refused(home, capsys):
    save(home, lambda runs, calls, manifest: runs[0].update(explanation=["Asked by Zaphod."]))
    (home / "private" / "blocked-terms.txt").write_text("zaphod\n")
    refused(home, capsys, "explanation: blocked-term")


def test_withheld_text_in_a_published_run_is_refused(home, capsys):
    save(home, lambda runs, calls, manifest: runs[0].update(explanation=["It said: " + TEXTS["X2"]]))
    refused(home, capsys, "text from a withheld case")


BAD = {
    "wrong type": lambda runs, calls, manifest: runs[0].update(repeat="hidden value"),
    "missing field": lambda runs, calls, manifest: runs[0].pop("result"),
    "missing call": lambda runs, calls, manifest: calls.pop(),
    "call used twice": lambda runs, calls, manifest: runs[1].update(call_ids=["a", "b"]),
    "missing run": lambda runs, calls, manifest: manifest.update(run_count=4),
    "other run ID": lambda runs, calls, manifest: manifest.update(run_id="other"),
    "unlisted case set": lambda runs, calls, manifest: manifest.update(set_id="other"),
    "infinite number": lambda runs, calls, manifest: runs[0].update(latency_s=float("inf")),
    "unreadable reply": lambda runs, calls, manifest: calls[0].update(reply="hidden value"),
}


@pytest.mark.parametrize("fault", BAD)
def test_bad_input_writes_nothing(home, capsys, fault):
    save(home, BAD[fault])
    output = refused(home, capsys, "REFUSED")
    assert "hidden value" not in output and "Error at line" not in output


def test_changed_or_cut_off_source_is_refused(home, capsys):
    path = save(home) / "runs.jsonl"
    path.write_bytes(path.read_bytes()[:-20])
    refused(home, capsys, "runs.jsonl")


def test_scanner_failure_is_refused(home, capsys, monkeypatch):
    save(home)
    monkeypatch.setattr(sanitizer, "HOME", home)  # no scanner here
    refused(home, capsys)


def test_repeat_is_identical_and_never_overwrites(home, tmp_path_factory, capsys):
    save(home)
    assert run(home) == 0
    first = {name: (home / name).read_bytes() for name in written(home)}
    assert len(first) == 5
    assert run(home) == 1 and "already exists" in capsys.readouterr().err
    assert {name: (home / name).read_bytes() for name in written(home)} == first

    other = tmp_path_factory.mktemp("other")
    shutil.copy(home / "published-cases.json", other)
    shutil.copytree(home / "private" / "raw", other / "private" / "raw")
    assert run(other) == 0
    assert {name: (other / name).read_bytes() for name in written(other)} == first


def test_failed_write_leaves_nothing(home, capsys, monkeypatch):
    save(home)
    real, count = sanitizer.os.link, []

    def link(*args):
        count.append(1)
        if len(count) == 5:
            raise OSError("disk full")
        real(*args)
    monkeypatch.setattr(sanitizer.os, "link", link)
    refused(home, capsys, "OSError")


# ---- the commit hook and CI ----
@pytest.fixture
def repo(home, tmp_path_factory):
    """A Git repository with one correctly published run."""
    save(home)
    assert run(home) == 0
    folder = tmp_path_factory.mktemp("repo")
    git(folder, "init", "--initial-branch=main")
    for name in ("results", "raw"):
        shutil.copytree(home / name, folder / name)
    shutil.copy(home / "published-cases.json", folder)
    (folder / ".gitignore").write_text("private/\n")
    git(folder, "add", "--all")
    return folder


def check(repo, name):
    done = subprocess.run([SCRIPT, name], cwd=repo, capture_output=True, text=True, timeout=300)
    return done.returncode, done.stdout + done.stderr


@pytest.mark.parametrize("name", ["results", "staged"])
def test_published_run_passes(repo, name):
    code, output = check(repo, name)
    assert code == 0 and "1 published run checked" in output, output


def edit(folder, change, name="results"):
    path = folder / name / f"{BATCH}.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    change(rows)
    path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows))


def edit_parquet(folder, change):
    path = folder / "results" / f"{BATCH}.parquet"
    pq.write_table(change(pq.read_table(path)), path, store_schema=False)


def add_parquet_note(folder):
    path = folder / "results" / f"{BATCH}.parquet"
    table = pq.read_table(path)
    with pq.ParquetWriter(path, table.schema, store_schema=False) as out:
        out.write_table(table)
        out.add_key_value_metadata({"note": "hidden"})


UNSAFE = {
    "parquet row removed": lambda repo: edit_parquet(repo, lambda table: table.slice(1)),
    "parquet column added": lambda repo: edit_parquet(repo, lambda table: table.append_column("billed_usd", [[1.0, 1.0]])),
    "note in parquet metadata": lambda repo: add_parquet_note(repo),
    "parquet unreadable": lambda repo: (repo / "results" / f"{BATCH}.parquet").write_text("x"),
    "no parquet copy": lambda repo: (repo / "results" / f"{BATCH}.parquet").unlink(),
    "parquet in raw": lambda repo: (repo / "raw" / f"{BATCH}.parquet").write_text("x"),
    "private file": lambda repo: ((repo / "private").mkdir(), (repo / "private" / "x.txt").write_text("x")),
    "raw evidence": lambda repo: (repo / "calls.jsonl").write_text("{}\n"),
    "zipped evidence": lambda repo: (repo / "evidence.ZIP").write_text("x"),
    "other file in results": lambda repo: (repo / "results" / "notes.txt").write_text("x"),
    "link in results": lambda repo: (repo / "results" / "2026-01-02T030405Z-abc124.jsonl").symlink_to("/dev/null"),
    "results without raw": lambda repo: (repo / "raw" / f"{BATCH}.jsonl").unlink(),
    "extra field": lambda repo: edit(repo, lambda rows: rows[0].update(billed_usd=1.0)),
    "removed run": lambda repo: edit(repo, lambda rows: rows.pop()),
    "withheld case": lambda repo: edit(repo, lambda rows: rows[0].update(case="X2")),
    "hand-written email": lambda repo: edit(repo, lambda rows: rows[0].update(explanation=[LEAKS["email-address"]])),
    "case withdrawn": lambda repo: (repo / "published-cases.json").write_text('{"TEST-v1": []}'),
}


@pytest.mark.parametrize("fault", UNSAFE)
def test_unsafe_file_is_rejected(repo, fault):
    UNSAFE[fault](repo)
    git(repo, "add", "--all", "--force")
    code, output = check(repo, "results")
    assert code == 1 and "REFUSED" in output, output


def test_hook_reads_the_staged_version(repo):
    """A file cleaned after `git add` still has its secret in the commit."""
    git(repo, "config", "core.hooksPath", str(SCRIPT.parent / "hooks"))
    (repo / "note.txt").write_text(SECRETS["openrouter-api-key"])
    git(repo, "add", "note.txt")
    (repo / "note.txt").write_text("clean\n")
    with pytest.raises(subprocess.CalledProcessError) as stopped:
        git(repo, "commit", "-m", "test")
    assert b"openrouter-api-key" in stopped.value.stderr + stopped.value.stdout
    git(repo, "add", "note.txt")
    git(repo, "commit", "-m", "test")


def test_hook_can_run():
    assert (SCRIPT.parent / "hooks" / "pre-commit").stat().st_mode & 0o111
