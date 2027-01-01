"""rocky/check.py must accept rounding, reject a real change, and keep private content out of its output."""

import importlib.util
from pathlib import Path

import nbformat
import pytest

spec = importlib.util.spec_from_file_location("rocky_check", Path(__file__).parent.parent / "rocky" / "check.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


@pytest.mark.parametrize("saved, new, expected", [
    ("x VALUED 0.12345678 PASS", "x VALUED 0.12345679 PASS", True),
    ("x VALUED -0.00000000 PASS", "x VALUED 0.00000000 PASS", True),
    ("x VALUED 0.12345678 PASS", "x VALUED 0.12345688 PASS", False),
    ("x VALUED 0.12345678 PASS", "x WITHHELD 0.12345678 PASS", False),
    ("Cases passed: 6 of 6", "Cases passed: 5 of 6", False),
    ("x VALUED 0.1", "x VALUED", False),
])
def test_same(saved, new, expected):
    assert check.same(saved, new) is expected


@pytest.mark.parametrize("source", ["price = 123.456\nraise ValueError(price)", "price = 123.456\nprice +"])
def test_failed_cell_prints_no_private_content(source, tmp_path, capfd):
    path = tmp_path / "private.ipynb"
    cells = [nbformat.v4.new_code_cell("x = 1"), nbformat.v4.new_code_cell(source)]
    nbformat.write(nbformat.v4.new_notebook(cells=cells), path)
    assert check.check_notebook(path) is False
    printed = "".join(capfd.readouterr())
    assert "stopped at cell 2 with CellExecutionError" in printed
    assert "price" not in printed and "123.456" not in printed
