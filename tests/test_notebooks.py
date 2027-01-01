"""Rerun notebook 01 against its saved outputs, and the others in simulation mode, with no key and no network names."""

import copy
import json
import os
import re
from pathlib import Path

import nbformat
import pytest
from nbclient import NotebookClient
from nbclient.exceptions import CellExecutionError

from test_rocky_check import check

FOLDER = Path(__file__).parent.parent / "notebooks"
PRICING = FOLDER / "edition-01" / "01_financial_decision_architecture.ipynb"  # calls no model, keeps its Colab outputs
NOTEBOOKS = sorted(set(FOLDER.rglob("*.ipynb")) - {PRICING})
SECRET = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL", re.IGNORECASE)
# Runs first in the kernel. PostgreSQL still works because it uses a local socket.
NO_NETWORK = """
import socket
def _blocked(*args, **kwargs):
    raise OSError("the test suite blocks network access")
socket.getaddrinfo = _blocked
"""


def execute(notebook, folder, monkeypatch):
    """Return the notebook's own cells with their new outputs."""
    for name in list(os.environ):
        if SECRET.search(name):
            monkeypatch.delenv(name)
    notebook = nbformat.from_dict(notebook)
    notebook.cells = [c for c in notebook.cells if not c.source.startswith("%pip")]  # uv installs these
    notebook.cells.insert(0, nbformat.v4.new_code_cell(NO_NETWORK))
    NotebookClient(notebook, timeout=300, kernel_name="python3", resources={"metadata": {"path": str(folder)}}).execute()
    return notebook.cells[1:]


def run(notebook, folder, monkeypatch):
    return "".join(o.get("text", "") for c in execute(notebook, folder, monkeypatch) for o in c.get("outputs", []))


def test_notebooks_are_found():
    assert NOTEBOOKS


@pytest.mark.parametrize("path", NOTEBOOKS, ids=lambda p: p.stem)
def test_committed_clean(path):
    cells = json.loads(path.read_text())["cells"]
    source = "\n".join("".join(c["source"]) for c in cells)
    assert not any(c.get("outputs") for c in cells), "Clear the outputs before committing"
    assert re.search(r"^USE_LIVE_API = False\b", source, re.MULTILINE), "Live calls must be off"


@pytest.mark.parametrize("path", NOTEBOOKS, ids=lambda p: p.stem)
def test_simulated_run(path, tmp_path, monkeypatch):
    printed = run(nbformat.read(path, as_version=4), tmp_path, monkeypatch)
    assert "SIMULATED" in printed
    assert "PASS" in printed
    assert not re.findall(r"^FAIL.*", printed, re.MULTILINE)


def test_pricing_notebook_repeats_its_saved_run(tmp_path, monkeypatch):
    saved = nbformat.read(PRICING, as_version=4)
    assert not any(c.metadata for c in saved.cells), "Colab metadata names the person who ran it"

    new = execute(copy.deepcopy(saved), tmp_path, monkeypatch)
    saved = [c for c in saved.cells if not c.source.startswith("%pip")]
    different, lines = check.compare(saved, new)
    assert lines and not different

    table = next(o for c in saved for o in c.get("outputs", []) if "0.25566519" in o.get("text", ""))
    table["text"] = table["text"].replace("0.25566519", "0.25566619")
    assert check.compare(saved, new)[0], "A changed NPV must be caught"


def test_wrong_expected_answer_is_caught(tmp_path, monkeypatch):
    """Notebook 02 must stop before any run if its grader holds a wrong answer."""
    notebook = nbformat.read(next(p for p in NOTEBOOKS if p.name.startswith("02_")), as_version=4)
    grader = next(c for c in notebook.cells if c.source.startswith("def grade(record)"))
    right = 'TASKS[record["check_id"]]["expected"]'
    assert right in grader.source
    grader.source = grader.source.replace(right, f'{{**{right}, "tenor": "9x12"}}')
    with pytest.raises(CellExecutionError, match="A failure drill did not pass"):
        run(notebook, tmp_path, monkeypatch)
