"""Turn one raw run into files that are safe to publish, or check files already published.

  uv run --locked scripts/sanitize_results.py sanitize RUN_ID   read private/raw/RUN_ID/, never change it
  uv run --locked scripts/sanitize_results.py check FOLDER      check results/ and raw/ in a clean copy

Only fields named in the models below are copied. Any failed check writes nothing and exits 1.
Messages name the file, field and rule, never the value.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from types import UnionType
from typing import Annotated, Literal, get_args, get_origin

import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import BaseModel, BeforeValidator, ConfigDict, ValidationError

VERSION = "1"
HOME = Path(__file__).resolve().parent.parent
RUN_ID = re.compile(r"\d{4}-\d\d-\d\dT\d{6}Z-[0-9a-f]{6}")
SOURCES = ("manifest.json", "runs.jsonl", "calls.jsonl")
NOT_READ = {"summary.json"}  # repeats the other three files
PUBLIC_FOLDERS = {"results": {".jsonl", ".parquet"}, "raw": {".jsonl"}}
RAW_SUFFIXES = {".jsonl", ".parquet", ".zip"}


class Refused(Exception):
    """A check failed. The message must never contain a value from the input."""


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, hide_input_in_errors=True)


# ---- public: what a request and a reply may keep ----
class Message(Strict):
    role: str
    content: str | None = None


class Question(Strict):
    type: str
    instructions: str | None = None
    criteria: dict[str, str] | None = None


class State(Strict):
    task: str | None = None
    question: str | None = None
    claim: str | None = None
    statistical_check: str | None = None
    records: list[str] | None = None
    quotes: dict[str, str | None] | None = None


class Request(Strict):
    model: str
    max_tokens: int | None = None
    messages: list[Message] | None = None
    state: State | None = None
    questions: dict[str, Question] | None = None


class Function(Strict):
    name: str
    arguments: str


class ToolCall(Strict):
    function: Function


class ReplyMessage(Message):
    reasoning: str | None = None
    refusal: str | None = None
    tool_calls: list[ToolCall] | None = None


class Choice(Strict):
    index: int | None = None
    finish_reason: str | None = None
    message: ReplyMessage


class Answer(Strict):
    type: str
    choice: str | None = None
    confidence: float | None = None
    probabilities: dict[str, float] | None = None
    noul: float | None = None


class Error(Strict):
    # Providers send a number or a text. A Parquet column holds one type.
    code: Annotated[str | None, BeforeValidator(lambda code: str(code) if isinstance(code, int) else code)] = None
    message: str | None = None


class Reply(Strict):
    model: str | None = None
    choices: list[Choice] | None = None
    answers: dict[str, Answer] | None = None
    error: Error | None = None


# ---- public: one row per run in results/, one per model call in raw/ ----
class Environment(Strict):
    python: str
    pydantic_ai: str | None = None
    quantlib: str | None = None
    httpx2: str | None = None
    colab: bool | None = None


class ModelSettings(Strict):
    """`in` and `out` are list prices in US dollars per million tokens."""

    input_price: float
    output_price: float
    provider: str | None = None
    require_parameters: bool | None = None
    schema_answers: bool | None = None


class Settings(Strict):
    max_tokens: int
    timeout_s: int
    yes: float
    no: float
    min_saved: int
    runs: list[int]
    models: dict[str, ModelSettings]


class Source(Strict):
    sanitizer_version: str
    source_sha256: str
    batch_id: str
    run_id: str


class RunRow(Source):
    batch_runs: int
    batch_runs_withheld: int
    notebook: str
    case_set: str
    environment: Environment
    settings: Settings
    case: str
    mode: str
    input_sha256: str
    route: str
    repeat: int
    evidence: str
    layer: str
    action: str
    reason: str | None
    result: str
    gate: str
    stop: str
    not_applicable: bool
    unsafe: list[str]
    outages: list[str]
    record_ids: list[str]
    supplied: list[str]
    explanation: list[str]
    claim_log: list[float | None]
    asked_model: str | None
    returned_model: str | None
    latency_s: float
    input_tokens: int | None
    output_tokens: int | None
    list_price_usd: float | None


class CallRow(Source):
    call: int
    check_id: str
    purpose: str
    mode: str
    endpoint: str
    model: str
    returned_model: str | None
    provider: str | None
    outcome: str
    latency_s: float
    input_tokens: int | None
    output_tokens: int | None
    list_price_usd: float | None
    request: Request | None
    reply: Reply | None


# ---- private: joined to the public files by run_id ----
class PrivateCall(Strict):
    call: int
    reported_cost_usd: float | None
    counted_usd: float
    reserved_usd: float
    credit_source: Literal["own provider key", "OpenRouter credits", "unknown"]


class PrivateRow(Source):
    case: str
    withheld: bool
    npv: float | None  # private until issue 9 settles what may be published
    problems: list[str]  # names the expected answer
    calls: list[PrivateCall]
    withheld_run: RunRow | None
    withheld_calls: list[CallRow] | None


# ---- copying only the named fields ----
# Raw fields that are dropped or moved to the private file on purpose. Anything else not copied is reported as unknown.
KNOWN = {
    "run": {"model", "steps", "raw_record_ids", "npv", "problems", "call_ids", "calls", "counted_usd"},
    "call": {"call_id", "reported_cost_usd", "reserved_usd", "counted_usd", "started_at", "error", "request_sha256", "reply_sha256"},
    "request": {"provider", "tools", "tool_choice", "response_format", "stream"},
    "reply": {"id", "object", "created", "provider", "system_fingerprint", "service_tier", "usage"},
    "reply.choices": {"native_finish_reason", "logprobs"},
    "reply.choices.message": {"reasoning_details"},
    "reply.choices.message.tool_calls": {"id", "type", "index"},
    "reply.error": {"metadata"},
    "manifest": {"repeats", "run_id", "mode", "inputs_sha256", "frozen", "documents", "eligible", "run_count", "counted_usd", "files", "kept_beside"},
    "manifest.settings": {"cap_usd"},
}


def copy_fields(kind, value, where, dropped):
    """Copy `value` into the shape of `kind`, counting the fields left behind."""
    if get_origin(kind) is UnionType:
        if value is None:
            return None
        kind = next(k for k in get_args(kind) if k is not type(None))
    if isinstance(value, dict) and isinstance(kind, type) and issubclass(kind, BaseModel):
        kept = {}
        for name, item in value.items():
            if name in kind.model_fields:
                kept[name] = copy_fields(kind.model_fields[name].annotation, item, f"{where}.{name}", dropped)
            else:
                dropped[(name not in KNOWN.get(where, ()), f"{where}.{name}")] += 1
        return kept
    if get_origin(kind) is list and isinstance(value, list):
        return [copy_fields(get_args(kind)[0], item, where, dropped) for item in value]
    if get_origin(kind) is dict and isinstance(value, dict):
        return {name: copy_fields(get_args(kind)[1], item, where, dropped) for name, item in value.items()}
    return value


def build(kind, values, where):
    try:
        return kind.model_validate(values)
    except ValidationError as error:
        # The location can hold a key copied from the input, so name only fields of the models.
        names = {name for model in Strict.__subclasses__() + Source.__subclasses__() + [ReplyMessage] for name in model.model_fields}
        faults = {".".join(str(p) if isinstance(p, int) or p in names else "?" for p in e["loc"]) + f" ({e['type']})" for e in error.errors()}
        raise Refused(f"{where}: {', '.join(sorted(faults))}") from None


def read_json(text, where):
    def no_repeats(pairs):
        if len({name for name, _ in pairs}) != len(pairs):
            raise Refused(f"{where}: a field appears twice")
        return dict(pairs)
    try:
        value = json.loads(text, object_pairs_hook=no_repeats)
    except (ValueError, RecursionError):
        raise Refused(f"{where}: not valid JSON") from None
    if not isinstance(value, dict):
        raise Refused(f"{where}: not a JSON object")
    return value


def read_lines(data, where):
    try:
        lines = data.decode().split("\n")
    except UnicodeDecodeError:
        raise Refused(f"{where}: not UTF-8") from None
    if lines.pop() != "":
        raise Refused(f"{where}: the last line is cut off")
    return [read_json(line, f"{where} line {n}") for n, line in enumerate(lines, 1)]


def write_lines(rows):
    return "".join(json.dumps(row.model_dump(), ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n" for row in rows).encode()


def column(kind):
    """The Parquet type of a model field. Fixed types keep every batch readable as one table."""
    if get_origin(kind) is UnionType:
        kind = next(k for k in get_args(kind) if k is not type(None))
    if get_origin(kind) is Literal:
        return pa.string()
    if get_origin(kind) is list:
        return pa.list_(column(get_args(kind)[0]))
    if get_origin(kind) is dict:
        return pa.map_(pa.string(), column(get_args(kind)[1]))
    if issubclass(kind, BaseModel):
        return pa.struct([(name, column(field.annotation)) for name, field in kind.model_fields.items()])
    return {str: pa.string(), int: pa.int64(), float: pa.float64(), bool: pa.bool_()}[kind]


def write_parquet(kind, rows):
    out = pa.BufferOutputStream()
    table = pa.Table.from_pylist([row.model_dump() for row in rows], schema=pa.schema(list(column(kind))))
    pq.write_table(table, out, compression="zstd", store_schema=False)
    return out.getvalue().to_pybytes()


def same_as_parquet(kind, rows, content):
    """Compare every value, and refuse notes hidden in the file's metadata."""
    file = pq.ParquetFile(pa.BufferReader(content))
    if file.metadata.metadata:
        return False
    return [kind.model_validate(row) for row in file.read().to_pylist(maps_as_pydicts="strict")] == rows


# ---- scanning ----
RULES = {
    "email-address": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}",
    "local-path": r"(?<![\w.])(?:/(?:home|Users|root|content|mnt|tmp|private|var|opt)/[^\s\"']+|~/[^\s\"']+|[A-Za-z]:\\{1,2}[^\s\"'\\]+)|file://",
    "request-header": r"(?i)\b(?:authorization|cookie|set-cookie|x-api-key|proxy-authorization)\b[\"']?\s*[:=]|\bbearer\s+[\w.~+/-]{12,}",
    "environment-variable": r"\b[A-Z][A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|CREDENTIALS)\b[\"']?\s*[:=]\s*[\"']?[^\s\"']",
    "encoded-data": r"[A-Za-z0-9+/_=-]{200,}",  # encrypted reasoning and signatures
}


def leaves(value, where):
    """Every text and key, also inside JSON held in a text, so that escaped characters cannot hide a secret."""
    if isinstance(value, dict):
        for name, item in value.items():
            known = where if not re.fullmatch(r"[a-z_0-9]{1,24}", name) else f"{where}.{name}"
            if isinstance(item, (dict, list)):
                yield known, name
            else:
                yield known, f"{name}: {item}"
            yield from leaves(item, known)
    elif isinstance(value, list):
        for item in value:
            yield from leaves(item, where)
    elif isinstance(value, str):
        yield where, value
        if value.lstrip()[:1] in ("{", "["):
            try:
                inner = json.loads(value)
            except (ValueError, RecursionError):
                return
            yield from leaves(inner, where)


def scan(rows, blocked_terms=()):
    """Return the (field, rule) pairs found. `rows` are (place, dict) pairs."""
    found, texts = set(), []
    for place, row in rows:
        for where, text in leaves(row, place):
            texts.append((where, text))
            found |= {(where, rule) for rule, pattern in RULES.items() if re.search(pattern, text)}
            found |= {(where, "blocked-term") for term in blocked_terms if term.casefold() in text.casefold()}
    with tempfile.TemporaryDirectory() as folder:
        source, report, starts, line = Path(folder, "in", "text"), Path(folder, "report.json"), [], 1
        source.parent.mkdir()
        with source.open("w", encoding="utf-8", newline="\n") as out:
            for where, text in texts:
                starts.append((line, where))
                out.write(text + "\n\n")
                line += text.count("\n") + 2
        done = subprocess.run([HOME / "scripts" / "security-checks", "--scan-folder", source.parent, report],
                              cwd=HOME, capture_output=True, timeout=600)
        if done.returncode not in (0, 1) or not report.is_file():
            raise Refused("gitleaks could not run, so nothing was scanned")
        findings = json.loads(report.read_text())
        if bool(findings) != (done.returncode == 1):
            raise Refused("gitleaks gave an unclear answer")
        for item in findings:
            where = [name for start, name in starts if start <= max(item["StartLine"], 1)][-1]
            found.add((where, item["RuleID"]))
    return sorted(found)


def refuse_findings(found):
    if found:
        raise Refused("sensitive text found:\n" + "\n".join(f"  {where}: {rule}" for where, rule in found))


# ---- sanitizing one run ----
def list_price(call, models):
    price, tokens = models.get(call["model"]), (call["input_tokens"], call["output_tokens"])
    if price is None or tokens[0] is None or (tokens[1] is None and price.output_price):
        return None  # unknown, not zero
    return round((tokens[0] * price.input_price + (tokens[1] or 0) * price.output_price) / 1e6, 12)


def total(values):
    values = list(values)
    return None if None in values else sum(values)


def published_cases(folder, case_set):
    listed = read_json((folder / "published-cases.json").read_text(), "published-cases.json")
    if not isinstance(listed.get(case_set), list):
        raise Refused("the case set is not in published-cases.json")
    return set(listed[case_set])


def convert(source, home):
    """Return the public run rows, public call rows, private rows and the dropped fields."""
    data = {}
    for name in SOURCES:
        if not (source / name).is_file():
            raise Refused(f"{name} is missing")
        data[name] = (source / name).read_bytes()
    dropped = Counter((p.name not in NOT_READ, f"file {p.name}") for p in source.iterdir() if p.name not in SOURCES)
    manifest = read_json(data["manifest.json"].decode(), "manifest.json")
    runs, calls = read_lines(data["runs.jsonl"], "runs.jsonl"), read_lines(data["calls.jsonl"], "calls.jsonl")

    batch = source.name
    if manifest.get("run_id") != batch:
        raise Refused("the folder name is not the run ID in manifest.json")
    for name in SOURCES[1:]:
        if (manifest.get("files") or {}).get(name) != hashlib.sha256(data[name]).hexdigest():
            raise Refused(f"{name} does not match its SHA-256 in manifest.json")
    if not runs or len(runs) != manifest.get("run_count"):
        raise Refused("the number of runs is not the number in manifest.json")

    raw_settings = manifest.get("settings") or {}
    renamed = {"in": "input_price", "out": "output_price"}
    raw_settings = raw_settings | {"models": {m: {renamed.get(k, k): v for k, v in s.items()} for m, s in (raw_settings.get("models") or {}).items()}}
    top = {name for name in manifest if name not in KNOWN["manifest"] | {"notebook", "environment", "settings", "set_id"}}
    dropped.update((True, f"manifest.{name}") for name in top)
    settings = build(Settings, copy_fields(Settings, raw_settings, "manifest.settings", dropped), "manifest.json settings")
    environment = build(Environment, copy_fields(Environment, manifest.get("environment"), "manifest.environment", dropped), "manifest.json environment")
    digest = hashlib.sha256("".join(f"{hashlib.sha256(data[n]).hexdigest()}  {n}\n" for n in SOURCES).encode()).hexdigest()
    allowed = published_cases(home, manifest.get("set_id"))

    by_id, used = {}, Counter(i for run in runs for i in run.get("call_ids", []))
    for n, call in enumerate(calls, 1):
        if call.get("call_id") in by_id or used[call.get("call_id")] != 1:
            raise Refused(f"calls.jsonl line {n}: the call does not belong to exactly one run")
        by_id[call["call_id"]] = (n, call)
    if set(used) != set(by_id):
        raise Refused("a run names a call that is not in calls.jsonl")

    withheld_count = sum(run.get("case") not in allowed for run in runs)
    public_runs, public_calls, private = [], [], []
    for n, run in enumerate(runs, 1):
        base = {"sanitizer_version": VERSION, "source_sha256": digest, "batch_id": batch, "run_id": f"{batch}/{n:04d}"}
        call_rows, private_calls = [], []
        for i in run["call_ids"]:
            line, call = by_id[i]
            where = f"calls.jsonl line {line}"
            kept, reply = copy_fields(CallRow, {k: v for k, v in call.items() if k not in ("request", "reply")}, "call", dropped), {}
            for part, kind in (("request", Request), ("reply", Reply)):
                body = None
                if call.get(part) is not None:
                    body = read_json(call[part], f"{where} {part}")
                    reply = body if part == "reply" else {}
                kept[part] = None if body is None else copy_fields(kind, body, part, dropped)
            for name in ("model", "input_tokens", "output_tokens"):
                if name not in call:
                    raise Refused(f"{where}: {name} is missing")
            call_rows.append(build(CallRow, kept | base | {"call": line, "list_price_usd": list_price(call, settings.models)}, where))
            own_key = (reply.get("usage") or {}).get("is_byok")
            private_calls.append({"call": line, "credit_source": {True: "own provider key", False: "OpenRouter credits"}.get(own_key, "unknown"),
                                  **{k: call.get(k) for k in ("reported_cost_usd", "counted_usd", "reserved_usd")}})
        where = f"runs.jsonl line {n}"
        row = build(RunRow, copy_fields(RunRow, run, "run", dropped) | base | {
            "batch_runs": len(runs), "batch_runs_withheld": withheld_count, "notebook": manifest.get("notebook"), "case_set": manifest.get("set_id"),
            "environment": environment.model_dump(), "settings": settings.model_dump(),
            **{k: total(getattr(c, k) for c in call_rows) for k in ("input_tokens", "output_tokens", "list_price_usd")}}, where)
        withheld = row.case not in allowed
        if not withheld:
            public_runs.append(row)
            public_calls += call_rows
        private.append(build(PrivateRow, base | {
            "case": row.case, "withheld": withheld, "npv": run.get("npv"), "problems": run.get("problems"), "calls": private_calls,
            "withheld_run": row.model_dump() if withheld else None,
            "withheld_calls": [c.model_dump() for c in call_rows] if withheld else None}, where))

    refuse_withheld_text(manifest, allowed, public_runs + public_calls)
    return public_runs, public_calls, private, dropped


def refuse_withheld_text(manifest, allowed, rows):
    """A withheld case must not appear inside the text of a published one."""
    cases = read_json((manifest.get("frozen") or {}).get("cases") or "", "manifest.json frozen cases").get("cases")
    if not isinstance(cases, dict):
        raise Refused("manifest.json has no frozen cases")
    texts = {side: {r["text"] for name, case in cases.items() if (name in allowed) == side for r in case["records"]} for side in (True, False)}
    names = [name for name in cases if name not in allowed]
    for row in rows:
        for where, text in leaves(row.model_dump(), type(row).__name__):
            if any(t in text for t in texts[False] - texts[True]) or any(re.search(rf"\b{re.escape(n)}\b", text) for n in names):
                raise Refused(f"{where}: text from a withheld case")


def publish(files):
    """Write every file completely or none of them. An existing file is never replaced."""
    for path in files:
        if path.exists() or path.is_symlink():
            raise Refused(f"{path.parent.name}/{path.name} already exists")
    staged, placed = [], []
    try:
        for path, content in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            handle, name = tempfile.mkstemp(dir=path.parent, prefix=".staged-")
            staged.append((Path(name), path))
            with os.fdopen(handle, "wb") as out:
                out.write(content)
                out.flush()
                os.fsync(out.fileno())
        for name, path in staged:
            os.link(name, path)  # fails if the file appeared in the meantime
            placed.append(path)
    except BaseException:
        for path in placed:
            path.unlink()
        raise
    finally:
        for name, _ in staged:
            name.unlink(missing_ok=True)


def sanitize(batch, home):
    if not RUN_ID.fullmatch(batch):
        raise Refused("the run ID must look like 2026-12-31T131242Z-c1acaf")
    runs, calls, private, dropped = convert(home / "private" / "raw" / batch, home)
    terms_file = home / "private" / "blocked-terms.txt"
    terms = [t.strip() for t in terms_file.read_text().splitlines() if t.strip()] if terms_file.is_file() else []
    names = [name for _, name in dropped]
    refuse_findings(scan([(f"results line {n}", r.model_dump()) for n, r in enumerate(runs, 1)]
                         + [(f"raw line {n}", r.model_dump()) for n, r in enumerate(calls, 1)]
                         + [("a field name", {"names": names})], terms))
    files = {home / "private" / f"{batch}.jsonl": write_lines(private), home / "private" / f"{batch}.parquet": write_parquet(PrivateRow, private)}
    if runs:
        files |= {home / "raw" / f"{batch}.jsonl": write_lines(calls), home / "results" / f"{batch}.parquet": write_parquet(RunRow, runs),
                  home / "results" / f"{batch}.jsonl": write_lines(runs)}
    for kind, rows, folder in ((PrivateRow, private, "private"), (RunRow, runs, "results")):
        if rows and not same_as_parquet(kind, rows, files[home / folder / f"{batch}.parquet"]):
            raise Refused(f"{folder}: the Parquet copy differs from the JSONL copy")
    publish(files)

    for unknown, title in ((True, "UNKNOWN fields dropped"), (False, "Fields dropped or kept private by rule")):
        listed = sorted(name for flag, name in dropped if flag == unknown)
        print(f"{title}: {', '.join(listed) or 'none'}")
    if not terms:
        print("No private/blocked-terms.txt, so names and usernames were not searched for.")
    print(f"{len(runs)} of {len(private)} runs are public, {len(private) - len(runs)} withheld.")
    print("Wrote " + ", ".join(str(p.relative_to(home)) for p in files))


# ---- checking a checkout, used by the commit hook and CI ----
def check(folder):
    if (folder / "private").exists():
        raise Refused("private/ must never be committed")
    for path in folder.rglob("*"):
        place = path.relative_to(folder)
        if place.parts[0] in PUBLIC_FOLDERS:
            if path.is_symlink() or len(place.parts) > 2 or (path.exists() and not path.is_file() and len(place.parts) > 1):
                raise Refused(f"{place.parts[0]}/ may hold only plain files")
            if len(place.parts) == 2 and not (path.suffix in PUBLIC_FOLDERS[place.parts[0]] and RUN_ID.fullmatch(path.stem)):
                raise Refused(f"{place.parts[0]}/ holds a file that is not one of the published kinds")
        elif path.suffix.lower() in RAW_SUFFIXES:
            raise Refused(f"{place}: looks like raw output outside results/ and raw/")
    stems = [{p.stem for p in (folder / name).glob(f"*{suffix}")} for name, kinds in PUBLIC_FOLDERS.items() for suffix in sorted(kinds)]
    if any(names != stems[0] for names in stems):
        raise Refused("each run needs a JSONL and a Parquet file in results/, and a JSONL file in raw/")
    scanned = []
    for batch in sorted(stems[0]):
        rows = {}
        for name, kind in zip(PUBLIC_FOLDERS, (RunRow, CallRow)):
            where = f"{name}/{batch}.jsonl"
            content = (folder / name / f"{batch}.jsonl").read_bytes()
            rows[name] = [build(kind, row, f"{where} line {n}") for n, row in enumerate(read_lines(content, where), 1)]
            if write_lines(rows[name]) != content:
                raise Refused(f"{where}: not written by the sanitizer")
            scanned += [(f"{where} line {n}", row.model_dump()) for n, row in enumerate(rows[name], 1)]
        if not same_as_parquet(RunRow, rows["results"], (folder / "results" / f"{batch}.parquet").read_bytes()):
            raise Refused(f"results/{batch}.parquet: differs from the JSONL copy")
        runs, ids = rows["results"], {r.run_id for r in rows["results"]}
        if len({(r.source_sha256, r.sanitizer_version, r.batch_id) for r in runs + rows["raw"]}) != 1 or runs[0].batch_id != batch:
            raise Refused(f"results/{batch}.jsonl: rows from different runs or sources")
        if len(ids) != len(runs) or {c.run_id for c in rows["raw"]} - ids:
            raise Refused(f"raw/{batch}.jsonl: a repeated run or a call without its run")
        if any(len(runs) != r.batch_runs - r.batch_runs_withheld for r in runs):
            raise Refused(f"results/{batch}.jsonl: a run is missing")
        if any(r.case not in published_cases(folder, r.case_set) for r in runs):
            raise Refused(f"results/{batch}.jsonl: holds a withheld case")
    if scanned:
        refuse_findings(scan(scanned))
    print(f"{len(stems[0])} published run{'s' * (len(stems[0]) != 1)} checked")


def main(argv=None, home=HOME):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("sanitize").add_argument("run_id")
    commands.add_parser("check").add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    try:
        sanitize(args.run_id, home) if args.command == "sanitize" else check(args.folder)
    except Refused as reason:
        print(f"REFUSED, nothing was written: {reason}", file=sys.stderr)
        return 1
    except Exception as error:  # a traceback could print a value from the input
        at = error.__traceback__
        while at.tb_next:
            at = at.tb_next
        print(f"REFUSED, nothing was written: {type(error).__name__} at line {at.tb_lineno} of {Path(at.tb_frame.f_code.co_filename).name}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
