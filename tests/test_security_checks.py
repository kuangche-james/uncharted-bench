"""Each security check must pass a clean repository and reject a planted fault.

Fake secrets are joined at run time, so this file itself stays clean.
"""

import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "security-checks"
BODY = "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6"


def git(repo, *args):
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *identity, *args], cwd=repo, check=True, capture_output=True)


def commit(repo, files):
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git(repo, "add", "--all")
    git(repo, "commit", "-m", "test")


def check(repo, *names):
    done = subprocess.run([SCRIPT, *names], cwd=repo, capture_output=True, text=True, timeout=300)
    return done.returncode, done.stdout + done.stderr


@pytest.fixture
def repo(tmp_path):
    folder = tmp_path / "repo"
    folder.mkdir()
    git(folder, "init", "--initial-branch=main")
    commit(folder, {"hello.py": 'print("hello")\n', "note.txt": "user_authenticationservice, 2026-12-31\n"})
    return folder


def test_clean_repository_passes(repo):
    code, output = check(repo, "ruff", "gitleaks", "zizmor")
    assert code == 0, output


def test_unknown_check_is_refused(repo):
    assert check(repo, "rufff")[0] == 2


def test_ruff_rejects_unsafe_code(repo):
    commit(repo, {"bad.py": "import subprocess\n\nsubprocess.run(input(), shell=True)\n"})
    code, output = check(repo, "ruff")
    assert code == 1 and "S602" in output


SECRETS = {
    "openrouter-api-key": "sk-or-" + "v1-" + "0123456789abcdef" * 4,
    "openrouter-generation-id": "gen-" + "1700000000-" + BODY[:20],
    "provider-account-id": "user" + "_" + BODY[:28],
    "stripe-billing-id": "cus" + "_" + BODY[:14],
    "gcp-billing-account": "-".join(["01A2B3", "C4D5E6", "F7A8B9"]),
    "cloud-account-id": "aws_account" + "_id = " + "1234" * 3,
    "github-pat": "ghp" + "_" + BODY + "q7R8",  # a default gitleaks rule
}


@pytest.mark.parametrize("rule", SECRETS)
def test_gitleaks_rejects_each_identifier(repo, rule):
    (repo / "note.txt").write_text(f"value: {SECRETS[rule]}\n")  # not committed
    code, output = check(repo, "gitleaks")
    assert code == 1 and rule in output
    assert SECRETS[rule].split(" = ")[-1] not in output, "the report must not repeat the secret"


def test_gitleaks_finds_a_deleted_secret(repo):
    commit(repo, {"note.txt": SECRETS["openrouter-api-key"]})
    commit(repo, {"note.txt": "clean\n"})
    assert check(repo, "gitleaks")[0] == 1


def test_gitleaks_refuses_a_shallow_clone(repo, tmp_path):
    commit(repo, {"second.txt": "two commits\n"})
    git(tmp_path, "clone", "--depth=1", repo.as_uri(), "shallow")
    code, output = check(tmp_path / "shallow", "gitleaks")
    assert code == 1 and "Full Git history" in output


def test_zizmor_rejects_script_injection(repo):
    commit(repo, {".github/workflows/bad.yml": (
        "on: issues\njobs:\n  bad:\n    runs-on: ubuntu-latest\n    steps:\n"
        "      - run: echo ${{ github.event.issue.title }}\n")})
    code, output = check(repo, "zizmor")
    assert code == 1 and "template-injection" in output


def test_pip_audit_rejects_a_vulnerable_package(repo):
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "bad"\nversion = "0"\nrequires-python = ">=3.14"\ndependencies = ["jinja2==2.11.2"]\n')
    subprocess.run(["uv", "lock"], cwd=repo, check=True, capture_output=True)
    code, output = check(repo, "pip-audit")
    assert code == 1 and "jinja2" in output.lower()


def test_npm_audit_rejects_a_vulnerable_package(repo):
    (repo / "page").mkdir()
    (repo / "page" / "package.json").write_text('{"name": "bad", "version": "0.0.0", "dependencies": {"lodash": "4.17.4"}}')
    subprocess.run(["npm", "install", "--package-lock-only", "--no-audit"], cwd=repo / "page", check=True, capture_output=True)
    code, output = check(repo, "npm-audit")
    assert code == 1 and "lodash" in output


def test_pip_audit_needs_a_lockfile(repo):
    code, output = check(repo, "pip-audit")
    assert code == 1 and "uv.lock is missing" in output
